"""Off-site backup on Infomaniak kDrive via the kDrive REST API - upload only (Phase 5).

Why: GeBüV Art. 9/10 require secure storage on suitable carriers; a single
PC disk is not. The kDrive copy is a second, physically separate copy of all
evidence (originals, manifests, timestamp tokens, OTS proofs, log, seals,
TSA certificates) that verifies on its own (docs/Pruefanleitung.md). It also
protects the log seals: deleting seals together with the log tail on the PC
is detected against the remote copy (§11; 1.1.1: ``compare_remote`` walks the
evidence folders completely and an evidence file that exists only on the
kDrive - the local log no longer names it - counts as damage,
``CompareReport.damaged``). It is a *backup*, not an
independent witness: the copy lives in the owner's own kDrive account, where
files can be deleted or replaced by hand in the web interface; only the TSA
tokens (genTime) and Prüfpakete handed to third parties are independent
(docs/Verfahrensdokumentation.md §6.6).

This module holds all backup **rules**; the transport is
``kdrive_api.KDriveFolder`` (REST API with an API token, whitelisted
requests only - no delete, move, rename). The remote copy mirrors the
archive layout below a target folder (a path inside the private or the team
space, default ``Belegarchiv-Backup``).

**Upload only.** Nothing on the server is ever deleted or renamed, and no
evidence file (original, manifest, token, seal, re-seal, Prüfbericht) is ever
overwritten. Files that only grow get a new version, and only when the new
content provably extends the old (kDrive keeps the previous version);
``config.json`` (settings, not evidence) is simply replaced. New files are uploaded with
``conflict=error``, so the *server* refuses an existing name. Per file kind:

=========================================  ===============  =============================================
local file                                 rule             remote file exists and differs
=========================================  ===============  =============================================
original, ``manifest.json``, ``*.tsr``     immutable        **conflict** (logged, never overwritten)
seal ``log/seals/*.json`` + ``*.tsr``      immutable        **conflict**
re-seal ``log/reseals/*`` (Phase 6)        immutable        **conflict**
``pruefberichte/YYYY/*`` (Phase 6)         immutable        **conflict**
``manifest.json.ots``                      OTS upgrade      new version only if the remote file is an
                                                            earlier logged version of this proof *and* the
                                                            local file contains all of its attestations
                                                            (pending → Bitcoin upgrade); else conflict
``log/YYYY-MM.jsonl``                      append-only      new version only if the remote content is a
``tsa-certs/<tsa>/*.pem``                                   byte-prefix of the local file; else conflict
``config.json``                            replaceable      new version (settings, not evidence)
=========================================  ===============  =============================================

A "new version" is an upload with ``conflict=version`` and ``If-Match`` =
the ETag of the version that was just downloaded and checked (HTTP 412 if it
changed meanwhile); kDrive keeps the previous content in the file's version
history. In every allowed case the new content contains the old one
completely, so no evidence is lost even after kDrive's version retention.

Not uploaded: ``index.sqlite`` (search cache, rebuilt from the log),
``archive.lock``, ``staging/`` (temporary/failed ingests), ``abgeleitet/``
(recognised text: derived data, regenerable from the originals, §15.2),
``*.tmp`` leftovers.

**Upload confirmation.** A file counts as backed up only after it was
uploaded *and downloaded again* with an identical SHA-256 (the API returns
no SHA-256) - or, if it already existed, after downloading it and comparing
size and SHA-256. Before uploading, evidence files are hashed and compared
with the hash in the log: a locally modified file is never "backed up".

**Log events** (GeBüV Art. 8; never the token): ``backup_configured``
{drive_id, space, folder}; ``backup_confirmed`` {id, files[{path, sha256,
size, action}]} per Beleg; ``backup_files_confirmed`` {files[…]} for log
months, seals, certificates and ``config.json``; ``backup_conflict`` {path,
local_sha256, remote_sha256[, id]}; ``backup_failed`` {target, error}. The
backup state is derived from these entries only (no local state file). An
unchanged failure or conflict is not logged again (same pattern as OCR).
The newest log month file is not considered pending when it only grew by
backup entries - otherwise every run would log, which would make the log
pending again, forever; the next run with real news uploads it completely.

**Disposal of paper.** ``disposal_status`` answers "darf das Papieroriginal
entsorgt werden?": only for scans/photos of paper with logged
``paper_scan_confirmed``, complete timestamps (2/2) and confirmed backup of
original, manifest and those timestamp tokens.
"""

from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import auditlog, config, ids
from .archive import paper_scan_confirmations
from .credentials import (
    TOKEN_USERNAME,
    CredentialStore,
    default_store,
    legacy_webdav_target,
    target_name,
)
from .errors import (
    BackupAuthError,
    BackupError,
    BackupUnreachableError,
    BelegarchivError,
    CredentialError,
    NotFoundError,
    ValidationError,
)
from .hashing import sha256_bytes
from .kdrive_api import (
    FATAL_CODES,
    SPACE_LABELS,
    SPACE_PRIVATE,
    SPACE_TEAM,
    KDriveClient,
    KDriveFolder,
    RemoteItem,
)
from .manifest import MANIFEST_FILENAME, PAPER_SOURCES
from .timestamps import (
    TARGET_MANIFEST,
    StampStatus,
    TimestampSettings,
    statuses_from_entries,
)

if TYPE_CHECKING:
    from .archive import Archive, IngestResult

DEFAULT_FOLDER = "Belegarchiv-Backup"
EXAMPLE_FOLDER = "Firma/Belegarchiv-Backup"
# "Verbindung testen" writes one new tiny file per test here (the backup never
# overwrites or deletes anything, so these files accumulate only when the
# user explicitly runs a connection test; they may be removed by hand).
TEST_FOLDER = "_verbindungstest"
MAX_CONFIG_BYTES = 10 * 1024 * 1024

RULE_IMMUTABLE = "unveränderlich"
RULE_APPEND = "nur-anhängen"
RULE_OTS = "ots-aktualisierung"
RULE_REPLACE = "ersetzbar"

ACTION_UPLOADED = "hochgeladen"
ACTION_PRESENT = "bereits vorhanden"
ACTION_EXTENDED = "ergänzt"
ACTION_REPLACED = "ersetzt"

TARGET_CONNECTION = "verbindung"
TARGET_CREDENTIALS = "zugangsdaten"

LEVEL_DONE = "gesichert"
LEVEL_PENDING = "ausstehend"
LEVEL_CONFLICT = "konflikt"

DISPOSAL_ALLOWED = "entsorgbar"
DISPOSAL_KEEP = "aufbewahren"
DISPOSAL_DIGITAL = "digital"

BACKUP_EVENTS = frozenset(e for e in auditlog.EVENTS if e.startswith("backup_"))
_SUCCESS_EVENTS = frozenset({"backup_confirmed", "backup_files_confirmed"})
# Keys of the 0.5.0 WebDAV configuration; removed from config.json when the backup is set up again.
_LEGACY_KEYS = ("url", "username", "remote_folder", "conditional_put")

# Root (str) -> lock: one backup run per archive and process at a time (the
# GUI may start the post-ingest backup while the maintenance run uploads).
_RUN_LOCKS: dict[str, threading.Lock] = {}
_RUN_LOCKS_GUARD = threading.Lock()


# ------------------------------------------------------------------ settings


def normalize_drive_id(text: str) -> str:
    """kDrive ID (digits) or a pasted kDrive web address (``…/drive/1234567/…``) -> ``"1234567"``."""
    value = (text or "").strip()
    if not value.isdigit():
        match = re.search(r"/drive/(\d+)(?:/|$|\?|#)", value)
        if match is None:
            raise ValidationError(
                "Bitte die kDrive-ID angeben: die Zahl nach /drive/ in der Adresse von kDrive im Browser "
                "(z.B. 1234567)."
            )
        value = match.group(1)
    if len(value) > 15:
        raise ValidationError(f"Die kDrive-ID {value} ist zu lang.")
    return str(int(value))


def normalize_space(text: str | None) -> str:
    """``private``/``team`` (also German: «Privat», «Gemeinsame Dokumente»; empty = private)."""
    value = (text or "").strip().lower()
    if value in ("", "p", "private", "privat", "persönlich", "is_private_space"):
        return SPACE_PRIVATE
    if value in ("t", "g", "team", "gemeinsam", "gemeinsame dokumente", "common", "common documents", "is_team_space"):
        return SPACE_TEAM
    raise ValidationError("Bereich: bitte «Privat» oder «Gemeinsame Dokumente» wählen.")


def normalize_folder(text: str | None) -> str:
    """Target folder path inside the space: ``Firma/Belegarchiv-Backup`` (NFC; empty = default).

    ``/`` separates folders (a ``\\`` is taken as ``/``); one trailing ``/``
    is ignored. Rejected: a leading ``/``, empty parts (``a//b``), ``.`` and
    ``..``, parts starting or ending with a space, control characters and
    names longer than 255 bytes.
    """
    value = unicodedata.normalize("NFC", (text or "").strip().replace("\\", "/"))
    if not value:
        return DEFAULT_FOLDER
    if value.startswith("/"):
        raise ValidationError(
            f"Der Zielordner ist ein Pfad im gewählten Bereich und beginnt nicht mit «/» (z.B. {EXAMPLE_FOLDER})."
        )
    value = value.removesuffix("/")
    segments = value.split("/")
    for segment in segments:
        if not segment:
            raise ValidationError("Der Zielordner enthält einen leeren Ordnernamen («//»).")
        if segment in (".", ".."):
            raise ValidationError("Der Zielordner darf keine «.»- oder «..»-Teile enthalten.")
        if segment != segment.strip():
            raise ValidationError(f"Ordnernamen dürfen nicht mit einem Leerzeichen beginnen oder enden: «{segment}».")
        if any(unicodedata.category(ch) == "Cc" for ch in segment):
            raise ValidationError("Der Zielordner enthält ein Steuerzeichen.")
        if len(segment.encode("utf-8")) > 255:
            raise ValidationError(f"Der Ordnername «{segment[:40]}…» ist zu lang (höchstens 255 Bytes).")
    return "/".join(segments)


def validate_token(text: str | None) -> str:
    """The pasted API token without surrounding whitespace (never logged or shown)."""
    value = (text or "").strip()
    if not value:
        raise ValidationError("Bitte das API-Token eingeben.")
    if any(ch.isspace() for ch in value) or not value.isprintable():
        raise ValidationError("Das API-Token enthält Leerzeichen oder unzulässige Zeichen – bitte neu einfügen.")
    if len(value) > 1000:
        raise ValidationError("Das API-Token ist ungewöhnlich lang – bitte prüfen.")
    return value


@dataclass(frozen=True)
class BackupSettings:
    """The ``backup`` section of ``config.json`` (no secrets)."""

    drive_id: str = ""
    space: str = SPACE_PRIVATE
    folder: str = DEFAULT_FOLDER
    timeout_s: float = 60.0
    retries: int = 3
    requests_per_minute: int = 55
    after_ingest: bool = True

    @property
    def configured(self) -> bool:
        return bool(self.drive_id)

    @property
    def credential_target(self) -> str:
        return target_name(self.drive_id)

    @property
    def space_label(self) -> str:
        return SPACE_LABELS.get(self.space, self.space)

    @property
    def location(self) -> str:
        """``kDrive 1234567 · Privat/<folder>`` for display (no secret)."""
        return f"kDrive {self.drive_id} · {self.space_label}/{self.folder}"

    def log_data(self) -> dict[str, str]:
        """What ``backup_configured`` records (never the token)."""
        return {"drive_id": self.drive_id, "space": self.space, "folder": self.folder}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> BackupSettings:
        try:
            drive_id = normalize_drive_id(str(raw.get("drive_id") or "")) if raw.get("drive_id") else ""
        except ValidationError:
            drive_id = ""  # unusable value: treated as "not set up"
        try:
            space = normalize_space(raw.get("space"))
        except ValidationError:
            space = SPACE_PRIVATE
        try:
            folder = normalize_folder(raw.get("folder"))
        except ValidationError:
            folder = DEFAULT_FOLDER
        return cls(
            drive_id=drive_id,
            space=space,
            folder=folder,
            timeout_s=float(raw.get("timeout_s", 60)),
            retries=int(raw.get("retries", 3)),
            requests_per_minute=int(raw.get("requests_per_minute", 55)),
            after_ingest=bool(raw.get("after_ingest", True)),
        )

    @classmethod
    def from_archive(cls, archive: Archive) -> BackupSettings:
        return cls.from_dict(config.section(archive.settings(), "backup"))


# Builds the transport for one run from the settings and the API token
# (tests and the self-test inject a factory pointing at a local fake API).
RemoteFactory = Callable[[BackupSettings, str], KDriveFolder]


def default_remote(settings: BackupSettings, token: str) -> KDriveFolder:
    """The real kDrive API transport for these settings."""
    client = KDriveClient(settings.drive_id, token, timeout=settings.timeout_s, retries=settings.retries,
                          requests_per_minute=settings.requests_per_minute)  # fmt: skip
    return KDriveFolder(client, settings.space, settings.folder)


# ------------------------------------------------------------ state from log


@dataclass
class BelegBackupState:
    """What must be on the kDrive for one Beleg (hashes from the log) and what is confirmed."""

    id: str
    original_sha256: str
    manifest_sha256: str
    tokens: dict[str, str] = field(default_factory=dict)  # tsa -> tsr_sha256
    ots_hashes: list[str] = field(default_factory=list)  # every logged version, newest last
    confirmed: dict[str, dict[str, Any]] = field(default_factory=dict)  # sha256 -> {path, ts_utc, action}
    conflicts: dict[str, dict[str, Any]] = field(default_factory=dict)  # open conflicts by path

    def required(self) -> dict[str, str]:
        """sha256 -> German label of every file that must be backed up now."""
        files = {self.original_sha256: "Original", self.manifest_sha256: "Manifest"}
        for tsa, sha in sorted(self.tokens.items()):
            files[sha] = f"Zeitstempel {tsa}"
        if self.ots_hashes:
            files[self.ots_hashes[-1]] = "OpenTimestamps-Nachweis"
        return files

    def missing(self) -> list[str]:
        return [label for sha, label in self.required().items() if sha not in self.confirmed]

    @property
    def level(self) -> str:
        if self.conflicts:
            return LEVEL_CONFLICT
        return LEVEL_PENDING if self.missing() else LEVEL_DONE

    def confirmed_tokens(self) -> list[str]:
        return sorted(tsa for tsa, sha in self.tokens.items() if sha in self.confirmed)


class BackupLog:
    """Backup state replayed from the audit log (incrementally updatable with ``apply``)."""

    def __init__(self) -> None:
        self.belege: dict[str, BelegBackupState] = {}
        self.confirmed: dict[str, dict[str, Any]] = {}  # path -> newest confirmation {sha256, size, ts_utc, action}
        self.conflicts: dict[str, dict[str, Any]] = {}  # path -> open conflict (data + ts_utc)
        self.failures: dict[str, dict[str, Any]] = {}  # target -> newest failure not followed by a success
        self.last_success: str | None = None
        self.configured: dict[str, Any] | None = None
        self.head: tuple[int, str] = (0, auditlog.GENESIS_HASH)

    @classmethod
    def from_entries(cls, entries: Iterable[dict[str, Any]]) -> BackupLog:
        state = cls()
        for entry in entries:
            state.apply(entry)
        return state

    def _beleg_of_path(self, path: str) -> BelegBackupState | None:
        parts = path.split("/")
        if len(parts) >= 5 and parts[0] == "archiv":
            return self.belege.get(parts[3])
        return None

    def apply(self, entry: dict[str, Any]) -> None:
        event, data = entry["event"], entry["data"]
        self.head = (entry["seq"], entry["entry_hash"])
        if event == "beleg_archived":
            self.belege[data["id"]] = BelegBackupState(data["id"], data["sha256"], data["manifest_sha256"])
        elif event == "timestamp_obtained" and data.get("target") == TARGET_MANIFEST:
            state = self.belege.get(data["id"])
            if state is not None:
                state.tokens.setdefault(data["tsa"], data["tsr_sha256"])
        elif event in ("ots_stamped", "ots_upgraded") and data.get("target") == TARGET_MANIFEST:
            state = self.belege.get(data["id"])
            if state is not None:
                state.ots_hashes.append(data["ots_sha256"])
        elif event in _SUCCESS_EVENTS:
            self.last_success = entry["ts_utc"]
            self.failures.pop(TARGET_CONNECTION, None)
            self.failures.pop(TARGET_CREDENTIALS, None)
            for item in data.get("files", []):
                path = item["path"]
                info = {**item, "ts_utc": entry["ts_utc"]}
                self.confirmed[path] = info
                self.conflicts.pop(path, None)
                self.failures.pop(path, None)
                state = self.belege.get(data.get("id", "")) or self._beleg_of_path(path)
                if state is not None:
                    state.confirmed[item["sha256"]] = info
                    state.conflicts.pop(path, None)
        elif event == "backup_conflict":
            info = {**data, "ts_utc": entry["ts_utc"]}
            self.conflicts[data["path"]] = info
            state = self._beleg_of_path(data["path"])
            if state is not None:
                state.conflicts[data["path"]] = info
        elif event == "backup_failed":
            self.failures[data["target"]] = {**data, "ts_utc": entry["ts_utc"]}
        elif event == "backup_configured":
            # 1.1.2: confirmations belong to one target (kDrive, space, folder).
            # After a change of target nothing is on the new target yet: forget
            # every confirmation, conflict and failure, so the next run uploads
            # everything again and the paper-disposal rule (confirmed backup)
            # does not rely on copies in the old folder. The old folder stays
            # untouched on the kDrive (upload-only: never deleted or moved).
            if self.configured is not None and target_of(self.configured) != target_of(data):
                self.confirmed.clear()
                self.conflicts.clear()
                self.failures.clear()
                self.last_success = None
                for beleg in self.belege.values():
                    beleg.confirmed.clear()
                    beleg.conflicts.clear()
            self.configured = {**data, "ts_utc": entry["ts_utc"]}


def target_of(data: Mapping[str, Any]) -> tuple[str, str, str]:
    """(drive_id, space, folder) of a ``backup_configured`` entry or ``BackupSettings.log_data()``."""
    return (str(data.get("drive_id") or ""), str(data.get("space") or ""), str(data.get("folder") or ""))


def backup_log(archive: Archive) -> BackupLog:
    return BackupLog.from_entries(archive.log_entries())


# ------------------------------------------------------------------ planning


@dataclass(frozen=True)
class PlannedFile:
    """One local file that belongs into the backup."""

    path: str  # relative to the archive root, POSIX separators
    rule: str
    group: str  # beleg / siegel / zertifikate / konfiguration / protokoll
    sha256: str  # expected hash: from the log (from_log) or of the file at planning time
    from_log: bool = False  # True: a different local hash is an integrity problem
    beleg_id: str | None = None
    previous_sha256: tuple[str, ...] = ()  # .ots: earlier logged versions that may be replaced


def _rel(archive: Archive, path: Path) -> str:
    return path.relative_to(archive.root).as_posix()


def _file_sha(path: Path) -> str | None:
    try:
        return sha256_bytes(path.read_bytes())
    except OSError:
        return None


def _original_name(archive: Archive, state: BelegBackupState) -> str:
    folder = archive.beleg_dir(state.id)
    try:
        raw = (folder / MANIFEST_FILENAME).read_bytes()
        if sha256_bytes(raw) == state.manifest_sha256:
            return str(json.loads(raw.decode("utf-8"))["stored_filename"])
    except (OSError, ValueError, KeyError):
        pass
    # Manifest missing/changed: the upload of the manifest reports the
    # integrity problem; still try to back up the original by its name pattern.
    candidates = sorted(p.name for p in folder.glob(f"{state.id}.*")) if folder.is_dir() else []
    return candidates[0] if candidates else f"{state.id}.unbekannt"


def beleg_plan(archive: Archive, state: BelegBackupState, *, only_pending: bool) -> list[PlannedFile]:
    """Files of one Beleg (original, manifest, tokens, current OTS proof)."""
    folder = _rel(archive, archive.beleg_dir(state.id))
    files = [
        PlannedFile(f"{folder}/{_original_name(archive, state)}", RULE_IMMUTABLE, "beleg", state.original_sha256, True, state.id),
        PlannedFile(f"{folder}/{MANIFEST_FILENAME}", RULE_IMMUTABLE, "beleg", state.manifest_sha256, True, state.id),
    ]
    for tsa, sha in sorted(state.tokens.items()):
        files.append(PlannedFile(f"{folder}/{MANIFEST_FILENAME}.{tsa}.tsr", RULE_IMMUTABLE, "beleg", sha, True, state.id))
    if state.ots_hashes:
        files.append(
            PlannedFile(f"{folder}/{MANIFEST_FILENAME}.ots", RULE_OTS, "beleg", state.ots_hashes[-1], True, state.id,
                        tuple(state.ots_hashes[:-1]))  # fmt: skip
        )
    if only_pending:
        files = [f for f in files if f.sha256 not in state.confirmed]
    return files


def other_plan(archive: Archive, entries: Iterable[dict[str, Any]], state: BackupLog, *, only_pending: bool) -> list[PlannedFile]:
    """Seals and re-seals (+ tokens), Prüfberichte, TSA certificates and ``config.json`` (not the log months, see ``log_plan``)."""
    files: list[PlannedFile] = []
    for entry in entries:
        event, data = entry["event"], entry["data"]
        if event == "log_sealed":
            seal = data["seal_file"]
            sha = _file_sha(archive.root / seal)
            if sha is not None:
                files.append(PlannedFile(seal, RULE_IMMUTABLE, "siegel", sha))
            for token in data.get("tsas", []):
                files.append(PlannedFile(f"{seal}.{token['tsa']}.tsr", RULE_IMMUTABLE, "siegel", token["tsr_sha256"], True))
        elif event == "archive_resealed":
            # Phase 6: yearly re-seal document + its tokens (immutable, hashes in the log).
            files.append(PlannedFile(data["file"], RULE_IMMUTABLE, "re-siegel", data["file_sha256"], True))
            for token in data.get("tsas", []):
                files.append(PlannedFile(f"{data['file']}.{token['tsa']}.tsr", RULE_IMMUTABLE, "re-siegel",
                                         token["tsr_sha256"], True))  # fmt: skip
        elif event == "archive_verified":
            # Phase 6: Prüfberichte are the evidence of the regular checks (GeBüV Art. 10).
            for item in data.get("report_files", []):
                files.append(PlannedFile(item["path"], RULE_IMMUTABLE, "pruefberichte", item["sha256"], True))
    if archive.tsa_dir.is_dir():
        for pem in sorted(archive.tsa_dir.glob("*/*.pem")):
            sha = _file_sha(pem)
            if sha is not None:
                files.append(PlannedFile(_rel(archive, pem), RULE_APPEND, "zertifikate", sha))
    sha = _file_sha(archive.root / config.CONFIG_FILENAME)
    if sha is not None:
        files.append(PlannedFile(config.CONFIG_FILENAME, RULE_REPLACE, "konfiguration", sha))
    if only_pending:
        files = [f for f in files if state.confirmed.get(f.path, {}).get("sha256") != f.sha256]
    return files


def _only_backup_growth(data: bytes, confirmed: Mapping[str, Any]) -> bool:
    """True if ``data`` = the confirmed content + nothing but backup_* entries."""
    size = int(confirmed.get("size", -1))
    if size < 0 or len(data) < size or sha256_bytes(data[:size]) != confirmed.get("sha256"):
        return False
    for line in data[size:].splitlines():
        try:
            if json.loads(line)["event"] not in BACKUP_EVENTS:
                return False
        except (ValueError, KeyError, TypeError):
            return False
    return True


def log_plan(archive: Archive, state: BackupLog, *, only_pending: bool) -> list[PlannedFile]:
    """Audit log month files. The newest one is not pending if it only grew by backup entries."""
    months = auditlog.month_files(archive.log_dir)
    files = []
    for number, path in enumerate(months):
        try:
            data = path.read_bytes()
        except OSError:
            continue
        rel = _rel(archive, path)
        sha = sha256_bytes(data)
        if only_pending:
            confirmed = state.confirmed.get(rel)
            if confirmed is not None and confirmed.get("sha256") == sha:
                continue
            # Older months must be complete on the kDrive (the chain continues
            # in the next file); only the newest may lag behind by backup entries.
            if confirmed is not None and number == len(months) - 1 and _only_backup_growth(data, confirmed):
                continue
        files.append(PlannedFile(rel, RULE_APPEND, "protokoll", sha))
    return files


# ------------------------------------------------------------------ syncing


@dataclass
class FileOutcome:
    """Result of backing up one file."""

    file: PlannedFile
    action: str | None = None  # ACTION_* when confirmed
    sha256: str | None = None
    size: int = 0
    remote_sha256: str | None = None
    replaced_sha256: str | None = None
    conflict: str | None = None  # German explanation
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.action is not None

    def log_item(self) -> dict[str, Any]:
        item: dict[str, Any] = {"path": self.file.path, "sha256": self.sha256, "size": self.size, "action": self.action}
        if self.replaced_sha256:
            item["replaced_sha256"] = self.replaced_sha256
        return item


def ots_is_upgrade(old: bytes, new: bytes) -> bool:
    """True if ``new`` is the same OTS proof as ``old`` with additional (e.g. Bitcoin) attestations.

    Same stamped digest, and every attestation of the old proof (with the
    message it attests) is still contained in the new one - so replacing the
    remote file loses no evidence.
    """
    from . import ots

    try:
        a, b = ots.deserialize(old), ots.deserialize(new)
    except Exception:
        return False
    if a.file_digest != b.file_digest:
        return False

    def keyset(dtf: Any) -> set[tuple[bytes, str, Any, Any]]:
        return {
            (msg, type(att).__name__, getattr(att, "uri", None), getattr(att, "height", None))
            for msg, att in dtf.timestamp.all_attestations()
        }

    old_keys, new_keys = keyset(a), keyset(b)
    return old_keys < new_keys


class _Syncer:
    """Uploads planned files for one run through the transport (which caches the remote folder listings)."""

    def __init__(self, archive: Archive, remote: KDriveFolder) -> None:
        self.archive = archive
        self.remote = remote

    def _confirm(self, rel: str, data: bytes, sha: str) -> None:
        # Upload confirmation: download again and compare the SHA-256 (the API returns no SHA-256).
        echoed = self.remote.read(rel, limit=len(data) + 1)
        if sha256_bytes(echoed) != sha:
            raise BackupError(
                f"Kontrolle nach dem Hochladen fehlgeschlagen: {rel} auf dem kDrive weicht von der lokalen Datei ab "
                "(wird nicht als gesichert gezählt; bitte «Backup-Vergleich» ausführen)."
            )

    def sync(self, pf: PlannedFile) -> FileOutcome:
        """Back up one file. Fatal problems (offline, token invalid, quota) raise; others become the outcome."""
        outcome = FileOutcome(pf)
        try:
            data = (self.archive.root / pf.path).read_bytes()
        except OSError as exc:
            outcome.error = f"Lokale Datei nicht lesbar: {exc}"
            return outcome
        sha = sha256_bytes(data)
        outcome.sha256, outcome.size = sha, len(data)
        if pf.from_log and sha != pf.sha256:
            outcome.error = (
                "Lokale Datei stimmt nicht mit dem Protokoll überein (verändert?); sie wird nicht gesichert. "
                "Bitte «Archiv prüfen» ausführen."
            )
            return outcome
        parent, _, name = pf.path.rpartition("/")
        try:
            return self._sync(pf, outcome, data, sha, parent, name)
        except (BackupUnreachableError, BackupAuthError):
            raise
        except BackupError as exc:
            if exc.code in FATAL_CODES:
                raise
            outcome.error = str(exc)
            return outcome

    def _sync(self, pf: PlannedFile, outcome: FileOutcome, data: bytes, sha: str, parent: str, name: str) -> FileOutcome:
        listing = self.remote.list_dir(parent)
        entry: RemoteItem | None = listing.get(name) if listing is not None else None
        if entry is None:
            try:
                # conflict=error: the server itself refuses to overwrite an existing name.
                self.remote.create(pf.path, data)
            except BackupError as exc:
                if exc.status != 409:
                    raise
                # The name exists although the listing did not show it (another
                # process, or a retried upload whose first answer was lost): compare it.
                entry = self.remote.stat(pf.path)
                if entry is None:
                    raise
            else:
                self._confirm(pf.path, data, sha)
                outcome.action = ACTION_UPLOADED
                return outcome
        if entry.is_dir:
            outcome.conflict = "Auf dem kDrive gibt es an dieser Stelle einen Ordner."
            return outcome
        # ETag first, then the content: a change in between makes the If-Match of a replacement fail (412).
        etag = self.remote.etag(pf.path) if pf.rule != RULE_IMMUTABLE else None
        remote = self.remote.read(pf.path)
        remote_sha = sha256_bytes(remote)
        outcome.remote_sha256 = remote_sha
        if len(remote) == len(data) and remote_sha == sha:
            outcome.action = ACTION_PRESENT
            return outcome
        if pf.rule == RULE_REPLACE:
            action, reason = ACTION_REPLACED, None
        elif pf.rule == RULE_APPEND:
            ok = len(data) > len(remote) and data.startswith(remote)
            if not ok and len(remote) > len(data):
                # Another process (e.g. the CLI next to the GUI) may have
                # appended and uploaded meanwhile: that is no conflict.
                try:
                    fresh = (self.archive.root / pf.path).read_bytes()
                except OSError:
                    fresh = b""
                if fresh.startswith(remote):
                    outcome.sha256, outcome.size, outcome.action = remote_sha, len(remote), ACTION_PRESENT
                    return outcome
            action, reason = ACTION_EXTENDED, None if ok else (
                "Die Datei auf dem kDrive ist kein früherer Stand der lokalen Datei (nur Anhängen ist erlaubt)."
            )
        elif pf.rule == RULE_OTS:
            ok = remote_sha in pf.previous_sha256 and ots_is_upgrade(remote, data)
            action, reason = ACTION_REPLACED, None if ok else (
                "Der OpenTimestamps-Nachweis auf dem kDrive ist kein früherer, protokollierter Stand des lokalen."
            )
        else:
            action, reason = None, "Die Datei auf dem kDrive unterscheidet sich vom Original (wird nie überschrieben)."
        if action is None or reason is not None:
            outcome.conflict = reason
            return outcome
        # Allowed growth/upgrade: new version of the file (kDrive keeps the previous one).
        self.remote.replace(pf.path, data, etag=etag)
        self._confirm(pf.path, data, sha)
        outcome.action = action
        outcome.replaced_sha256 = remote_sha
        return outcome


# --------------------------------------------------------------------- run


@dataclass
class BackupReport:
    """What one backup run did (German texts)."""

    not_configured: bool = False
    offline: bool = False
    busy: bool = False  # another run of this process was active
    up_to_date: bool = False  # nothing was pending, the server was not contacted
    outcomes: list[FileOutcome] = field(default_factory=list)
    confirmed_belege: list[str] = field(default_factory=list)
    stopped: str | None = None  # fatal problem that ended the run (connection, token)
    errors: list[str] = field(default_factory=list)
    pending_belege: int = 0  # after the run
    requests: int = 0

    @property
    def transferred(self) -> list[FileOutcome]:
        return [o for o in self.outcomes if o.action in (ACTION_UPLOADED, ACTION_EXTENDED, ACTION_REPLACED)]

    @property
    def conflicts(self) -> list[FileOutcome]:
        return [o for o in self.outcomes if o.conflict]

    @property
    def failed(self) -> list[FileOutcome]:
        return [o for o in self.outcomes if o.error]

    @property
    def ok(self) -> bool:
        return not (self.stopped or self.conflicts or self.failed or self.errors)

    def problem_text(self) -> str | None:
        """German description of what went wrong (None if nothing)."""
        parts = []
        if self.stopped:
            parts.append(self.stopped)
        if self.conflicts:
            parts.append(f"Konflikt bei {len(self.conflicts)} Datei(en): " + ", ".join(o.file.path for o in self.conflicts[:3]))
        if self.failed:
            parts.append(f"{len(self.failed)} Datei(en) nicht gesichert: " + "; ".join(
                f"{o.file.path}: {o.error}" for o in self.failed[:3]))  # fmt: skip
        parts.extend(self.errors)
        return " ".join(parts) if parts else None

    def summary(self) -> str:
        if self.not_configured:
            return "Backup nicht eingerichtet"
        if self.offline:
            return "Backup: Offline-Modus, nichts übertragen"
        if self.busy:
            return "Backup läuft bereits"
        if self.stopped:
            return f"Backup nicht möglich ({self.stopped})"
        parts = []
        if self.up_to_date:
            parts.append("Backup aktuell")
        else:
            parts.append(f"Backup: {len(self.transferred)} Datei(en) übertragen")
        if self.conflicts:
            parts.append(f"{len(self.conflicts)} Konflikt(e) – bitte prüfen")
        if self.failed:
            parts.append(f"{len(self.failed)} Datei(en) fehlgeschlagen")
        if self.pending_belege:
            parts.append(f"{self.pending_belege} Beleg(e) ausstehend")
        return " · ".join(parts)


def _run_lock(root: Path) -> threading.Lock:
    key = str(root).lower()
    with _RUN_LOCKS_GUARD:
        return _RUN_LOCKS.setdefault(key, threading.Lock())


class _Recorder:
    """Writes backup events, keeps the log-derived state current and avoids duplicate entries."""

    def __init__(self, archive: Archive, state: BackupLog) -> None:
        self.archive = archive
        self.state = state

    def _fresh(self) -> None:
        # Another process may have written meanwhile: then replay the log.
        head = self.archive.log_head()
        if (head.seq, head.entry_hash) != self.state.head:
            self.state = backup_log(self.archive)

    def _append(self, event: str, data: dict[str, Any]) -> None:
        entry = self.archive.append_event(event, data)
        self.state.apply(entry)

    def failure(self, target: str, error: str) -> None:
        with self.archive.locked():
            self._fresh()
            last = self.state.failures.get(target)
            if last is not None and last.get("error") == error:
                return  # unchanged situation: not logged again (no log spam while offline)
            self._append("backup_failed", {"target": target, "error": error[:1000]})

    def outcomes(self, outcomes: list[FileOutcome], beleg_id: str | None) -> None:
        with self.archive.locked():
            self._fresh()
            done = [o for o in outcomes if o.ok and self.state.confirmed.get(o.file.path, {}).get("sha256") != o.sha256]
            if done:
                items = [o.log_item() for o in done]
                if beleg_id is not None:
                    self._append("backup_confirmed", {"id": beleg_id, "files": items})
                else:
                    self._append("backup_files_confirmed", {"files": items})
            for o in outcomes:
                if o.conflict:
                    last = self.state.conflicts.get(o.file.path)
                    if last and last.get("local_sha256") == o.sha256 and last.get("remote_sha256") == o.remote_sha256:
                        continue
                    data = {"path": o.file.path, "local_sha256": o.sha256, "remote_sha256": o.remote_sha256}
                    if o.file.beleg_id:
                        data["id"] = o.file.beleg_id
                    self._append("backup_conflict", data)
            for o in outcomes:
                if o.error:
                    last = self.state.failures.get(o.file.path)
                    if last is None or last.get("error") != o.error:
                        self._append("backup_failed", {"target": o.file.path, "error": o.error[:1000]})


def _remote_archive_uuid(remote: KDriveFolder) -> str | None:
    """``archive_uuid`` of the ``config.json`` in the target folder (None if there is none)."""
    listing = remote.list_dir("") or {}
    entry = listing.get(config.CONFIG_FILENAME)
    if entry is None or entry.is_dir:
        return None
    raw = remote.read(config.CONFIG_FILENAME, limit=MAX_CONFIG_BYTES)
    try:
        return str(json.loads(raw.decode("utf-8")).get("archive_uuid"))
    except (ValueError, AttributeError, UnicodeDecodeError):
        return "unlesbar"


def _check_target(remote: KDriveFolder, archive: Archive, settings: BackupSettings) -> None:
    """Target folder exists (created if missing) and does not hold the backup of another archive."""
    remote.open()
    remote_uuid = _remote_archive_uuid(remote)
    local_uuid = config.load_config(archive.root).get("archive_uuid")
    if remote_uuid is not None and remote_uuid != local_uuid:
        raise BackupError(
            f"Im Zielordner {settings.space_label}/{settings.folder} liegt das Backup eines anderen Archivs "
            f"(archive_uuid {remote_uuid}). Bitte einen anderen Zielordner wählen; es wurde nichts übertragen."
        )


def run_backup(
    archive: Archive,
    *,
    client_factory: RemoteFactory = default_remote,
    store: CredentialStore | None = None,
    progress: Callable[[str], None] | None = None,
    belege: Collection[str] | None = None,
    wait_s: float = 0.0,
) -> BackupReport:
    """Upload everything pending (``belege`` limits the Belege; seals, certificates, config and log always).

    Never raises for network or server problems: they end up in the report
    (and, deduplicated, in the log as ``backup_failed``).
    """
    report = BackupReport()
    settings = BackupSettings.from_archive(archive)
    if not settings.configured:
        report.not_configured = True
        return report
    if config.network_disabled():
        report.offline = True
        return report
    lock = _run_lock(archive.root)
    acquired = lock.acquire(timeout=wait_s) if wait_s > 0 else lock.acquire(blocking=False)
    if not acquired:
        report.busy = True
        return report
    try:
        # 1.1.2: config.json can be edited by hand without a ``backup_configured``
        # entry. If its target differs from the last logged one, log the change
        # first, so the confirmations of the old target are not carried over.
        with archive.locked():
            logged = backup_log(archive).configured
            if logged is None or target_of(logged) != target_of(settings.log_data()):
                archive.append_event("backup_configured", settings.log_data())
        _run(archive, settings, report, client_factory, store, progress, belege)
    finally:
        lock.release()
    final = backup_log(archive)
    report.pending_belege = sum(1 for s in final.belege.values() if s.missing())
    return report


def _missing_token_text() -> str:
    return ("Das API-Token für das kDrive fehlt in der Windows-Anmeldeinformationsverwaltung. "
            "Bitte das Backup neu einrichten («Backup (kDrive)…» bzw. 'backup-einrichten').")  # fmt: skip


def _run(
    archive: Archive,
    settings: BackupSettings,
    report: BackupReport,
    client_factory: RemoteFactory,
    store: CredentialStore | None,
    progress: Callable[[str], None] | None,
    belege: Collection[str] | None,
) -> None:
    def say(text: str) -> None:
        if progress is not None:
            progress(text)

    entries = list(archive.log_entries())
    state = BackupLog.from_entries(entries)
    recorder = _Recorder(archive, state)
    beleg_work = {
        beleg_id: beleg_plan(archive, s, only_pending=True)
        for beleg_id, s in state.belege.items()
        if (belege is None or beleg_id in belege) and s.missing()
    }
    beleg_work = {k: v for k, v in beleg_work.items() if v}
    other = other_plan(archive, entries, state, only_pending=True)
    if not beleg_work and not other and not log_plan(archive, state, only_pending=True):
        report.up_to_date = True
        return

    try:
        token = stored_token(settings, store)
    except CredentialError as exc:
        report.stopped = str(exc)
        recorder.failure(TARGET_CREDENTIALS, report.stopped)
        return
    if not token:
        report.stopped = _missing_token_text()
        recorder.failure(TARGET_CREDENTIALS, report.stopped)
        return

    remote = client_factory(settings, token)
    syncer = _Syncer(archive, remote)
    try:
        say(f"Backup: Verbindung zu kDrive {settings.drive_id}")
        _check_target(remote, archive, settings)
        total = len(beleg_work)
        for number, (beleg_id, files) in enumerate(beleg_work.items(), start=1):
            say(f"Backup: Beleg {beleg_id} ({number} von {total})")
            _sync_group(syncer, recorder, report, files, beleg_id)
            if all(o.ok for o in report.outcomes if o.file.beleg_id == beleg_id):
                report.confirmed_belege.append(beleg_id)
        if other:
            say("Backup: Siegel, Zertifikate, Einstellungen")
            _sync_group(syncer, recorder, report, other, None)
        # The log last, so it contains the backup entries written above.
        logs = log_plan(archive, recorder.state, only_pending=True)
        if logs:
            say("Backup: Protokoll")
            _sync_group(syncer, recorder, report, logs, None)
    except BackupError as exc:  # unreachable, token invalid, foreign archive, drive/space not found, quota
        report.stopped = str(exc)
        recorder.failure(TARGET_CONNECTION, report.stopped)
    finally:
        report.requests = remote.requests
        remote.close()


def _sync_group(syncer: _Syncer, recorder: _Recorder, report: BackupReport, files: list[PlannedFile],
                beleg_id: str | None) -> None:  # fmt: skip
    outcomes: list[FileOutcome] = []
    try:
        for pf in files:
            outcomes.append(syncer.sync(pf))
    finally:
        # Also after a fatal error: what was confirmed so far is logged (partial progress counts).
        report.outcomes.extend(outcomes)
        recorder.outcomes(outcomes, beleg_id)


def backup_new_beleg(
    archive: Archive,
    result: IngestResult,
    *,
    client_factory: RemoteFactory = default_remote,
    store: CredentialStore | None = None,
    wait_s: float = 120.0,
) -> BackupReport | None:
    """Post-ingest step (after timestamps/OTS/OCR/seal): upload the new Beleg plus seals/log.

    Not configured or offline: nothing happens (no warning - the status
    "Backup ausstehend" is shown instead). Problems become a German warning on
    ``result``; the Beleg stays archived and is uploaded by the next run.
    """
    settings = BackupSettings.from_archive(archive)
    if not settings.configured or not settings.after_ingest or config.network_disabled():
        return None
    report = run_backup(archive, client_factory=client_factory, store=store, belege=[result.id], wait_s=wait_s)
    problem = report.problem_text()
    if problem:
        result.warnings.append(f"Backup: {problem} Der Beleg ist archiviert; das Backup wird später nachgeholt.")
    elif report.busy:
        result.warnings.append("Backup: ein anderer Backup-Vorgang läuft gerade; der Beleg wird beim nächsten Durchgang gesichert.")
    return report


# ----------------------------------------------------------- configuration


def configure(
    archive: Archive,
    *,
    drive_id: str,
    token: str | None,
    space: str | None = SPACE_PRIVATE,
    folder: str | None = None,
    store: CredentialStore | None = None,
) -> BackupSettings:
    """Save the backup settings: token -> Credential Manager, the rest -> ``config.json``, log ``backup_configured``.

    ``token`` None/empty keeps the stored token of this kDrive (it must exist).
    Leftovers of the 0.5.0 WebDAV set-up (``url``, ``username`` … in
    ``config.json`` and the app password in the Credential Manager) are removed.
    """
    store = store or default_store()
    old = BackupSettings.from_archive(archive)
    new = BackupSettings(
        drive_id=normalize_drive_id(drive_id),
        space=normalize_space(space),
        folder=normalize_folder(folder),
        timeout_s=old.timeout_s,
        retries=old.retries,
        requests_per_minute=old.requests_per_minute,
        after_ingest=old.after_ingest,
    )
    if token and token.strip():
        store.write(new.credential_target, TOKEN_USERNAME, validate_token(token))
    elif store.read(new.credential_target) is None:
        raise ValidationError("Bitte das API-Token eingeben (für dieses kDrive ist noch keines gespeichert).")
    with archive.locked():
        cfg = config.load_config(archive.root)
        settings = cfg.setdefault("settings", {})
        section = dict(settings.get("backup") or {}) if isinstance(settings.get("backup"), dict) else {}
        legacy = {key: section.pop(key) for key in _LEGACY_KEYS if key in section}
        section.update({"drive_id": new.drive_id, "space": new.space, "folder": new.folder})
        settings["backup"] = section
        config.write_config(archive.root, cfg)
        archive.append_event("backup_configured", new.log_data())  # never the token
    stale = []
    if old.configured and old.credential_target != new.credential_target:
        stale.append(old.credential_target)  # the old drive's token is no longer needed
    if legacy.get("url") and legacy.get("username"):
        host = re.sub(r"^[a-z]+://", "", str(legacy["url"]).lower()).split("/")[0].split(":")[0]
        stale.append(legacy_webdav_target(str(legacy["username"]), host))
    for target in stale:
        try:
            store.delete(target)
        except CredentialError:
            pass
    return new


def stored_token(settings: BackupSettings, store: CredentialStore | None = None) -> str | None:
    """The API token from the Credential Manager (None if missing)."""
    if not settings.configured:
        return None
    stored = (store or default_store()).read(settings.credential_target)
    return stored.password if stored else None


@dataclass
class ConnectionTest:
    """Result of "Verbindung testen"."""

    ok: bool = False
    steps: list[str] = field(default_factory=list)
    error: str | None = None
    test_file: str | None = None  # relative path of the uploaded test file

    def text(self) -> str:
        lines = [f"✓ {s}" for s in self.steps]
        if self.error:
            lines.append(f"✗ {self.error}")
        return "\n".join(lines)


def check_connection(
    settings: BackupSettings,
    token: str,
    *,
    client_factory: RemoteFactory = default_remote,
    archive_uuid: str | None = None,
    now: Callable[[], str] | None = None,
) -> ConnectionTest:
    """Open the drive, find the space, find/create the target folder, check it is ours, write+read a test file.

    The test file ``<folder>/_verbindungstest/verbindungstest-<Zeit>.txt`` is
    a **new** file for every test (create-only: the backup never overwrites
    or deletes anything), so these tiny files accumulate only when the user
    explicitly tests the connection.
    """
    result = ConnectionTest()
    if config.network_disabled():
        result.error = "Offline-Modus aktiv: keine Verbindung möglich."
        return result
    remote = client_factory(settings, token)
    try:
        info = remote.open()
        result.steps.append(f"Anmeldung mit dem API-Token erfolgreich (kDrive {settings.drive_id}).")
        result.steps.append(f"Bereich «{settings.space_label}» gefunden ({info.space_name}).")
        if info.created:
            result.steps.append(f"Zielordner {settings.folder} angelegt (neu: {', '.join(info.created)}).")
        else:
            result.steps.append(f"Zielordner {settings.folder} vorhanden.")
        remote_uuid = _remote_archive_uuid(remote)
        if remote_uuid is not None and archive_uuid:
            if remote_uuid != archive_uuid:
                raise BackupError(f"Im Zielordner {settings.folder} liegt das Backup eines anderen Archivs. "
                                  "Bitte einen anderen Ordner wählen.")  # fmt: skip
            result.steps.append("Der Zielordner enthält bereits das Backup dieses Archivs.")
        stamp = now() if now else time.strftime("%Y%m%d-%H%M%S")
        payload = f"Belegarchiv Verbindungstest {stamp}\n".encode()
        rel = ""
        for attempt in range(1, 6):
            rel = f"{TEST_FOLDER}/verbindungstest-{stamp}{'' if attempt == 1 else f'-{attempt}'}.txt"
            try:
                remote.create(rel, payload)  # never overwrites: a new name per test
                break
            except BackupError as exc:
                if exc.status != 409 or attempt == 5:
                    raise
        if remote.read(rel, limit=len(payload) + 1) != payload:
            raise BackupError("Die Testdatei auf dem kDrive stimmt nach dem Hochladen nicht überein.")
        entry = remote.stat(rel)
        if entry is None or (entry.size is not None and entry.size != len(payload)):
            raise BackupError("Die Testdatei ist auf dem kDrive nicht mit der richtigen Grösse sichtbar.")
        result.test_file = rel
        result.steps.append(f"Testdatei {rel} geschrieben, gelesen und geprüft ({len(payload)} Bytes).")
        result.ok = True
    except BelegarchivError as exc:
        result.error = str(exc)
    finally:
        remote.close()
    return result


# ----------------------------------------------------------------- status


@dataclass
class BackupStatus:
    """Local view of the backup (no network): what is pending, conflicts, last success/failure."""

    settings: BackupSettings
    pending_belege: list[str]
    pending_files: list[PlannedFile]
    conflicts: dict[str, dict[str, Any]]
    last_success: str | None
    failure: dict[str, Any] | None  # newest unresolved failure

    @property
    def configured(self) -> bool:
        return self.settings.configured

    @property
    def level(self) -> str:
        if self.conflicts:
            return LEVEL_CONFLICT
        return LEVEL_PENDING if (self.pending_belege or self.pending_files) else LEVEL_DONE

    def summary(self) -> str:
        """One German line for the status bar / CLI."""
        if not self.configured:
            return "Backup nicht eingerichtet"
        parts = []
        if self.conflicts:
            parts.append(f"{len(self.conflicts)} Konflikt(e) – bitte prüfen")
        if self.pending_belege:
            parts.append(f"{len(self.pending_belege)} Beleg(e) ausstehend")
        elif self.pending_files:
            parts.append(f"{len(self.pending_files)} Datei(en) ausstehend")
        if not parts:
            parts.append("aktuell")
        if self.failure is not None:
            parts.append("letzter Versuch fehlgeschlagen")
        return "Backup: " + " · ".join(parts)


def backup_status(archive: Archive) -> BackupStatus:
    entries = list(archive.log_entries())
    state = BackupLog.from_entries(entries)
    settings = BackupSettings.from_archive(archive)
    pending_belege = [beleg_id for beleg_id, s in state.belege.items() if s.missing()]
    files = other_plan(archive, entries, state, only_pending=True) + log_plan(archive, state, only_pending=True)
    failure = max(state.failures.values(), key=lambda f: f["ts_utc"], default=None)
    return BackupStatus(settings, pending_belege, files, dict(state.conflicts), state.last_success, failure)


# --------------------------------------------------------- remote comparison


@dataclass
class CompareLine:
    path: str
    state: str  # identisch / gleiche Grösse / fehlt auf kDrive / auf kDrive gelöscht / abweichend / älterer Stand / nur auf kDrive
    detail: str = ""


@dataclass
class CompareReport:
    lines: list[CompareLine] = field(default_factory=list)
    hashed: bool = False

    def count(self, state: str) -> int:
        return sum(1 for line in self.lines if line.state == state)

    def damaged(self) -> list[CompareLine]:
        """Lines that mean lost or changed evidence (Fehler in the verification, exit code 3 of backup-vergleich).

        A changed copy, a confirmed file missing on the kDrive, and (1.1.1) an
        evidence file that exists only on the kDrive: the backup uploads only
        files named in the local log, so such a file means the local log no
        longer names it - it was truncated or rewritten after the backup.
        """
        return [line for line in self.lines if line.state in (COMPARE_DIFFERENT, COMPARE_LOST)
                or (line.state == COMPARE_ONLY_REMOTE and remote_only_evidence(line.path) is not None)]  # fmt: skip


COMPARE_IDENTICAL = "identisch"
COMPARE_SAME_SIZE = "gleiche Grösse"
COMPARE_MISSING = "fehlt auf kDrive"
# A file the log records as confirmed on the kDrive but that is no longer
# there (deleted on the kDrive or in the synced kDrive folder). The backup
# never re-uploads a confirmed file by itself, so this needs the user.
COMPARE_LOST = "auf kDrive gelöscht"
COMPARE_DIFFERENT = "abweichend"
COMPARE_OLDER = "älterer Stand"
COMPARE_ONLY_REMOTE = "nur auf kDrive"

# 1.1.1: the folders whose remote content is walked completely by the
# comparison (not only the folders that hold a local file): a seal, log month,
# re-seal, Prüfbericht or Beleg file that is only on the kDrive must be found
# even when no local file of the same folder is left.
EVIDENCE_TREES = ("archiv", "log", "pruefberichte")
_REMOTE_ONLY_KINDS = (
    (re.compile(r"^log/\d{4}-\d{2}\.jsonl$"), "log"),
    (re.compile(r"^log/seals/\d{4}-\d{2}-\d{2}_seq\d+\.json(\.[a-z0-9_-]+\.tsr)?$"), "seal"),
    (re.compile(r"^log/reseals/\d{4}-\d{2}-\d{2}_reseal(-\d+)?\.json(\.[a-z0-9_-]+\.tsr)?$"), "reseal"),
    (re.compile(r"^pruefberichte/\d{4}/\d{4}-\d{2}-\d{2}_\d{6}_pruefbericht(-\d+)?\.(txt|json)$"), "report"),
    (re.compile(r"^archiv/\d{4}/\d{2}/([^/]+)/(manifest\.json(\.ots|\.[a-z0-9_-]+\.tsr)?|\1\.[A-Za-z0-9]+)$"), "beleg"),
)


def remote_only_evidence(path: str) -> str | None:
    """Kind of evidence file (log / seal / reseal / report / beleg) by its path, None for anything else."""
    for pattern, kind in _REMOTE_ONLY_KINDS:
        if pattern.match(path):
            return kind
    return None


def compare_remote(
    archive: Archive,
    *,
    hashes: bool = False,
    client_factory: RemoteFactory = default_remote,
    store: CredentialStore | None = None,
    progress: Callable[[str], None] | None = None,
    file_progress: Callable[[int, int], None] | None = None,
) -> CompareReport:
    """List local vs. remote (read-only: nothing is uploaded, created or logged).

    Without ``hashes`` files are compared by size; with ``hashes`` every file
    that exists on both sides is downloaded and its SHA-256 compared.
    ``file_progress(number, total)`` is called before each file (the full
    verification uses it for its progress bar and to cancel by raising).
    """
    settings = BackupSettings.from_archive(archive)
    if not settings.configured:
        raise ValidationError("Das Backup ist nicht eingerichtet ('backup-einrichten').")
    if config.network_disabled():
        raise BackupError("Offline-Modus aktiv: kein Vergleich möglich.")
    token = stored_token(settings, store)
    if not token:
        raise ValidationError("Das API-Token fehlt in der Windows-Anmeldeinformationsverwaltung ('backup-einrichten').")
    entries = list(archive.log_entries())
    state = BackupLog.from_entries(entries)
    files: list[PlannedFile] = []
    for s in state.belege.values():
        files += beleg_plan(archive, s, only_pending=False)
    files += other_plan(archive, entries, state, only_pending=False) + log_plan(archive, state, only_pending=False)
    report = CompareReport(hashed=hashes)
    remote = client_factory(settings, token)
    remote.read_only = True  # a comparison never creates folders or uploads
    seen_dirs: dict[str, set[str]] = {}
    try:
        for number, pf in enumerate(files, start=1):
            if file_progress is not None:
                file_progress(number, len(files))
            if progress and number % 20 == 1:
                progress(f"Vergleich: {number} von {len(files)}")
            parent, _, name = pf.path.rpartition("/")
            listing = remote.list_dir(parent)  # never creates anything (cached per folder)
            seen_dirs.setdefault(parent, set()).add(name)
            entry = (listing or {}).get(name)
            local = archive.root / pf.path
            size = local.stat().st_size if local.is_file() else -1
            if entry is None:
                confirmed = state.confirmed.get(pf.path)
                if confirmed is not None:
                    report.lines.append(CompareLine(pf.path, COMPARE_LOST, f"am {confirmed['ts_utc']} als gesichert "
                                                    "bestätigt; im kDrive-Papierkorb bzw. in den Dateiversionen "
                                                    "suchen (wird nicht automatisch neu hochgeladen)"))  # fmt: skip
                else:
                    report.lines.append(CompareLine(pf.path, COMPARE_MISSING))
                continue
            if not hashes:
                same = entry.size == size
                report.lines.append(CompareLine(pf.path, COMPARE_SAME_SIZE if same else COMPARE_DIFFERENT,
                                                "" if same else f"lokal {size} Bytes, kDrive {entry.size} Bytes"))  # fmt: skip
                continue
            data_remote = remote.read(pf.path)
            data = local.read_bytes() if size >= 0 else b""
            if sha256_bytes(data_remote) == sha256_bytes(data):
                report.lines.append(CompareLine(pf.path, COMPARE_IDENTICAL))
            elif pf.rule in (RULE_APPEND, RULE_OTS) and (data.startswith(data_remote)
                                                          or sha256_bytes(data_remote) in pf.previous_sha256):  # fmt: skip
                report.lines.append(CompareLine(pf.path, COMPARE_OLDER, "wird beim nächsten Backup ergänzt"))
            else:
                report.lines.append(CompareLine(pf.path, COMPARE_DIFFERENT,
                                                f"kDrive SHA-256 {sha256_bytes(data_remote)[:16]}…"))  # fmt: skip
        planned = {pf.path for pf in files}
        only_remote: set[str] = set()
        for parent, names in sorted(seen_dirs.items()):
            for name, entry in sorted((remote.list_dir(parent) or {}).items()):
                if name not in names and not entry.is_dir:
                    only_remote.add(f"{parent}/{name}" if parent else name)
        # 1.1.1: walk the evidence folders completely (archiv/YYYY/MM/<ID>,
        # log, log/seals, log/reseals, pruefberichte/YYYY): a seal deleted
        # locally together with its log entry leaves no local file in its
        # folder that would make the comparison look there.
        pending = list(EVIDENCE_TREES)
        while pending:
            folder = pending.pop()
            for name, entry in sorted((remote.list_dir(folder) or {}).items()):
                path = f"{folder}/{name}"
                if entry.is_dir:
                    pending.append(path)
                elif path not in planned:
                    only_remote.add(path)
        for path in sorted(only_remote):
            kind = remote_only_evidence(path)
            report.lines.append(CompareLine(path, COMPARE_ONLY_REMOTE, "" if kind is None else
                                            "Beweisdatei, die das lokale Protokoll nicht mehr nennt"))  # fmt: skip
    finally:
        remote.close()
    return report


# ------------------------------------------------------- paper disposal


@dataclass
class DisposalStatus:
    """May the paper original of this Beleg be discarded?"""

    id: str
    level: str  # DISPOSAL_ALLOWED / DISPOSAL_KEEP / DISPOSAL_DIGITAL
    reasons: list[str] = field(default_factory=list)  # German, why not (yet)

    @property
    def allowed(self) -> bool:
        return self.level == DISPOSAL_ALLOWED

    def summary(self) -> str:
        if self.level == DISPOSAL_DIGITAL:
            return "digitales Original – kein Papierbeleg"
        if self.allowed:
            return ("darf entsorgt werden (Scan bestätigt, Zeitstempel vollständig, "
                    "Original, Manifest und Zeitstempel auf kDrive gesichert)")  # fmt: skip
        return "noch nicht entsorgen: " + "; ".join(self.reasons)


def disposal_from_state(
    beleg_id: str,
    source: str | None,
    *,
    paper_confirmed: bool,
    stamp: StampStatus | None,
    backup: BelegBackupState | None,
    configured: bool,
) -> DisposalStatus:
    """The disposal rule (docs/Benutzerhandbuch.md "Papier entsorgen – wann ist es erlaubt?")."""
    if source not in PAPER_SOURCES:
        return DisposalStatus(beleg_id, DISPOSAL_DIGITAL)
    reasons = []
    if not paper_confirmed:
        reasons.append("Scan/Foto ist noch nicht als vollständig und lesbar bestätigt")
    required = stamp.required if stamp else 2
    count = stamp.count if stamp else 0
    if count < required:
        reasons.append(f"Zeitstempel noch nicht vollständig ({count} von {required})")
    if not configured:
        reasons.append("Backup auf kDrive ist nicht eingerichtet")
    elif backup is None:
        reasons.append("Backup auf kDrive noch nicht bestätigt")
    else:
        missing = []
        if backup.original_sha256 not in backup.confirmed:
            missing.append("Original")
        if backup.manifest_sha256 not in backup.confirmed:
            missing.append("Manifest")
        confirmed_tokens = backup.confirmed_tokens()
        if len(confirmed_tokens) < required:
            missing.append(f"Zeitstempel ({len(confirmed_tokens)} von {required} gesichert)")
        if missing:
            reasons.append("Backup auf kDrive noch nicht bestätigt für: " + ", ".join(missing))
    return DisposalStatus(beleg_id, DISPOSAL_KEEP if reasons else DISPOSAL_ALLOWED, reasons)


def disposal_states(
    entries: Iterable[dict[str, Any]], *, required: int, sources: Mapping[str, str], configured: bool
) -> dict[str, DisposalStatus]:
    """Disposal status of every Beleg in ``sources`` (id -> current source) from one pass over the log."""
    entries = list(entries)
    stamps = statuses_from_entries(entries, required)
    state = BackupLog.from_entries(entries)
    confirmed = paper_scan_confirmations(entries)
    return {
        beleg_id: disposal_from_state(
            beleg_id, source, paper_confirmed=beleg_id in confirmed, stamp=stamps.get(beleg_id),
            backup=state.belege.get(beleg_id), configured=configured,
        )  # fmt: skip
        for beleg_id, source in sources.items()
    }


def disposal_status(archive: Archive, beleg_id: str) -> DisposalStatus:
    """``Papieroriginal darf entsorgt werden?`` for one Beleg, with the reasons if not."""
    ids.parse_id(beleg_id)
    view = archive.get(beleg_id)  # current source (correctable); NotFoundError if unknown
    required = TimestampSettings.from_archive(archive).required_tokens
    configured = BackupSettings.from_archive(archive).configured
    result = disposal_states(archive.log_entries(), required=required, sources={beleg_id: view.source},
                             configured=configured)  # fmt: skip
    if beleg_id not in result:
        raise NotFoundError(f"Beleg {beleg_id} ist nicht im Archiv.")
    return result[beleg_id]


def beleg_backup_state(archive: Archive, beleg_id: str) -> BelegBackupState:
    state = backup_log(archive).belege.get(beleg_id)
    if state is None:
        raise NotFoundError(f"Beleg {beleg_id} ist nicht im Archiv.")
    return state
