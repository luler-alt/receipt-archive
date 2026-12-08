"""The hash-chained, append-only audit log (GeBüV Art. 8 "Protokollierung").

The log is the authoritative record of everything that happens to the archive:
which Beleg got which ID, every metadata correction, every rejected or failed
ingest. It is stored as JSON Lines, one file per UTC month (``log/YYYY-MM.jsonl``).

Each line is the canonical JSON of one entry::

    {seq, ts_utc, event, data, app_version, prev_hash, entry_hash}

* ``seq`` is global and gapless starting at 1, so deleted or inserted lines show
  up as sequence breaks.
* ``prev_hash`` is the ``entry_hash`` of the previous entry (64 zeros for the
  first), chained across month files, so reordering, deleting whole files or
  editing any earlier entry breaks the chain (GeBüV Art. 3 integrity).
* ``entry_hash`` = SHA-256 of the canonical JSON of the entry without
  ``entry_hash``.

Lines are appended with flush + ``os.fsync`` so an acknowledged entry survives a
power loss. Callers must hold the archive lock while appending.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import Any

from . import __version__
from .errors import LogCorruptError
from .hashing import canonical_json, sha256_bytes
from .timeutil import Clock, format_utc, system_clock

GENESIS_HASH = "0" * 64

EVENTS = frozenset(
    {
        "archive_initialized",
        "beleg_archived",
        "duplicate_rejected",
        "ingest_failed",
        "metadata_corrected",
        "annotation_set",
        "beleg_opened",
        "index_rebuilt",
        "chain_verified",
        # Phase 2: trusted timestamps (GeBüV Art. 9 "Zeitpunkt unverfälschbar nachweisbar")
        "timestamp_obtained",  # target, id, tsa, gen_time, serial, tsr_sha256
        "timestamp_failed",  # target, id, tsa, error
        "clock_skew_detected",  # target, id, tsa, gen_time, local_time, skew_s
        "log_sealed",  # seq, entry_hash, seal_file, tsas[{tsa, gen_time, serial, tsr_sha256}]
        "ots_stamped",  # target, id, calendars, ots_sha256
        "ots_upgraded",  # target, id, bitcoin_heights, ots_sha256
        "ots_failed",  # target, id, stage, error
        # Phase 3: text recognition (derived data, not evidence; see derived.py)
        "ocr_completed",  # id, engine, language, chars, pages, text_sha256, trigger
        "ocr_failed",  # id, error, trigger
        # Phase 4: the user confirmed that the scan/photo of a paper Beleg is
        # complete and legible (prerequisite for discarding the paper, Phase 5)
        "paper_scan_confirmed",  # id
        # Phase 5: off-site backup on kDrive (REST API, upload-only). Never
        # contains the API token (see backup.py).
        "backup_configured",  # drive_id, space, folder (0.5.0: host, remote_folder)
        "backup_confirmed",  # id, files[{path, sha256, size, action[, replaced_sha256]}]
        "backup_files_confirmed",  # files[{path, sha256, size, action}] (log, seals, tsa-certs, config)
        "backup_conflict",  # path, local_sha256, remote_sha256[, id]
        "backup_failed",  # target, error
        # Phase 6: regular checks of integrity and readability (GeBüV Art. 10),
        # audit export and the yearly re-seal (long-term validity of the evidence)
        "archive_verified",  # ok, counts, scope, report_sha256, report_files[{path, sha256}], belege, log_seq
        "export_created",  # range{basis, from, to}, count, kind, file, zip_sha256, target_dir_kind
        "archive_resealed",  # file, entries, root_hash, reason, log_seq, tsas[{tsa, gen_time, serial, tsr_sha256}]
        # 1.0: free-text note of the owner (e.g. an incident, a check done by
        # hand, a paper original handed over) - documented in the tamper-evident log
        "note_added",  # text, id (Beleg-ID or None)
    }
)

ENTRY_KEYS = frozenset({"seq", "ts_utc", "event", "data", "app_version", "prev_hash", "entry_hash"})

_MONTH_FILE_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])\.jsonl$")
_TAIL_CHUNK = 8192


@dataclass(frozen=True)
class LogHead:
    """Position of the newest entry (seq 0 / genesis hash for an empty log)."""

    seq: int
    entry_hash: str


EMPTY_HEAD = LogHead(0, GENESIS_HASH)


@dataclass(frozen=True)
class ChainVerifyResult:
    """Outcome of ``verify_chain``. ``reason`` is a German message if not ok."""

    ok: bool
    entries_checked: int
    last_seq: int
    last_hash: str
    first_broken_seq: int | None = None
    reason: str | None = None
    file: str | None = None
    line_no: int | None = None


def compute_entry_hash(entry: dict[str, Any]) -> str:
    """SHA-256 over the canonical JSON of the entry *without* ``entry_hash``."""
    body = {k: v for k, v in entry.items() if k != "entry_hash"}
    return sha256_bytes(canonical_json(body))


def month_files(log_dir: Path) -> list[Path]:
    """All month files in chronological (= lexical) order; other files are ignored."""
    if not log_dir.is_dir():
        return []
    return sorted(p for p in log_dir.iterdir() if p.is_file() and _MONTH_FILE_RE.match(p.name))


def _read_last_line(path: Path) -> bytes | None:
    """Return the last complete line of a file (without newline) or None if empty.

    Reads backwards in chunks so the cost does not grow with the file size.
    """
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        if size == 0:
            return None
        fh.seek(size - 1)
        if fh.read(1) != b"\n":
            # A torn write (crash mid-append). Repairing the log automatically
            # would itself be an undocumented change, so we refuse to continue.
            raise LogCorruptError(
                f"Protokolldatei {path.name} endet mit einer unvollständigen Zeile. "
                "Schreiben ist gesperrt; bitte 'verify-log' ausführen und den Fall prüfen."
            )
        end = size - 1  # offset of the final newline; the last line is [start, end)
        start = 0
        scan_end = end
        while scan_end > 0:
            chunk_start = max(0, scan_end - _TAIL_CHUNK)
            fh.seek(chunk_start)
            chunk = fh.read(scan_end - chunk_start)
            nl = chunk.rfind(b"\n")
            if nl != -1:
                start = chunk_start + nl + 1
                break
            scan_end = chunk_start
        fh.seek(start)
        return fh.read(end - start)


def _parse_line(raw: bytes, where: str) -> dict[str, Any]:
    try:
        entry = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LogCorruptError(f"Protokollzeile nicht lesbar ({where}): {exc}") from None
    if not isinstance(entry, dict) or set(entry) != ENTRY_KEYS:
        raise LogCorruptError(f"Protokollzeile hat ein ungültiges Format ({where}).")
    return entry


class AuditLog:
    """Append/read access to the log directory. Not thread-safe; hold the archive lock."""

    def __init__(self, log_dir: Path, clock: Clock = system_clock, app_version: str = __version__):
        self.log_dir = log_dir
        self._clock = clock
        self._app_version = app_version

    def head(self) -> LogHead:
        """Seq and hash of the newest entry, read from the file tail (cheap).

        The newest entry's own hash is re-checked: appending behind a modified
        entry would make the tampering look like legitimate history.
        """
        for path in reversed(month_files(self.log_dir)):
            raw = _read_last_line(path)
            if raw is None:
                continue  # empty month file (e.g. crash right after creation)
            entry = _parse_line(raw, path.name)
            if compute_entry_hash(entry) != entry["entry_hash"]:
                raise LogCorruptError(
                    f"Der letzte Protokolleintrag (seq {entry.get('seq')}) wurde verändert. "
                    "Schreiben ist gesperrt; bitte 'verify-log' ausführen."
                )
            return LogHead(entry["seq"], entry["entry_hash"])
        return EMPTY_HEAD

    def _target_file(self, ts_month: str) -> Path:
        # Normally the entry's UTC month. If the clock went backwards (NTP
        # correction, manual change) never append to an *older* month file:
        # the chain must stay readable in file-name order.
        name = f"{ts_month}.jsonl"
        files = month_files(self.log_dir)
        if files and files[-1].name > name:
            return files[-1]
        return self.log_dir / name

    def append(self, event: str, data: dict[str, Any]) -> dict[str, Any]:
        """Append one entry, fsync it and return it (including ``entry_hash``)."""
        if event not in EVENTS:
            raise ValueError(f"unknown audit event: {event}")
        head = self.head()
        now = self._clock()
        entry: dict[str, Any] = {
            "seq": head.seq + 1,
            "ts_utc": format_utc(now),
            "event": event,
            "data": dict(data),
            "app_version": self._app_version,
            "prev_hash": head.entry_hash,
        }
        entry["entry_hash"] = compute_entry_hash(entry)
        line = canonical_json(entry) + b"\n"
        path = self._target_file(now.astimezone(UTC).strftime("%Y-%m"))
        # One write call per line plus fsync: the entry is durable before the
        # caller reports success (GeBüV Art. 8 requires a complete log).
        with open(path, "ab") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())
        return entry

    def entries(self) -> Iterator[dict[str, Any]]:
        """Iterate over all entries in order (parsed, not verified; see ``verify_chain``)."""
        for path in month_files(self.log_dir):
            with open(path, "rb") as fh:
                for line_no, raw in enumerate(fh, start=1):
                    yield _parse_line(raw.rstrip(b"\n"), f"{path.name}:{line_no}")


def verify_chain(log_dir: Path) -> ChainVerifyResult:
    """Check the whole chain: format, gapless seq, prev_hash links, entry hashes.

    Detects edited entries (hash mismatch / non-canonical bytes), deleted or
    inserted lines (seq gap / prev_hash mismatch), reordering (seq out of order)
    and deleted month files in the middle (seq gap at the next file).
    Truncation of the *newest* entries cannot be seen from the chain alone; the
    archive-level check (manifests vs. log) and the timestamped log seals
    (``seals.py``) cover it.
    """
    expected_seq = 1
    prev_hash = GENESIS_HASH
    checked = 0

    def broken(reason: str, file: str, line_no: int | None) -> ChainVerifyResult:
        return ChainVerifyResult(
            ok=False,
            entries_checked=checked,
            last_seq=expected_seq - 1,
            last_hash=prev_hash,
            first_broken_seq=expected_seq,
            reason=reason,
            file=file,
            line_no=line_no,
        )

    for path in month_files(log_dir):
        content = path.read_bytes()
        lines = content.split(b"\n")
        trailing = lines.pop()  # b"" if the file ends with a newline
        for line_no, raw in enumerate(lines, start=1):
            if not raw.strip():
                return broken("Leere Zeile im Protokoll.", path.name, line_no)
            try:
                entry = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return broken("Zeile ist kein gültiges JSON (verändert oder beschädigt).", path.name, line_no)
            if not isinstance(entry, dict) or set(entry) != ENTRY_KEYS:
                return broken("Eintrag hat fehlende oder unbekannte Felder.", path.name, line_no)
            if entry["seq"] != expected_seq:
                return broken(
                    f"Sequenzbruch: erwartet seq {expected_seq}, gefunden {entry['seq']!r} "
                    "(Eintrag oder Monatsdatei gelöscht, eingefügt oder vertauscht).",
                    path.name,
                    line_no,
                )
            if entry["prev_hash"] != prev_hash:
                return broken(
                    "prev_hash passt nicht zum vorherigen Eintrag (Kette unterbrochen).",
                    path.name,
                    line_no,
                )
            if compute_entry_hash(entry) != entry["entry_hash"]:
                return broken("Eintrag wurde verändert (entry_hash stimmt nicht).", path.name, line_no)
            if canonical_json(entry) != raw:
                # Same content but different bytes (e.g. whitespace edits).
                return broken("Eintrag ist nicht in kanonischer Form (Datei verändert).", path.name, line_no)
            if entry["event"] not in EVENTS:
                return broken(f"Unbekanntes Ereignis {entry['event']!r}.", path.name, line_no)
            prev_hash = entry["entry_hash"]
            expected_seq += 1
            checked += 1
        if trailing:
            return broken("Unvollständige letzte Zeile (abgebrochener Schreibvorgang).", path.name, len(lines) + 1)

    return ChainVerifyResult(ok=True, entries_checked=checked, last_seq=expected_seq - 1, last_hash=prev_hash)
