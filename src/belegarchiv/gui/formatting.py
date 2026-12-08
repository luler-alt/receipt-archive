"""Display formats and German labels for the GUI (pure functions, no Qt).

Swiss conventions: dates ``TT.MM.JJJJ``, amounts with apostrophe as thousands
separator and a dot as decimal separator (``1'234.50``), "ss" instead of
"ß". Values are only *formatted* here; parsing/validation of user input is
always done by ``manifest.validate_field`` (which accepts ``1'234.50``,
``1234,50``, ``TT.MM.JJJJ`` …).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from .. import backup, fulltext, timestamps
from ..manifest import field_label
from ..timeutil import ZURICH

SOURCE_LABELS = {
    "digital_original": "Digitales Original",
    "scan_papier": "Scan von Papier",
    "foto_papier": "Foto von Papier",
}

STAMP_LABELS = {
    timestamps.LEVEL_COMPLETE: "vollständig",
    timestamps.LEVEL_PARTIAL: "teilweise",
    timestamps.LEVEL_PENDING: "ausstehend",
}
# Colour key per timestamp level (see icons.status_icon).
STAMP_COLORS = {
    timestamps.LEVEL_COMPLETE: "green",
    timestamps.LEVEL_PARTIAL: "yellow",
    timestamps.LEVEL_PENDING: "red",
}
OCR_LABELS = {
    fulltext.LEVEL_DONE: "erkannt",
    fulltext.LEVEL_PENDING: "ausstehend",
    fulltext.LEVEL_FAILED: "fehlgeschlagen",
}
OCR_COLORS = {fulltext.LEVEL_DONE: "green", fulltext.LEVEL_PENDING: "grey", fulltext.LEVEL_FAILED: "orange"}
# Phase 5: backup state per Beleg and "Papier darf entsorgt werden".
BACKUP_LABELS = {
    backup.LEVEL_DONE: "gesichert",
    backup.LEVEL_PENDING: "ausstehend",
    backup.LEVEL_CONFLICT: "Konflikt",
}
BACKUP_COLORS = {backup.LEVEL_DONE: "green", backup.LEVEL_PENDING: "grey", backup.LEVEL_CONFLICT: "red"}
DISPOSAL_LABELS = {
    backup.DISPOSAL_ALLOWED: "✓ entsorgbar",
    backup.DISPOSAL_KEEP: "⏳ aufbewahren",
    backup.DISPOSAL_DIGITAL: "—",
}
DISPOSAL_COLORS = {backup.DISPOSAL_ALLOWED: "green", backup.DISPOSAL_KEEP: "yellow", backup.DISPOSAL_DIGITAL: "grey"}

EVENT_LABELS = {
    "archive_initialized": "Archiv angelegt",
    "beleg_archived": "Beleg archiviert",
    "duplicate_rejected": "Duplikat abgelehnt",
    "ingest_failed": "Archivierung fehlgeschlagen",
    "metadata_corrected": "Angabe korrigiert",
    "annotation_set": "Buchungsreferenz gesetzt",
    "beleg_opened": "Original geöffnet",
    "index_rebuilt": "Suchindex neu aufgebaut",
    "chain_verified": "Protokoll geprüft",
    "timestamp_obtained": "Zeitstempel erhalten",
    "timestamp_failed": "Zeitstempel fehlgeschlagen",
    "clock_skew_detected": "PC-Uhr weicht ab",
    "log_sealed": "Protokoll versiegelt",
    "ots_stamped": "OpenTimestamps eingereicht",
    "ots_upgraded": "OpenTimestamps in Bitcoin verankert",
    "ots_failed": "OpenTimestamps fehlgeschlagen",
    "ocr_completed": "Text erkannt",
    "ocr_failed": "Texterkennung fehlgeschlagen",
    "paper_scan_confirmed": "Scan als vollständig bestätigt",
    "backup_configured": "Backup eingerichtet",
    "backup_confirmed": "Backup bestätigt",
    "backup_files_confirmed": "Backup bestätigt (Protokoll/Siegel)",
    "backup_conflict": "Backup-Konflikt",
    "backup_failed": "Backup fehlgeschlagen",
    "archive_verified": "Archiv geprüft (Prüfbericht)",
    "export_created": "Prüfpaket erstellt",
    "archive_resealed": "Re-Siegel erstellt",
    "note_added": "Notiz",
}

MONTHS = (
    "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
)  # fmt: skip


def format_date(iso: str | None) -> str:
    """``2026-11-28`` -> ``28.11.2026`` (empty for None; unknown formats unchanged)."""
    if not iso:
        return ""
    try:
        year, month, day = iso.split("-")
        return f"{int(day):02d}.{int(month):02d}.{int(year):04d}"
    except ValueError:
        return iso


def format_amount(value: str | Decimal | None) -> str:
    """``1234.5`` -> ``1'234.50``; empty for None; unparsable text unchanged."""
    if value is None or value == "":
        return ""
    try:
        number = Decimal(str(value).replace("'", "").replace("’", ""))
    except InvalidOperation:
        return str(value)
    sign = "-" if number < 0 else ""
    text = format(abs(number).quantize(Decimal("0.01")), "f")
    whole, _, cents = text.partition(".")
    groups = []
    while len(whole) > 3:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    groups.insert(0, whole)
    return f"{sign}{"'".join(groups)}.{cents}"


def format_money(currency: str | None, amount: str | None) -> str:
    """``CHF 1'234.50`` (empty if there is no amount)."""
    if amount is None or amount == "":
        return ""
    return f"{currency or ''} {format_amount(amount)}".strip()


def format_rate(rate: str | None) -> str:
    return f"{rate} %" if rate else ""


def parse_utc(text: str) -> datetime:
    return timestamps.parse_utc(text)


def format_ts_local(ts_utc: str | None, *, seconds: bool = False) -> str:
    """Log time (``...Z``) as Zurich local time ``TT.MM.JJJJ HH:MM[:SS]``."""
    if not ts_utc:
        return ""
    try:
        local = parse_utc(ts_utc).astimezone(ZURICH)
    except ValueError:
        return ts_utc
    return local.strftime("%d.%m.%Y %H:%M:%S" if seconds else "%d.%m.%Y %H:%M")


def format_field(name: str, value: Any, currency: str | None = None) -> str:
    """Current value of a field for display."""
    if value is None or value == "":
        return ""
    if name == "belegdatum":
        return format_date(value)
    if name in ("betrag", "mwst_betrag"):
        return format_money(currency, value) if currency else format_amount(value)
    if name == "mwst_satz":
        return format_rate(value)
    if name == "source":
        return SOURCE_LABELS.get(value, value)
    return str(value)


def input_value(name: str, value: Any) -> str:
    """A stored/suggested value as it is typed into the form (``28.11.2026``, ``1'099.95``)."""
    if value is None:
        return ""
    if name == "belegdatum":
        return format_date(value)
    if name in ("betrag", "mwst_betrag"):
        return format_amount(value)
    return str(value)


def size_text(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size} Bytes"


def event_details(entry: dict[str, Any]) -> str:
    """Short German description of a log entry's data for the log viewer."""
    event, data = entry["event"], entry.get("data") or {}
    if event == "beleg_archived":
        return f"SHA-256 {data['sha256'][:16]}…" + (f", ersetzt {data['supersedes']}" if data.get("supersedes") else "")
    if event in ("metadata_corrected", "annotation_set"):
        old = format_field(data["field"], data.get("old")) or "–"
        new = format_field(data["field"], data.get("new")) or "–"
        reason = f" (Grund: {data['reason']})" if data.get("reason") else ""
        return f"{field_label(data['field'])}: {old} → {new}{reason}"
    if event == "duplicate_rejected":
        return f"Datei {data.get('original_filename')} = {data.get('existing_id')}"
    if event == "ingest_failed":
        return str(data.get("reason", ""))
    if event in ("timestamp_obtained",):
        return f"{data.get('tsa')}: {format_ts_local(data.get('gen_time'), seconds=True)}"
    if event == "timestamp_failed":
        return f"{data.get('tsa')}: {data.get('error')}"
    if event == "clock_skew_detected":
        return f"{data.get('tsa')}: Abweichung {data.get('skew_s')} s"
    if event == "log_sealed":
        tsas = ", ".join(t.get("tsa", "") for t in data.get("tsas", []))
        return f"bis Eintrag {data.get('seq')} ({tsas})"
    if event in ("ots_stamped", "ots_upgraded", "ots_failed"):
        if event == "ots_upgraded":
            return "Block " + ", ".join(map(str, data.get("bitcoin_heights", [])))
        if event == "ots_failed":
            return f"{data.get('stage')}: {data.get('error')}"
        return f"{len(data.get('calendars', []))} Kalender"
    if event == "ocr_completed":
        return f"{data.get('chars')} Zeichen, {data.get('pages')} Seite(n) ({data.get('trigger')})"
    if event == "ocr_failed":
        return str(data.get("error", ""))
    if event == "chain_verified":
        return "in Ordnung" if data.get("ok") else f"FEHLER: {data.get('reason') or ''} ({data.get('problems')} Problem(e))"
    if event == "index_rebuilt":
        return f"{data.get('count')} Beleg(e), {data.get('reason')}"
    if event == "archive_initialized":
        return f"UUID {data.get('archive_uuid')}"
    if event == "backup_configured":
        if "drive_id" in data:
            space = {"private": "Privat", "team": "Gemeinsame Dokumente"}.get(data.get("space"), data.get("space"))
            return f"kDrive {data.get('drive_id')} · {space}/{data.get('folder')}"
        return f"{data.get('host')}{data.get('remote_folder')} (WebDAV, Version 0.5.0)"
    if event in ("backup_confirmed", "backup_files_confirmed"):
        files = data.get("files", [])
        names = ", ".join(f.get("path", "").rsplit("/", 1)[-1] for f in files[:4]) + (" …" if len(files) > 4 else "")
        return f"{len(files)} Datei(en): {names}"
    if event == "backup_conflict":
        return f"{data.get('path')} weicht auf dem kDrive ab (nicht überschrieben)"
    if event == "backup_failed":
        return f"{data.get('target')}: {data.get('error')}"
    if event == "archive_verified":
        counts = data.get("counts") or {}
        scope = " inkl. kDrive-Vergleich" if data.get("scope") == "lokal+kdrive" else ""
        # 1.1: Warnungen are named, never summarised as "in Ordnung"
        if not data.get("ok"):
            verdict = "FEHLER gefunden"
        elif data.get("time_proof_ok") is False:
            verdict = "keine Fehler, Zeitnachweis lückenhaft"
        elif counts.get("Warnung", 0):
            verdict = "keine Fehler, aber Warnungen"
        else:
            verdict = "in Ordnung"
        return (f"{verdict}{scope}: {data.get('belege')} Beleg(e), {counts.get('Fehler', 0)} Fehler, "
                f"{counts.get('Warnung', 0)} Warnung(en), {counts.get('Hinweis', 0)} Hinweis(e)")  # fmt: skip
    if event == "export_created":
        span = data.get("range") or {}
        return (f"{data.get('count')} Beleg(e), {format_date(span.get('from'))} – {format_date(span.get('to'))} "
                f"({span.get('basis')}), {data.get('file')} auf {data.get('target_dir_kind')}")  # fmt: skip
    if event == "archive_resealed":
        tsas = ", ".join(t.get("tsa", "") for t in data.get("tsas", []))
        return f"{data.get('entries')} Dateien ({tsas}); Grund: {data.get('reason')}"
    if event == "note_added":
        return " / ".join(line.strip() for line in str(data.get("text", "")).splitlines() if line.strip())
    return ""


def entry_beleg_id(entry: dict[str, Any]) -> str:
    """The Beleg ID a log entry is about ('' if none; seals and other targets are not Belege)."""
    data = entry.get("data") or {}
    if entry["event"] == "duplicate_rejected":
        return data.get("existing_id") or ""
    if data.get("target") not in (None, timestamps.TARGET_MANIFEST):
        return ""
    value = data.get("id")
    return value if isinstance(value, str) else ""
