"""Log seals: trusted timestamps over the head of the audit log.

The hash chain (``auditlog.py``) detects every change *inside* the log, but
not the deletion of its newest entries (or newest month files): the shortened
chain is still consistent. A seal closes that gap (GeBüV Art. 8: the log must
be kept and protected). ``seal_log`` writes a small canonical-JSON document::

    log/seals/<UTC-date>_seq<N>.json
    {"schema": "belegarchiv.seal/1", "archive_uuid": ..., "seq": N,
     "entry_hash": <entry_hash of log entry N>, "created_at_utc": ...}

and has it timestamped by the same TSAs as the Belege
(``<name>.json.<tsa>.tsr`` next to it, read-only). Then it logs
``log_sealed`` {seq, entry_hash, seal_file, tsas}. From that moment on,
anybody can prove with OpenSSL alone that log entry N with that hash existed
at the TSA's time; a log that no longer contains entry N (or contains a
different one) has been truncated or rewritten.

Policy (``seal_if_due``, called at app start, after every ingest and by the
CLI): seal when the log advanced since the last seal and the last seal is from
an earlier UTC day. ``seal_log(force=True)`` / CLI ``seal --force`` always
seals. After a failed attempt (all TSAs failed) the next automatic attempt
waits ``seals.retry_after_failure_s`` (default 1 h) to keep the log quiet
while offline.

1.1, seal on exit (``seal_on_exit``): when the GUI closes and after a CLI
command that wrote to the log, entries newer than the last seal are sealed at
once, so their time of storage is proven by a TSA genTime within minutes and
not only at the next start (possibly weeks later; the full check warns about
log entries without a witness within ``timestamps.proof_grace_days``). To
never hold up quitting, this seal asks for **one** token only (the first TSA
that answers, in configured order), with a short timeout per TSA
(``seals.on_exit_timeout_s``, 5 s), and skips a TSA whose request spacing
(Sectigo: 15 s) would require waiting instead of sleeping. One valid token
proves the existence of the log head at genTime just as well as two; the
second TSA (independence of the evidence) follows with the regular daily seal
at the next start, which is due because the exit seal itself advanced the log.
Failures are only logged (``timestamp_failed``) and retried at the next start.
Entries written by sealing itself (``log_sealed``, failures and clock
deviations of seal requests, see ``is_seal_bookkeeping``) never make a seal
necessary - otherwise every seal would call for the next one. The same holds
for the backup's receipts (``backup_confirmed``, ``backup_files_confirmed``,
``backup_failed``; ``needs_no_witness``): otherwise every backup run would
seal, the new seal file would be pending for the next backup, which would
seal again - the backup would never be "aktuell".

Verification (``verify_seals``, hooked into ``Archive.verify_log``): every seal
document on disk with at least one valid token must match the chain at its
seq; every ``log_sealed`` entry must point to an existing, unchanged seal.
1.1: a valid seal is also the *time witness* of the log up to its seq (the
full check's "Zeitnachweis", ``verification._check_time_proof``).
Limit: entries appended *after* the newest seal can still be removed
unnoticed by the seals (the Beleg/manifest cross-check still catches removed
``beleg_archived`` entries unless the folder goes too). Worse, the newest
seal files can be deleted together with their ``log_sealed`` entries, the log
rewritten and sealed again: the new tokens are valid with today's genTime, so
if every rewritten entry is younger than ``timestamps.proof_grace_days``
(7 days) the time proof passes too. The window is therefore up to the grace
period back, not only the current session (the seal on exit does not shorten
it). It is only detectable outside the PC: against the kDrive backup (1.1.1:
a seal only on the kDrive is a Fehler, ``backup.compare_remote``) as long as
the copy in the owner's kDrive account was not changed as well (a backup,
not an independent witness), or against an earlier Prüfbericht/Prüfpaket
kept elsewhere whose log head the rewritten chain no longer has.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import config
from .auditlog import ChainVerifyResult
from .errors import ArchiveStateError
from .fsutil import make_read_only, write_once
from .hashing import canonical_json, sha256_bytes
from .timestamps import TARGET_SEAL, ObtainedToken, Stamper, parse_utc, token_path, verify_token_file
from .timeutil import format_utc

if TYPE_CHECKING:
    from .archive import Archive, IngestResult
    from .timestamps import Sleep
    from .tsa import Transport

SEAL_SCHEMA = "belegarchiv.seal/1"
_SEAL_NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_seq(\d+)\.json$")


@dataclass
class SealResult:
    """Outcome of one seal attempt. ``tokens`` empty = failed (nothing logged as sealed)."""

    seal_file: Path
    seq: int
    entry_hash: str
    tokens: list[ObtainedToken] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    log_seq: int | None = None  # seq of the log_sealed entry

    @property
    def ok(self) -> bool:
        return bool(self.tokens)


def _relative(archive: Archive, path: Path) -> str:
    return path.relative_to(archive.root).as_posix()


def seal_log(archive: Archive, *, stamper: Stamper | None = None) -> SealResult:
    """Seal the current log head now (CLI ``seal --force``)."""
    stamper = stamper or Stamper(archive)
    archive.seals_dir.mkdir(parents=True, exist_ok=True)
    with archive.locked():
        head = archive.log_head()
        if head.seq == 0:
            raise ArchiveStateError("Das Protokoll ist leer; es gibt nichts zu versiegeln.")
        created = archive.now()
        try:
            archive_uuid = config.load_config(archive.root).get("archive_uuid")
        except (OSError, ValueError):
            archive_uuid = None
        doc = canonical_json(
            {
                "schema": SEAL_SCHEMA,
                "archive_uuid": archive_uuid,
                "seq": head.seq,
                "entry_hash": head.entry_hash,
                "created_at_utc": format_utc(created),
            }
        )
        path = archive.seals_dir / f"{created.astimezone(UTC):%Y-%m-%d}_seq{head.seq}.json"
        if path.exists():
            # Leftover of an interrupted attempt for the same head: reuse it if
            # it describes exactly this head (its tokens prove the same fact).
            existing = _read_seal(path)
            if existing is None or existing["seq"] != head.seq or existing["entry_hash"] != head.entry_hash:
                raise ArchiveStateError(f"Siegel-Datei {path.name} existiert bereits mit anderem Inhalt.")
            doc = path.read_bytes()
        else:
            # Not read-only yet: removed again if no TSA answers.
            write_once(path, doc, read_only=False)
    result = SealResult(path, head.seq, head.entry_hash)

    # Network part outside the lock. Token files left over from an interrupted
    # attempt are not trusted; Stamper._store moves them to staging/failed/.
    outcome = stamper.stamp_data(TARGET_SEAL, path.name, path, doc)
    result.tokens = outcome.obtained
    result.errors = outcome.errors

    with archive.locked():
        if not result.tokens:
            # A seal without any timestamp proves nothing; do not keep it.
            if not any(path.parent.glob(f"{path.name}.*.tsr")):
                path.unlink(missing_ok=True)
            return result
        make_read_only(path)
        entry = archive.append_event(
            "log_sealed",
            {
                "seq": head.seq,
                "entry_hash": head.entry_hash,
                "seal_file": _relative(archive, path),
                "tsas": [t.log_data() for t in result.tokens],
            },
        )
        result.log_seq = entry["seq"]
    return result


def _last_seal_and_failure(entries: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    last_seal = None
    last_failure = None
    for entry in entries:
        if entry["event"] == "log_sealed":
            last_seal = entry
        elif entry["event"] == "timestamp_failed" and entry["data"].get("target") == TARGET_SEAL:
            last_failure = entry
    return last_seal, last_failure


def seal_due(archive: Archive) -> bool:
    """Policy: log advanced since the last seal AND last seal from an earlier UTC day."""
    settings = config.section(archive.settings(), "seals")
    if not settings.get("enabled", True):
        return False
    entries = list(archive.log_entries())
    if not entries:
        return False
    now = archive.now()
    last_seal, last_failure = _last_seal_and_failure(entries)
    if last_failure is not None and (last_seal is None or last_failure["seq"] > last_seal["seq"]):
        waited = (now - parse_utc(last_failure["ts_utc"])).total_seconds()
        if 0 <= waited < float(settings.get("retry_after_failure_s", 3600)):
            return False
    if last_seal is None:
        return True
    advanced = entries[-1]["seq"] > last_seal["seq"]
    earlier_day = parse_utc(last_seal["ts_utc"]).date() < now.astimezone(UTC).date()
    return advanced and earlier_day


def seal_if_due(archive: Archive, *, stamper: Stamper | None = None) -> SealResult | None:
    """Seal if the policy says so; returns None if no seal was due."""
    if config.network_disabled() or not seal_due(archive):
        return None
    return seal_log(archive, stamper=stamper)


def is_seal_bookkeeping(entry: dict[str, Any]) -> bool:
    """True for log entries written by sealing itself (``log_sealed``, failed/skewed seal requests).

    They carry no business data and their content is proven by the seal's own
    tokens, so they do not make a new seal necessary and need no witness of
    their own in the time-proof check (``verification._check_time_proof``).
    """
    event = entry.get("event")
    if event == "log_sealed":
        return True
    data = entry.get("data") or {}
    return event in ("timestamp_failed", "clock_skew_detected") and data.get("target") == TARGET_SEAL


# Receipts of the backup about the remote copy: no Beleg data, no statement whose
# time matters for the evidence (the copy itself is checked by the kDrive comparison).
BACKUP_RECEIPTS = frozenset({"backup_confirmed", "backup_files_confirmed", "backup_failed"})


def needs_no_witness(entry: dict[str, Any]) -> bool:
    """Entries that neither make a seal necessary nor need a time witness of their own (1.1).

    The seal's own bookkeeping (``is_seal_bookkeeping``) and the backup's
    receipts (``BACKUP_RECEIPTS``). Everything else - Belege, corrections,
    notes, verifications, exports, conflicts, configuration - needs one.
    """
    return is_seal_bookkeeping(entry) or entry.get("event") in BACKUP_RECEIPTS


def unsealed_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Entries after the newest logged seal that need a witness (``needs_no_witness`` excluded)."""
    last_seal, _ = _last_seal_and_failure(entries)
    sealed_seq = int(last_seal["data"]["seq"]) if last_seal is not None else 0
    return [e for e in entries if e["seq"] > sealed_seq and not needs_no_witness(e)]


def seal_on_exit(archive: Archive, *, transport: Transport | None = None, sleep: Sleep | None = None,
                 timeout_s: float | None = None) -> SealResult | None:  # fmt: skip
    """1.1: seal the newest log entries when the app or a CLI command ends (best effort, see module docstring).

    Returns None when nothing is to do (offline mode, disabled, nothing new
    since the last seal, a failed attempt less than ``retry_after_failure_s``
    ago, or every TSA would require waiting for its request spacing).
    Never raises for network problems: they are a failed ``SealResult``.
    """
    import dataclasses

    from .timestamps import TimestampSettings
    from .tsa import http_post

    if config.network_disabled():
        return None
    settings = config.section(archive.settings(), "seals")
    if not settings.get("enabled", True) or not settings.get("on_exit", True):
        return None
    entries = list(archive.log_entries())
    if not unsealed_entries(entries):
        return None
    last_seal, last_failure = _last_seal_and_failure(entries)
    if last_failure is not None and (last_seal is None or last_failure["seq"] > last_seal["seq"]):
        # Same quiet rule as seal_if_due: closing the app while offline must not
        # add failure entries every time.
        waited = (archive.now() - parse_utc(last_failure["ts_utc"])).total_seconds()
        if 0 <= waited < float(settings.get("retry_after_failure_s", 3600)):
            return None
    regular = TimestampSettings.from_archive(archive)
    limit = float(settings.get("on_exit_timeout_s", 5)) if timeout_s is None else timeout_s
    # One token, short timeout: quitting must never wait long (see module docstring).
    quick = dataclasses.replace(regular, required_tokens=1, timeout_s=min(regular.timeout_s, limit))
    stamper = Stamper(archive, transport=transport or http_post, sleep=sleep or (lambda _s: None), settings=quick)
    ready = tuple(t for t in quick.tsas if stamper.wait_needed(t) <= 0)
    if not ready:
        return None
    stamper.settings = dataclasses.replace(quick, tsas=ready)
    return seal_log(archive, stamper=stamper)


def seal_after_ingest(stamper: Stamper, result: IngestResult) -> None:
    """``seal_if_due`` after an ingest; a failed seal becomes a German warning on ``result``."""
    sealed = seal_if_due(stamper.archive, stamper=stamper)
    if sealed is not None and not sealed.ok:
        result.warnings.append(
            "Protokoll-Siegel konnte nicht erstellt werden (" + "; ".join(sealed.errors) + "). "
            "Wird später erneut versucht."
        )


# --------------------------------------------------------------- verification


def _read_seal(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_bytes()
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(doc, dict) or doc.get("schema") != SEAL_SCHEMA or canonical_json(doc) != raw:
        return None
    if not isinstance(doc.get("seq"), int) or not isinstance(doc.get("entry_hash"), str):
        return None
    return doc


@dataclass
class SealCheck:
    """One seal document on disk and the verification of its tokens."""

    path: Path
    seq: int | None
    entry_hash: str | None
    valid_tokens: list[str]  # tsa keys
    gen_times: list[str]
    messages: list[str]


def check_seal_file(archive: Archive, path: Path) -> SealCheck:
    """Parse a seal document and re-verify all its tokens offline."""
    doc = _read_seal(path)
    if doc is None:
        return SealCheck(path, None, None, [], [], ["Siegel-Datei unlesbar oder verändert."])
    data = path.read_bytes()
    valid, times, messages = [], [], []
    for tsr in sorted(path.parent.glob(f"{path.name}.*.tsr")):
        key = tsr.name[len(path.name) + 1 : -len(".tsr")]
        check = verify_token_file(archive, key, tsr, data)
        if check.ok:
            valid.append(key)
            times.append(check.gen_time or "")
        else:
            messages.append(f"{tsr.name}: {check.message}")
    return SealCheck(path, doc["seq"], doc["entry_hash"], valid, times, messages)


def check_all_seal_files(archive: Archive) -> dict[str, SealCheck]:
    """Every seal document on disk (by file name), parsed and with its tokens re-verified offline."""
    checks: dict[str, SealCheck] = {}
    if archive.seals_dir.is_dir():
        for path in sorted(archive.seals_dir.glob("*.json")):
            if _SEAL_NAME_RE.match(path.name):
                checks[path.name] = check_seal_file(archive, path)
    return checks


def verify_seals(archive: Archive, chain: ChainVerifyResult, *, checks: dict[str, SealCheck] | None = None) -> list[str]:
    """``Archive.verify_log`` extension: detect truncation/rewrite up to the newest seal.

    ``checks`` (from ``check_all_seal_files``) avoids verifying every token a
    second time when the caller needs the checks too (full verification).
    """
    problems: list[str] = []
    entries = list(archive.log_entries())
    hashes = {e["seq"]: e["entry_hash"] for e in entries}
    if checks is None:
        checks = check_all_seal_files(archive)

    # 1. Every seal with a valid timestamp must agree with the chain.
    for name, check in sorted(checks.items(), key=lambda kv: kv[1].seq or 0):
        if not check.valid_tokens or check.seq is None:
            continue  # without a valid token the file proves nothing (see 2.)
        if check.seq > chain.last_seq:
            problems.append(
                f"Protokoll wurde gekürzt: Siegel {name} (Zeitstempel {', '.join(check.gen_times)}) "
                f"bestätigt Eintrag seq {check.seq}, das Protokoll endet aber bei seq {chain.last_seq}."
            )
        elif hashes.get(check.seq) != check.entry_hash:
            problems.append(
                f"Protokoll wurde verändert: Eintrag seq {check.seq} passt nicht zum Siegel {name}."
            )

    # 2. Every log_sealed entry must point to an existing seal with its logged tokens.
    for entry in entries:
        if entry["event"] != "log_sealed":
            continue
        data = entry["data"]
        name = Path(data["seal_file"]).name
        check = checks.get(name)
        if check is None:
            problems.append(f"Siegel-Datei {data['seal_file']} (seq {entry['seq']}) fehlt.")
            continue
        if check.seq != data["seq"] or check.entry_hash != data["entry_hash"]:
            problems.append(f"Siegel-Datei {name} passt nicht zum Protokolleintrag seq {entry['seq']}.")
        for token in data.get("tsas", []):
            tsr = token_path(check.path, token["tsa"])
            try:
                actual = sha256_bytes(tsr.read_bytes())
            except FileNotFoundError:
                problems.append(f"Zeitstempel {tsr.name} des Siegels fehlt.")
                continue
            if actual != token["tsr_sha256"]:
                problems.append(f"Zeitstempel {tsr.name} des Siegels wurde verändert.")
            elif token["tsa"] not in check.valid_tokens:
                problems.append(f"Zeitstempel {tsr.name} des Siegels ist ungültig: {'; '.join(check.messages)}")
    return problems


def newest_seal(archive: Archive, *, checks: dict[str, SealCheck] | None = None) -> SealCheck | None:
    """The valid seal with the highest seq (for display)."""
    best = None
    for check in (check_all_seal_files(archive) if checks is None else checks).values():
        if check.valid_tokens and (best is None or (check.seq or 0) > (best.seq or 0)):
            best = check
    return best

