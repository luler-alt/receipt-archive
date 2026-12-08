"""The ``Archive`` class: the single entry point for every archive operation.

It ties the building blocks together and enforces the GeBüV-relevant rules:

* every write holds the inter-process lock (``lock.py``) so the log stays linear;
* originals and manifests are written once, verified and set read-only
  (Art. 3 integrity, Art. 9/10 secure storage);
* every state change is recorded in the hash-chained audit log
  (``auditlog.py``, Art. 8), and the log - not the SQLite index - is the source
  of truth for IDs, duplicates and the current view of each Beleg;
* IDs are gapless: all fallible work happens before an ID is allocated, and if
  anything still fails afterwards the ID is logged as ``ingest_failed``.

On-disk layout below the archive root::

    archiv/YYYY/MM/<ID>/<ID><ext>     original (read-only)
    archiv/YYYY/MM/<ID>/manifest.json manifest (read-only, canonical JSON)
    log/YYYY-MM.jsonl                 audit log, one file per UTC month
    log/seals/                        Phase 2: periodic log seals
    tsa-certs/                        Phase 2: TSA certificate chains
    abgeleitet/                       Phase 3: derived data (recognised text), not evidence
    staging/                          temporary copies during ingest
    index.sqlite                      disposable search cache (incl. full-text index)
    config.json                       mutable settings
    archive.lock                      write lock

Extension points (used by Phase 2: timestamps, seals, OpenTimestamps):

* ``post_ingest_steps``: callables ``step(archive, result)`` run after a
  successful ingest, outside the lock. A failing step never undoes the ingest;
  it adds a warning to the ``IngestResult`` and records its own pending state
  (in the log) for retry.
* ``verify_checks``: callables ``check(archive, chain_result) -> list[str]``
  run by ``verify_log`` after a successful chain check; returned strings are
  German problem descriptions (e.g. the log-seal truncation check).
* Public write API for extensions: ``locked()``, ``append_event()`` (with
  ``reindex=`` to refresh the search index rows of the named Belege), plus the
  read helpers ``log_entries()``, ``log_head()``, ``now()``, ``beleg_dir()``,
  ``settings()``, ``logged_sha256()``.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from . import config, derived, filetypes, ids
from . import manifest as manifest_mod
from .auditlog import GENESIS_HASH, AuditLog, ChainVerifyResult, LogHead, verify_chain
from .errors import (
    ArchiveStateError,
    BelegarchivError,
    DuplicateError,
    IngestError,
    IntegrityError,
    LogCorruptError,
    NotFoundError,
    ValidationError,
)
from .fsutil import make_read_only
from .hashing import CHUNK_SIZE, FileDigests, digest_file, sha256_bytes, sha256_file
from .index import INDEX_FILENAME, SearchFilters, SearchIndex
from .lock import LOCK_FILENAME, ArchiveLock
from .manifest import MANIFEST_FILENAME
from .timeutil import Clock, format_utc, system_clock, to_zurich
from .views import BelegView, apply_change, build_views

_logger = logging.getLogger(__name__)

ARCHIVE_DIRNAME = "archiv"
LOG_DIRNAME = "log"
SEALS_DIRNAME = "seals"
TSA_DIRNAME = "tsa-certs"
STAGING_DIRNAME = "staging"
FAILED_DIRNAME = "failed"
LAYOUT_VERSION = 1
DEFAULT_LOCK_TIMEOUT = 3.0
NOTE_MAX_CHARS = 4000  # free-text notes in the log (``add_note``)


@dataclass
class IngestResult:
    """What ``Archive.ingest`` produced. ``warnings`` are German, for the user."""

    id: str
    sha256: str
    sha512: str
    manifest_sha256: str
    stored_path: Path
    manifest_path: Path
    source: str
    log_seq: int
    warnings: list[str] = field(default_factory=list)


# Hook signatures (see module docstring).
PostIngestStep = Callable[["Archive", IngestResult], None]
VerifyCheck = Callable[["Archive", ChainVerifyResult], list[str]]


@dataclass
class VerifyReport:
    """Result of ``Archive.verify_log``: chain check plus manifest/log cross-check."""

    chain: ChainVerifyResult
    problems: list[str]

    @property
    def ok(self) -> bool:
        return self.chain.ok and not self.problems


def _make_read_only(path: Path) -> None:
    # Sets the Windows read-only attribute. This prevents accidental edits;
    # deliberate tampering is detected through the hashes in the log.
    make_read_only(path)


def paper_scan_confirmations(entries: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Beleg ID -> its (first) ``paper_scan_confirmed`` log entry."""
    result: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if entry["event"] == "paper_scan_confirmed":
            result.setdefault(entry["data"]["id"], entry)
    return result


def _amount_filter(value: Any) -> Decimal | None:
    """Amount bound for a search filter, parsed like the Betrag field (``1'099.95``, ``649,95``)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(manifest_mod.validate_field("betrag", value))


class Archive:
    """An opened archive. Create with ``Archive.init(root)`` or ``Archive.open(root)``."""

    def __init__(
        self,
        root: Path,
        *,
        clock: Clock = system_clock,
        lock_timeout: float = DEFAULT_LOCK_TIMEOUT,
        post_ingest_steps: Sequence[PostIngestStep] = (),
        verify_checks: Sequence[VerifyCheck] = (),
    ) -> None:
        self.root = root
        self.archive_dir = root / ARCHIVE_DIRNAME
        self.log_dir = root / LOG_DIRNAME
        self.seals_dir = self.log_dir / SEALS_DIRNAME
        self.tsa_dir = root / TSA_DIRNAME
        self.staging_dir = root / STAGING_DIRNAME
        self.derived_dir = derived.derived_dir(root)
        self.index_path = root / INDEX_FILENAME
        self._clock = clock
        self._log = AuditLog(self.log_dir, clock)
        self._index = SearchIndex(self.index_path)
        self._lock = ArchiveLock(root / LOCK_FILENAME, lock_timeout)
        self._lock_depth = 0
        self.post_ingest_steps: list[PostIngestStep] = list(post_ingest_steps)
        self.verify_checks: list[VerifyCheck] = list(verify_checks)

    # ------------------------------------------------------------------ setup

    @classmethod
    def init(cls, root: str | os.PathLike[str] | None = None, **kwargs: Any) -> Archive:
        """Create a new archive in an empty or non-existing folder."""
        path = config.resolve_root(root)
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            raise ArchiveStateError(
                f"Der Ordner {path} ist nicht leer. Ein neues Belegarchiv kann nur in einem "
                "leeren oder noch nicht existierenden Ordner angelegt werden."
            )
        path.mkdir(parents=True, exist_ok=True)
        archive = cls(path, **kwargs)
        with archive.locked():
            for directory in (
                archive.archive_dir,
                archive.log_dir,
                archive.seals_dir,
                archive.tsa_dir,
                archive.staging_dir,
            ):
                directory.mkdir(parents=True, exist_ok=True)
            archive_uuid = str(uuid.uuid4())
            config.write_config(path, config.new_config(archive_uuid, format_utc(archive._clock())))
            # Genesis entry: the log documents the archive from its very first moment.
            archive._append("archive_initialized", {"archive_uuid": archive_uuid, "layout_version": LAYOUT_VERSION})
            archive._index.rebuild([], archive._log.head())
        return archive

    @classmethod
    def open(cls, root: str | os.PathLike[str] | None = None, **kwargs: Any) -> Archive:
        """Open an existing archive."""
        path = config.resolve_root(root)
        if not (path / config.CONFIG_FILENAME).is_file() or not (path / LOG_DIRNAME).is_dir():
            raise ArchiveStateError(
                f"Unter {path} wurde kein Belegarchiv gefunden. "
                "Bitte zuerst 'init' ausführen oder den Pfad (--root) prüfen."
            )
        return cls(path, **kwargs)

    # --------------------------------------------------------------- plumbing

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Hold the exclusive archive write lock (re-entrant within this object).

        Public for extensions (timestamps, seals, OTS): every write to the log
        or to files below the root must happen inside ``with archive.locked():``
        so the hash chain stays linear (GeBüV Art. 8).
        """
        # Re-entrant within this object so composite operations can nest; the
        # OS-level lock is taken once and excludes all other processes.
        if self._lock_depth == 0:
            self._lock.acquire()
        self._lock_depth += 1
        try:
            yield
        finally:
            self._lock_depth -= 1
            if self._lock_depth == 0:
                self._lock.release()

    @property
    def lock_held(self) -> bool:
        """True while this object holds the write lock."""
        return self._lock_depth > 0

    # ------------------------------------------------- public extension API
    # Phase 2+ modules (timestamps.py, seals.py, ots.py) use only these
    # methods, never the private ones, so the core invariants stay in one place.

    def append_event(self, event: str, data: Mapping[str, Any], *, reindex: Sequence[str] = ()) -> dict[str, Any]:
        """Append a log entry for an extension; the caller must hold ``locked()``.

        ``event`` must be listed in ``auditlog.EVENTS``. ``reindex`` names
        Belege whose search-index rows must be rebuilt together with this
        entry (e.g. after ``ocr_completed`` the full-text row gets the new
        text); otherwise the index would advance to the new log head with a
        stale row. Returns the written entry (with ``seq`` and ``entry_hash``).
        """
        rows_after = None
        if reindex:

            def rows_after(entry: dict[str, Any]) -> list[dict[str, Any]]:
                return [self._row(self._view(beleg_id)) for beleg_id in reindex]

        return self._append(event, data, rows_after)

    def log_entries(self) -> Iterator[dict[str, Any]]:
        """All log entries in order (parsed, not chain-verified)."""
        return self._log.entries()

    def log_head(self) -> LogHead:
        """Seq and hash of the newest log entry."""
        return self._log.head()

    def now(self) -> datetime:
        """Current time from the archive's (injectable) clock, aware UTC."""
        return self._clock()

    def beleg_dir(self, beleg_id: str) -> Path:
        """Folder of a Beleg (``archiv/YYYY/MM/<ID>``); does not check existence."""
        return ids.beleg_dir(self.archive_dir, beleg_id)

    def logged_sha256(self, beleg_id: str) -> str:
        """SHA-256 of the original as recorded in ``beleg_archived`` (``NotFoundError`` if unknown)."""
        ids.parse_id(beleg_id)
        for entry in self._log.entries():
            if entry["event"] == "beleg_archived" and entry["data"]["id"] == beleg_id:
                return entry["data"]["sha256"]
        raise NotFoundError(f"Beleg {beleg_id} ist nicht im Archiv.")

    def settings(self) -> dict[str, Any]:
        """The ``settings`` object of ``config.json`` (mutable settings, not evidence)."""
        try:
            return dict(config.load_config(self.root).get("settings") or {})
        except (OSError, ValueError):
            return {}

    def _append(
        self,
        event: str,
        data: Mapping[str, Any],
        rows_after: Callable[[dict[str, Any]], list[dict[str, Any]]] | None = None,
    ) -> dict[str, Any]:
        """Append a log entry (lock must be held), then update the index cache."""
        if self._lock_depth == 0:
            raise RuntimeError("archive lock must be held for writing")
        entry = self._log.append(event, dict(data))
        try:
            rows = rows_after(entry) if rows_after else []
            self._index.apply(entry["seq"] - 1, LogHead(entry["seq"], entry["entry_hash"]), rows)
        except (sqlite3.Error, OSError, BelegarchivError) as exc:
            # The index is only a cache: it now stays stale and is rebuilt on the
            # next read. The log entry above is what counts.
            _logger.warning("Suchindex konnte nicht aktualisiert werden: %s", exc)
        return entry

    def _load_manifest(self, beleg_id: str, expected_sha256: str) -> dict[str, Any]:
        """Read a manifest and check it against the hash recorded in the log."""
        path = ids.beleg_dir(self.archive_dir, beleg_id) / MANIFEST_FILENAME
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise IntegrityError(f"Manifest von {beleg_id} fehlt ({path}).") from None
        if sha256_bytes(data) != expected_sha256:
            raise IntegrityError(
                f"Manifest von {beleg_id} wurde verändert (SHA-256 stimmt nicht mit dem Protokoll überein)."
            )
        return manifest_mod.parse_manifest(data)

    def _view(self, beleg_id: str) -> BelegView:
        ids.parse_id(beleg_id)
        views = build_views(self._log.entries(), self._load_manifest, only_id=beleg_id)
        if beleg_id not in views:
            raise NotFoundError(f"Beleg {beleg_id} ist nicht im Archiv.")
        return views[beleg_id]

    def _row(self, view: BelegView, text_hashes: Mapping[str, str] | None = None) -> dict[str, Any]:
        """Index row: current view + the stored text (only if it matches the log)."""
        if text_hashes is None:
            text_hashes = derived.logged_text_hashes(self._log.entries())
        row = view.to_row(self.root, self.archive_dir)
        row["ocr_text"] = derived.read_text(self.root, view.id, text_hashes.get(view.id)) or ""
        return row

    # ----------------------------------------------------------------- ingest

    def ingest(
        self,
        path: str | os.PathLike[str],
        fields: Mapping[str, Any],
        source: str,
        supersedes: str | None = None,
        *,
        paper_scan_confirmed: bool = False,
    ) -> IngestResult:
        """Archive a file. Raises ``DuplicateError``, ``ValidationError``, ``IngestError``...

        ``paper_scan_confirmed``: the user confirmed that the scan/photo of a
        paper Beleg is complete and legible; logged as ``paper_scan_confirmed``
        right after ``beleg_archived`` (only allowed for paper sources).
        """
        src = Path(path)
        if not src.is_file():
            raise ValidationError(f"Datei nicht gefunden: {src}")
        clean_fields = manifest_mod.validate_fields(fields)
        source = manifest_mod.validate_source(source)
        if paper_scan_confirmed and source not in manifest_mod.PAPER_SOURCES:
            raise ValidationError(
                "Die Bestätigung 'Scan/Foto vollständig und lesbar' gilt nur für Scans oder Fotos von Papierbelegen."
            )
        if supersedes is not None:
            ids.parse_id(supersedes)
        file_type = filetypes.detect(src)
        digests = digest_file(src)

        with self.locked():
            entries = list(self._log.entries())
            archived = {e["data"]["sha256"]: e["data"]["id"] for e in entries if e["event"] == "beleg_archived"}
            if digests.sha256 in archived:
                # Each original is archived exactly once; the attempt itself is logged.
                self._append(
                    "duplicate_rejected",
                    {"sha256": digests.sha256, "existing_id": archived[digests.sha256], "original_filename": src.name},
                )
                raise DuplicateError(archived[digests.sha256])
            if supersedes is not None:
                self._check_supersedable(supersedes, entries)

            # --- fallible work BEFORE allocating an ID (keeps numbering gapless)
            staged = self._stage_copy(src, digests.sha256)
            try:
                beleg_id, archived_at = self._allocate_id(entries)
            except BaseException:
                staged.unlink(missing_ok=True)
                raise

            # --- from here on the ID is taken; any failure must be logged
            try:
                result = self._finalize_ingest(
                    beleg_id, archived_at, staged, src.name, file_type, digests, source, clean_fields, supersedes
                )
            except Exception as exc:
                staged.unlink(missing_ok=True)
                self._record_failed_ingest(beleg_id, exc)
                raise IngestError(
                    f"Archivierung fehlgeschlagen ({exc}). Die Nummer {beleg_id} wurde als "
                    "'ingest_failed' protokolliert und wird nicht erneut vergeben."
                ) from exc

            if paper_scan_confirmed:
                # Outside the try above: the Beleg is archived at this point; a
                # failure here must not be logged as ingest_failed.
                try:
                    self._append("paper_scan_confirmed", {"id": beleg_id})
                except Exception as exc:
                    result.warnings.append(
                        f"Bestätigung 'Scan/Foto vollständig' konnte nicht protokolliert werden ({exc}); "
                        "bitte in der Detailansicht erneut bestätigen."
                    )

        self._run_post_ingest_steps(result)
        return result

    def _check_supersedable(self, target: str, entries: Sequence[dict[str, Any]]) -> None:
        archived_ids = {e["data"]["id"] for e in entries if e["event"] == "beleg_archived"}
        if target not in archived_ids:
            raise NotFoundError(f"Der zu ersetzende Beleg {target} ist nicht im Archiv.")
        for entry in entries:
            if entry["event"] == "beleg_archived" and entry["data"].get("supersedes") == target:
                raise ValidationError(f"Beleg {target} wurde bereits durch {entry['data']['id']} ersetzt.")

    def _stage_copy(self, src: Path, expected_sha256: str) -> Path:
        """Copy into ``staging/`` (same volume as ``archiv/``), fsync and verify the copy."""
        self.staging_dir.mkdir(exist_ok=True)
        staged = self.staging_dir / f"{uuid.uuid4().hex}.part"
        try:
            with open(src, "rb") as fin, open(staged, "xb") as fout:
                shutil.copyfileobj(fin, fout, CHUNK_SIZE)
                fout.flush()
                os.fsync(fout.fileno())
            # Re-read what actually landed on disk: proves the archived copy is
            # bit-identical to the original (GeBüV Art. 3).
            if sha256_file(staged) != expected_sha256:
                raise IngestError(
                    "Die Kopie im Archiv stimmt nicht mit der Originaldatei überein "
                    "(wurde die Datei während des Kopierens verändert?). Es wurde nichts archiviert."
                )
        except OSError as exc:
            staged.unlink(missing_ok=True)
            raise IngestError(f"Kopieren ins Archiv fehlgeschlagen: {exc}. Es wurde nichts archiviert.") from exc
        except BaseException:
            staged.unlink(missing_ok=True)
            raise
        return staged

    def _allocate_id(self, entries: Sequence[dict[str, Any]]) -> tuple[str, datetime]:
        """Next free ID for the current Zurich month, derived from the log."""
        archived_at = self._clock()
        local = to_zurich(archived_at)
        used = ids.allocated_ids(entries)
        while True:
            candidate = ids.next_id(used, local.year, local.month)
            if not ids.beleg_dir(self.archive_dir, candidate).exists():
                return candidate, archived_at
            # A Beleg folder without a log entry is left over from a crash between
            # the final rename and the log append. Its number counts as used and
            # the gap is explained in the log (gapless numbering, GeBüV Art. 8).
            self._append(
                "ingest_failed",
                {
                    "id": candidate,
                    "reason": "Verwaister Beleg-Ordner ohne Protokolleintrag gefunden "
                    "(vermutlich Absturz); Nummer wird übersprungen.",
                },
            )
            used.add(candidate)

    def _finalize_ingest(
        self,
        beleg_id: str,
        archived_at: datetime,
        staged: Path,
        original_filename: str,
        file_type: filetypes.FileType,
        digests: FileDigests,
        source: str,
        fields: Mapping[str, str | None],
        supersedes: str | None,
    ) -> IngestResult:
        target_dir = ids.beleg_dir(self.archive_dir, beleg_id)
        target_dir.mkdir(parents=True, exist_ok=False)
        stored_path = target_dir / f"{beleg_id}{file_type.extension}"
        os.replace(staged, stored_path)  # atomic on the same volume

        manifest = manifest_mod.build_manifest(
            beleg_id=beleg_id,
            archived_at=archived_at,
            original_filename=original_filename,
            stored_filename=stored_path.name,
            size_bytes=digests.size,
            media_type=file_type.media_type,
            sha256=digests.sha256,
            sha512=digests.sha512,
            source=source,
            fields=fields,
            supersedes=supersedes,
            log_head=self._log.head(),
        )
        manifest_path = target_dir / MANIFEST_FILENAME
        manifest_sha256 = sha256_bytes(manifest_mod.write_manifest(manifest_path, manifest))
        _make_read_only(stored_path)
        _make_read_only(manifest_path)

        new_view = BelegView(
            id=beleg_id, manifest=manifest, fields=dict(manifest["fields"]), source=source, archived_seq=0
        )

        def rows_after(entry: dict[str, Any]) -> list[dict[str, Any]]:
            new_view.archived_seq = entry["seq"]
            rows = [self._row(new_view, {})]  # a new Beleg has no text yet
            if supersedes:
                rows.append(self._row(self._view(supersedes)))  # now shows superseded_by
            return rows

        # The log entry is written last: the log only ever claims what is on disk.
        entry = self._append(
            "beleg_archived",
            {"id": beleg_id, "sha256": digests.sha256, "manifest_sha256": manifest_sha256, "supersedes": supersedes},
            rows_after,
        )
        return IngestResult(
            id=beleg_id,
            sha256=digests.sha256,
            sha512=digests.sha512,
            manifest_sha256=manifest_sha256,
            stored_path=stored_path,
            manifest_path=manifest_path,
            source=source,
            log_seq=entry["seq"],
        )

    def _record_failed_ingest(self, beleg_id: str, exc: BaseException) -> None:
        """Explain the gap in the numbering and move partial files out of ``archiv/``."""
        try:
            self._append("ingest_failed", {"id": beleg_id, "reason": f"{type(exc).__name__}: {exc}"})
        except Exception:
            # Leave the folder where it is: _allocate_id will find it as an
            # orphan next time and log the gap then.
            _logger.exception("ingest_failed für %s konnte nicht protokolliert werden", beleg_id)
            return
        target_dir = ids.beleg_dir(self.archive_dir, beleg_id)
        if target_dir.exists():
            failed_dir = self.staging_dir / FAILED_DIRNAME
            try:
                failed_dir.mkdir(parents=True, exist_ok=True)
                # Kept for analysis, but outside archiv/ so it is never mistaken
                # for an archived Beleg.
                os.replace(target_dir, failed_dir / f"{beleg_id}_{uuid.uuid4().hex[:8]}")
            except OSError:
                _logger.exception("Teilweise geschriebener Ordner %s konnte nicht verschoben werden", target_dir)

    def _run_post_ingest_steps(self, result: IngestResult) -> None:
        for step in self.post_ingest_steps:
            try:
                step(self, result)
            except Exception as exc:
                # The Beleg is archived regardless. A failed follow-up step (e.g. a
                # Phase-2 timestamp request) must be retried, never undo the ingest.
                name = getattr(step, "__name__", repr(step))
                result.warnings.append(f"Nachbearbeitung '{name}' fehlgeschlagen: {exc}")

    # ------------------------------------------------------- metadata changes

    def correct_metadata(self, beleg_id: str, field_name: str, new_value: Any, reason: str) -> dict[str, Any]:
        """Correct a field via a ``metadata_corrected`` log event; manifest stays untouched."""
        reason_text = (reason or "").strip()
        if not reason_text:
            raise ValidationError("Für eine Korrektur ist eine Begründung (--grund) Pflicht.")
        if field_name == "buchungsreferenz":
            raise ValidationError("Die Buchungsreferenz wird mit dem Befehl 'buchungsref' gesetzt, nicht als Korrektur.")
        if field_name not in manifest_mod.CORRECTABLE_FIELDS:
            raise ValidationError(
                f"Feld '{field_name}' kann nicht korrigiert werden "
                f"(erlaubt: {', '.join(manifest_mod.CORRECTABLE_FIELDS)})."
            )
        new = manifest_mod.validate_field(field_name, new_value)
        with self.locked():
            view = self._view(beleg_id)
            old = view.value(field_name)
            if old == new:
                raise ValidationError(f"{manifest_mod.field_label(field_name)} hat bereits den Wert '{new}'.")
            return self._append(
                "metadata_corrected",
                {"id": beleg_id, "field": field_name, "old": old, "new": new, "reason": reason_text},
                lambda entry: self._rows_with_change(view, entry),
            )

    def set_buchungsreferenz(self, beleg_id: str, value: str) -> dict[str, Any]:
        """Set or change the booking reference via an ``annotation_set`` log event."""
        new = manifest_mod.validate_field("buchungsreferenz", value)
        if new is None:
            raise ValidationError("Die Buchungsreferenz darf nicht leer sein.")
        with self.locked():
            view = self._view(beleg_id)
            old = view.value("buchungsreferenz")
            if old == new:
                raise ValidationError(f"Buchungsreferenz ist bereits '{new}'.")
            return self._append(
                "annotation_set",
                {"id": beleg_id, "field": "buchungsreferenz", "old": old, "new": new},
                lambda entry: self._rows_with_change(view, entry),
            )

    def confirm_paper_scan(self, beleg_id: str) -> dict[str, Any]:
        """Log ``paper_scan_confirmed``: the scan/photo of this paper Beleg is complete and legible.

        For Belege archived without the confirmation (e.g. via the CLI). Only
        for paper sources (current view, ``source`` is correctable); a second
        confirmation is refused. Phase 5 uses the confirmation to decide when
        the paper original may be discarded.
        """
        with self.locked():
            view = self._view(beleg_id)
            if view.source not in manifest_mod.PAPER_SOURCES:
                raise ValidationError(
                    f"Beleg {beleg_id} ist ein digitales Original; eine Bestätigung des Scans ist nicht nötig."
                )
            existing = self.paper_scan_confirmation(beleg_id)
            if existing is not None:
                raise ValidationError(f"Der Scan von Beleg {beleg_id} wurde bereits am {existing['ts_utc']} bestätigt.")
            return self._append("paper_scan_confirmed", {"id": beleg_id})

    def add_note(self, text: str, beleg_id: str | None = None) -> dict[str, Any]:
        """Log ``note_added``: a free-text note of the owner, optionally about one Beleg.

        Used to document incidents and manual actions in the tamper-evident
        log (Verfahrensdokumentation: Störfall-Protokoll), e.g. "Prüfbericht
        mit Fehler, Ursache: …", "Papieroriginal an Treuhänder übergeben".
        A note changes nothing else; like every log entry it cannot be edited
        or deleted - a wrong note is corrected by a further note.
        """
        clean = (text or "").strip()
        if not clean:
            raise ValidationError("Die Notiz darf nicht leer sein.")
        if len(clean) > NOTE_MAX_CHARS:
            raise ValidationError(f"Die Notiz ist zu lang ({len(clean)} Zeichen, höchstens {NOTE_MAX_CHARS}).")
        target = (beleg_id or "").strip() or None
        with self.locked():
            if target is not None:
                self._view(target)  # NotFoundError / ValidationError for an unknown or malformed ID
            return self._append("note_added", {"text": clean, "id": target})

    def paper_scan_confirmation(self, beleg_id: str) -> dict[str, Any] | None:
        """The ``paper_scan_confirmed`` log entry of a Beleg, or None."""
        return paper_scan_confirmations(self._log.entries()).get(beleg_id)

    def archived_id_for_sha256(self, sha256: str) -> str | None:
        """ID of the Beleg whose original has this SHA-256 (duplicate check before ingest), from the log."""
        for entry in self._log.entries():
            if entry["event"] == "beleg_archived" and entry["data"]["sha256"] == sha256:
                return entry["data"]["id"]
        return None

    def _rows_with_change(self, view: BelegView, entry: dict[str, Any]) -> list[dict[str, Any]]:
        apply_change(view, entry)
        return [self._row(view)]

    # ------------------------------------------------------------------ reads

    def get(self, beleg_id: str) -> BelegView:
        """Current view of one Beleg (manifest + corrections from the log)."""
        return self._view(beleg_id)

    def views(self, entries: Iterable[dict[str, Any]] | None = None) -> dict[str, BelegView]:
        """Current views of all Belege straight from manifests + log (no index; Phase 6 export).

        ``IntegrityError`` if a manifest no longer matches the log.
        """
        return build_views(self._log.entries() if entries is None else entries, self._load_manifest)

    def open_file_path(self, beleg_id: str) -> Path:
        """Path of the stored original; the access is logged as ``beleg_opened``."""
        with self.locked():
            view = self._view(beleg_id)
            path = view.stored_file(self.archive_dir)
            if not path.is_file():
                raise IntegrityError(f"Originaldatei von {beleg_id} fehlt ({path}).")
            self._append("beleg_opened", {"id": beleg_id})
        return path

    def rebuild_index(self, reason: str = "manuell") -> int:
        """Regenerate ``index.sqlite`` completely from manifests + log; returns the count."""
        with self.locked():
            head = self._log.head()
            views = build_views(self._log.entries(), self._load_manifest)
            # Reads the stored text files (derived data); nothing is re-recognised.
            hashes = derived.logged_text_hashes(self._log.entries())
            rows = [self._row(v, hashes) for v in views.values()]
            self._index.rebuild(rows, head)
            self._append("index_rebuilt", {"count": len(rows), "reason": reason})
        return len(rows)

    def _fresh_index(self) -> SearchIndex:
        if self._index.read_head() != self._log.head():
            self.rebuild_index(reason="Index veraltet oder fehlend")
        return self._index

    def list(self) -> list[dict[str, Any]]:
        """All Belege (current view) from the index; rebuilds it first if stale."""
        return self._fresh_index().all_rows()

    def search(
        self,
        query: str | None = None,
        *,
        date_from: str | None = None,
        date_to: str | None = None,
        kategorie: str | None = None,
        amount_min: Any = None,
        amount_max: Any = None,
        waehrung: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Full-text search over the current view and the recognised text.

        ``query`` is free user input (any characters are safe; every word is
        a prefix match, all words must occur; "double quotes" = exact
        phrase). Filters: Belegdatum range (ISO or TT.MM.JJJJ), Kategorie,
        Betrag range, Währung. Returns index rows plus ``snippet`` (text
        around the hit, hits in [brackets]) and ``rank``; best hits first.
        """
        filters = SearchFilters(
            date_from=manifest_mod.validate_field("belegdatum", date_from) if date_from else None,
            date_to=manifest_mod.validate_field("belegdatum", date_to) if date_to else None,
            kategorie=kategorie or None,
            amount_min=_amount_filter(amount_min),
            amount_max=_amount_filter(amount_max),
            waehrung=waehrung or None,
        )
        return self._fresh_index().search(query, filters, limit)

    # ----------------------------------------------------------- verification

    def verify_log(self) -> VerifyReport:
        """Verify the hash chain, cross-check manifests, and log the result."""
        chain = verify_chain(self.log_dir)
        problems: list[str] = []
        if chain.ok:
            problems = self._check_belege_against_log()
            for check in self.verify_checks:
                # Extension checks (e.g. log seals detecting a truncated log
                # tail). A crashing check is itself reported as a problem: a
                # verification that silently skips a part must not say "OK".
                try:
                    problems.extend(check(self, chain))
                except Exception as exc:
                    name = getattr(check, "__name__", repr(check))
                    problems.append(f"Prüfung '{name}' konnte nicht ausgeführt werden: {exc}")
        report = VerifyReport(chain, problems)
        try:
            with self.locked():
                self._append(
                    "chain_verified",
                    {
                        "ok": report.ok,
                        "entries_checked": chain.entries_checked,
                        "first_broken_seq": chain.first_broken_seq,
                        "reason": chain.reason,
                        "problems": len(problems),
                    },
                )
        except LogCorruptError:
            pass  # cannot append behind a corrupt tail; the report still tells the user
        return report

    def _check_belege_against_log(self) -> list[str]:
        """Cross-check Beleg folders/manifests with the log.

        Catches what the chain alone cannot: manifests changed on disk, and a
        truncated log tail (Beleg folders whose log entries are gone). Originals
        are not re-hashed here (expensive); that is part of the full
        verification planned for a later phase.
        """
        problems: list[str] = []
        entries = list(self._log.entries())
        hashes = {0: GENESIS_HASH} | {e["seq"]: e["entry_hash"] for e in entries}
        archived = {e["data"]["id"]: e for e in entries if e["event"] == "beleg_archived"}
        failed = {e["data"]["id"] for e in entries if e["event"] == "ingest_failed"}

        for beleg_id, entry in archived.items():
            try:
                manifest = self._load_manifest(beleg_id, entry["data"]["manifest_sha256"])
            except IntegrityError as exc:
                problems.append(str(exc))
                continue
            head = manifest["log_head_at_ingest"]
            if head["seq"] >= entry["seq"] or hashes.get(head["seq"]) != head["entry_hash"]:
                problems.append(f"{beleg_id}: log_head_at_ingest im Manifest passt nicht zum Protokoll.")
            if manifest["id"] != beleg_id or manifest["sha256"] != entry["data"]["sha256"]:
                problems.append(f"{beleg_id}: Manifest widerspricht dem Protokolleintrag seq {entry['seq']}.")
            if not (ids.beleg_dir(self.archive_dir, beleg_id) / manifest["stored_filename"]).is_file():
                problems.append(f"{beleg_id}: Originaldatei fehlt.")

        for folder in sorted(self.archive_dir.glob("*/*/*")):
            if folder.is_dir() and folder.name not in archived and folder.name not in failed:
                problems.append(
                    f"Beleg-Ordner {folder.name} hat keinen Protokolleintrag "
                    "(Protokoll gekürzt oder Absturz während der Archivierung)."
                )
        return problems
