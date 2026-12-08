"""Application wiring: an ``Archive`` with the Phase-2/3 extensions attached.

``Archive`` itself (Phase 1 core) knows nothing about the network or OCR.
This module attaches:

* one post-ingest step doing, in this order: RFC 3161 timestamps of the new
  manifest (``timestamps``), OpenTimestamps submission (``ots``), text
  recognition (``fulltext``, Phase 3; after the timestamps so the time of
  storage is proven as early as possible) and the daily log seal
  (``seals.seal_if_due``, so it also covers the OCR log entry) and, last,
  the off-site backup on kDrive (``backup``, Phase 5; after the timestamps so
  the tokens and the seal are uploaded together with the Beleg) - each best
  effort, failures become warnings on the ``IngestResult``;
* verify check: log seals (``seals.verify_seals``) for ``verify_log``.

``run_maintenance`` is what the app does at every start (and the CLI command
``stamp-pending``): retry missing TSA tokens, stamp/upgrade OTS proofs,
recognise text of Belege without text, Phase 6: the yearly re-seal when due
and the full verification when due (every 30 days, kDrive comparison
yearly; GeBüV Art. 10), seal the log if due, upload everything not yet
backed up to the kDrive. 1.1: ``seal_on_exit`` seals the newest log entries
when the GUI closes and after CLI commands that wrote to the log (best effort,
see ``seals.seal_on_exit``). The CLI and the
GUI open archives only through here (the GUI runs ``run_maintenance`` in a
background thread and shows its ``progress`` messages in the status bar).
Network functions are injectable so tests never touch the real network.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import backup, fulltext, ots, reseal, seals, timestamps, verification
from .archive import Archive, IngestResult
from .backup import BackupReport, RemoteFactory
from .credentials import CredentialStore
from .ots import CalendarFactory, OtsReport, default_calendar
from .seals import SealResult
from .timestamps import PendingReport, Sleep, Stamper
from .tsa import Transport, http_post

_logger = logging.getLogger(__name__)


@dataclass
class Network:
    """The injectable network layer (real by default)."""

    transport: Transport = http_post
    sleep: Sleep = time.sleep
    calendar_factory: CalendarFactory = default_calendar
    # Phase 5 backup: kDrive API transport factory and secret store (None =
    # Windows Credential Manager). Tests inject a local fake API and a memory store.
    kdrive_factory: RemoteFactory = backup.default_remote
    credentials: CredentialStore | None = None


def _post_ingest_step(network: Network) -> Callable[[Archive, IngestResult], None]:
    def timestamps_ots_ocr_seal(archive: Archive, result: IngestResult) -> None:
        # One Stamper for the whole step: a TSA that just timed out for the
        # Beleg is not contacted again for the seal (an offline ingest costs
        # one timeout per TSA, not two), and the Sectigo spacing is shared.
        stamper = Stamper(archive, transport=network.transport, sleep=network.sleep)
        ots_client = ots.OtsClient(archive, calendar_factory=network.calendar_factory)
        parts: list[tuple[str, Callable[[], None]]] = [
            ("Zeitstempel", lambda: timestamps.stamp_new_beleg(stamper, result)),
            ("OpenTimestamps", lambda: ots.stamp_new_beleg(ots_client, result)),
            ("Texterkennung", lambda: fulltext.ocr_new_beleg(archive, result)),
            ("Protokoll-Siegel", lambda: seals.seal_after_ingest(stamper, result)),
            # Last: the upload includes the tokens, the OTS proof and the seal.
            ("Backup", lambda: backup.backup_new_beleg(archive, result, client_factory=network.kdrive_factory,
                                                        store=network.credentials)),
        ]
        for label, part in parts:
            try:
                part()
            except Exception as exc:
                # Never undo or block the ingest; the work is retried later.
                result.warnings.append(f"{label}: {exc} (wird später nachgeholt).")

    return timestamps_ots_ocr_seal


def _extensions(network: Network) -> dict[str, Any]:
    return {"post_ingest_steps": [_post_ingest_step(network)], "verify_checks": [seals.verify_seals]}


def open_archive(root: str | os.PathLike[str] | None = None, *, network: Network | None = None, **kwargs: Any) -> Archive:
    """Open an existing archive with timestamps, OTS and seals attached."""
    return Archive.open(root, **_extensions(network or Network()), **kwargs)


def init_archive(root: str | os.PathLike[str] | None = None, *, network: Network | None = None, **kwargs: Any) -> Archive:
    """Create a new archive (with default settings) and install the TSA trust anchors."""
    archive = Archive.init(root, **_extensions(network or Network()), **kwargs)
    timestamps.install_trust_anchors(archive)
    return archive


def make_stamper(archive: Archive, *, network: Network | None = None) -> Stamper:
    """A ``Stamper`` using the (injectable) network layer."""
    network = network or Network()
    return Stamper(archive, transport=network.transport, sleep=network.sleep)


@dataclass
class MaintenanceReport:
    """What ``run_maintenance`` did."""

    timestamps: PendingReport
    ots: OtsReport
    ocr: fulltext.OcrPendingReport
    seal: SealResult | None
    backup: BackupReport
    reseal: reseal.ResealResult | None = None  # Phase 6: yearly re-seal (None = not due)
    reseal_error: str | None = None
    verification: verification.VerificationResult | None = None  # Phase 6: full check (None = not due)
    verification_error: str | None = None


def run_maintenance(
    archive: Archive,
    *,
    network: Network | None = None,
    force_seal: bool = False,
    progress: Callable[[str], None] | None = None,
) -> MaintenanceReport:
    """App start / CLI ``stamp-pending``: retry TSA tokens, OTS stamp+upgrade, OCR, seal if due, backup.

    ``progress`` (optional) receives a short German description before each
    step (called from the thread running the maintenance).
    """
    network = network or Network()

    def step(text: str) -> None:
        if progress is not None:
            progress(text)

    stamper = make_stamper(archive, network=network)
    step("Zeitstempel nachholen")
    pending = timestamps.stamp_pending(archive, stamper)
    step("OpenTimestamps einreichen/aktualisieren")
    ots_report = ots.process_pending(archive, ots.OtsClient(archive, calendar_factory=network.calendar_factory))
    # Local work, no network: text of Belege that have none yet (or lost it).
    step("Texterkennung nachholen")
    ocr_report = fulltext.ocr_pending(archive)
    # Phase 6: yearly re-seal (long-term validity) - before the verification, which checks it.
    step("Re-Siegel (falls fällig)")
    reseal_result, reseal_error = None, None
    try:
        reseal_result = reseal.reseal_if_due(archive, stamper=stamper)
    except Exception as exc:  # e.g. a modified file: never reseal it; reported, retried next run
        reseal_error = str(exc)
    # Phase 6: regular full check (GeBüV Art. 10), every 30 days; kDrive comparison yearly.
    step("Archivprüfung (falls fällig)")
    verify_result, verify_error = None, None
    try:
        verify_result = verification.run_if_due(archive, network=network, progress=progress)
    except Exception as exc:
        verify_error = str(exc)
    # Seal last, so the seal also covers the entries written above. The same
    # Stamper keeps the per-run "unreachable" memory and the Sectigo spacing.
    step("Protokoll versiegeln (falls fällig)")
    seal = seals.seal_log(archive, stamper=stamper) if force_seal else seals.seal_if_due(archive, stamper=stamper)
    # Backup after everything else, so new tokens, proofs and the seal go along.
    step("Backup auf kDrive")
    backup_report = run_backup(archive, network=network, progress=progress)
    return MaintenanceReport(pending, ots_report, ocr_report, seal, backup_report, reseal_result, reseal_error,
                             verify_result, verify_error)


def run_backup(
    archive: Archive,
    *,
    network: Network | None = None,
    progress: Callable[[str], None] | None = None,
    wait_s: float = 0.0,
) -> BackupReport:
    """Upload everything pending to the kDrive ("Jetzt sichern", CLI ``backup``, maintenance)."""
    network = network or Network()
    return backup.run_backup(archive, client_factory=network.kdrive_factory, store=network.credentials,
                             progress=progress, wait_s=wait_s)  # fmt: skip


def seal_on_exit(archive: Archive, *, network: Network | None = None) -> SealResult | None:
    """1.1: seal entries newer than the last seal when the GUI closes / a CLI command ends.

    Best effort (``seals.seal_on_exit``: one token, short timeouts, no waiting
    for the Sectigo spacing). Never raises: quitting must not fail because of
    the seal; a problem is logged here and the seal is retried at the next start.
    """
    network = network or Network()
    try:
        return seals.seal_on_exit(archive, transport=network.transport, sleep=network.sleep)
    except Exception as exc:  # e.g. the archive is locked by another process
        _logger.warning("Protokoll-Siegel beim Beenden nicht möglich: %s", exc)
        return None
