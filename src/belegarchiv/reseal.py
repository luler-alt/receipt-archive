"""Yearly re-seal: renew the timestamp evidence before certificates or algorithms weaken.

Why (long-term validity, 10 years, Art. 958f OR; GeBüV Art. 9): an RFC 3161
token is only as strong as the TSA's signature algorithm, key and certificate
chain. Within ten years a certificate expires (the pinned roots in 2038-2041,
signer certificates earlier) and an algorithm may weaken. The idea of
RFC 4998 (Evidence Record Syntax, "archive timestamps") is to **renew the
evidence while it is still verifiable**: a new timestamp, with then-current
algorithms, over the hashes of all existing evidence - including the old
tokens. Whoever later doubts an old token can show that the token (and the
file it covers) already existed when the newer, still strong re-seal was made.
This module implements that idea in a simple, auditable form (not the ASN.1
ERS format):

``log/reseals/YYYY-MM-DD_reseal.json`` (canonical JSON, read-only)::

    {"schema": "belegarchiv.reseal/1", "archive_uuid": ..., "created_at_utc": ...,
     "reason": ..., "log_head": {"seq": N, "entry_hash": ...}, "hash_algorithm": "sha256",
     "count": n, "root_hash": <hex>, "entries": [{"path", "sha256", "size"}, ...]}

``entries`` lists every evidence file (``evidence.inventory``: originals,
manifests, all ``.tsr``/``.ots``, log months, seals, previous re-seals,
``tsa-certs``, Prüfberichte) sorted by path. ``root_hash`` = SHA-256 of the
UTF-8 text with one line ``<sha256> <size> <path>\\n`` per entry (a plain
list hash, reproducible with any tool). The document is timestamped by the
same TSAs as the Belege (``<name>.json.<tsa>.tsr``), and logged as
``archive_resealed`` {file, file_sha256, entries, root_hash, reason,
log_seq, tsas}. A re-seal is only created when every file still matches the
log (a tampered file must never receive a trusted time).

Triggers (``reseal_due``): once per calendar year (the first maintenance run
in a new year), when a TSA certificate (pinned root, intermediate or signer
seen in the tokens) expires within ``expiry_window_days`` (730) - once per
certificate -, or on demand (CLI ``reseal --force``). Offline: nothing
happens; after a failed attempt the next one waits ``retry_after_failure_s``.

Verification (``verify_reseals``): document unchanged (logged SHA-256,
canonical form, root hash), tokens valid (pinned anchors, at genTime), the
log head it names still in the chain, and every listed file still present
with the listed content - append-only files (log months, certificates) by
their prefix, an OTS proof also in a later logged (upgraded) version.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cryptography import x509

from . import auditlog, config, evidence
from .errors import ArchiveStateError, IntegrityError
from .fsutil import make_read_only, write_once
from .hashing import canonical_json, sha256_bytes
from .timestamps import (
    CHAIN_PEM,
    SIGNERS_PEM,
    TARGET_RESEAL,
    ObtainedToken,
    Stamper,
    TimestampSettings,
    anchors_for,
    parse_utc,
    token_path,
    verify_token_file,
)
from .timeutil import format_utc
from .tsa import load_pem_certs
from .tsa_roots import fingerprint

if TYPE_CHECKING:
    from .archive import Archive

RESEAL_SCHEMA = "belegarchiv.reseal/1"
RESEAL_NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_reseal(-\d+)?\.json$")
REASON_YEARLY = "jährliche Erneuerung"
REASON_MANUAL = "manuell (--force)"

# (relative path) -> (sha256, size) of the whole file, or None if missing; cached by the caller.
Hasher = Callable[[str], "tuple[str, int] | None"]
# (relative path, size) -> sha256 of the first ``size`` bytes, or None if the file is shorter/missing.
PrefixHasher = Callable[[str, int], "str | None"]


def reseals_dir(archive: Archive) -> Path:
    return archive.log_dir / evidence.RESEALS_DIRNAME


def list_text(entries: Iterable[dict[str, Any]]) -> bytes:
    """The hashed list: one line ``<sha256> <size> <path>`` per entry (UTF-8, LF)."""
    return "".join(f"{e['sha256']} {e['size']} {e['path']}\n" for e in entries).encode("utf-8")


def root_hash(entries: Iterable[dict[str, Any]]) -> str:
    return sha256_bytes(list_text(entries))


# ------------------------------------------------------------------ building


def _head_of(log_bytes: list[bytes]) -> auditlog.LogHead:
    for data in reversed(log_bytes):
        lines = data.split(b"\n")[:-1]
        if lines:
            entry = json.loads(lines[-1])
            return auditlog.LogHead(entry["seq"], entry["entry_hash"])
    return auditlog.EMPTY_HEAD


def build_entries(archive: Archive) -> tuple[list[dict[str, Any]], auditlog.LogHead]:
    """Hash every evidence file; raise ``IntegrityError`` if one is missing or differs from the log.

    Runs without the archive lock (hashing all originals can take a while);
    the log months are read last and the log head is taken from exactly the
    bytes that were hashed, so the document is self-consistent.
    """
    facts = evidence.LogFacts.from_entries(archive.log_entries())
    files = [f for f in evidence.inventory(archive, facts) if f.kind != evidence.KIND_LOG]
    problems: list[str] = []
    result: list[dict[str, Any]] = []
    for item in files:
        try:
            data = (archive.root / item.path).read_bytes()
        except OSError:
            problems.append(f"{item.path} fehlt")
            continue
        sha = sha256_bytes(data)
        if item.sha256 is not None and sha != item.sha256:
            problems.append(f"{item.path} stimmt nicht mit dem Protokoll überein")
            continue
        result.append({"path": item.path, "sha256": sha, "size": len(data)})
    if problems:
        raise IntegrityError(
            "Re-Siegel nicht erstellt: " + "; ".join(problems[:5]) + (" …" if len(problems) > 5 else "")
            + ". Ein veränderter Beweis darf keinen neuen Zeitstempel erhalten - bitte «Archiv prüfen»."
        )  # fmt: skip
    log_bytes = []
    for path in auditlog.month_files(archive.log_dir):
        data = path.read_bytes()
        log_bytes.append(data)
        result.append({"path": evidence.rel(archive, path), "sha256": sha256_bytes(data), "size": len(data)})
    result.sort(key=lambda e: e["path"])
    return result, _head_of(log_bytes)


@dataclass
class ResealResult:
    """Outcome of one re-seal attempt. ``tokens`` empty = failed (nothing logged)."""

    path: Path
    reason: str
    entries: int = 0
    root_hash: str = ""
    tokens: list[ObtainedToken] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    log_seq: int | None = None

    @property
    def ok(self) -> bool:
        return bool(self.tokens)

    def summary(self) -> str:
        if self.ok:
            return (f"Re-Siegel {self.path.name}: {self.entries} Dateien, Zeitstempel von "
                    f"{', '.join(t.tsa for t in self.tokens)}")  # fmt: skip
        return f"Re-Siegel fehlgeschlagen: {'; '.join(self.errors) or 'keine Zeitstempelstelle erreichbar'}"


def _new_path(archive: Archive, created: datetime) -> Path:
    folder = reseals_dir(archive)
    base = f"{created.astimezone(UTC):%Y-%m-%d}_reseal"
    candidate = folder / f"{base}.json"
    number = 2
    while candidate.exists():
        candidate = folder / f"{base}-{number}.json"
        number += 1
    return candidate


def reseal(archive: Archive, *, stamper: Stamper | None = None, reason: str = REASON_MANUAL) -> ResealResult:
    """Create, timestamp and log a re-seal document now (CLI ``reseal --force``)."""
    stamper = stamper or Stamper(archive)
    entries, head = build_entries(archive)
    if head.seq == 0:
        raise ArchiveStateError("Das Protokoll ist leer; es gibt nichts zu versiegeln.")
    try:
        archive_uuid = config.load_config(archive.root).get("archive_uuid")
    except (OSError, ValueError):
        archive_uuid = None
    total = root_hash(entries)
    created = archive.now()
    doc = canonical_json({
        "schema": RESEAL_SCHEMA,
        "archive_uuid": archive_uuid,
        "created_at_utc": format_utc(created),
        "reason": reason,
        "log_head": {"seq": head.seq, "entry_hash": head.entry_hash},
        "hash_algorithm": "sha256",
        "count": len(entries),
        "root_hash": total,
        "entries": entries,
    })  # fmt: skip
    with archive.locked():
        reseals_dir(archive).mkdir(parents=True, exist_ok=True)
        path = _new_path(archive, created)
        write_once(path, doc, read_only=False)  # read-only only once a TSA confirmed it
    result = ResealResult(path, reason, len(entries), total)

    outcome = stamper.stamp_data(TARGET_RESEAL, path.name, path, doc)  # network, outside the lock
    result.tokens, result.errors = outcome.obtained, outcome.errors
    with archive.locked():
        if not result.tokens:
            # Without a timestamp the document proves nothing: remove it again.
            path.unlink(missing_ok=True)
            return result
        make_read_only(path)
        entry = archive.append_event(
            "archive_resealed",
            {
                "file": evidence.rel(archive, path),
                "file_sha256": sha256_bytes(doc),
                "entries": len(entries),
                "root_hash": total,
                "reason": reason,
                "log_seq": head.seq,
                "tsas": [t.log_data() for t in result.tokens],
            },
        )
        result.log_seq = entry["seq"]
    return result


# -------------------------------------------------------------------- policy


@dataclass(frozen=True)
class ExpiringCertificate:
    tsa: str
    subject: str
    not_after: datetime

    def text(self) -> str:
        return f"Zertifikat «{self.subject}» ({self.tsa}) läuft am {self.not_after:%d.%m.%Y} ab"


def _cn(cert: x509.Certificate) -> str:
    names = cert.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
    return str(names[0].value) if names else cert.subject.rfc4514_string()


def tsa_certificates(archive: Archive) -> list[tuple[str, x509.Certificate]]:
    """Trust anchors, intermediates and signer certificates of every TSA that is configured or has tokens."""
    keys = {t.key for t in TimestampSettings.from_archive(archive).tsas}
    if archive.tsa_dir.is_dir():
        keys |= {p.name for p in archive.tsa_dir.iterdir() if p.is_dir()}
    result: list[tuple[str, x509.Certificate]] = []
    for key in sorted(keys):
        certs = list(anchors_for(archive, key))
        for name in (CHAIN_PEM, SIGNERS_PEM):
            try:
                certs += load_pem_certs((archive.tsa_dir / key / name).read_bytes())
            except (OSError, ValueError):
                pass
        result += [(key, c) for c in certs]
    return result


def expiring_certificates(archive: Archive, now: datetime, window_days: int) -> list[ExpiringCertificate]:
    """Certificates whose validity ends within ``window_days`` (or already ended), soonest first."""
    limit = now + timedelta(days=window_days)
    found = {}
    for key, cert in tsa_certificates(archive):
        not_after = cert.not_valid_after_utc
        if not_after <= limit:
            found[(key, fingerprint(cert))] = ExpiringCertificate(key, _cn(cert), not_after)
    return sorted(found.values(), key=lambda c: c.not_after)


@dataclass(frozen=True)
class ResealSettings:
    enabled: bool
    expiry_window_days: int
    retry_after_failure_s: float

    @classmethod
    def from_archive(cls, archive: Archive) -> ResealSettings:
        raw = config.section(archive.settings(), "reseal")
        return cls(bool(raw.get("enabled", True)), int(raw.get("expiry_window_days", 730)),
                   float(raw.get("retry_after_failure_s", 86400)))  # fmt: skip


def reseal_due(archive: Archive, entries: list[dict[str, Any]] | None = None) -> str | None:
    """Reason why a re-seal is due now (German), or None.

    Due once per calendar year (the last re-seal - or, if there is none, the
    creation of the archive - is from an earlier year), and once for every
    TSA certificate that entered the expiry window after the last re-seal.
    """
    settings = ResealSettings.from_archive(archive)
    if not settings.enabled:
        return None
    entries = list(archive.log_entries()) if entries is None else entries
    if not entries:
        return None
    now = archive.now()
    last = None
    last_failure = None
    for entry in entries:
        if entry["event"] == "archive_resealed":
            last = entry
        elif entry["event"] == "timestamp_failed" and entry["data"].get("target") == TARGET_RESEAL:
            last_failure = entry
    if last_failure is not None and (last is None or last_failure["seq"] > last["seq"]):
        waited = (now - parse_utc(last_failure["ts_utc"])).total_seconds()
        if 0 <= waited < settings.retry_after_failure_s:
            return None
    reference = parse_utc((last or entries[0])["ts_utc"])
    if reference.year < now.astimezone(UTC).year:
        return REASON_YEARLY
    window = timedelta(days=settings.expiry_window_days)
    for cert in expiring_certificates(archive, now, settings.expiry_window_days):
        if last is None or reference < cert.not_after - window:
            return f"Zertifikatsablauf: {cert.text()}"
    return None


def reseal_if_due(archive: Archive, *, stamper: Stamper | None = None) -> ResealResult | None:
    """Maintenance step: re-seal if due (never in offline mode)."""
    if config.network_disabled():
        return None
    reason = reseal_due(archive)
    if reason is None:
        return None
    return reseal(archive, stamper=stamper, reason=reason)


# -------------------------------------------------------------- verification


@dataclass
class ResealFinding:
    severity: str  # "Fehler" / "Warnung" / "Hinweis"
    message: str
    path: str | None = None


def _read_doc(path: Path) -> tuple[dict[str, Any] | None, bytes | None]:
    try:
        raw = path.read_bytes()
    except OSError:
        return None, None
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, raw
    if not isinstance(doc, dict) or doc.get("schema") != RESEAL_SCHEMA or canonical_json(doc) != raw:
        return None, raw
    if not isinstance(doc.get("entries"), list) or not isinstance(doc.get("log_head"), dict):
        return None, raw
    return doc, raw


def verify_reseals(
    archive: Archive,
    entries: list[dict[str, Any]],
    chain_hashes: dict[int, str],
    whole: Hasher,
    prefix: PrefixHasher,
) -> tuple[list[ResealFinding], int]:
    """Check every re-seal on disk and every ``archive_resealed`` entry; returns (findings, number checked)."""
    findings: list[ResealFinding] = []
    facts = evidence.LogFacts.from_entries(entries)
    logged = {e["data"]["file"]: e for e in facts.reseals}
    ots_versions = {r.id: r.ots_hashes for r in facts.belege.values()}
    folder = reseals_dir(archive)
    on_disk = sorted(p for p in folder.glob("*.json") if RESEAL_NAME_RE.match(p.name)) if folder.is_dir() else []
    seen: set[str] = set()
    last_seq = max(chain_hashes) if chain_hashes else 0
    for path in on_disk:
        name = evidence.rel(archive, path)
        seen.add(name)
        doc, raw = _read_doc(path)
        entry = logged.get(name)
        if entry is not None and raw is not None and sha256_bytes(raw) != entry["data"].get("file_sha256"):
            findings.append(ResealFinding("Fehler", f"Re-Siegel {path.name} wurde verändert (SHA-256 ≠ Protokoll).", name))
        if doc is None:
            findings.append(ResealFinding("Fehler" if entry else "Warnung",
                                          f"Re-Siegel {path.name} ist unlesbar oder nicht in kanonischer Form.", name))  # fmt: skip
            continue
        valid = []
        for tsr in sorted(path.parent.glob(f"{path.name}.*.tsr")):
            key = tsr.name[len(path.name) + 1 : -len(".tsr")]
            expected = next((t["tsr_sha256"] for t in (entry or {}).get("data", {}).get("tsas", []) if t["tsa"] == key), None)
            check = verify_token_file(archive, key, tsr, raw or b"", expected)
            if check.ok:
                valid.append(key)
            elif entry is not None:
                findings.append(ResealFinding("Fehler", f"Zeitstempel {tsr.name} des Re-Siegels: {check.message}",
                                              evidence.rel(archive, tsr)))  # fmt: skip
        if entry is not None:
            for token in entry["data"].get("tsas", []):
                if not token_path(path, token["tsa"]).exists():
                    findings.append(ResealFinding("Fehler", f"Zeitstempel {path.name}.{token['tsa']}.tsr des Re-Siegels fehlt.", name))
        if not valid:
            findings.append(ResealFinding("Fehler" if entry else "Warnung",
                                          f"Re-Siegel {path.name} hat keinen gültigen Zeitstempel.", name))  # fmt: skip
            continue
        if entry is None:
            findings.append(ResealFinding("Warnung", f"Re-Siegel {path.name} ist nicht im Protokoll verzeichnet "
                                                     "(abgebrochener Vorgang oder gekürztes Protokoll).", name))  # fmt: skip
        if root_hash(doc["entries"]) != doc.get("root_hash"):
            findings.append(ResealFinding("Fehler", f"Re-Siegel {path.name}: Gesamt-Hash stimmt nicht mit der Liste überein.", name))
        head = doc["log_head"]
        if head.get("seq", 0) > last_seq:
            findings.append(ResealFinding("Fehler", f"Protokoll wurde gekürzt: Re-Siegel {path.name} bestätigt Eintrag "
                                                    f"seq {head.get('seq')}, das Protokoll endet bei seq {last_seq}.", name))  # fmt: skip
        elif chain_hashes.get(head.get("seq")) != head.get("entry_hash"):
            findings.append(ResealFinding("Fehler", f"Protokoll wurde verändert: Eintrag seq {head.get('seq')} passt nicht "
                                                    f"zum Re-Siegel {path.name}.", name))  # fmt: skip
        findings += _check_listed_files(doc, path.name, whole, prefix, ots_versions)
    for name, entry in logged.items():
        if name not in seen:
            findings.append(ResealFinding("Fehler", f"Re-Siegel-Datei {name} (seq {entry['seq']}) fehlt.", name))
    return findings, len(on_disk)


def log_witnesses(archive: Archive, chain_hashes: dict[int, str]) -> list[tuple[int, datetime, str]]:
    """1.1: (log seq, earliest valid genTime, file name) of every re-seal on disk that witnesses the log.

    A re-seal document names the log head at its creation; with a valid token
    and that head still in the chain it proves that the log up to that seq
    existed at genTime - a time witness like a log seal (used by the full
    check's "Zeitnachweis"). Unreadable documents or invalid tokens give no
    witness (``verify_reseals`` reports them).
    """
    witnesses = []
    folder = reseals_dir(archive)
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        if not RESEAL_NAME_RE.match(path.name):
            continue
        doc, raw = _read_doc(path)
        if doc is None or raw is None:
            continue
        head = doc["log_head"]
        seq = head.get("seq")
        if not isinstance(seq, int) or seq <= 0 or chain_hashes.get(seq) != head.get("entry_hash"):
            continue
        times = []
        for tsr in sorted(path.parent.glob(f"{path.name}.*.tsr")):
            check = verify_token_file(archive, tsr.name[len(path.name) + 1 : -len(".tsr")], tsr, raw)
            if check.ok and check.gen_time:
                times.append(parse_utc(check.gen_time))
        if times:
            witnesses.append((seq, min(times), path.name))
    return witnesses


def _check_listed_files(doc: dict[str, Any], name: str, whole: Hasher, prefix: PrefixHasher,
                        ots_versions: dict[str, list[str]]) -> list[ResealFinding]:  # fmt: skip
    findings = []
    for item in doc["entries"]:
        path, sha, size = item.get("path", ""), item.get("sha256"), int(item.get("size", -1))
        if (path.startswith("log/") and path.endswith(".jsonl")) or path.startswith("tsa-certs/"):
            # Append-only: the content at re-seal time must still be the beginning of the file.
            if prefix(path, size) != sha:
                findings.append(ResealFinding("Fehler", f"{path} ist kürzer oder anders als beim Re-Siegel {name} "
                                                        "(nur Anhängen ist erlaubt).", path))  # fmt: skip
            continue
        current = whole(path)
        if current is None:
            findings.append(ResealFinding("Fehler", f"{path} fehlt (war im Re-Siegel {name} enthalten).", path))
            continue
        if current[0] == sha:
            continue
        if path.endswith("/manifest.json.ots"):
            beleg_id = path.split("/")[3] if path.count("/") >= 4 else ""
            versions = ots_versions.get(beleg_id, [])
            if sha in versions[:-1] and current[0] == (versions[-1] if versions else None):
                continue  # pending proof upgraded to Bitcoin afterwards (both logged)
        findings.append(ResealFinding("Fehler", f"{path} wurde nach dem Re-Siegel {name} verändert.", path))
    return findings
