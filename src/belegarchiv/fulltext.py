"""Text recognition for archived Belege: post-ingest step, storage, log, status, retry.

Uses only the public extension API of ``Archive`` (like the Phase-2 modules).

Flow:

* **Before archiving** (GUI pre-fill, CLI ``vorschlag``): ``prepare_file``
  extracts the text of a not yet archived file, stores the result in the
  cache ``abgeleitet/ocr-cache/<sha256>.json`` and returns field suggestions.
* **After archiving** (post-ingest step, runs after the timestamp step):
  ``ocr_new_beleg`` takes the cached result for the original's SHA-256 if
  there is one (no second OCR), otherwise extracts the text from the stored
  original; it writes ``abgeleitet/ocr/YYYY/MM/<ID>.txt`` + ``.json`` and logs
  ``ocr_completed`` {id, engine, language, chars, pages, text_sha256,
  trigger}. Any failure is logged as ``ocr_failed`` {id, error, trigger} and
  becomes a warning; the ingest itself is never affected.
* **Retry**: ``ocr_pending`` (CLI ``ocr-pending``, and ``app.run_maintenance``
  at every start) processes every Beleg without valid text (never
  recognised, failed, or text file missing/changed). An unchanged failure
  (same error as the last ``ocr_failed`` for that Beleg, e.g. "OCR not
  installed") is not logged again on every start, to keep the log readable.
* **Re-run**: ``recognize_beleg(..., force=True)`` (CLI ``ocr ID --neu``)
  recognises again (e.g. after installing a better engine/language), replaces
  the text file and logs ``ocr_completed`` with ``trigger = "neu"``. The old
  text hash stays in the log history.

The text is *derived data* (see ``derived.py``): it is never written into the
Beleg folder or the manifest. Before recognising an archived original its
SHA-256 is compared with the log, so text is never derived from a modified
file. The status of a Beleg is derived from the log plus a check that the
text file still has the logged hash.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import config, derived, ids, suggest
from .errors import BelegarchivError, IntegrityError, NotFoundError
from .fsutil import atomic_replace
from .hashing import sha256_bytes, sha256_file
from .textextract import ExtractSettings, TextCache, TextResult, extract_text
from .timeutil import format_utc

if TYPE_CHECKING:
    from .archive import Archive, IngestResult

TRIGGER_INGEST = "ingest"
TRIGGER_PENDING = "nachgeholt"
TRIGGER_RERUN = "neu"

LEVEL_DONE = "vorhanden"
LEVEL_FAILED = "fehlgeschlagen"
LEVEL_PENDING = "ausstehend"
LEVEL_DISABLED = "deaktiviert"


# --------------------------------------------------------------- settings


def extract_settings(archive: Archive | None) -> ExtractSettings:
    return ExtractSettings.from_settings(archive.settings() if archive is not None else {})


def ocr_enabled(archive: Archive) -> bool:
    return bool(config.section(archive.settings(), "ocr").get("enabled", True))


def text_cache(archive: Archive) -> TextCache:
    return TextCache(derived.cache_dir(archive.root))


# ---------------------------------------------------------------- status


@dataclass
class OcrState:
    """Text-recognition state of one Beleg, derived from the log."""

    id: str
    completed: dict[str, Any] | None = None  # data of the newest ocr_completed (+ seq, ts_utc)
    failures: list[dict[str, Any]] = field(default_factory=list)  # ocr_failed after the newest completion
    file_ok: bool | None = None  # text file present with the logged hash (None = not checked)

    @property
    def level(self) -> str:
        if self.completed is not None and self.file_ok is not False:
            return LEVEL_DONE
        return LEVEL_FAILED if self.failures else LEVEL_PENDING

    def summary(self) -> str:
        """German one-liner for ``show``."""
        if self.completed is not None and self.file_ok is not False:
            c = self.completed
            lang = f", Sprache {c['language']}" if c.get("language") else ""
            text = f"{LEVEL_DONE} ({c['engine']}{lang}, {c['chars']} Zeichen, {c['ts_utc']})"
            if self.failures:
                text += f"; letzter Neuversuch fehlgeschlagen: {self.failures[-1]['error']}"
            return text
        if self.completed is not None and self.file_ok is False:
            return f"{LEVEL_PENDING} (Textdatei fehlt oder wurde verändert; wird mit 'ocr-pending' neu erstellt)"
        if self.failures:
            return f"{LEVEL_FAILED} ({self.failures[-1]['error']}; wird mit 'ocr-pending' nachgeholt)"
        return f"{LEVEL_PENDING} (noch nicht erkannt)"


def states_from_entries(entries: Any) -> dict[str, OcrState]:
    """State of every archived Beleg (insertion order = archiving order), without file checks."""
    states: dict[str, OcrState] = {}
    for entry in entries:
        event, data = entry["event"], entry["data"]
        if event == "beleg_archived":
            states[data["id"]] = OcrState(data["id"])
        elif event == "ocr_completed" and data["id"] in states:
            state = states[data["id"]]
            state.completed = {**data, "seq": entry["seq"], "ts_utc": entry["ts_utc"]}
            state.failures = []
        elif event == "ocr_failed" and data["id"] in states:
            states[data["id"]].failures.append({**data, "seq": entry["seq"], "ts_utc": entry["ts_utc"]})
    return states


def check_file(archive: Archive, state: OcrState) -> OcrState:
    """Fill ``state.file_ok``: does the text file still have the logged hash?"""
    if state.completed is None:
        state.file_ok = None
        return state
    expected = state.completed["text_sha256"]
    state.file_ok = derived.read_text(archive.root, state.id, expected) is not None
    return state


def beleg_state(archive: Archive, beleg_id: str) -> OcrState:
    """State of one Beleg incl. file check; ``NotFoundError`` if not archived."""
    ids.parse_id(beleg_id)  # German error for a malformed ID
    states = states_from_entries(archive.log_entries())
    if beleg_id not in states:
        raise NotFoundError(f"Beleg {beleg_id} ist nicht im Archiv.")
    return check_file(archive, states[beleg_id])


def stored_text(archive: Archive, beleg_id: str) -> str | None:
    """The valid stored text of a Beleg (None if there is none)."""
    state = beleg_state(archive, beleg_id)
    if state.completed is None or not state.file_ok:
        return None
    return derived.read_text(archive.root, beleg_id, state.completed["text_sha256"])


# --------------------------------------------------------------- storage


def _stored_original(archive: Archive, beleg_id: str) -> tuple[Path, str]:
    """Path of the archived original, after checking manifest and original against the log."""
    view = archive.get(beleg_id)  # verifies the manifest hash against the log
    expected = archive.logged_sha256(beleg_id)
    path = view.stored_file(archive.archive_dir)
    if not path.is_file():
        raise IntegrityError(f"Originaldatei von {beleg_id} fehlt ({path}).")
    if sha256_file(path) != expected:
        raise IntegrityError(
            f"Originaldatei von {beleg_id} stimmt nicht mit dem Protokoll überein (SHA-256); "
            "es wird kein Text daraus erzeugt."
        )
    return path, expected


def store_result(archive: Archive, beleg_id: str, result: TextResult, trigger: str) -> dict[str, Any]:
    """Write text + details below ``abgeleitet/ocr/`` and log ``ocr_completed``; returns the log entry."""
    text_bytes = derived.encode_text(result.text)
    text_sha256 = sha256_bytes(text_bytes)
    details = {
        "schema": "belegarchiv.ocr/1",
        "id": beleg_id,
        "source_sha256": result.sha256,
        "engine": result.engine,
        "language": result.language,
        "duration_s": result.duration_s,
        "fingerprint": result.fingerprint,
        "recognized_at_utc": result.created_at_utc,
        "stored_at_utc": format_utc(archive.now()),
        "text_sha256": text_sha256,
        "pages": [{"number": p.number, "method": p.method, "chars": p.chars} for p in result.pages],
    }
    text_path = derived.text_path(archive.root, beleg_id)
    with archive.locked():
        text_path.parent.mkdir(parents=True, exist_ok=True)
        # Derived data is replaceable by design (ocr --neu): atomic replace,
        # not write-once. The log entry below is written last, so the log
        # never names a text that is not on disk.
        atomic_replace(text_path, text_bytes)
        atomic_replace(
            derived.meta_path(archive.root, beleg_id),
            (json.dumps(details, ensure_ascii=False, indent=1) + "\n").encode("utf-8"),
        )
        return archive.append_event(
            "ocr_completed",
            {
                "id": beleg_id,
                "engine": result.engine,
                "language": result.language,
                "chars": result.chars,
                "pages": len(result.pages),
                "text_sha256": text_sha256,
                "trigger": trigger,
            },
            reindex=[beleg_id],
        )


def _log_failure(archive: Archive, beleg_id: str, error: str, trigger: str) -> None:
    with archive.locked():
        archive.append_event("ocr_failed", {"id": beleg_id, "error": error, "trigger": trigger})


def _error_text(exc: BaseException) -> str:
    return str(exc) if isinstance(exc, BelegarchivError) else f"{type(exc).__name__}: {exc}"


def recognize_beleg(archive: Archive, beleg_id: str, *, trigger: str, use_cache: bool = True) -> dict[str, Any]:
    """Extract, store and log the text of an archived Beleg (raises on failure, nothing logged)."""
    path, sha256 = _stored_original(archive, beleg_id)
    settings = extract_settings(archive)
    cache = text_cache(archive)
    result = cache.get(sha256, settings.fingerprint()) if use_cache else None
    if result is None:
        result = extract_text(path, settings, sha256=sha256, now=archive.now)
    entry = store_result(archive, beleg_id, result, trigger)
    cache.discard(sha256)  # consumed: the text now lives below abgeleitet/ocr/
    return entry


# ------------------------------------------------------------- post-ingest


def ocr_new_beleg(archive: Archive, result: IngestResult) -> None:
    """Post-ingest step: recognise the new Beleg; failures are logged and become warnings."""
    if not ocr_enabled(archive):
        return
    try:
        recognize_beleg(archive, result.id, trigger=TRIGGER_INGEST)
    except Exception as exc:
        error = _error_text(exc)
        try:
            _log_failure(archive, result.id, error, TRIGGER_INGEST)
        finally:
            result.warnings.append(
                f"Texterkennung {result.id}: {error} Der Beleg ist archiviert; der Text wird mit "
                "'ocr-pending' bzw. beim nächsten Programmstart nachgeholt."
            )


def make_post_ingest_step() -> Any:
    """Stand-alone post-ingest hook (``app.py`` calls ``ocr_new_beleg`` inside its combined step)."""

    def text_recognition(archive: Archive, result: IngestResult) -> None:
        ocr_new_beleg(archive, result)

    return text_recognition


# ------------------------------------------------------------------ retry


@dataclass
class OcrPendingReport:
    """Result of ``ocr_pending``."""

    checked: int = 0
    done: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    cache_pruned: int = 0
    disabled: bool = False


def ocr_pending(archive: Archive) -> OcrPendingReport:
    """Recognise every Beleg without valid text (app start / CLI ``ocr-pending``)."""
    report = OcrPendingReport()
    if not ocr_enabled(archive):
        report.disabled = True
        return report
    raw = config.section(archive.settings(), "ocr")
    report.cache_pruned = text_cache(archive).prune(
        timedelta(days=float(raw.get("cache_max_age_days", 30))), archive.now()
    )
    for beleg_id, state in states_from_entries(archive.log_entries()).items():
        check_file(archive, state)
        if state.level == LEVEL_DONE:
            continue
        report.checked += 1
        try:
            recognize_beleg(archive, beleg_id, trigger=TRIGGER_PENDING)
        except Exception as exc:
            error = _error_text(exc)
            report.failed[beleg_id] = error
            last = state.failures[-1]["error"] if state.failures else None
            # An unchanged failure (typically: OCR not installed) is not
            # logged again at every start; a new/different one is.
            if error != last:
                _log_failure(archive, beleg_id, error, TRIGGER_PENDING)
            continue
        report.done.append(beleg_id)
    return report


def rerun(archive: Archive, beleg_id: str) -> dict[str, Any]:
    """``ocr ID --neu``: recognise again without cache; on failure log it, keep the old text, re-raise."""
    try:
        return recognize_beleg(archive, beleg_id, trigger=TRIGGER_RERUN, use_cache=False)
    except NotFoundError:
        raise
    except Exception as exc:
        _log_failure(archive, beleg_id, _error_text(exc), TRIGGER_RERUN)
        raise


# ------------------------------------------------------------- pre-ingest


@dataclass
class PreparedFile:
    """Text and field suggestions for a file that is not archived yet."""

    result: TextResult
    suggestions: suggest.Suggestions
    from_cache: bool


def prepare_file(path: str | Path, archive: Archive | None = None) -> PreparedFile:
    """Recognise a not yet archived file and propose field values (GUI pre-fill).

    With an archive, its OCR settings are used and the result is cached by
    SHA-256, so the following ingest of the same file reuses it. Without an
    archive the defaults are used and nothing is written. The cache file is
    written atomically without the archive lock: it is not referenced by the
    log, and the GUI must not wait for a background maintenance run here.
    """
    src = Path(path)
    settings = extract_settings(archive)
    sha256 = sha256_file(src)
    cache = text_cache(archive) if archive is not None else None
    result = cache.get(sha256, settings.fingerprint()) if cache else None
    from_cache = result is not None
    if result is None:
        if archive is not None:
            result = extract_text(src, settings, sha256=sha256, now=archive.now)
        else:
            result = extract_text(src, settings, sha256=sha256)
        if cache is not None:
            cache.put(result)
    today = archive.now().date() if archive is not None else None
    return PreparedFile(result, suggest.suggest_fields(result.text, today=today), from_cache)

