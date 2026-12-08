"""OpenTimestamps (OTS): free, Bitcoin-anchored timestamps as a second, independent proof.

RFC 3161 tokens depend on the TSAs' certificates and organisations staying
trustworthy for the whole retention period (10 years, Art. 958f OR). An
OpenTimestamps proof depends only on the Bitcoin block chain, so it survives
TSAs disappearing or their keys being compromised. It is an *additional*
safety net: never required for the "complete" status, never blocking.

Flow (implemented with the ``opentimestamps`` library, no external CLI, so it
works in a packaged .exe):

1. ``stamp``: SHA-256 of ``manifest.json`` -> append a random 16-byte nonce
   (the calendars never learn the manifest hash) -> SHA-256 -> submit to the
   public calendars -> ``manifest.json.ots`` (standard detached .ots format,
   still writable because it will be upgraded) + log ``ots_stamped``.
2. ``upgrade`` (hours later, from ``stamp-pending``): ask the calendars named in
   the pending attestations for the completed path to a Bitcoin block; if one
   is returned, rewrite the .ots atomically, set it read-only and log
   ``ots_upgraded`` with the block heights.
3. Failures are logged as ``ots_failed``; "not yet in a block" is not a failure.

Verification of the Bitcoin attestation needs Bitcoin block headers, which
this app does not have offline: ``inspect`` checks that the proof belongs to
the manifest and lists the attestations; the final check is done with
https://opentimestamps.org or ``ots verify`` (see docs/Pruefanleitung.md).
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from opentimestamps.calendar import DEFAULT_CALENDAR_WHITELIST, CommitmentNotFoundError, RemoteCalendar
from opentimestamps.core.notary import BitcoinBlockHeaderAttestation, PendingAttestation
from opentimestamps.core.op import OpAppend, OpSHA256
from opentimestamps.core.serialize import BytesDeserializationContext, BytesSerializationContext
from opentimestamps.core.timestamp import DetachedTimestampFile, Timestamp

from . import __version__, config
from .errors import IntegrityError, NotFoundError
from .fsutil import atomic_replace, write_once
from .hashing import sha256_bytes
from .manifest import MANIFEST_FILENAME
from .timestamps import TARGET_MANIFEST, verified_manifest_bytes

if TYPE_CHECKING:
    from .archive import Archive, IngestResult

OTS_SUFFIX = ".ots"

# url -> calendar object with submit(digest, timeout) and get_timestamp(commitment, timeout)
CalendarFactory = Callable[[str], Any]


def default_calendar(url: str) -> RemoteCalendar:
    """Real calendar client; generic user agent (no user data)."""
    return RemoteCalendar(url, user_agent=f"Belegarchiv/{__version__}")


def ots_path(stamped_file: Path) -> Path:
    """``manifest.json.ots`` next to the manifest (standard name for ``ots verify``)."""
    return stamped_file.with_name(stamped_file.name + OTS_SUFFIX)


def serialize(dtf: DetachedTimestampFile) -> bytes:
    ctx = BytesSerializationContext()
    dtf.serialize(ctx)
    return ctx.getbytes()


def deserialize(raw: bytes) -> DetachedTimestampFile:
    return DetachedTimestampFile.deserialize(BytesDeserializationContext(raw))


@dataclass
class OtsState:
    """OTS state of one Beleg from the log: none / pending (stamped) / bitcoin (upgraded)."""

    id: str
    ots_sha256: str | None = None  # hash of the newest logged .ots version
    calendars: list[str] = field(default_factory=list)
    bitcoin_heights: list[int] = field(default_factory=list)
    failures: int = 0

    @property
    def state(self) -> str:
        if self.bitcoin_heights:
            return "bitcoin"
        return "pending" if self.ots_sha256 else "none"

    def summary(self) -> str:
        if self.state == "bitcoin":
            return f"in Bitcoin verankert (Block {', '.join(map(str, self.bitcoin_heights))})"
        if self.state == "pending":
            return "eingereicht, Bitcoin-Bestätigung ausstehend"
        return "kein OTS-Nachweis"


def states_from_entries(entries: Iterable[dict[str, Any]]) -> dict[str, OtsState]:
    states: dict[str, OtsState] = {}
    for entry in entries:
        event, data = entry["event"], entry["data"]
        if event == "beleg_archived":
            states[data["id"]] = OtsState(data["id"])
        elif event in ("ots_stamped", "ots_upgraded", "ots_failed") and data.get("target") == TARGET_MANIFEST:
            state = states.get(data["id"])
            if state is None:
                continue
            if event == "ots_stamped":
                state.ots_sha256 = data["ots_sha256"]
                state.calendars = list(data.get("calendars", []))
            elif event == "ots_upgraded":
                state.ots_sha256 = data["ots_sha256"]
                state.bitcoin_heights = list(data.get("bitcoin_heights", []))
            else:
                state.failures += 1
    return states


@dataclass(frozen=True)
class OtsSettings:
    enabled: bool
    timeout_s: float
    calendars: tuple[str, ...]

    @classmethod
    def from_archive(cls, archive: Archive) -> OtsSettings:
        raw = config.section(archive.settings(), "ots")
        return cls(bool(raw.get("enabled", True)), float(raw.get("timeout_s", 10)), tuple(raw.get("calendars", [])))


def _pending_stamps(stamp: Timestamp) -> Iterable[tuple[Timestamp, PendingAttestation]]:
    """Sub-timestamps that carry a pending (calendar) attestation."""
    for attestation in stamp.attestations:
        if isinstance(attestation, PendingAttestation):
            yield stamp, attestation
    for sub in stamp.ops.values():
        yield from _pending_stamps(sub)


def bitcoin_heights(dtf: DetachedTimestampFile) -> list[int]:
    return sorted({a.height for _, a in dtf.timestamp.all_attestations() if isinstance(a, BitcoinBlockHeaderAttestation)})


class OtsClient:
    """Stamps and upgrades OTS proofs for Belege; one instance per run (with circuit breaker)."""

    def __init__(
        self,
        archive: Archive,
        *,
        calendar_factory: CalendarFactory = default_calendar,
        settings: OtsSettings | None = None,
    ) -> None:
        self.archive = archive
        self.factory = calendar_factory
        self.settings = settings or OtsSettings.from_archive(archive)
        self.unreachable: set[str] = set()

    @property
    def active(self) -> bool:
        return self.settings.enabled and not config.network_disabled()

    def _log(self, event: str, data: dict[str, Any]) -> None:
        with self.archive.locked():
            self.archive.append_event(event, {"target": TARGET_MANIFEST, **data})

    def stamp(self, beleg_id: str) -> tuple[bool, str]:
        """Submit the manifest hash to the calendars; returns (ok, German message)."""
        if not self.active:
            return False, "OpenTimestamps deaktiviert oder Offline-Modus."
        entries = list(self.archive.log_entries())
        data = verified_manifest_bytes(self.archive, beleg_id, entries)
        dtf = DetachedTimestampFile(OpSHA256(), Timestamp(hashlib.sha256(data).digest()))
        # Privacy nonce, as in the official client: calendars see only a
        # random-looking hash, never the manifest hash itself.
        tip = dtf.timestamp.ops.add(OpAppend(os.urandom(16))).ops.add(OpSHA256())
        used, errors = [], []
        for url in self.settings.calendars:
            if url in self.unreachable:
                continue
            try:
                tip.merge(self.factory(url).submit(tip.msg, timeout=self.settings.timeout_s))
                used.append(url)
            except Exception as exc:  # network errors, HTTP errors, malformed answers
                self.unreachable.add(url)
                errors.append(f"{url}: {type(exc).__name__}: {exc}")
        if not used:
            if not errors:
                return False, "Alle OTS-Kalender in diesem Durchgang nicht erreichbar, übersprungen."
            message = "Kein OTS-Kalender erreichbar: " + "; ".join(errors)
            self._log("ots_failed", {"id": beleg_id, "stage": "stamp", "error": message[:1000]})
            return False, message
        raw = serialize(dtf)
        path = ots_path(self.archive.beleg_dir(beleg_id) / MANIFEST_FILENAME)
        with self.archive.locked():
            if states_from_entries(self.archive.log_entries()).get(beleg_id, OtsState(beleg_id)).ots_sha256:
                return True, "bereits von einem anderen Vorgang eingereicht"
            if path.exists():
                atomic_replace(path, raw)  # unlogged leftover of a crash: not evidence, replace
            else:
                write_once(path, raw, read_only=False)  # stays writable until upgraded
            self.archive.append_event(
                "ots_stamped",
                {"target": TARGET_MANIFEST, "id": beleg_id, "calendars": used, "ots_sha256": sha256_bytes(raw)},
            )
        return True, f"eingereicht bei {len(used)} Kalender(n)"

    def upgrade(self, beleg_id: str) -> tuple[bool, str]:
        """Try to complete a pending proof; returns (upgraded, German message)."""
        if not self.active:
            return False, "OpenTimestamps deaktiviert oder Offline-Modus."
        entries = list(self.archive.log_entries())
        state = states_from_entries(entries).get(beleg_id)
        if state is None:
            raise NotFoundError(f"Beleg {beleg_id} ist nicht im Archiv.")
        if state.state != "pending":
            return False, state.summary()
        data = verified_manifest_bytes(self.archive, beleg_id, entries)
        path = ots_path(self.archive.beleg_dir(beleg_id) / MANIFEST_FILENAME)
        try:
            raw = path.read_bytes()
            if sha256_bytes(raw) != state.ots_sha256:
                raise IntegrityError("OTS-Datei stimmt nicht mit dem Protokoll überein (verändert).")
            dtf = deserialize(raw)
            if dtf.file_digest != hashlib.sha256(data).digest():
                raise IntegrityError("OTS-Datei gehört nicht zu diesem Manifest.")
        except (OSError, IntegrityError, ValueError) as exc:
            message = f"OTS-Datei unbrauchbar: {exc}"
            self._log("ots_failed", {"id": beleg_id, "stage": "upgrade", "error": message[:1000]})
            return False, message
        changed = False
        errors = []
        for sub_stamp, attestation in list(_pending_stamps(dtf.timestamp)):
            uri = attestation.uri
            # Only contact well-known calendars, never a URL an attacker could
            # have planted in a manipulated .ots file.
            if uri not in DEFAULT_CALENDAR_WHITELIST or uri in self.unreachable:
                continue
            try:
                upgraded = self.factory(uri).get_timestamp(sub_stamp.msg, timeout=self.settings.timeout_s)
            except CommitmentNotFoundError:
                continue  # not yet in a Bitcoin block: normal for the first hours
            except Exception as exc:
                self.unreachable.add(uri)
                errors.append(f"{uri}: {type(exc).__name__}: {exc}")
                continue
            if any(isinstance(a, BitcoinBlockHeaderAttestation) for _, a in upgraded.all_attestations()):
                sub_stamp.merge(upgraded)
                changed = True
        heights = bitcoin_heights(dtf)
        if not (changed and heights):
            return False, ("; ".join(errors) if errors else "Bitcoin-Bestätigung noch ausstehend")
        new_raw = serialize(dtf)
        with self.archive.locked():
            current = states_from_entries(self.archive.log_entries()).get(beleg_id)
            if current is None or current.ots_sha256 != state.ots_sha256:
                return False, "von einem anderen Vorgang bereits aktualisiert"
            atomic_replace(path, new_raw, read_only=True)  # final proof: read-only from now on
            self.archive.append_event(
                "ots_upgraded",
                {"target": TARGET_MANIFEST, "id": beleg_id, "bitcoin_heights": heights, "ots_sha256": sha256_bytes(new_raw)},
            )
        return True, f"in Bitcoin-Block {', '.join(map(str, heights))} verankert"


@dataclass
class OtsReport:
    stamped: list[str] = field(default_factory=list)
    upgraded: list[str] = field(default_factory=list)
    still_pending: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def process_pending(archive: Archive, client: OtsClient | None = None) -> OtsReport:
    """Stamp Belege without OTS proof and try to upgrade pending ones (app start / CLI)."""
    client = client or OtsClient(archive)
    report = OtsReport()
    if not client.active:
        return report
    for beleg_id, state in states_from_entries(archive.log_entries()).items():
        try:
            if state.state == "none":
                ok, message = client.stamp(beleg_id)
                if ok:
                    report.stamped.append(beleg_id)
                else:
                    report.errors.append(f"{beleg_id}: {message}")
            elif state.state == "pending":
                ok, message = client.upgrade(beleg_id)
                if ok:
                    report.upgraded.append(beleg_id)
                else:
                    report.still_pending.append(beleg_id)
        except (IntegrityError, NotFoundError) as exc:
            report.errors.append(f"{beleg_id}: {exc}")
    return report


def stamp_new_beleg(client: OtsClient, result: IngestResult) -> None:
    """Submit a freshly archived manifest to the OTS calendars (best effort, warning on failure)."""
    if not client.active:
        return
    ok, message = client.stamp(result.id)
    if not ok:
        result.warnings.append(f"OpenTimestamps {result.id}: {message} (wird später nachgeholt).")


@dataclass
class OtsInfo:
    """Offline inspection of a stored .ots proof."""

    ok: bool
    message: str
    pending_calendars: list[str] = field(default_factory=list)
    bitcoin_heights: list[int] = field(default_factory=list)


def inspect(archive: Archive, beleg_id: str) -> OtsInfo:
    """Check that the stored proof matches the log and the current manifest (no network)."""
    state = states_from_entries(archive.log_entries()).get(beleg_id)
    if state is None:
        raise NotFoundError(f"Beleg {beleg_id} ist nicht im Archiv.")
    if state.ots_sha256 is None:
        return OtsInfo(True, state.summary())
    manifest_path = archive.beleg_dir(beleg_id) / MANIFEST_FILENAME
    path = ots_path(manifest_path)
    try:
        raw = path.read_bytes()
        data = manifest_path.read_bytes()
    except FileNotFoundError as exc:
        return OtsInfo(False, f"Datei fehlt: {exc.filename}")
    if sha256_bytes(raw) != state.ots_sha256:
        return OtsInfo(False, "OTS-Datei wurde verändert (SHA-256 ≠ Protokoll).")
    try:
        dtf = deserialize(raw)
    except Exception as exc:
        return OtsInfo(False, f"OTS-Datei unlesbar: {exc}")
    if dtf.file_digest != hashlib.sha256(data).digest():
        return OtsInfo(False, "OTS-Nachweis passt nicht zum aktuellen Manifest (Manifest verändert?).")
    pending = sorted({a.uri for _, a in dtf.timestamp.all_attestations() if isinstance(a, PendingAttestation)})
    heights = bitcoin_heights(dtf)
    return OtsInfo(True, state.summary(), pending, heights)
