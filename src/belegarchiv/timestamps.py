"""Trusted RFC 3161 timestamps for Belege: obtain, store, log, retry, verify.

What is stamped: the SHA-256 of the bytes of ``manifest.json``. The manifest
contains the original's SHA-256/SHA-512 and every field entered at archiving
time, so one token proves file + metadata + point in time (GeBüV Art. 9: the
time of storage must be provable in a way that cannot be falsified).

Files (next to the manifest, written once and set read-only)::

    archiv/YYYY/MM/<ID>/manifest.json.<tsa-key>.tsr   DER TimeStampResp
    tsa-certs/<tsa-key>/root.pem                      pinned trust anchor(s)
    tsa-certs/<tsa-key>/chain.pem                     intermediate CA certificates seen
    tsa-certs/<tsa-key>/signers.pem                   TSA signer certificates seen

Every token can be checked with plain OpenSSL (see docs/Pruefanleitung.md)::

    openssl ts -verify -data manifest.json -in manifest.json.<tsa>.tsr
            -CAfile tsa-certs/<tsa>/root.pem -untrusted tsa-certs/<tsa>/chain.pem

Log events (GeBüV Art. 8): ``timestamp_obtained``, ``timestamp_failed`` and
``clock_skew_detected``. The status of a Beleg is derived from the log only:
0 tokens = pending (red), 1 = partial (yellow), >= ``required_tokens`` (2)
from different TSAs = complete (green).

Failure handling: an offline or failing TSA never blocks archiving. The
post-ingest step records failures in the log and returns warnings; the Beleg
stays pending/partial until ``stamp_pending`` (app start, CLI
``stamp-pending``) succeeds. Network requests run outside the archive lock;
only writing the token file and the log entry takes the lock.
"""

from __future__ import annotations

import math
import re
import time
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cryptography import x509

from . import config
from .errors import IntegrityError, NotFoundError, TimestampError, TokenInvalidError, TsaUnreachableError
from .fsutil import atomic_replace, make_writable, write_once
from .hashing import sha256_bytes
from .manifest import MANIFEST_FILENAME
from .timeutil import format_utc
from .tsa import Transport, VerifiedToken, http_post, load_pem_certs, request_timestamp, to_pem, verify_response
from .tsa_roots import fingerprint, pinned_roots

if TYPE_CHECKING:
    from .archive import Archive, IngestResult

TARGET_MANIFEST = "manifest"
TARGET_SEAL = "seal"
TARGET_RESEAL = "reseal"  # Phase 6: yearly re-seal document (reseal.py)
ROOT_PEM = "root.pem"
CHAIN_PEM = "chain.pem"
SIGNERS_PEM = "signers.pem"

LEVEL_PENDING = "ausstehend"
LEVEL_PARTIAL = "teilweise"
LEVEL_COMPLETE = "vollständig"
_LEVEL_COLOR = {LEVEL_PENDING: "rot", LEVEL_PARTIAL: "gelb", LEVEL_COMPLETE: "grün"}

Sleep = Callable[[float], None]
_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


def token_path(stamped_file: Path, tsa_key: str) -> Path:
    """``<file>.<tsa-key>.tsr`` next to the stamped file."""
    return stamped_file.with_name(f"{stamped_file.name}.{tsa_key}.tsr")


def parse_utc(text: str) -> datetime:
    """Parse ``...Z`` ISO timestamps written by ``format_utc`` / ``gen_time_str``."""
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


# --------------------------------------------------------------------- settings

# 1.1.1: the grace period of the time proof is a setting in config.json, and
# config.json is not evidence: changes to it are neither logged nor sealed (it
# is meant to be human-editable). A value of 3650 days silently switched the
# time proof off in the program's own check (the stand-alone scripts always
# use 7 days). The effective value is therefore clamped to 1-30 days, and
# every deviation from the default is a Warnung in the full check
# (verification._check_grace_setting).
PROOF_GRACE_DEFAULT_DAYS = 7.0
PROOF_GRACE_MIN_DAYS = 1.0
PROOF_GRACE_MAX_DAYS = 30.0


def grace_number(value: Any) -> float | None:
    """The configured value as a finite number of days, or None if it is none (bool, text, NaN ...)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def effective_grace_days(value: Any) -> float:
    """``timestamps.proof_grace_days`` as used: clamped to 1-30 days; not a number -> the default 7."""
    number = grace_number(value)
    if number is None:
        return PROOF_GRACE_DEFAULT_DAYS
    return min(max(number, PROOF_GRACE_MIN_DAYS), PROOF_GRACE_MAX_DAYS)



@dataclass(frozen=True)
class TsaConfig:
    """One configured timestamp authority (from ``config.json``)."""

    key: str
    url: str
    role: str = "primary"  # "primary" or "fallback"
    min_interval_s: float = 0
    enabled: bool = True


@dataclass(frozen=True)
class TimestampSettings:
    """The ``timestamps`` section of ``config.json`` with defaults applied."""

    required_tokens: int
    timeout_s: float
    clock_skew_warn_s: int
    clock_skew_reject_s: int
    tsas: tuple[TsaConfig, ...]
    # 1.1: maximum gap between a PC-clock time and the TSA genTime that proves
    # it (verification.py, "Zeitnachweis"); see config.DEFAULT_SETTINGS.
    # 1.1.1: always the *effective* value (``effective_grace_days``: clamped
    # to 1-30 days); ``proof_grace_configured`` keeps the raw config value so
    # the verification can report a deviation from the default.
    proof_grace_days: float = PROOF_GRACE_DEFAULT_DAYS
    proof_grace_configured: Any = PROOF_GRACE_DEFAULT_DAYS

    @classmethod
    def from_archive(cls, archive: Archive) -> TimestampSettings:
        return cls.from_dict(config.section(archive.settings(), "timestamps"))

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> TimestampSettings:
        tsas = []
        for item in raw.get("tsas") or []:
            key = str(item["key"])
            # The key becomes part of file names (manifest.json.<key>.tsr).
            if not _KEY_RE.match(key):
                raise TimestampError(f"Ungültiger TSA-Schlüssel '{key}' in config.json (erlaubt: a-z, 0-9, -, _).")
            tsas.append(
                TsaConfig(
                    key=key,
                    url=str(item["url"]),
                    role=str(item.get("role", "primary")),
                    min_interval_s=float(item.get("min_interval_s", 0)),
                    enabled=bool(item.get("enabled", True)),
                )
            )
        # Primaries first (in config order), then fallbacks (in config order).
        ordered = [t for t in tsas if t.role != "fallback"] + [t for t in tsas if t.role == "fallback"]
        return cls(
            required_tokens=int(raw.get("required_tokens", 2)),
            timeout_s=float(raw.get("timeout_s", 10)),
            clock_skew_warn_s=int(raw.get("clock_skew_warn_s", 300)),
            clock_skew_reject_s=int(raw.get("clock_skew_reject_s", 86400)),
            tsas=tuple(t for t in ordered if t.enabled),
            proof_grace_days=effective_grace_days(raw.get("proof_grace_days", PROOF_GRACE_DEFAULT_DAYS)),
            proof_grace_configured=raw.get("proof_grace_days", PROOF_GRACE_DEFAULT_DAYS),
        )

    @property
    def proof_grace_s(self) -> float:
        """``proof_grace_days`` (effective) in seconds."""
        return self.proof_grace_days * 86400

    @property
    def proof_grace_deviates(self) -> bool:
        """True if ``config.json`` sets anything else than the default 7 (also an invalid value)."""
        return grace_number(self.proof_grace_configured) != PROOF_GRACE_DEFAULT_DAYS


# ------------------------------------------------------------- trust anchors


def anchors_for(archive: Archive, key: str) -> list[x509.Certificate]:
    """Trust anchors of a TSA: the pinned roots for built-in keys, else ``tsa-certs/<key>/root.pem``.

    For the default TSAs the file on disk is only a copy for OpenSSL users;
    the app trusts the pins in code, so editing the file cannot make a forged
    token valid. A custom TSA's root must be placed in ``root.pem`` by hand
    (a deliberate trust decision, documented in docs/Architektur.md).
    """
    pinned = pinned_roots(key)
    if pinned is not None:
        return list(pinned)
    path = archive.tsa_dir / key / ROOT_PEM
    try:
        return load_pem_certs(path.read_bytes())
    except (OSError, ValueError):
        return []


def _read_pem(path: Path) -> list[x509.Certificate]:
    try:
        return load_pem_certs(path.read_bytes())
    except (OSError, ValueError):
        return []


def stored_chain(archive: Archive, key: str) -> list[x509.Certificate]:
    """Untrusted helper certificates stored for a TSA: intermediates + signers (may be empty)."""
    folder = archive.tsa_dir / key
    return _read_pem(folder / CHAIN_PEM) + _read_pem(folder / SIGNERS_PEM)


def install_trust_anchors(archive: Archive, keys: Iterable[str] | None = None) -> None:
    """Write ``tsa-certs/<key>/root.pem`` for built-in TSAs if missing (for OpenSSL users)."""
    if keys is None:
        keys = [t.key for t in TimestampSettings.from_archive(archive).tsas]
    with archive.locked():
        for key in keys:
            pinned = pinned_roots(key)
            path = archive.tsa_dir / key / ROOT_PEM
            if pinned is None or path.exists():
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_replace(path, to_pem(pinned))


def _merge_pem(path: Path, certs: Sequence[x509.Certificate]) -> None:
    existing = _read_pem(path)
    known = {fingerprint(c) for c in existing}
    new = [c for c in certs if fingerprint(c) not in known]
    if new:
        atomic_replace(path, to_pem([*existing, *new]))


def _update_chain_files(archive: Archive, key: str, token: VerifiedToken) -> None:
    # chain.pem accumulates the intermediate CA certificates and signers.pem
    # the TSA signer certificates of every accepted token (TSAs rotate their
    # signer certificates). Both are conveniences for offline/OpenSSL
    # verification, not evidence: the tokens embed the same certificates.
    # The signer is kept out of chain.pem because OpenSSL warns about non-CA
    # certificates passed with -untrusted.
    folder = archive.tsa_dir / key
    folder.mkdir(parents=True, exist_ok=True)
    root_path = folder / ROOT_PEM
    if not root_path.exists():
        atomic_replace(root_path, to_pem(anchors_for(archive, key) or [token.anchor]))
    _merge_pem(folder / CHAIN_PEM, token.chain[1:-1])
    _merge_pem(folder / SIGNERS_PEM, token.chain[:1])


# ---------------------------------------------------------------- log status


@dataclass
class StampStatus:
    """Timestamp state of one Beleg, derived from the log."""

    id: str
    required: int
    tokens: dict[str, dict[str, Any]] = field(default_factory=dict)  # tsa -> timestamp_obtained data
    failures: list[dict[str, Any]] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.tokens)

    @property
    def level(self) -> str:
        if self.count >= self.required:
            return LEVEL_COMPLETE
        return LEVEL_PARTIAL if self.count else LEVEL_PENDING

    @property
    def color(self) -> str:
        return _LEVEL_COLOR[self.level]

    def summary(self) -> str:
        """German one-liner, e.g. ``vollständig (grün, 2/2: digicert, sectigo)``."""
        names = ", ".join(sorted(self.tokens)) or "keine"
        return f"{self.level} ({self.color}, {self.count}/{self.required}: {names})"


def statuses_from_entries(entries: Iterable[dict[str, Any]], required: int) -> dict[str, StampStatus]:
    """Status of every archived Beleg (insertion order = archiving order)."""
    result: dict[str, StampStatus] = {}
    for entry in entries:
        event, data = entry["event"], entry["data"]
        if event == "beleg_archived":
            result[data["id"]] = StampStatus(data["id"], required)
        elif event in ("timestamp_obtained", "timestamp_failed") and data.get("target") == TARGET_MANIFEST:
            status = result.get(data["id"])
            if status is None:
                continue
            if event == "timestamp_obtained":
                status.tokens.setdefault(data["tsa"], {**data, "seq": entry["seq"]})
            else:
                status.failures.append({**data, "seq": entry["seq"], "ts_utc": entry["ts_utc"]})
    return result


def beleg_status(archive: Archive, beleg_id: str) -> StampStatus:
    """Status of one Beleg; ``NotFoundError`` if it is not archived."""
    required = TimestampSettings.from_archive(archive).required_tokens
    statuses = statuses_from_entries(archive.log_entries(), required)
    if beleg_id not in statuses:
        raise NotFoundError(f"Beleg {beleg_id} ist nicht im Archiv.")
    return statuses[beleg_id]


def _last_request_times(entries: Iterable[dict[str, Any]]) -> dict[str, datetime]:
    # Approximate time of the last request per TSA, from the log: works across
    # processes (CLI call right after the GUI) for the Sectigo spacing rule.
    last: dict[str, datetime] = {}
    for entry in entries:
        data = entry["data"]
        keys: list[str] = []
        if entry["event"] in ("timestamp_obtained", "timestamp_failed"):
            keys = [data.get("tsa", "")]
        elif entry["event"] in ("log_sealed", "archive_resealed"):
            keys = [t.get("tsa", "") for t in data.get("tsas", [])]
        for key in keys:
            last[key] = parse_utc(entry["ts_utc"])
    return last


def verified_manifest_bytes(archive: Archive, beleg_id: str, entries: Sequence[dict[str, Any]]) -> bytes:
    """Manifest bytes, but only if they still match the hash recorded in the log.

    Stamping a modified manifest would give a falsified record a trusted time,
    so a mismatch is an integrity error and nothing is stamped.
    """
    expected = None
    for entry in entries:
        if entry["event"] == "beleg_archived" and entry["data"]["id"] == beleg_id:
            expected = entry["data"]["manifest_sha256"]
    if expected is None:
        raise NotFoundError(f"Beleg {beleg_id} ist nicht im Archiv.")
    path = archive.beleg_dir(beleg_id) / MANIFEST_FILENAME
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise IntegrityError(f"Manifest von {beleg_id} fehlt ({path}).") from None
    if sha256_bytes(data) != expected:
        raise IntegrityError(
            f"Manifest von {beleg_id} wurde verändert (SHA-256 stimmt nicht mit dem Protokoll überein); "
            "es wird kein Zeitstempel angefordert."
        )
    return data


# ------------------------------------------------------------------ stamping


@dataclass
class ObtainedToken:
    """A token that was accepted, written to disk and (for Belege) logged."""

    tsa: str
    gen_time: str
    serial: str
    tsr_sha256: str
    path: Path

    def log_data(self) -> dict[str, str]:
        return {"tsa": self.tsa, "gen_time": self.gen_time, "serial": self.serial, "tsr_sha256": self.tsr_sha256}


@dataclass
class StampOutcome:
    """Result of stamping one target: new tokens, German error texts, skipped TSAs."""

    target: str
    id: str
    obtained: list[ObtainedToken] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    already: int = 0  # tokens that existed before
    offline: bool = False

    @property
    def total(self) -> int:
        return self.already + len(self.obtained)


class Stamper:
    """Requests, validates, stores and logs RFC 3161 tokens for one archive.

    One instance = one "run" (an ingest, one ``stamp_pending`` call): a TSA
    that is unreachable is not contacted again within the same run, so a
    backlog while offline costs one timeout per TSA, not one per Beleg.
    ``transport`` and ``sleep`` are injectable for tests.
    """

    def __init__(
        self,
        archive: Archive,
        *,
        transport: Transport = http_post,
        sleep: Sleep = time.sleep,
        settings: TimestampSettings | None = None,
    ) -> None:
        self.archive = archive
        self.transport = transport
        self.sleep = sleep
        self.settings = settings or TimestampSettings.from_archive(archive)
        self.unreachable: set[str] = set()
        self._last_request: dict[str, datetime] = _last_request_times(archive.log_entries())

    # -- low level -----------------------------------------------------------

    def wait_needed(self, tsa: TsaConfig) -> float:
        """Seconds to wait before the next request to ``tsa`` (its ``min_interval_s`` spacing); 0 = now."""
        last = self._last_request.get(tsa.key)
        if last is None or tsa.min_interval_s <= 0:
            return 0.0
        elapsed = (self.archive.now() - last).total_seconds()
        return tsa.min_interval_s - elapsed if 0 <= elapsed < tsa.min_interval_s else 0.0

    def _respect_interval(self, tsa: TsaConfig) -> None:
        # Sectigo asks automated clients to wait >= 15 s between requests.
        wait = self.wait_needed(tsa)
        if wait > 0:
            self.sleep(wait)

    def _request(self, tsa: TsaConfig, data: bytes) -> VerifiedToken:
        self._respect_interval(tsa)
        try:
            return request_timestamp(
                tsa.url,
                data,
                anchors_for(self.archive, tsa.key),
                timeout=self.settings.timeout_s,
                transport=self.transport,
                extra_certs=stored_chain(self.archive, tsa.key),
            )
        finally:
            self._last_request[tsa.key] = self.archive.now()

    def _log_failure(self, target: str, target_id: str, tsa: str, error: str) -> None:
        with self.archive.locked():
            self.archive.append_event(
                "timestamp_failed", {"target": target, "id": target_id, "tsa": tsa, "error": error}
            )

    def _store(self, target: str, target_id: str, path: Path, tsa: TsaConfig, token: VerifiedToken) -> ObtainedToken | None:
        """Write the token and (for Belege) log it, under the lock. None if another process won."""
        dest = token_path(path, tsa.key)
        record = ObtainedToken(
            tsa=tsa.key,
            gen_time=token.gen_time_str,
            serial=str(token.serial),
            tsr_sha256=sha256_bytes(token.tsr),
            path=dest,
        )
        with self.archive.locked():
            if target == TARGET_MANIFEST:
                status = statuses_from_entries(self.archive.log_entries(), self.settings.required_tokens).get(target_id)
                if status is not None and tsa.key in status.tokens:
                    return None  # another process stored a token for this TSA meanwhile
            if dest.exists():
                # Left over from a crash between writing the file and logging
                # it (it is not in the log). Keep it for analysis in
                # staging/failed/, never trust it blindly, and store the new token.
                failed = self.archive.staging_dir / "failed"
                failed.mkdir(parents=True, exist_ok=True)
                make_writable(dest)
                dest.replace(failed / f"{target_id}_{dest.name}.{uuid.uuid4().hex[:8]}")
            write_once(dest, token.tsr)
            _update_chain_files(self.archive, tsa.key, token)
            if target == TARGET_MANIFEST:
                self.archive.append_event(
                    "timestamp_obtained", {"target": target, "id": target_id, **record.log_data()}
                )
            skew = int((token.gen_time - self.archive.now()).total_seconds())
            if abs(skew) > self.settings.clock_skew_warn_s:
                # The TSA clock is trusted; a large difference means the PC
                # clock is wrong (archived_at times would be wrong too).
                self.archive.append_event(
                    "clock_skew_detected",
                    {
                        "target": target,
                        "id": target_id,
                        "tsa": tsa.key,
                        "gen_time": record.gen_time,
                        "local_time": format_utc(self.archive.now()),
                        "skew_s": skew,
                    },
                )
        return record

    # -- public --------------------------------------------------------------

    def stamp_data(
        self,
        target: str,
        target_id: str,
        path: Path,
        data: bytes,
        have: Iterable[str] = (),
    ) -> StampOutcome:
        """Obtain tokens for ``data`` (the bytes of ``path``) until ``required_tokens`` is reached.

        ``have`` names TSAs that already issued a token for this target.
        Failures are logged as ``timestamp_failed`` (also for seals).
        """
        existing = set(have)
        outcome = StampOutcome(target, target_id, already=len(existing))
        if config.network_disabled():
            outcome.offline = True
            outcome.errors.append("Offline-Modus: keine Zeitstempel angefordert.")
            return outcome
        for tsa in self.settings.tsas:
            if outcome.total >= self.settings.required_tokens:
                break
            if tsa.key in existing:
                continue
            if tsa.key in self.unreachable:
                outcome.errors.append(f"{tsa.key}: in diesem Durchgang nicht erreichbar, übersprungen.")
                continue
            try:
                token = self._request(tsa, data)
                skew = abs((token.gen_time - self.archive.now()).total_seconds())
                if skew > self.settings.clock_skew_reject_s:
                    raise TokenInvalidError(
                        f"genTime {token.gen_time_str} weicht um {int(skew)} s von der PC-Uhr ab "
                        "(unplausibel; bitte Uhrzeit des PCs prüfen)."
                    )
            except TsaUnreachableError as exc:
                self.unreachable.add(tsa.key)
                outcome.errors.append(f"{tsa.key}: {exc}")
                self._log_failure(target, target_id, tsa.key, str(exc))
                continue
            except TimestampError as exc:
                outcome.errors.append(f"{tsa.key}: {exc}")
                self._log_failure(target, target_id, tsa.key, str(exc))
                continue
            except Exception as exc:
                # A malformed answer must never abort the whole run (e.g. a
                # stamp_pending backlog); it is logged like any invalid token.
                message = f"Antwort nicht auswertbar ({type(exc).__name__}: {exc})."
                outcome.errors.append(f"{tsa.key}: {message}")
                self._log_failure(target, target_id, tsa.key, message)
                continue
            record = self._store(target, target_id, path, tsa, token)
            if record is None:
                outcome.already += 1
            else:
                outcome.obtained.append(record)
        return outcome

    def stamp_beleg(self, beleg_id: str) -> StampOutcome:
        """Stamp the manifest of one Beleg up to the required number of TSAs."""
        entries = list(self.archive.log_entries())
        data = verified_manifest_bytes(self.archive, beleg_id, entries)
        status = statuses_from_entries(entries, self.settings.required_tokens)[beleg_id]
        path = self.archive.beleg_dir(beleg_id) / MANIFEST_FILENAME
        return self.stamp_data(TARGET_MANIFEST, beleg_id, path, data, have=status.tokens)


def _outcome_warning(outcome: StampOutcome, required: int) -> str | None:
    if outcome.total >= required:
        return None
    detail = "; ".join(outcome.errors) or "keine TSA konfiguriert"
    return (
        f"Zeitstempel {outcome.id}: {outcome.total} von {required} erhalten ({detail}). "
        "Wird mit 'stamp-pending' bzw. beim nächsten Programmstart nachgeholt."
    )


def stamp_new_beleg(stamper: Stamper, result: IngestResult) -> None:
    """Timestamp a freshly archived manifest; shortfalls become German warnings on ``result``."""
    outcome = stamper.stamp_beleg(result.id)
    warning = _outcome_warning(outcome, stamper.settings.required_tokens)
    if warning:
        result.warnings.append(warning)


def make_post_ingest_step(*, transport: Transport = http_post, sleep: Sleep = time.sleep) -> Callable[..., None]:
    """Stand-alone post-ingest hook that timestamps the new manifest (never raises for TSA problems)."""

    def timestamp_manifest(archive: Archive, result: IngestResult) -> None:
        stamp_new_beleg(Stamper(archive, transport=transport, sleep=sleep), result)

    return timestamp_manifest


@dataclass
class PendingReport:
    """Result of ``stamp_pending``."""

    checked: int = 0
    outcomes: list[StampOutcome] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def still_incomplete(self, required: int) -> list[StampOutcome]:
        return [o for o in self.outcomes if o.total < required]


def stamp_pending(archive: Archive, stamper: Stamper | None = None) -> PendingReport:
    """Retry all Belege with fewer than ``required_tokens`` tokens (app start / CLI)."""
    stamper = stamper or Stamper(archive)
    required = stamper.settings.required_tokens
    report = PendingReport()
    for beleg_id, status in statuses_from_entries(archive.log_entries(), required).items():
        if status.count >= required:
            continue
        report.checked += 1
        try:
            report.outcomes.append(stamper.stamp_beleg(beleg_id))
        except (IntegrityError, NotFoundError) as exc:
            report.errors.append(f"{beleg_id}: {exc}")
    return report


# --------------------------------------------------------------- verification


@dataclass
class TokenCheck:
    """Offline re-verification result of one stored token."""

    tsa: str
    ok: bool
    message: str
    gen_time: str | None = None
    serial: str | None = None
    path: Path | None = None


def verify_token_file(
    archive: Archive, tsa_key: str, tsr_path: Path, data: bytes, expected_sha256: str | None = None
) -> TokenCheck:
    """Re-verify one stored token against ``data`` with the stored/pinned trust anchors (no network)."""
    try:
        tsr = tsr_path.read_bytes()
    except FileNotFoundError:
        return TokenCheck(tsa_key, False, f"Zeitstempel-Datei fehlt ({tsr_path.name}).", path=tsr_path)
    if expected_sha256 is not None and sha256_bytes(tsr) != expected_sha256:
        return TokenCheck(tsa_key, False, "Zeitstempel-Datei wurde verändert (SHA-256 ≠ Protokoll).", path=tsr_path)
    try:
        token = verify_response(tsr, data, anchors_for(archive, tsa_key), extra_certs=stored_chain(archive, tsa_key))
    except TimestampError as exc:
        return TokenCheck(tsa_key, False, str(exc), path=tsr_path)
    return TokenCheck(tsa_key, True, "gültig", token.gen_time_str, str(token.serial), tsr_path)


@dataclass
class BelegTimestampReport:
    """All stored tokens of one Beleg, re-verified offline."""

    id: str
    status: StampStatus
    checks: list[TokenCheck]
    problems: list[str]

    @property
    def ok(self) -> bool:
        return not self.problems and all(c.ok for c in self.checks)


def verify_beleg_timestamps(
    archive: Archive, beleg_id: str, entries: Sequence[dict[str, Any]] | None = None
) -> BelegTimestampReport:
    """Re-verify the stored tokens of a Beleg against the *current* manifest bytes.

    A manifest changed after stamping no longer matches the message imprint,
    so every token check fails (tamper evidence independent of the log).
    """
    entries = list(archive.log_entries()) if entries is None else entries
    settings = TimestampSettings.from_archive(archive)
    statuses = statuses_from_entries(entries, settings.required_tokens)
    if beleg_id not in statuses:
        raise NotFoundError(f"Beleg {beleg_id} ist nicht im Archiv.")
    status = statuses[beleg_id]
    folder = archive.beleg_dir(beleg_id)
    manifest_path = folder / MANIFEST_FILENAME
    problems: list[str] = []
    try:
        data = manifest_path.read_bytes()
    except FileNotFoundError:
        return BelegTimestampReport(beleg_id, status, [], [f"Manifest fehlt ({manifest_path})."])
    checks = []
    for key, info in sorted(status.tokens.items()):
        check = verify_token_file(archive, key, token_path(manifest_path, key), data, info["tsr_sha256"])
        if check.ok and check.gen_time != info["gen_time"]:
            check = TokenCheck(key, False, "genTime im Zeitstempel weicht vom Protokoll ab.", path=check.path)
        checks.append(check)
    logged = {token_path(manifest_path, k).name for k in status.tokens}
    for path in sorted(folder.glob(f"{MANIFEST_FILENAME}.*.tsr")):
        if path.name not in logged:
            problems.append(f"Zeitstempel-Datei {path.name} ist nicht im Protokoll verzeichnet.")
    return BelegTimestampReport(beleg_id, status, checks, problems)


def verify_all_timestamps(archive: Archive) -> list[BelegTimestampReport]:
    """Offline re-verification of every Beleg's tokens."""
    entries = list(archive.log_entries())
    settings = TimestampSettings.from_archive(archive)
    return [
        verify_beleg_timestamps(archive, beleg_id, entries)
        for beleg_id in statuses_from_entries(entries, settings.required_tokens)
    ]


def check_anchor_files(archive: Archive) -> list[str]:
    """Report ``tsa-certs/<key>/root.pem`` files that differ from the pinned roots."""
    problems = []
    for folder in sorted(p for p in archive.tsa_dir.iterdir() if p.is_dir()) if archive.tsa_dir.is_dir() else []:
        pinned = pinned_roots(folder.name)
        path = folder / ROOT_PEM
        if pinned is None or not path.exists():
            continue
        try:
            on_disk = {fingerprint(c) for c in load_pem_certs(path.read_bytes())}
        except ValueError:
            on_disk = set()
        if on_disk != {fingerprint(c) for c in pinned}:
            problems.append(
                f"tsa-certs/{folder.name}/{ROOT_PEM} weicht vom fest hinterlegten Stammzertifikat ab "
                "(für OpenSSL-Prüfungen nicht verwenden)."
            )
    return problems
