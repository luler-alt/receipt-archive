"""Inventory of the evidence files of an archive (what must stay unchanged, and how).

Shared by the full verification (``verification.py``), the yearly re-seal
(``reseal.py``) and the audit export (``export.py``), so all three agree on
what counts as evidence (GeBüV Art. 3 integrity, Art. 8 log, Art. 9 time
of storage, Art. 10 checks):

=====================================  ==============  =================================================
file                                   kind            expected content
=====================================  ==============  =================================================
``archiv/…/<ID>/<ID>.<ext>``           original        SHA-256 from ``beleg_archived``
``archiv/…/<ID>/manifest.json``        manifest        ``manifest_sha256`` from ``beleg_archived``
``archiv/…/manifest.json.<tsa>.tsr``   token           ``tsr_sha256`` from ``timestamp_obtained``
``archiv/…/manifest.json.ots``         ots             newest ``ots_sha256`` (earlier logged versions
                                                       are legitimate predecessors: pending -> Bitcoin)
``log/YYYY-MM.jsonl``                  log             append-only (hash chain, seals)
``log/seals/*.json`` (+ ``.tsr``)      seal(_token)    logged in ``log_sealed`` (tokens with SHA-256)
``log/reseals/*.json`` (+ ``.tsr``)    reseal(_token)  logged in ``archive_resealed`` (with SHA-256)
``tsa-certs/<tsa>/*.pem``              certificate     append-only (certificates are only added)
``pruefberichte/YYYY/*.txt|.json``     report          SHA-256 from ``archive_verified``
=====================================  ==============  =================================================

Not evidence: ``config.json`` (settings), ``index.sqlite`` (cache),
``abgeleitet/`` (derived text, §15.2), ``staging/``, ``archive.lock``.
Only *logged* seal/re-seal/report files are listed; a file the log does not
mention proves nothing (crash leftover) and is reported by the verification.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import auditlog
from .hashing import sha256_bytes
from .manifest import MANIFEST_FILENAME
from .timestamps import TARGET_MANIFEST

if TYPE_CHECKING:
    from .archive import Archive

KIND_ORIGINAL = "original"
KIND_MANIFEST = "manifest"
KIND_TOKEN = "token"
KIND_OTS = "ots"
KIND_LOG = "log"
KIND_SEAL = "seal"
KIND_SEAL_TOKEN = "seal_token"
KIND_RESEAL = "reseal"
KIND_RESEAL_TOKEN = "reseal_token"
KIND_CERTIFICATE = "certificate"
KIND_REPORT = "report"

APPEND_ONLY_KINDS = frozenset({KIND_LOG, KIND_CERTIFICATE})
REPORTS_DIRNAME = "pruefberichte"
RESEALS_DIRNAME = "reseals"


@dataclass(frozen=True)
class EvidenceFile:
    """One evidence file; ``sha256`` = hash the log expects (None: no logged hash, e.g. append-only files)."""

    path: str  # relative to the archive root, POSIX separators
    kind: str
    sha256: str | None = None
    beleg_id: str | None = None
    previous_sha256: tuple[str, ...] = ()  # OTS: earlier logged versions

    @property
    def append_only(self) -> bool:
        return self.kind in APPEND_ONLY_KINDS


@dataclass
class BelegRecord:
    """What the log says about one Beleg's files."""

    id: str
    seq: int
    sha256: str
    manifest_sha256: str
    supersedes: str | None = None
    tokens: dict[str, dict[str, Any]] = field(default_factory=dict)  # tsa -> timestamp_obtained data
    ots_hashes: list[str] = field(default_factory=list)  # every logged version, newest last
    ots_heights: list[int] = field(default_factory=list)
    text_sha256: str | None = None  # newest ocr_completed (derived data)


@dataclass
class LogFacts:
    """Everything the inventory needs from one pass over the log."""

    belege: dict[str, BelegRecord] = field(default_factory=dict)
    failed_ids: set[str] = field(default_factory=set)
    seals: list[dict[str, Any]] = field(default_factory=list)  # log_sealed entries
    reseals: list[dict[str, Any]] = field(default_factory=list)  # archive_resealed entries
    reports: list[dict[str, Any]] = field(default_factory=list)  # archive_verified entries

    @classmethod
    def from_entries(cls, entries: Iterable[dict[str, Any]]) -> LogFacts:
        facts = cls()
        for entry in entries:
            event, data = entry["event"], entry["data"]
            if event == "beleg_archived":
                facts.belege[data["id"]] = BelegRecord(data["id"], entry["seq"], data["sha256"], data["manifest_sha256"],
                                                       data.get("supersedes"))  # fmt: skip
            elif event == "ingest_failed":
                facts.failed_ids.add(data["id"])
            elif event == "timestamp_obtained" and data.get("target") == TARGET_MANIFEST:
                record = facts.belege.get(data["id"])
                if record is not None:
                    record.tokens.setdefault(data["tsa"], {**data, "seq": entry["seq"]})
            elif event in ("ots_stamped", "ots_upgraded") and data.get("target") == TARGET_MANIFEST:
                record = facts.belege.get(data["id"])
                if record is not None:
                    record.ots_hashes.append(data["ots_sha256"])
                    if event == "ots_upgraded":
                        record.ots_heights = list(data.get("bitcoin_heights", []))
            elif event == "ocr_completed":
                record = facts.belege.get(data["id"])
                if record is not None:
                    record.text_sha256 = data["text_sha256"]
            elif event == "log_sealed":
                facts.seals.append(entry)
            elif event == "archive_resealed":
                facts.reseals.append(entry)
            elif event == "archive_verified":
                facts.reports.append(entry)
        return facts


def rel(archive: Archive, path: Path) -> str:
    return path.relative_to(archive.root).as_posix()


def stored_filename(archive: Archive, record: BelegRecord) -> str | None:
    """Name of the original: from the manifest if it matches the log, else by the name pattern ``<ID>.*``."""
    folder = archive.beleg_dir(record.id)
    try:
        raw = (folder / MANIFEST_FILENAME).read_bytes()
        if sha256_bytes(raw) == record.manifest_sha256:
            return str(json.loads(raw.decode("utf-8"))["stored_filename"])
    except (OSError, ValueError, KeyError):
        pass
    candidates = sorted(p.name for p in folder.glob(f"{record.id}.*")) if folder.is_dir() else []
    return candidates[0] if candidates else None


def beleg_files(archive: Archive, record: BelegRecord) -> list[EvidenceFile]:
    """Original, manifest, logged tokens and the current OTS proof of one Beleg."""
    folder = rel(archive, archive.beleg_dir(record.id))
    name = stored_filename(archive, record) or f"{record.id}.unbekannt"
    files = [
        EvidenceFile(f"{folder}/{name}", KIND_ORIGINAL, record.sha256, record.id),
        EvidenceFile(f"{folder}/{MANIFEST_FILENAME}", KIND_MANIFEST, record.manifest_sha256, record.id),
    ]
    for tsa, info in sorted(record.tokens.items()):
        files.append(EvidenceFile(f"{folder}/{MANIFEST_FILENAME}.{tsa}.tsr", KIND_TOKEN, info["tsr_sha256"], record.id))
    if record.ots_hashes:
        files.append(EvidenceFile(f"{folder}/{MANIFEST_FILENAME}.ots", KIND_OTS, record.ots_hashes[-1], record.id,
                                  tuple(record.ots_hashes[:-1])))  # fmt: skip
    return files


def log_files(archive: Archive) -> list[EvidenceFile]:
    return [EvidenceFile(rel(archive, p), KIND_LOG) for p in auditlog.month_files(archive.log_dir)]


def seal_files(facts: LogFacts) -> list[EvidenceFile]:
    files: list[EvidenceFile] = []
    for entry in facts.seals:
        seal = entry["data"]["seal_file"]
        files.append(EvidenceFile(seal, KIND_SEAL))
        for token in entry["data"].get("tsas", []):
            files.append(EvidenceFile(f"{seal}.{token['tsa']}.tsr", KIND_SEAL_TOKEN, token["tsr_sha256"]))
    return files


def reseal_files(facts: LogFacts) -> list[EvidenceFile]:
    files: list[EvidenceFile] = []
    for entry in facts.reseals:
        data = entry["data"]
        files.append(EvidenceFile(data["file"], KIND_RESEAL, data.get("file_sha256")))
        for token in data.get("tsas", []):
            files.append(EvidenceFile(f"{data['file']}.{token['tsa']}.tsr", KIND_RESEAL_TOKEN, token["tsr_sha256"]))
    return files


def report_files(facts: LogFacts) -> list[EvidenceFile]:
    return [
        EvidenceFile(item["path"], KIND_REPORT, item["sha256"])
        for entry in facts.reports
        for item in entry["data"].get("report_files", [])
    ]


def certificate_files(archive: Archive) -> list[EvidenceFile]:
    if not archive.tsa_dir.is_dir():
        return []
    return [EvidenceFile(rel(archive, p), KIND_CERTIFICATE) for p in sorted(archive.tsa_dir.glob("*/*.pem"))]


def inventory(archive: Archive, facts: LogFacts) -> list[EvidenceFile]:
    """Every evidence file the log knows about (Belege first, then log, seals, re-seals, certificates, reports)."""
    files: list[EvidenceFile] = []
    for record in facts.belege.values():
        files += beleg_files(archive, record)
    files += log_files(archive) + seal_files(facts) + reseal_files(facts) + certificate_files(archive)
    files += report_files(facts)
    return files
