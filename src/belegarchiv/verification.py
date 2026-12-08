"""Full archive verification (GeBüV Art. 10: regular checks of integrity and readability).

One entry point, ``verify_archive``, used by the CLI (``pruefen``), the GUI
("Archiv prüfen") and the maintenance (automatically every 30 days, with a
kDrive comparison once a year). Everything is checked offline from the files
and the log; nothing in the archive is changed except that the **Prüfbericht**
is written and the check is logged (``archive_verified``).

What is checked (each finding has a severity: OK / Hinweis / Warnung / Fehler):

* **Log** (Art. 8): hash chain over all month files (seq, prev_hash, entry
  hashes, canonical bytes); log seals (truncation/rewrite up to the newest
  seal; missing/changed seal files and tokens); unexpected files in ``log/``;
  1.0: plausibility of the PC clock (log times running backwards, i.e. a
  backdating attempt; logged ``clock_skew_detected``).
* **Re-seals** (long-term validity, ``reseal.py``): document unchanged,
  tokens valid, every listed file still present with the listed content.
* **Per Beleg** (Art. 3 integrity, Art. 9 time of storage): original
  re-hashed (SHA-256 **and** SHA-512) against manifest and log; manifest hash
  against the log, manifest consistent with the log entry; every logged
  ``.tsr`` re-verified offline against the pinned roots and the *current*
  manifest bytes (genTime = logged value, certificates valid at genTime);
  unlogged token files; OpenTimestamps proof matches log and manifest
  (attestation status); read-only attributes (warning only: tamper evidence
  comes from the hashes); **readability** (Art. 6: PDF opens and every page
  renders via pdfium, images decode completely via Pillow, the content
  matches the media type); unexpected files in the Beleg folder; derived OCR
  text consistent with the log (not evidence -> warning only); timestamp
  status (pending is a hint); 1.0: the number's month matches the archiving
  month, archiving time vs. the earliest genTime (1.1: a gap above
  ``timestamps.proof_grace_days`` is a Warnung "Archivierungszeit nicht
  nachgewiesen", as is a Beleg older than that without any valid token);
  backup coverage from the log.
* **Zeitnachweis des Protokolls** (1.1, GeBüV Art. 9): the archiving time
  and every log time come from the PC clock, which the owner can set back.
  Only a TSA genTime cannot be faked. Every log entry therefore needs an
  external witness within the grace period: the earliest genTime of a valid
  log seal or re-seal covering it (document names a log head at or after the
  entry, and that head is in the chain) or of a valid Beleg token whose
  manifest names such a head (``log_head_at_ingest``; the head hash ties the
  whole chain prefix to the manifest). Entries witnessed later are grouped
  into stretches (Warnung each); entries not yet witnessed are a Warnung once
  they are older than the grace period. The summary "Protokoll lückenlos
  zeitlich nachgewiesen seit …" appears at the top of the Prüfbericht. This
  is what exposes an archive rebuilt later with a backdated PC clock and
  fresh tokens (docs/Verfahrensdokumentation.md §6.6).
* **Archive folder**: Beleg folders without log entry, misplaced folders,
  unexpected files; TSA trust-anchor copies; certificates expiring soon.
* **Prüfberichte** of earlier checks unchanged (they are the evidence of the
  Art. 10 checks themselves); 1.1.1: the log head named in every report must
  still be in the chain (``_check_report_head``).
* **Backup** (Art. 9/10, second copy): pending files and open conflicts from
  the log; optionally (``remote=True``) a comparison with the kDrive copy
  that downloads every file (``backup.compare_remote(hashes=True)``, slow,
  respects the API rate limit). 1.1.1: an evidence file only on the kDrive
  (seal, log month, re-seal, Prüfbericht, Beleg file) is a Fehler - the local
  log was truncated or rewritten after the backup; this is the only check
  that sees a rewrite of the log tail within the grace period
  (docs/Verfahrensdokumentation.md §6.6).
* **Grace period** (1.1.1): ``timestamps.proof_grace_days`` from config.json
  is clamped to 1-30 days; any value other than 7 is a Warnung (config.json
  changes are not logged), named again in the report header ("Frist:").

The Prüfbericht is written to ``pruefberichte/YYYY/YYYY-MM-DD_HHMMSS_pruefbericht.txt``
(German, for people) and ``.json`` (machine-readable), both read-only;
``archive_verified`` {ok, counts, scope, report_sha256, report_files, belege,
log_seq} records their SHA-256, so the reports themselves are evidence and are
uploaded by the backup. A cancelled check writes and logs nothing.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import (
    __version__,
    auditlog,
    backup,
    config,
    derived,
    evidence,
    filetypes,
    ids,
    reseal,
    seals,
    timestamps,
)
from .errors import BelegarchivError, LogCorruptError
from .fsutil import write_once
from .hashing import CHUNK_SIZE, digest_file, sha256_bytes
from .manifest import MANIFEST_FILENAME, parse_manifest
from .retention import RetentionSettings, retention_until
from .timeutil import format_utc, to_zurich
from .views import BelegView, apply_change

if TYPE_CHECKING:
    from .app import Network
    from .archive import Archive

SEV_OK = "OK"
SEV_HINT = "Hinweis"
SEV_WARN = "Warnung"
SEV_ERROR = "Fehler"
SEVERITIES = (SEV_ERROR, SEV_WARN, SEV_HINT, SEV_OK)  # display order
_RANK = {SEV_OK: 0, SEV_HINT: 1, SEV_WARN: 2, SEV_ERROR: 3}
_PLURAL = {SEV_ERROR: "Fehler", SEV_WARN: "Warnungen", SEV_HINT: "Hinweise", SEV_OK: "OK"}

SCOPE_LOCAL = "lokal"
SCOPE_REMOTE = "lokal+kdrive"
REPORT_SCHEMA = "belegarchiv.pruefbericht/1"
REPORT_SUFFIX = "_pruefbericht"
REPORT_NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}_pruefbericht(-\d+)?\.(txt|json)$")
MAX_PDF_PAGES = 500

_SEAL_NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_seq\d+\.json(\.[a-z0-9_-]+\.tsr)?$")
_RESEAL_FILE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_reseal(-\d+)?\.json(\.[a-z0-9_-]+\.tsr)?$")
_TOKEN_RE = re.compile(r"^manifest\.json\.([a-z0-9][a-z0-9_-]{0,31})\.tsr$")
_ROOT_KNOWN = {"archiv", "log", "tsa-certs", "staging", "abgeleitet", evidence.REPORTS_DIRNAME, "config.json",
               "index.sqlite", "archive.lock"}  # fmt: skip


class VerificationCancelled(Exception):
    """Raised internally when the user cancels; ``verify_archive`` returns a result with ``cancelled``."""


@dataclass(frozen=True)
class Progress:
    """Progress of a running check (``done`` of ``total`` steps, German text)."""

    done: int
    total: int
    text: str

    def __str__(self) -> str:
        return f"{self.text} ({self.done}/{self.total})" if self.total else self.text


ProgressCallback = Callable[[Progress], None]


@dataclass
class Finding:
    """One check result that is not plain OK (and global OK lines for the report)."""

    severity: str
    area: str
    message: str
    beleg_id: str | None = None
    path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"severity": self.severity, "area": self.area, "message": self.message, "beleg_id": self.beleg_id,
                "path": self.path}  # fmt: skip

    def text(self) -> str:
        where = f"[{self.beleg_id}] " if self.beleg_id else ""
        return f"{where}{self.area}: {self.message}"


@dataclass
class BelegCheck:
    """All checks of one Beleg."""

    id: str
    belegdatum: str | None = None
    lieferant: str | None = None
    retention_until: str | None = None  # ISO date
    checks: list[tuple[str, str, str]] = field(default_factory=list)  # (name, severity, detail)

    @property
    def severity(self) -> str:
        return max((c[1] for c in self.checks), key=lambda s: _RANK[s], default=SEV_OK)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "belegdatum": self.belegdatum, "lieferant": self.lieferant,
                "retention_until": self.retention_until, "severity": self.severity,
                "checks": [{"name": n, "severity": s, "detail": d} for n, s, d in self.checks]}  # fmt: skip


@dataclass
class VerificationResult:
    """Everything a full check found. ``ok`` = no Fehler and not cancelled."""

    scope: str
    started_utc: str
    app_version: str = __version__
    archive_uuid: str | None = None
    finished_utc: str = ""
    duration_ms: int = 0
    log_seq: int = 0
    log_hash: str = auditlog.GENESIS_HASH
    findings: list[Finding] = field(default_factory=list)
    passed: list[Finding] = field(default_factory=list)  # global checks that were OK
    belege: list[BelegCheck] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=lambda: {s: 0 for s in SEVERITIES})
    cancelled: bool = False
    remote_requested: bool = False
    report_txt: Path | None = None
    report_json: Path | None = None
    report_sha256: str | None = None
    log_entry_seq: int | None = None
    log_error: str | None = None
    # 1.1: time proof of the log (``_check_time_proof``): one German summary
    # line for the top of the Prüfbericht, False if some entries have no
    # timely TSA witness, and the start of the latest fully witnessed stretch.
    time_proof: str = ""
    time_proof_ok: bool = True
    time_proof_since_utc: str | None = None
    # 1.1.1: grace period of the time proof as used (clamped) and as found in
    # config.json; a deviation from the default is a Warnung (_check_grace_setting).
    proof_grace_days: float = timestamps.PROOF_GRACE_DEFAULT_DAYS
    proof_grace_configured: Any = timestamps.PROOF_GRACE_DEFAULT_DAYS
    proof_grace_deviates: bool = False

    @property
    def ok(self) -> bool:
        return not self.cancelled and self.counts.get(SEV_ERROR, 0) == 0

    @property
    def severity(self) -> str:
        return max((s for s in SEVERITIES if self.counts.get(s) and s != SEV_OK), key=lambda s: _RANK[s], default=SEV_OK)

    def by_severity(self, severity: str) -> list[Finding]:
        if severity == SEV_OK:
            return list(self.passed)
        return [f for f in self.findings if f.severity == severity]

    def summary(self) -> str:
        """One German line, e.g. ``Archiv geprüft: in Ordnung (2 Hinweise)``.

        1.1: Warnungen are never hidden behind "in Ordnung" (the GUI shows this
        line as the headline): with Warnungen it says so, and a time proof
        with gaps is named explicitly.
        """
        if self.cancelled:
            return "Archivprüfung abgebrochen (nichts gespeichert)"
        parts = [f"{self.counts[s]} {_PLURAL[s]}" for s in (SEV_ERROR, SEV_WARN, SEV_HINT) if self.counts.get(s)]
        if not self.ok:
            verdict = "FEHLER gefunden"
        elif self.counts.get(SEV_WARN):
            verdict = "keine Fehler, aber Warnungen beachten"
        else:
            verdict = "in Ordnung"
        gap = "" if self.time_proof_ok else " – Zeitnachweis lückenhaft"
        return f"Archiv geprüft: {verdict}" + (f" ({', '.join(parts)})" if parts else "") + gap

    @property
    def verdict(self) -> str:
        """The verdict line of the Prüfbericht (also shown by the GUI)."""
        if self.cancelled:
            return "ABGEBROCHEN – unvollständige Prüfung"
        if not self.ok:
            return f"NICHT BESTANDEN – {self.counts.get(SEV_ERROR, 0)} Fehler"
        warnings = self.counts.get(SEV_WARN, 0)
        if not self.time_proof_ok:
            return (f"BESTANDEN MIT WARNUNGEN – keine Fehler, aber Zeitpunkt der Speicherung nicht lückenlos "
                    f"nachgewiesen ({warnings} Warnung(en), siehe unten)")  # fmt: skip
        if warnings:
            return f"BESTANDEN MIT WARNUNGEN – keine Fehler, {warnings} Warnung(en) (siehe unten)"
        return "BESTANDEN – keine Fehler gefunden"

    # -------------------------------------------------------------- report

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": REPORT_SCHEMA,
            "ok": self.ok,
            "scope": self.scope,
            "started_utc": self.started_utc,
            "finished_utc": self.finished_utc,
            "duration_ms": self.duration_ms,
            "app_version": self.app_version,
            "archive_uuid": self.archive_uuid,
            "log_head": {"seq": self.log_seq, "entry_hash": self.log_hash},
            "counts": dict(self.counts),
            "stats": dict(self.stats),
            "time_proof": {"ok": self.time_proof_ok, "text": self.time_proof, "since_utc": self.time_proof_since_utc,
                           "grace_days": self.proof_grace_days, "grace_days_configured": self.proof_grace_configured,
                           "grace_days_default": timestamps.PROOF_GRACE_DEFAULT_DAYS},
            "findings": [f.to_dict() for f in self.findings],
            "passed": [f.to_dict() for f in self.passed],
            "belege": [b.to_dict() for b in self.belege],
        }

    def to_text(self) -> str:
        return _report_text(self)


# ------------------------------------------------------------------ helpers


class _Files:
    """Hash cache for one run (each file is read once, also for the re-seal checks)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._whole: dict[str, tuple[str, int] | None] = {}
        self.bytes_hashed = 0
        self.files_hashed = 0

    def whole(self, rel: str) -> tuple[str, int] | None:
        if rel not in self._whole:
            try:
                digests = digest_file(self.root / rel)
                self._whole[rel] = (digests.sha256, digests.size)
                self.bytes_hashed += digests.size
                self.files_hashed += 1
            except OSError:
                self._whole[rel] = None
        return self._whole[rel]

    def remember(self, rel: str, sha256: str, size: int) -> None:
        """Record a file hashed elsewhere in this run (counted, reused by the re-seal checks)."""
        if rel not in self._whole:
            self.bytes_hashed += size
            self.files_hashed += 1
        self._whole[rel] = (sha256, size)

    def prefix(self, rel: str, size: int) -> str | None:
        import hashlib

        try:
            with open(self.root / rel, "rb") as fh:
                h = hashlib.sha256()
                remaining = size
                while remaining > 0:
                    chunk = fh.read(min(CHUNK_SIZE, remaining))
                    if not chunk:
                        return None  # file is shorter than at re-seal time
                    h.update(chunk)
                    remaining -= len(chunk)
            return h.hexdigest()
        except OSError:
            return None


def _read_entries_tolerant(log_dir: Path) -> tuple[list[dict[str, Any]], int]:
    """All parsable log entries (a damaged line is skipped and counted; the chain check reports it)."""
    entries, broken = [], 0
    for path in auditlog.month_files(log_dir):
        for raw in path.read_bytes().split(b"\n"):
            if not raw.strip():
                continue
            try:
                entry = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                broken += 1
                continue
            if isinstance(entry, dict) and set(entry) == auditlog.ENTRY_KEYS and isinstance(entry.get("data"), dict):
                entries.append(entry)
            else:
                broken += 1
    return entries, broken


def check_readable(path: Path, media_type: str | None) -> tuple[bool, str]:
    """Can the original still be opened and decoded completely (GeBüV Art. 6)? Returns (ok, German detail)."""
    from .errors import UnsupportedFileError

    try:
        file_type = filetypes.detect(path)
    except UnsupportedFileError as exc:
        return False, str(exc)
    except OSError as exc:
        return False, f"Datei nicht lesbar: {exc}"
    if media_type and file_type.media_type != media_type:
        return False, f"Inhalt ({file_type.media_type}) passt nicht zum Manifest ({media_type})."
    if file_type.family == "pdf":
        return _pdf_readable(path)
    return _image_readable(path, file_type.family)


def _pdf_readable(path: Path) -> tuple[bool, str]:
    import pypdfium2 as pdfium

    from .textextract import PDFIUM_LOCK

    with PDFIUM_LOCK:
        try:
            pdf = pdfium.PdfDocument(str(path))
        except Exception as exc:
            return False, f"PDF lässt sich nicht öffnen: {exc}"
        try:
            count = len(pdf)
            if count == 0:
                return False, "PDF enthält keine Seiten."
            for number in range(min(count, MAX_PDF_PAGES)):
                page = pdf[number]
                try:
                    width, height = page.get_size()
                    # Tiny rendering: proves that the page content can be interpreted.
                    bitmap = page.render(scale=96 / max(width, height, 1))
                    bitmap.close()
                finally:
                    page.close()
        except Exception as exc:
            return False, f"PDF-Seite nicht darstellbar: {exc}"
        finally:
            pdf.close()
    return True, f"PDF, {count} Seite(n) darstellbar"


def _image_readable(path: Path, family: str) -> tuple[bool, str]:
    from PIL import Image, ImageSequence

    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    try:
        with Image.open(path) as img:
            frames = 0
            for frame in ImageSequence.Iterator(img) if family == "tiff" else [img]:
                frame.load()  # decodes all pixel data: a truncated/corrupt file fails here
                frames += 1
            size = f"{img.width}x{img.height}"
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        return False, f"Bild lässt sich nicht dekodieren: {exc}"
    pages = f", {frames} Seiten" if frames > 1 else ""
    return True, f"{family.upper()} {size}{pages} dekodierbar"


def _writable(path: Path) -> bool:
    return path.exists() and os.access(path, os.W_OK)


# --------------------------------------------------------------- the check


class _Run:
    """State of one verification run."""

    def __init__(self, archive: Archive, result: VerificationResult, progress: ProgressCallback | None,
                 cancel: Callable[[], bool] | None) -> None:  # fmt: skip
        self.archive = archive
        self.result = result
        self.progress = progress
        self.cancel = cancel
        self.files = _Files(archive.root)
        self.done = 0
        self.total = 0
        # Beleg-ID -> German note: archived while the PC clock ran backwards (see _check_clock)
        self.clock_suspect: dict[str, str] = {}
        # 1.1: reference time of this check ("now" of the archive clock, injectable in tests)
        self.now = timestamps.parse_utc(result.started_utc)
        # 1.1: external witnesses of the log (``_check_time_proof``): (covered seq, genTime, source text).
        # A witness proves that the log up to the covered seq existed at genTime.
        self.witnesses: list[tuple[int, datetime, str]] = []

    def step(self, text: str, advance: int = 1) -> None:
        if self.cancel is not None and self.cancel():
            raise VerificationCancelled
        if self.progress is not None:
            self.progress(Progress(self.done, self.total, text))
        self.done += advance

    def add(self, severity: str, area: str, message: str, beleg_id: str | None = None, path: str | None = None) -> None:
        self.result.counts[severity] = self.result.counts.get(severity, 0) + 1
        finding = Finding(severity, area, message, beleg_id, path)
        if severity == SEV_OK:
            if beleg_id is None:
                self.result.passed.append(finding)
        else:
            self.result.findings.append(finding)

    def beleg(self, check: BelegCheck, name: str, severity: str, detail: str, path: str | None = None) -> None:
        check.checks.append((name, severity, detail))
        self.add(severity, name, detail, check.id, path)


def verify_archive(
    archive: Archive,
    *,
    remote: bool = False,
    network: Network | None = None,
    progress: ProgressCallback | None = None,
    cancel: Callable[[], bool] | threading.Event | None = None,
    write_report: bool = True,
    readability: bool = True,
) -> VerificationResult:
    """Run the full check; write + log the Prüfbericht (unless cancelled or ``write_report=False``).

    ``remote`` adds the comparison with the kDrive copy (downloads every
    file). ``cancel`` is polled between steps (a ``threading.Event`` or a
    callable). Never raises for problems found - they are findings.
    """
    if isinstance(cancel, threading.Event):
        cancel = cancel.is_set
    started = time.perf_counter()
    result = VerificationResult(scope=SCOPE_LOCAL, started_utc=format_utc(archive.now()), remote_requested=remote)
    try:
        result.archive_uuid = config.load_config(archive.root).get("archive_uuid")
    except (OSError, ValueError):
        result.archive_uuid = None
    run = _Run(archive, result, progress, cancel)
    try:
        _verify(run, remote, network, readability)
    except VerificationCancelled:
        result.cancelled = True
    result.finished_utc = format_utc(archive.now())
    result.duration_ms = int((time.perf_counter() - started) * 1000)
    result.stats["dateien_gehasht"] = run.files.files_hashed
    result.stats["bytes_gehasht"] = run.files.bytes_hashed
    if not result.cancelled and write_report:
        write_and_log(archive, result)
    return result


def _verify(run: _Run, remote: bool, network: Network | None, readability: bool) -> None:
    archive = run.archive
    result = run.result
    entries, broken_lines = _read_entries_tolerant(archive.log_dir)
    facts = evidence.LogFacts.from_entries(entries)
    run.total = len(facts.belege) + 8 + (1 if remote else 0)

    # 1. Log: hash chain (GeBüV Art. 8)
    run.step("Protokoll-Hashkette")
    chain = auditlog.verify_chain(archive.log_dir)
    result.log_seq, result.log_hash = chain.last_seq, chain.last_hash
    result.stats["protokolleintraege"] = chain.entries_checked
    if chain.ok:
        run.add(SEV_OK, "Protokoll", f"Hashkette ununterbrochen: {chain.entries_checked} Einträge, bis seq {chain.last_seq}.")
    else:
        where = f"{chain.file}, Zeile {chain.line_no}" if chain.file else "?"
        run.add(SEV_ERROR, "Protokoll", f"Hashkette unterbrochen bei seq {chain.first_broken_seq} ({where}): {chain.reason}",
                path=f"log/{chain.file}" if chain.file else None)  # fmt: skip
    if broken_lines:
        run.add(SEV_ERROR, "Protokoll", f"{broken_lines} Protokollzeile(n) nicht lesbar.")
    chain_hashes = {e["seq"]: e["entry_hash"] for e in entries}
    _check_log_folder(run)
    settings_ts = timestamps.TimestampSettings.from_archive(archive)
    _check_grace_setting(run, settings_ts)
    _check_clock(run, entries, settings_ts)

    # 2. Seals (truncation of the log tail)
    run.step("Protokoll-Siegel")
    _check_seals(run, chain, facts, chain_hashes)

    # 3. Re-seals (long-term validity)
    run.step("Re-Siegel")
    reseal_findings, reseal_count = reseal.verify_reseals(archive, entries, chain_hashes, run.files.whole, run.files.prefix)
    # 1.1: a valid re-seal names a log head that is in the chain: it witnesses the log up to there.
    for seq, gen_time, name in reseal.log_witnesses(archive, chain_hashes):
        run.witnesses.append((seq, gen_time, f"Re-Siegel {name}"))
    for f in reseal_findings:
        run.add(f.severity, "Re-Siegel", f.message, path=f.path)
    result.stats["re_siegel"] = reseal_count
    if reseal_count and not any(f.severity == SEV_ERROR for f in reseal_findings):
        run.add(SEV_OK, "Re-Siegel", f"{reseal_count} Re-Siegel geprüft (Zeitstempel und alle aufgeführten Dateien).")
    elif not reseal_count:
        run.add(SEV_HINT, "Re-Siegel", "Noch kein Re-Siegel vorhanden (wird jährlich automatisch erstellt).")

    # 4. Earlier Prüfberichte (evidence of the Art. 10 checks)
    run.step("Frühere Prüfberichte")
    _check_reports(run, facts, chain_hashes if chain.ok else None)

    # 5. Belege
    try:
        retention_settings = RetentionSettings.from_archive(archive)
    except BelegarchivError as exc:
        run.add(SEV_WARN, "Aufbewahrung", f"{exc} Es wird das Kalenderjahr verwendet.")
        retention_settings = RetentionSettings()
    backup_settings = backup.BackupSettings.from_archive(archive)
    backup_state = backup.BackupLog.from_entries(entries)
    changes: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        if entry["event"] in ("metadata_corrected", "annotation_set"):
            changes.setdefault(entry["data"]["id"], []).append(entry)
    total = len(facts.belege)
    for number, record in enumerate(facts.belege.values(), start=1):
        run.step(f"Beleg {record.id} ({number} von {total})")
        result.belege.append(_check_beleg(run, record, chain_hashes, changes.get(record.id, []), settings_ts,
                                          retention_settings, backup_settings, backup_state, readability))  # fmt: skip
    result.stats["belege"] = total

    # 5b. 1.1: time proof of the log (needs the witnesses of seals, re-seals and Belege)
    run.step("Zeitnachweis des Protokolls")
    _check_time_proof(run, entries, settings_ts)

    # 6. Archive folder: orphans and unexpected files (with a fresh look at the log:
    # a Beleg archived by another process while this check ran is not an orphan)
    run.step("Archiv-Ordner")
    fresh, _ = _read_entries_tolerant(archive.log_dir)
    _check_archive_folder(run, evidence.LogFacts.from_entries(fresh))
    _check_root(run)

    # 7. TSA trust anchors and certificate expiry
    run.step("Zertifikate der Zeitstempelstellen")
    for problem in timestamps.check_anchor_files(archive):
        run.add(SEV_ERROR, "Zertifikate", problem)
    window = reseal.ResealSettings.from_archive(archive).expiry_window_days
    expiring = reseal.expiring_certificates(archive, archive.now(), window)
    for cert in expiring[:10]:
        run.add(SEV_HINT, "Zertifikate", f"{cert.text()}; das jährliche Re-Siegel erneuert den Nachweis rechtzeitig.")
    if not expiring:
        run.add(SEV_OK, "Zertifikate", f"Kein Zertifikat der Zeitstempelstellen läuft in den nächsten {window} Tagen ab.")

    # 8. Backup coverage (from the log)
    run.step("Backup-Stand")
    _check_backup(run, archive, entries, backup_settings, backup_state)

    # 9. Optional: comparison with the kDrive copy
    if remote:
        run.step("Vergleich mit der kDrive-Kopie")
        _check_remote(run, network)


def _check_log_folder(run: _Run) -> None:
    log_dir = run.archive.log_dir
    if not log_dir.is_dir():
        return
    known = {p.name for p in auditlog.month_files(log_dir)} | {"seals", evidence.RESEALS_DIRNAME}
    for path in sorted(log_dir.iterdir()):
        if path.name not in known:
            run.add(SEV_WARN, "Protokoll", f"Unerwartete Datei im Protokoll-Ordner: log/{path.name}", path=f"log/{path.name}")
    folder = log_dir / evidence.RESEALS_DIRNAME
    if folder.is_dir():
        for path in sorted(folder.iterdir()):
            if not _RESEAL_FILE_RE.match(path.name):
                rel = f"log/{evidence.RESEALS_DIRNAME}/{path.name}"
                run.add(SEV_WARN, "Re-Siegel", f"Unerwartete Datei: {rel}", path=rel)


MAX_CLOCK_FINDINGS = 10


def _swiss_time(dt: datetime) -> str:
    """``TT.MM.JJJJ HH:MM`` in Zurich time (for findings)."""
    return to_zurich(dt).strftime("%d.%m.%Y %H:%M")


def _duration_text(seconds: float) -> str:
    """German duration for findings: minutes below 2 h, hours below 2 days, else days."""
    seconds = abs(seconds)
    if seconds < 2 * 3600:
        return f"{max(1, round(seconds / 60))} Minuten"
    if seconds < 2 * 86400:
        return f"{round(seconds / 3600)} Stunden"
    return f"{round(seconds / 86400)} Tage"


def _check_clock(run: _Run, entries: list[dict[str, Any]], settings: timestamps.TimestampSettings) -> None:
    """Plausibility of the PC clock (GeBüV Art. 9: the time of storage must not be falsifiable).

    The order of the log entries is protected by the hash chain (and the
    seals), so an entry whose time is clearly *before* an earlier entry shows
    that the PC clock was set back - e.g. an attempt to backdate a Beleg
    into an earlier month. Its archiving time and the month in its number then
    come from a wrong clock; the trusted time of storage is the genTime of the
    TSA tokens. Each such phase is a Warnung (contiguous entries reported
    once), and so is every logged ``clock_skew_detected`` (the TSA time
    differed from the PC clock by more than ``clock_skew_warn_s`` when a
    token was obtained). Small corrections (below ``clock_skew_warn_s``, e.g.
    by Windows time synchronisation) are ignored.
    """
    limit = settings.clock_skew_warn_s
    newest: tuple[datetime, int] | None = None  # latest time seen so far and its seq
    phases: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for entry in entries:
        try:
            ts = timestamps.parse_utc(entry["ts_utc"])
        except (KeyError, TypeError, ValueError):
            continue
        behind = newest is not None and (newest[0] - ts).total_seconds() > limit
        if behind:
            if current is None:
                current = {"first": entry, "ts": ts, "newest": newest, "ids": []}
                phases.append(current)
            current["last"] = entry
            if entry["event"] == "beleg_archived":
                current["ids"].append(entry["data"]["id"])
        else:
            current = None
        if newest is None or ts > newest[0]:
            newest = (ts, entry["seq"])
    for phase in phases[:MAX_CLOCK_FINDINGS]:
        first, last = phase["first"], phase["last"]
        newest_ts, newest_seq = phase["newest"]
        span = f"seq {first['seq']}" if first is last else f"seq {first['seq']}–{last['seq']}"
        belege = f" Betroffene Belege: {', '.join(phase['ids'])}." if phase["ids"] else ""
        run.add(SEV_WARN, "PC-Uhr", f"PC-Uhr lief rückwärts: Protokolleinträge {span} tragen eine Zeit "
                                    f"({_swiss_time(phase['ts'])}) {_duration_text((newest_ts - phase['ts']).total_seconds())} "
                                    f"vor dem früheren Eintrag seq {newest_seq} ({_swiss_time(newest_ts)}).{belege} "
                                    "Archivierungszeit und Monat der Belegnummer stammen dort von einer falschen "
                                    "Uhr; massgebend ist der Zeitstempel (genTime) der Zeitstempelstellen.")  # fmt: skip
        for beleg_id in phase["ids"]:
            run.clock_suspect[beleg_id] = (f"archiviert, als die PC-Uhr rückwärts lief (Protokoll {span}); "
                                           "massgebend ist der Zeitstempel (genTime)")  # fmt: skip
    if len(phases) > MAX_CLOCK_FINDINGS:
        run.add(SEV_WARN, "PC-Uhr", f"… und {len(phases) - MAX_CLOCK_FINDINGS} weitere Abschnitte mit rückwärts laufender PC-Uhr.")
    skews = [e for e in entries if e["event"] == "clock_skew_detected"]
    for entry in skews[:MAX_CLOCK_FINDINGS]:
        data = entry["data"]
        is_beleg = data.get("target") == timestamps.TARGET_MANIFEST
        what = f"Beleg {data.get('id')}" if is_beleg else f"{data.get('target')} {data.get('id')}"
        run.add(SEV_WARN, "PC-Uhr", f"PC-Uhr wich beim Zeitstempel von {data.get('tsa')} für {what} um "
                                    f"{_duration_text(int(data.get('skew_s', 0)))} ab ({int(data.get('skew_s', 0))} s; "
                                    f"Protokoll seq {entry['seq']}). Uhrzeit des PCs prüfen; massgebend ist genTime.",
                beleg_id=data.get("id") if is_beleg else None)  # fmt: skip
    if len(skews) > MAX_CLOCK_FINDINGS:
        run.add(SEV_WARN, "PC-Uhr", f"… und {len(skews) - MAX_CLOCK_FINDINGS} weitere Abweichungen der PC-Uhr.")
    if not phases and not skews:
        run.add(SEV_OK, "PC-Uhr", "Protokollzeiten fortlaufend, keine Abweichung der PC-Uhr von den Zeitstempelstellen.")


def _check_seals(run: _Run, chain: auditlog.ChainVerifyResult, facts: evidence.LogFacts,
                 chain_hashes: dict[int, str]) -> None:  # fmt: skip
    archive = run.archive
    if not chain.ok:
        run.add(SEV_HINT, "Siegel", "Siegelprüfung übersprungen, weil die Hashkette unterbrochen ist.")
        return
    try:
        # Every seal file is parsed and its tokens re-verified once; the same
        # checks serve the truncation check, the newest seal and the witnesses.
        seal_checks = seals.check_all_seal_files(archive)
        problems = seals.verify_seals(archive, chain, checks=seal_checks)
    except Exception as exc:  # a check that cannot run must never say "OK"
        run.add(SEV_ERROR, "Siegel", f"Siegelprüfung konnte nicht ausgeführt werden: {exc}")
        return
    for name, check in seal_checks.items():
        # 1.1: a seal with a valid token whose head is in the chain witnesses the log up to its seq.
        if check.valid_tokens and check.seq is not None and chain_hashes.get(check.seq) == check.entry_hash:
            times = [timestamps.parse_utc(t) for t in check.gen_times if t]
            if times:
                run.witnesses.append((check.seq, min(times), f"Siegel {name}"))
    for problem in problems:
        run.add(SEV_ERROR, "Siegel", problem)
    logged = {Path(e["data"]["seal_file"]).name for e in facts.seals}
    for entry in facts.seals:
        for name in [Path(entry["data"]["seal_file"]).name] + [
                f"{Path(entry['data']['seal_file']).name}.{t['tsa']}.tsr" for t in entry["data"].get("tsas", [])]:  # fmt: skip
            path = archive.seals_dir / name
            if _writable(path):
                run.add(SEV_WARN, "Siegel", f"Schreibschutz fehlt: log/seals/{name}", path=f"log/seals/{name}")
    if archive.seals_dir.is_dir():
        for path in sorted(archive.seals_dir.iterdir()):
            base = path.name.split(".json")[0] + ".json"
            if not _SEAL_NAME_RE.match(path.name):
                run.add(SEV_WARN, "Siegel", f"Unerwartete Datei: log/seals/{path.name}", path=f"log/seals/{path.name}")
            elif base not in logged:
                run.add(SEV_WARN, "Siegel", f"log/seals/{path.name} ist nicht im Protokoll verzeichnet "
                                            "(abgebrochener Vorgang; beweist nichts).", path=f"log/seals/{path.name}")  # fmt: skip
    newest = seals.newest_seal(archive, checks=seal_checks)
    if not problems:
        if newest is not None:
            run.add(SEV_OK, "Siegel", f"{len(facts.seals)} Siegel geprüft; neuestes bis seq {newest.seq} "
                                      f"(Zeitstempel {', '.join(newest.gen_times)} von {', '.join(newest.valid_tokens)}).")  # fmt: skip
        else:
            run.add(SEV_HINT, "Siegel", "Noch kein Protokoll-Siegel vorhanden (wird mit Internetverbindung täglich erstellt).")
    if newest is not None and newest.seq is not None and chain.last_seq > newest.seq:
        run.add(SEV_OK, "Siegel", f"Einträge nach seq {newest.seq} sind durch die Hashkette geschützt und werden "
                                  "beim nächsten Siegel versiegelt.")  # fmt: skip


def _check_reports(run: _Run, facts: evidence.LogFacts, chain_hashes: dict[int, str] | None) -> None:
    files = evidence.report_files(facts)
    bad = 0
    for item in files:
        current = run.files.whole(item.path)
        if current is None:
            bad += 1
            run.add(SEV_ERROR, "Prüfberichte", f"Prüfbericht {item.path} fehlt.", path=item.path)
        elif current[0] != item.sha256:
            bad += 1
            run.add(SEV_ERROR, "Prüfberichte", f"Prüfbericht {item.path} wurde verändert (SHA-256 ≠ Protokoll).", path=item.path)
        elif _writable(run.archive.root / item.path):
            run.add(SEV_WARN, "Prüfberichte", f"Schreibschutz fehlt: {item.path}", path=item.path)
    logged = {item.path for item in files}
    folder = run.archive.root / evidence.REPORTS_DIRNAME
    if folder.is_dir():
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            rel = evidence.rel(run.archive, path)
            if rel not in logged:
                run.add(SEV_WARN, "Prüfberichte", f"{rel} ist nicht im Protokoll verzeichnet.", path=rel)
            if chain_hashes is not None and path.suffix == ".json":
                _check_report_head(run, path, rel, chain_hashes)
    if files and not bad:
        run.add(SEV_OK, "Prüfberichte", f"{len(facts.reports)} frühere(r) Prüfbericht(e) unverändert.")


def _check_report_head(run: _Run, path: Path, rel: str, chain_hashes: dict[int, str]) -> None:
    """1.1.1: the log head named in a Prüfbericht (.json) must still be in the chain.

    A report records ``log_head`` {seq, entry_hash} of the log it checked.
    Reports logged in the kept part of a log always match; a report left
    behind after the log was truncated or rewritten behind it (its own
    ``archive_verified`` entry removed) names a head the current chain no
    longer has. The same comparison by hand works for a Prüfbericht or
    Prüfpaket kept outside the archive (Prüfanleitung §3.3).
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        head = data["log_head"]
        seq, entry_hash = int(head["seq"]), str(head["entry_hash"])
    except (OSError, ValueError, KeyError, TypeError):
        return  # not a Prüfbericht of this program (an unexpected file is reported above)
    if data.get("schema") != REPORT_SCHEMA or seq <= 0:
        return
    current = chain_hashes.get(seq)
    if current is None:
        last = max(chain_hashes, default=0)
        run.add(SEV_ERROR, "Prüfberichte", f"{rel} nennt den Protokollstand seq {seq}, das Protokoll endet aber bei seq "
                                           f"{last}: es wurde nach diesem Prüfbericht gekürzt.", path=rel)  # fmt: skip
    elif current != entry_hash:
        run.add(SEV_ERROR, "Prüfberichte", f"{rel} nennt für seq {seq} den entry_hash {entry_hash[:16]}…, das Protokoll "
                                           f"hat dort {current[:16]}…: das Protokoll wurde nach diesem Prüfbericht "
                                           "umgeschrieben.", path=rel)  # fmt: skip


def _view_for(record: evidence.BelegRecord, manifest: dict[str, Any] | None, changes: list[dict[str, Any]]) -> BelegView:
    fields = dict((manifest or {}).get("fields") or {})
    view = BelegView(id=record.id, manifest=manifest or {}, fields=fields, source=(manifest or {}).get("source"),
                     archived_seq=record.seq)  # fmt: skip
    for entry in changes:
        apply_change(view, entry)
    return view


def _check_beleg(
    run: _Run,
    record: evidence.BelegRecord,
    chain_hashes: dict[int, str],
    changes: list[dict[str, Any]],
    ts_settings: timestamps.TimestampSettings,
    retention_settings: RetentionSettings,
    backup_settings: backup.BackupSettings,
    backup_state: backup.BackupLog,
    readability: bool,
) -> BelegCheck:
    archive = run.archive
    check = BelegCheck(record.id)
    folder = archive.beleg_dir(record.id)
    folder_rel = evidence.rel(archive, folder)
    if not folder.is_dir():
        run.beleg(check, "Beleg-Ordner", SEV_ERROR, f"Ordner {folder_rel} fehlt.", folder_rel)
        return check

    # --- manifest (hash from the log, consistency with the log entry)
    manifest_path = folder / MANIFEST_FILENAME
    manifest_rel = f"{folder_rel}/{MANIFEST_FILENAME}"
    manifest: dict[str, Any] | None = None
    manifest_bytes: bytes | None = None
    try:
        manifest_bytes = manifest_path.read_bytes()
    except OSError:
        run.beleg(check, "Manifest", SEV_ERROR, "Manifest fehlt.", manifest_rel)
    if manifest_bytes is not None:
        run.files.remember(manifest_rel, sha256_bytes(manifest_bytes), len(manifest_bytes))
        if sha256_bytes(manifest_bytes) != record.manifest_sha256:
            run.beleg(check, "Manifest", SEV_ERROR, "Manifest wurde verändert (SHA-256 ≠ Protokoll).", manifest_rel)
        try:
            manifest = parse_manifest(manifest_bytes)
        except Exception as exc:
            run.beleg(check, "Manifest", SEV_ERROR, f"Manifest nicht lesbar: {exc}", manifest_rel)
        if manifest is not None and sha256_bytes(manifest_bytes) == record.manifest_sha256:
            problems = []
            head = manifest.get("log_head_at_ingest") or {}
            if manifest.get("id") != record.id or manifest.get("sha256") != record.sha256:
                problems.append("widerspricht dem Protokolleintrag")
            # The number is allocated from the archiving month (Zurich time).
            if not str(manifest.get("archived_at_local") or "").startswith(record.id[:7]):
                problems.append("Belegnummer passt nicht zum Archivierungsmonat")
            seq = head.get("seq", -1)
            if seq >= record.seq or (seq == 0 and head.get("entry_hash") != auditlog.GENESIS_HASH) or (
                    seq > 0 and chain_hashes.get(seq) != head.get("entry_hash")):  # fmt: skip
                problems.append("log_head_at_ingest passt nicht zum Protokoll")
            if problems:
                run.beleg(check, "Manifest", SEV_ERROR, "Manifest " + ", ".join(problems) + ".", manifest_rel)
            else:
                run.beleg(check, "Manifest", SEV_OK, "SHA-256 wie im Protokoll")
        if _writable(manifest_path):
            run.beleg(check, "Schreibschutz", SEV_WARN, "Schreibschutz des Manifests fehlt.", manifest_rel)

    view = _view_for(record, manifest, changes)
    check.belegdatum = view.fields.get("belegdatum")
    check.lieferant = view.fields.get("lieferant")
    if check.belegdatum:
        try:
            check.retention_until = retention_until(check.belegdatum, retention_settings).isoformat()
        except ValueError:
            pass

    # --- original: SHA-256 and SHA-512 against manifest and log, read-only, readability
    name = (manifest or {}).get("stored_filename") or evidence.stored_filename(archive, record)
    original = folder / name if name else None
    expected_files = {MANIFEST_FILENAME}
    if original is None or not original.is_file():
        run.beleg(check, "Original", SEV_ERROR, "Originaldatei fehlt.", f"{folder_rel}/{name or record.id + '.*'}")
    else:
        expected_files.add(original.name)
        original_rel = f"{folder_rel}/{original.name}"
        try:
            digests = digest_file(original)
        except OSError as exc:
            run.beleg(check, "Original", SEV_ERROR, f"Originaldatei nicht lesbar: {exc}", original_rel)
            digests = None
        if digests is not None:
            run.files.remember(original_rel, digests.sha256, digests.size)
            problems = []
            if digests.sha256 != record.sha256:
                problems.append("SHA-256 ≠ Protokoll")
            if manifest is not None:
                if digests.sha256 != manifest.get("sha256"):
                    problems.append("SHA-256 ≠ Manifest")
                if digests.sha512 != manifest.get("sha512"):
                    problems.append("SHA-512 ≠ Manifest")
                if digests.size != manifest.get("size_bytes"):
                    problems.append(f"Grösse {digests.size} ≠ Manifest {manifest.get('size_bytes')}")
            if problems:
                run.beleg(check, "Original", SEV_ERROR, "Original wurde verändert (" + ", ".join(problems) + ").", original_rel)
            else:
                run.beleg(check, "Original", SEV_OK, "SHA-256 und SHA-512 wie Manifest und Protokoll")
        if _writable(original):
            run.beleg(check, "Schreibschutz", SEV_WARN, "Schreibschutz des Originals fehlt.", original_rel)
        if readability:
            ok, detail = check_readable(original, (manifest or {}).get("media_type"))
            run.beleg(check, "Lesbarkeit", SEV_OK if ok else SEV_ERROR,
                      detail if ok else f"Original nicht lesbar (GeBüV Art. 6): {detail}", original_rel)  # fmt: skip

    # --- RFC 3161 tokens: re-verified offline against the current manifest bytes
    valid_tokens = 0
    gen_times: list[str] = []
    for tsa, info in sorted(record.tokens.items()):
        token = folder / f"{MANIFEST_FILENAME}.{tsa}.tsr"
        token_rel = f"{folder_rel}/{token.name}"
        expected_files.add(token.name)
        token_check = timestamps.verify_token_file(archive, tsa, token, manifest_bytes or b"", info["tsr_sha256"])
        if token_check.ok and token_check.gen_time != info["gen_time"]:
            token_check = timestamps.TokenCheck(tsa, False, "genTime im Zeitstempel weicht vom Protokoll ab.")
        if token_check.ok:
            valid_tokens += 1
            gen_times.append(info["gen_time"])
            run.files.remember(token_rel, info["tsr_sha256"], token.stat().st_size)
            if _writable(token):
                run.beleg(check, "Schreibschutz", SEV_WARN, f"Schreibschutz von {token.name} fehlt.", token_rel)
        else:
            run.beleg(check, f"Zeitstempel {tsa}", SEV_ERROR, token_check.message, token_rel)
    for path in sorted(folder.glob(f"{MANIFEST_FILENAME}.*.tsr")):
        if path.name not in expected_files:
            expected_files.add(path.name)
            run.beleg(check, "Zeitstempel", SEV_WARN, f"{path.name} ist nicht im Protokoll verzeichnet "
                                                      "(abgebrochener Vorgang; beweist nichts).", f"{folder_rel}/{path.name}")  # fmt: skip
    if valid_tokens:
        names = ", ".join(sorted(record.tokens))
        run.beleg(check, "Zeitstempel", SEV_OK, f"{valid_tokens} gültig ({names}), geprüft zum Zeitpunkt genTime")
        head = (manifest or {}).get("log_head_at_ingest") or {}
        head_seq = head.get("seq")
        # 1.1: the manifest names the log head at ingest and its token proves the
        # manifest existed at genTime - hence the whole chain prefix up to that
        # head (the head hash commits to every earlier entry). Only when the
        # manifest is the logged one and the head is in the chain.
        if (manifest_bytes is not None and sha256_bytes(manifest_bytes) == record.manifest_sha256
                and isinstance(head_seq, int) and head_seq > 0 and chain_hashes.get(head_seq) == head.get("entry_hash")):  # fmt: skip
            run.witnesses.append((head_seq, min(timestamps.parse_utc(t) for t in gen_times), f"Zeitstempel Beleg {record.id}"))
    if len(record.tokens) < ts_settings.required_tokens:
        run.beleg(check, "Zeitstempel", SEV_HINT, f"{len(record.tokens)} von {ts_settings.required_tokens} Zeitstempeln – "
                                                  "werden mit Internetverbindung automatisch nachgeholt.")  # fmt: skip
    _check_times(run, check, record, manifest, gen_times, ts_settings)

    # --- OpenTimestamps proof
    ots_path = folder / f"{MANIFEST_FILENAME}.ots"
    if record.ots_hashes:
        expected_files.add(ots_path.name)
        _check_ots(run, check, record, ots_path, f"{folder_rel}/{ots_path.name}", manifest_bytes)
    elif ots_path.exists():
        expected_files.add(ots_path.name)
        run.beleg(check, "OpenTimestamps", SEV_WARN, "OTS-Datei ist nicht im Protokoll verzeichnet.", f"{folder_rel}/{ots_path.name}")

    # --- unexpected files in the Beleg folder
    for path in sorted(folder.iterdir()):
        if path.name not in expected_files:
            run.beleg(check, "Beleg-Ordner", SEV_WARN, f"Unerwartete Datei {path.name}", f"{folder_rel}/{path.name}")

    # --- derived text (not evidence)
    if record.text_sha256:
        text_path = derived.text_path(archive.root, record.id)
        try:
            ok = sha256_bytes(text_path.read_bytes()) == record.text_sha256
            if not ok:
                run.beleg(check, "Erkannter Text", SEV_WARN, "Textdatei wurde verändert (abgeleitete Daten, kein Beweismittel; "
                                                             "wird mit 'ocr-pending' neu erzeugt).", evidence.rel(archive, text_path))  # fmt: skip
        except OSError:
            run.beleg(check, "Erkannter Text", SEV_HINT, "Textdatei fehlt (abgeleitete Daten; wird neu erzeugt).")

    # --- backup coverage (log only)
    if backup_settings.configured:
        state = backup_state.belege.get(record.id)
        if state is not None and state.conflicts:
            run.beleg(check, "Backup", SEV_WARN, "Konflikt auf dem kDrive: " + ", ".join(state.conflicts))
        elif state is not None and state.missing():
            run.beleg(check, "Backup", SEV_HINT, "noch nicht auf dem kDrive bestätigt: " + ", ".join(state.missing()))
        else:
            run.beleg(check, "Backup", SEV_OK, "auf dem kDrive gesichert und bestätigt")
    return check


def _check_times(run: _Run, check: BelegCheck, record: evidence.BelegRecord, manifest: dict[str, Any] | None,
                 gen_times: list[str], settings: timestamps.TimestampSettings) -> None:  # fmt: skip
    """Archiving time (PC clock, in the manifest) against the earliest valid TSA genTime.

    The token proves that the manifest existed at genTime; the archiving time
    is only what the PC clock said - and the PC clock can be set back. 1.1:
    a token more than ``proof_grace_days`` (7) after the archiving time is a
    Warnung "Archivierungszeit nicht nachgewiesen": normal after a long
    offline capture, but also exactly what a Beleg created later with a
    backdated clock looks like. Between ``clock_skew_reject_s`` (1 day) and
    the grace period it stays a Hinweis that names the proven time. A Beleg
    without any valid token that is older than the grace period is a
    Warnung, too (not proven yet). A genTime clearly *before* the archiving
    time means the PC clock was ahead (Warnung). A Beleg archived while the
    clock ran backwards (``_check_clock``) gets a Warnung, too.
    """
    suspect = run.clock_suspect.get(record.id)
    if suspect:
        run.beleg(check, "Zeitangaben", SEV_WARN, suspect[0].upper() + suspect[1:] + ".")
    if manifest is None:
        return
    try:
        archived = timestamps.parse_utc(str(manifest.get("archived_at_utc")))
    except ValueError:
        return
    grace = settings.proof_grace_s
    if not gen_times:
        age = (run.now - archived).total_seconds()
        if age > grace:
            run.beleg(check, "Zeitnachweis", SEV_WARN, f"Archivierungszeit nicht nachgewiesen: kein gültiger Zeitstempel, "
                                                        f"obwohl am {_swiss_time(archived)} archiviert (vor "
                                                        f"{_duration_text(age)}). Zeitstempel nachholen (Internetverbindung); "
                                                        "nachgewiesen ist die Speicherung erst ab dem Zeitstempel.")  # fmt: skip
        return
    try:
        first = min(timestamps.parse_utc(t) for t in gen_times)
    except ValueError:
        return
    delta = (first - archived).total_seconds()
    if delta > grace:
        run.beleg(check, "Zeitnachweis", SEV_WARN, f"Archivierungszeit nicht nachgewiesen: Speicherung erst ab "
                                                    f"{_swiss_time(first)} belegt ({_duration_text(delta)} nach der "
                                                    f"angegebenen Archivierung am {_swiss_time(archived)}). Möglich bei "
                                                    "langer Offline-Erfassung – sonst ein Hinweis auf nachträglich "
                                                    "erstellte Belege.")  # fmt: skip
    elif delta > settings.clock_skew_reject_s:
        run.beleg(check, "Zeitangaben", SEV_HINT, f"Zeitstempel erst {_duration_text(delta)} nach der Archivierung "
                                                  f"(z.B. offline erfasst): Zeitpunkt der Speicherung nachgewiesen ab "
                                                  f"{_swiss_time(first)} (genTime).")  # fmt: skip
    elif delta < -settings.clock_skew_warn_s:
        run.beleg(check, "Zeitangaben", SEV_WARN, f"Archivierungszeit liegt {_duration_text(delta)} nach dem Zeitstempel "
                                                  f"({_swiss_time(first)}): die PC-Uhr ging vor.")  # fmt: skip
    elif not suspect:
        run.beleg(check, "Zeitangaben", SEV_OK, "Archivierungszeit passt zum Zeitstempel (genTime)")


MAX_TIME_PROOF_FINDINGS = 10


def _days_text(days: float) -> str:
    return f"{days:g} Tag" if days == 1 else f"{days:g} Tage"


def _check_grace_setting(run: _Run, settings: timestamps.TimestampSettings) -> None:
    """1.1.1: a grace period other than the default 7 days in config.json is a Warnung.

    config.json is not evidence and its changes are not logged, so a longer
    period could hide exactly what the time proof is for (a rebuilt archive).
    The effective value is clamped to 1-30 days (``timestamps.effective_grace_days``);
    the warning names both values and reminds that the stand-alone scripts
    of the Prüfpaket always use 7 days, so their result may differ.
    """
    result = run.result
    result.proof_grace_days = settings.proof_grace_days
    result.proof_grace_configured = settings.proof_grace_configured
    result.proof_grace_deviates = settings.proof_grace_deviates
    default = timestamps.PROOF_GRACE_DEFAULT_DAYS
    if not settings.proof_grace_deviates:
        return
    configured = settings.proof_grace_configured
    shown = json.dumps(configured, ensure_ascii=False) if not isinstance(configured, str) else f"«{configured}»"
    if timestamps.grace_number(configured) is None:
        why = "ungültig (keine Zahl), deshalb gilt der Standard"
    elif settings.proof_grace_days != float(configured):
        why = (f"ausserhalb des erlaubten Bereichs {timestamps.PROOF_GRACE_MIN_DAYS:g}–"
               f"{timestamps.PROOF_GRACE_MAX_DAYS:g} Tage, deshalb begrenzt")  # fmt: skip
    else:
        why = "abweichend vom Standard"
    run.add(SEV_WARN, "Zeitnachweis", f"Frist des Zeitnachweises in config.json geändert: timestamps.proof_grace_days "
                                      f"= {shown} ({why}); diese Prüfung verwendet {_days_text(settings.proof_grace_days)} "
                                      f"statt {_days_text(default)}. Änderungen an config.json werden nicht protokolliert; "
                                      f"die Prüfskripte des Prüfpakets (pruefen.ps1, pruefen.py) verwenden immer "
                                      f"{_days_text(default)} (ausser mit -FristTage bzw. --frist-tage).")  # fmt: skip


def _check_time_proof(run: _Run, entries: list[dict[str, Any]], settings: timestamps.TimestampSettings) -> None:
    """1.1: is every log entry witnessed by a TSA genTime within ``proof_grace_days`` of its (PC-clock) time?

    Witnesses (collected in ``run.witnesses`` by the seal, re-seal and Beleg
    checks) prove that the log up to a seq existed at their genTime. The
    first witness of an entry is the earliest genTime among all witnesses
    covering a seq at or after it. Entries witnessed more than the grace
    period after their time are grouped into contiguous stretches (one
    Warnung each, at most ``MAX_TIME_PROOF_FINDINGS``); entries not witnessed
    yet (after the newest seal) are a Warnung once they are older than the
    grace period relative to the time of this check. The seal's own
    bookkeeping entries and the backup's receipts (``seals.needs_no_witness``)
    need no witness: they carry no Beleg data (the seal entries are proven by
    the seal's own tokens).
    The summary line goes to ``result.time_proof`` (top of the Prüfbericht).
    """
    result = run.result
    grace = settings.proof_grace_s
    timed: list[tuple[dict[str, Any], datetime]] = []
    for entry in entries:
        if seals.needs_no_witness(entry):
            continue
        try:
            timed.append((entry, timestamps.parse_utc(entry["ts_utc"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not timed:
        return
    # Earliest witness covering each seq: running minimum over the witnesses
    # sorted by covered seq, from the newest entry backwards. It never
    # decreases with the seq (fewer witnesses cover later entries).
    witnesses = sorted(run.witnesses, key=lambda w: w[0], reverse=True)
    cover: dict[int, tuple[int, datetime, str] | None] = {}
    best: tuple[int, datetime, str] | None = None
    index = 0
    for entry, _ts in reversed(timed):
        while index < len(witnesses) and witnesses[index][0] >= entry["seq"]:
            if best is None or witnesses[index][1] < best[1]:
                best = witnesses[index]
            index += 1
        cover[entry["seq"]] = best
    # ok = witnessed in time; late = witnessed too late, or not yet and already
    # older than the grace period; pending = young entries after the newest witness.
    states: list[str] = []
    for entry, ts in timed:
        witness = cover[entry["seq"]]
        if witness is None:
            states.append("late" if (run.now - ts).total_seconds() > grace else "pending")
        else:
            states.append("late" if (witness[1] - ts).total_seconds() > grace else "ok")
    stretches: list[tuple[int, int]] = []  # index ranges [first, last] into ``timed``
    for number, state in enumerate(states):
        if state != "late":
            continue
        if stretches and stretches[-1][1] == number - 1:
            stretches[-1] = (stretches[-1][0], number)
        else:
            stretches.append((number, number))
    for first, last in stretches[:MAX_TIME_PROOF_FINDINGS]:
        (e_first, ts_first), (e_last, ts_last) = timed[first], timed[last]
        span = f"seq {e_first['seq']}" if first == last else f"seq {e_first['seq']}–{e_last['seq']}"
        claimed = _swiss_time(ts_first) if first == last else f"{_swiss_time(ts_first)} bis {_swiss_time(ts_last)}"
        ids_in = [e["data"].get("id") for e, _ in timed[first : last + 1] if e["event"] == "beleg_archived"]
        belege = ""
        if ids_in:
            belege = " Betroffene Belege: " + ", ".join(ids_in[:10]) + (" …" if len(ids_in) > 10 else "") + "."
        w_first, w_last = cover[e_first["seq"]], cover[e_last["seq"]]
        if w_first is None:
            proof = (f"bisher durch keinen Zeitstempel nachgewiesen (seit {_duration_text((run.now - ts_first).total_seconds())}; "
                     "das nächste Siegel mit Internetverbindung weist sie nach, aber erst ab dann)")  # fmt: skip
        else:
            until = "" if w_last is None or _swiss_time(w_last[1]) == _swiss_time(w_first[1]) else f" bzw. {_swiss_time(w_last[1])}"
            newest = " (die neuesten davon noch gar nicht)" if w_last is None else ""
            proof = (f"zeitlich erst ab {_swiss_time(w_first[1])}{until} nachgewiesen ({w_first[2]}; "
                     f"{_duration_text((w_first[1] - ts_first).total_seconds())} nach dem ersten Eintrag){newest}")  # fmt: skip
        run.add(SEV_WARN, "Zeitnachweis", f"Protokolleinträge {span} (Zeit laut PC-Uhr {claimed}) sind {proof}.{belege} "
                                          "Möglich nach langer Offline-Erfassung oder wenn das Programm lange nicht "
                                          "mit Internetverbindung lief – sonst ein Hinweis, dass diese Einträge "
                                          "nachträglich (z.B. mit zurückgestellter PC-Uhr) erstellt wurden.")  # fmt: skip
    if len(stretches) > MAX_TIME_PROOF_FINDINGS:
        run.add(SEV_WARN, "Zeitnachweis", f"… und {len(stretches) - MAX_TIME_PROOF_FINDINGS} weitere Abschnitte ohne "
                                          "rechtzeitigen Zeitnachweis.")  # fmt: skip

    # Summary: start of the latest stretch in which every entry is witnessed in time.
    days = f"{settings.proof_grace_days:g}"
    young = [ts for (_e, ts), state in zip(timed, states, strict=True) if state == "pending"]
    tail = (f"; die neuesten {len(young)} Einträge (seit {_swiss_time(young[0])}) werden mit dem nächsten Siegel "
            "nachgewiesen" if young else "")  # fmt: skip
    if not stretches:
        since = timed[0][1]
        result.time_proof = (f"Protokoll lückenlos zeitlich nachgewiesen seit Beginn ({_swiss_time(since)}): jeder "
                             f"Eintrag innert {days} Tagen durch einen Zeitstempel bestätigt{tail}.")  # fmt: skip
        result.time_proof_since_utc = format_utc(since)
        run.add(SEV_OK, "Zeitnachweis", result.time_proof)
        return
    result.time_proof_ok = False
    after = stretches[-1][1] + 1
    if after < len(timed):
        since = timed[after][1]
        result.time_proof_since_utc = format_utc(since)
        result.time_proof = (f"Protokoll lückenlos zeitlich nachgewiesen erst seit {_swiss_time(since)} – davor "
                             f"{len(stretches)} Abschnitt(e) ohne Zeitstempel innert {days} Tagen (siehe Warnungen "
                             f"«Zeitnachweis»){tail}.")  # fmt: skip
    else:
        result.time_proof = (f"Protokoll zeitlich NICHT lückenlos nachgewiesen: die neuesten Einträge (seit "
                             f"{_swiss_time(timed[stretches[-1][0]][1])}) sind nicht innert {days} Tagen durch einen "
                             "Zeitstempel bestätigt (siehe Warnungen «Zeitnachweis»).")  # fmt: skip


def _check_ots(run: _Run, check: BelegCheck, record: evidence.BelegRecord, path: Path, rel: str,
               manifest_bytes: bytes | None) -> None:  # fmt: skip
    from . import ots

    try:
        raw = path.read_bytes()
    except OSError:
        run.beleg(check, "OpenTimestamps", SEV_ERROR, "OTS-Datei fehlt.", rel)
        return
    if sha256_bytes(raw) != record.ots_hashes[-1]:
        run.beleg(check, "OpenTimestamps", SEV_ERROR, "OTS-Datei wurde verändert (SHA-256 ≠ Protokoll).", rel)
        return
    run.files.remember(rel, record.ots_hashes[-1], len(raw))
    try:
        dtf = ots.deserialize(raw)
    except Exception as exc:
        run.beleg(check, "OpenTimestamps", SEV_ERROR, f"OTS-Datei unlesbar: {exc}", rel)
        return
    import hashlib

    if manifest_bytes is None or dtf.file_digest != hashlib.sha256(manifest_bytes).digest():
        run.beleg(check, "OpenTimestamps", SEV_ERROR, "OTS-Nachweis passt nicht zum aktuellen Manifest.", rel)
        return
    heights = ots.bitcoin_heights(dtf)
    if heights:
        run.beleg(check, "OpenTimestamps", SEV_OK, f"in Bitcoin verankert (Block {', '.join(map(str, heights))})")
        if _writable(path):
            run.beleg(check, "Schreibschutz", SEV_WARN, "Schreibschutz der OTS-Datei fehlt.", rel)
    else:
        run.beleg(check, "OpenTimestamps", SEV_HINT, "eingereicht, Bitcoin-Bestätigung ausstehend (wird nachgeholt)")


def _check_archive_folder(run: _Run, facts: evidence.LogFacts) -> None:
    archive = run.archive
    base = archive.archive_dir
    if not base.is_dir():
        run.add(SEV_ERROR, "Archiv-Ordner", "Ordner archiv/ fehlt.")
        return
    problems = 0
    for year in sorted(base.iterdir()):
        if not (year.is_dir() and re.fullmatch(r"\d{4}", year.name)):
            problems += 1
            run.add(SEV_WARN, "Archiv-Ordner", f"Unerwarteter Eintrag archiv/{year.name}", path=f"archiv/{year.name}")
            continue
        for month in sorted(year.iterdir()):
            if not (month.is_dir() and re.fullmatch(r"0[1-9]|1[0-2]", month.name)):
                problems += 1
                run.add(SEV_WARN, "Archiv-Ordner", f"Unerwarteter Eintrag {evidence.rel(archive, month)}",
                        path=evidence.rel(archive, month))  # fmt: skip
                continue
            for folder in sorted(month.iterdir()):
                rel = evidence.rel(archive, folder)
                if not folder.is_dir():
                    problems += 1
                    run.add(SEV_WARN, "Archiv-Ordner", f"Unerwartete Datei {rel}", path=rel)
                    continue
                try:
                    year_id, month_id, _ = ids.parse_id(folder.name)
                    misplaced = (year_id, month_id) != (int(year.name), int(month.name))
                except BelegarchivError:
                    misplaced = True
                if folder.name in facts.belege and not misplaced:
                    continue
                problems += 1
                if folder.name in facts.belege:
                    run.add(SEV_ERROR, "Archiv-Ordner", f"Beleg-Ordner {rel} liegt am falschen Ort.", folder.name, rel)
                elif folder.name in facts.failed_ids:
                    run.add(SEV_HINT, "Archiv-Ordner", f"Verwaister Ordner {rel} (Archivierung abgebrochen, als "
                                                       "'ingest_failed' protokolliert; Nummer nicht vergeben).", folder.name, rel)  # fmt: skip
                else:
                    run.add(SEV_ERROR, "Archiv-Ordner", f"Beleg-Ordner {rel} hat keinen Protokolleintrag "
                                                        "(Protokoll gekürzt oder Datei eingeschleust).", folder.name, rel)  # fmt: skip
    if not problems:
        run.add(SEV_OK, "Archiv-Ordner", "Keine Ordner ohne Protokolleintrag und keine unerwarteten Dateien.")


def _check_root(run: _Run) -> None:
    for path in sorted(run.archive.root.iterdir()):
        if path.name in _ROOT_KNOWN or path.name.startswith("config.json.") and path.name.endswith(".tmp"):
            continue
        run.add(SEV_HINT, "Archiv-Ordner", f"Unbekannter Eintrag im Archiv-Ordner: {path.name}", path=path.name)


def _check_backup(run: _Run, archive: Archive, entries: list[dict[str, Any]], settings: backup.BackupSettings,
                  state: backup.BackupLog) -> None:  # fmt: skip
    if not settings.configured:
        run.add(SEV_HINT, "Backup", "Backup auf kDrive ist nicht eingerichtet (GeBüV Art. 9/10: eine zweite, getrennte "
                                    "Kopie wird dringend empfohlen).")  # fmt: skip
        return
    pending = [b for b, s in state.belege.items() if s.missing() and not s.conflicts]
    conflicts = dict(state.conflicts)
    others = backup.other_plan(archive, entries, state, only_pending=True) + backup.log_plan(archive, state, only_pending=True)
    for path in conflicts:
        if not path.startswith(f"{archive.archive_dir.name}/"):  # Beleg conflicts are reported per Beleg
            run.add(SEV_WARN, "Backup", f"Konflikt auf dem kDrive: {path} weicht ab (nicht überschrieben).", path=path)
    if pending:
        shown = ", ".join(pending[:5]) + (" …" if len(pending) > 5 else "")
        run.add(SEV_HINT, "Backup", f"{len(pending)} Beleg(e) noch nicht auf dem kDrive bestätigt: {shown}")
    if others:
        run.add(SEV_HINT, "Backup", f"{len(others)} weitere Datei(en) noch nicht gesichert (Protokoll, Siegel, Berichte …).")
    failure = max(state.failures.values(), key=lambda f: f["ts_utc"], default=None)
    if failure is not None:
        run.add(SEV_HINT, "Backup", f"Letzter Backup-Versuch fehlgeschlagen ({failure['ts_utc']}): {failure['error']}")
    if not pending and not conflicts and not others:
        run.add(SEV_OK, "Backup", f"Alles auf {settings.location} gesichert und bestätigt"
                                  + (f" (zuletzt {state.last_success})." if state.last_success else "."))  # fmt: skip


_REMOTE_ONLY_TEXT = {
    "seal": ("Siegel {path} liegt auf dem kDrive, fehlt aber auf dem PC bzw. in dessen Protokoll: das Protokoll auf "
             "dem PC wurde nach diesem Siegel gekürzt oder neu geschrieben (Siegel samt Eintrag «log_sealed» "
             "entfernt)."),
    "log": ("Protokolldatei {path} liegt auf dem kDrive, fehlt aber auf dem PC: das Protokoll auf dem PC wurde "
            "gekürzt oder neu geschrieben."),
    "reseal": ("Re-Siegel {path} liegt auf dem kDrive, fehlt aber auf dem PC bzw. in dessen Protokoll: das Protokoll "
               "auf dem PC wurde nach diesem Re-Siegel gekürzt oder neu geschrieben."),
    "report": ("Prüfbericht {path} liegt auf dem kDrive, fehlt aber auf dem PC bzw. in dessen Protokoll: ein früherer "
               "Prüfbericht wurde samt Protokolleintrag entfernt (Protokoll gekürzt oder neu geschrieben)."),
    "beleg": ("Beleg-Datei {path} liegt auf dem kDrive, fehlt aber auf dem PC bzw. in dessen Protokoll: Beleg samt "
              "Protokolleintrag entfernt oder Protokoll neu geschrieben."),
}


def _check_remote(run: _Run, network: Network | None) -> None:
    from . import app

    network = network or app.Network()
    archive = run.archive

    def file_progress(number: int, total: int) -> None:
        if run.cancel is not None and run.cancel():
            raise VerificationCancelled
        if run.progress is not None and (number == 1 or number % 10 == 0 or number == total):
            run.progress(Progress(run.done, run.total, f"kDrive-Vergleich: Datei {number} von {total}"))

    try:
        report = backup.compare_remote(archive, hashes=True, client_factory=network.kdrive_factory,
                                       store=network.credentials, file_progress=file_progress)  # fmt: skip
    except VerificationCancelled:
        raise
    except BelegarchivError as exc:
        run.add(SEV_WARN, "kDrive-Vergleich", f"Vergleich mit der kDrive-Kopie nicht möglich: {exc}")
        return
    run.result.scope = SCOPE_REMOTE
    groups: dict[str, list[str]] = {}
    for line in report.lines:
        groups.setdefault(line.state, []).append(line.path)
    for line in report.lines:
        if line.state == backup.COMPARE_DIFFERENT and backup.remote_only_evidence(line.path) == "log":
            # 1.1.1: a log month whose kDrive copy is not the start of the local file.
            run.add(SEV_ERROR, "kDrive-Vergleich", f"{line.path} weicht auf dem kDrive ab ({line.detail}): die gesicherte "
                                                   "Fassung ist nicht der Anfang der Datei auf dem PC – das Protokoll "
                                                   "auf dem PC wurde nach der Sicherung gekürzt oder umgeschrieben "
                                                   "(oder die Kopie auf dem kDrive verändert).", path=line.path)  # fmt: skip
        elif line.state == backup.COMPARE_DIFFERENT:
            run.add(SEV_ERROR, "kDrive-Vergleich", f"{line.path} weicht auf dem kDrive ab ({line.detail}).", path=line.path)
        elif line.state == backup.COMPARE_LOST:
            # The second copy lost a file that was confirmed: as serious as a changed copy.
            run.add(SEV_ERROR, "kDrive-Vergleich", f"{line.path} fehlt auf dem kDrive, obwohl es als gesichert bestätigt "
                                                   f"war ({line.detail}).", path=line.path)  # fmt: skip
        elif line.state == backup.COMPARE_ONLY_REMOTE and backup.remote_only_evidence(line.path) is not None:
            # 1.1.1: the backup uploads only files named in the local log. An
            # evidence file that is only on the kDrive therefore means that the
            # local log no longer names it: truncated or rewritten after the backup.
            run.add(SEV_ERROR, "kDrive-Vergleich", _REMOTE_ONLY_TEXT[backup.remote_only_evidence(line.path) or ""]
                    .format(path=line.path), path=line.path)  # fmt: skip
        elif line.state == backup.COMPARE_ONLY_REMOTE:
            run.add(SEV_WARN, "kDrive-Vergleich", f"{line.path} liegt nur auf dem kDrive, nicht im Archiv "
                                                  "(lokal gelöscht?).", path=line.path)  # fmt: skip
    for state, label in ((backup.COMPARE_MISSING, "noch nicht auf dem kDrive"),
                         (backup.COMPARE_OLDER, "auf dem kDrive in einem älteren Stand (wird ergänzt)")):  # fmt: skip
        paths = groups.get(state, [])
        if paths:
            run.add(SEV_HINT, "kDrive-Vergleich", f"{len(paths)} Datei(en) {label}: " + ", ".join(paths[:3])
                    + (" …" if len(paths) > 3 else ""))  # fmt: skip
    identical = len(groups.get(backup.COMPARE_IDENTICAL, []))
    run.result.stats["kdrive_identisch"] = identical
    run.add(SEV_OK, "kDrive-Vergleich", f"{identical} Datei(en) auf dem kDrive heruntergeladen und identisch (SHA-256).")


# ----------------------------------------------------------- report writing


def _report_paths(archive: Archive, finished: datetime) -> tuple[Path, Path]:
    local = to_zurich(finished)
    folder = archive.root / evidence.REPORTS_DIRNAME / f"{local:%Y}"
    stem = f"{local:%Y-%m-%d_%H%M%S}{REPORT_SUFFIX}"
    number = 1
    while True:
        name = stem if number == 1 else f"{stem}-{number}"
        txt, js = folder / f"{name}.txt", folder / f"{name}.json"
        if not txt.exists() and not js.exists():
            return txt, js
        number += 1


def write_and_log(archive: Archive, result: VerificationResult) -> None:
    """Write the Prüfbericht (.txt + .json, read-only) and log ``archive_verified`` with their SHA-256."""
    from .timestamps import parse_utc

    text = result.to_text().encode("utf-8")
    data = (json.dumps(result.to_json(), indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    with archive.locked():
        txt, js = _report_paths(archive, parse_utc(result.finished_utc))
        txt.parent.mkdir(parents=True, exist_ok=True)
        write_once(txt, text)
        write_once(js, data)
        result.report_txt, result.report_json = txt, js
        result.report_sha256 = sha256_bytes(data)
        files = [{"path": evidence.rel(archive, p), "sha256": sha256_bytes(b)} for p, b in ((txt, text), (js, data))]
        try:
            entry = archive.append_event("archive_verified", {
                "ok": result.ok,
                "counts": {s: result.counts.get(s, 0) for s in SEVERITIES},
                "scope": result.scope,
                "report_sha256": result.report_sha256,
                "report_files": files,
                "belege": len(result.belege),
                "log_seq": result.log_seq,
                # 1.1: shown by the GUI ("Letzte Prüfung") next to the counts
                "time_proof_ok": result.time_proof_ok,
            })  # fmt: skip
            result.log_entry_seq = entry["seq"]
        except LogCorruptError as exc:
            # The report stays (it documents the problem); the log cannot take entries now.
            result.log_error = str(exc)


def _fmt_ts(ts: str) -> str:
    from .timestamps import parse_utc

    try:
        return to_zurich(parse_utc(ts)).strftime("%d.%m.%Y %H:%M:%S")
    except ValueError:
        return ts


def _fmt_date(iso: str | None) -> str:
    if not iso:
        return "–"
    try:
        return date.fromisoformat(iso).strftime("%d.%m.%Y")
    except ValueError:
        return iso


def _grace_line(r: VerificationResult) -> str:
    default = timestamps.PROOF_GRACE_DEFAULT_DAYS
    if not r.proof_grace_deviates:
        return f"Zeitnachweis innert {_days_text(r.proof_grace_days)} (Standard)"
    configured = r.proof_grace_configured
    shown = json.dumps(configured, ensure_ascii=False) if not isinstance(configured, str) else f"«{configured}»"
    return (f"Zeitnachweis innert {_days_text(r.proof_grace_days)} – ABWEICHEND vom Standard {_days_text(default)} "
            f"(config.json: proof_grace_days = {shown}; die Prüfskripte verwenden {_days_text(default)}; siehe Warnungen)")


def _report_text(r: VerificationResult) -> str:
    lines: list[str] = []
    title = "PRÜFBERICHT BELEGARCHIV"
    lines += [title, "=" * len(title), ""]
    verdict = r.verdict
    scope = "vollständige Prüfung des lokalen Archivs" + (" und Vergleich mit der kDrive-Kopie (alle Dateien "
                                                          "heruntergeladen)" if r.scope == SCOPE_REMOTE else "")  # fmt: skip
    if r.remote_requested and r.scope != SCOPE_REMOTE:
        scope += " (kDrive-Vergleich war verlangt, aber nicht möglich – siehe Warnungen)"
    lines += [
        f"Ergebnis:          {verdict}",
        (f"Geprüft:           {_fmt_ts(r.started_utc)} bis {_fmt_ts(r.finished_utc)} (Zeitzone Zürich; "
        f"UTC {r.started_utc} – {r.finished_utc})"),
        f"Umfang:            {scope}",
        f"Programm:          Belegarchiv {r.app_version}",
        f"Archiv-UUID:       {r.archive_uuid}",
        (f"Protokoll:         {r.stats.get('protokolleintraege', 0)} Einträge, neuester seq {r.log_seq}, "
        f"entry_hash {r.log_hash}"),
        (f"Belege:            {r.stats.get('belege', 0)}; {r.stats.get('dateien_gehasht', 0)} Dateien mit "
        f"{r.stats.get('bytes_gehasht', 0) / 1e6:.1f} MB neu gehasht; Dauer {r.duration_ms / 1000:.1f} s"),
        "Zusammenfassung:   " + " · ".join(f"{_PLURAL[s]} {r.counts.get(s, 0)}" for s in SEVERITIES),
        # 1.1: prominent, so a reader sees at once from when the time of storage is proven.
        f"Zeitnachweis:      {r.time_proof or '(nicht ermittelt)'}",
        # 1.1.1: the grace period in use, with a deviation from the default named right here.
        f"Frist:             {_grace_line(r)}",
        "",
        "Rechtsgrundlage: GeBüV Art. 10 (regelmässige Prüfung von Integrität und Lesbarkeit der Daten),",
        "Art. 3 (Integrität), Art. 6 (Verfügbarkeit/Lesbarkeit), Art. 8 (Protokoll), Art. 9 (Zeitpunkt der",
        "Speicherung). Die SHA-256-Werte dieses Berichts (.txt und .json) werden im Protokoll festgehalten",
        "(Ereignis archive_verified); der Bericht ist schreibgeschützt und wird mitgesichert.",
        "",
        "Schweregrade: Fehler = Beweis verändert, fehlt oder ist unlesbar (handeln!); Warnung = Auffälligkeit",
        "ohne Beweisverlust (z.B. Schreibschutz fehlt, abgeleiteter Text verändert) oder Zeitpunkt der",
        "Speicherung nicht rechtzeitig durch einen Zeitstempel nachgewiesen (Zeitnachweis, siehe",
        "Verfahrensdokumentation §6.6); Hinweis = normaler, vorübergehender Zustand (z.B. Zeitstempel oder",
        "Backup ausstehend); OK = geprüft und in Ordnung.",
        "",
    ]
    for severity in (SEV_ERROR, SEV_WARN, SEV_HINT):
        items = r.by_severity(severity)
        heading = f"{_PLURAL[severity].upper()} ({len(items)})"
        lines += [heading, "-" * len(heading)]
        lines += [f"- {f.text()}" + (f"  [{f.path}]" if f.path and f.path not in f.message else "") for f in items] or ["(keine)"]
        lines.append("")
    heading = "GEPRÜFT UND IN ORDNUNG"
    lines += [heading, "-" * len(heading)] + [f"- {f.text()}" for f in r.passed] + [""]
    heading = f"BELEGE ({len(r.belege)})"
    lines += [heading, "-" * len(heading)]
    lines.append(f"{'Nummer':<13} {'Belegdatum':<11} {'Ergebnis':<8} {'Aufbewahren bis':<15} Lieferant")
    for b in r.belege:
        lines.append(f"{b.id:<13} {_fmt_date(b.belegdatum):<11} {b.severity:<8} {_fmt_date(b.retention_until):<15} "
                     f"{(b.lieferant or '')[:40]}")  # fmt: skip
        for name, severity, detail in b.checks:
            mark = "ok" if severity == SEV_OK else severity.upper()
            lines.append(f"    {mark:<8} {name}: {detail}")
    lines += ["", "Ende des Berichts."]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ schedule


@dataclass(frozen=True)
class VerificationSettings:
    enabled: bool
    local_interval_days: float
    remote_interval_days: float

    @classmethod
    def from_archive(cls, archive: Archive) -> VerificationSettings:
        raw = config.section(archive.settings(), "verification")
        return cls(bool(raw.get("enabled", True)), float(raw.get("local_interval_days", 30)),
                   float(raw.get("remote_interval_days", 365)))  # fmt: skip


def last_verification(entries: list[dict[str, Any]], scope: str | None = None) -> dict[str, Any] | None:
    """The newest ``archive_verified`` entry (of a scope: ``lokal+kdrive`` also counts as ``lokal``)."""
    for entry in reversed(entries):
        if entry["event"] == "archive_verified" and (scope in (None, SCOPE_LOCAL) or entry["data"].get("scope") == scope):
            return entry
    return None


@dataclass(frozen=True)
class Due:
    local: bool
    remote: bool

    def __bool__(self) -> bool:
        return self.local or self.remote


def verification_due(archive: Archive, entries: list[dict[str, Any]] | None = None) -> Due:
    """Is a check due? Local: the last check - or, if there was none, the creation of
    the archive - is older than ``local_interval_days`` (30).

    Remote (kDrive comparison): backup configured and the last remote check -
    or, if there was none, the set-up of the backup - older than
    ``remote_interval_days`` (365). A brand-new archive is therefore first
    checked automatically after 30 days ("Archiv prüfen" works any time).
    """
    from .timestamps import parse_utc

    settings = VerificationSettings.from_archive(archive)
    if not settings.enabled:
        return Due(False, False)
    entries = list(archive.log_entries()) if entries is None else entries
    now = archive.now()
    if not entries:
        return Due(False, False)
    last = last_verification(entries) or entries[0]  # entries[0] = archive_initialized
    local = now - parse_utc(last["ts_utc"]) >= timedelta(days=settings.local_interval_days)
    remote = False
    if backup.BackupSettings.from_archive(archive).configured:
        reference = last_verification(entries, SCOPE_REMOTE)
        if reference is None:
            reference = next((e for e in reversed(entries) if e["event"] == "backup_configured"), None)
        remote = reference is not None and now - parse_utc(reference["ts_utc"]) >= timedelta(days=settings.remote_interval_days)
    return Due(local or remote, remote)


def run_if_due(
    archive: Archive,
    *,
    network: Network | None = None,
    progress: Callable[[str], None] | None = None,
) -> VerificationResult | None:
    """Maintenance step: full check when due (kDrive comparison when that is due and the PC is online)."""
    due = verification_due(archive)
    if not due:
        return None
    remote = due.remote and not config.network_disabled()

    def relay(p: Progress) -> None:
        if progress is not None:
            progress(f"Archivprüfung: {p.text}")

    return verify_archive(archive, remote=remote, network=network, progress=relay)


def latest_report(archive: Archive) -> tuple[dict[str, Any], Path | None] | None:
    """The newest ``archive_verified`` entry and the path of its .txt report (None if never checked)."""
    entry = last_verification(list(archive.log_entries()))
    if entry is None:
        return None
    for item in entry["data"].get("report_files", []):
        if item["path"].endswith(".txt"):
            return entry, archive.root / item["path"]
    return entry, None
