"""Prüfpaket: audit export for a tax audit, the Treuhänder or an external auditor.

A Prüfpaket is a ZIP file (or a folder) that an auditor can check on any
Windows PC **without installing anything** (GeBüV Art. 6: the records must be
made available and readable for inspection; Art. 7/9/10). It contains, in
the archive's own layout so every path in the log stays valid::

    Pruefpaket_<Zeitraum>_<Zeit>/
        LIESMICH.txt              what is inside, how to check it (German)
        INHALT.csv                one line per Beleg (Excel CH: ";", UTF-8 with BOM)
        pruefen.ps1               stand-alone check, Windows PowerShell 5.1+
        pruefen.py                the same check for Python 3.8+ (standard library only)
        Pruefanleitung.md/.html   the auditor's guide
        PRUEFSUMMEN.sha256        SHA-256 of every file of the package ("<hash> *<path>")
        paket.json                selection, Beleg IDs, log head, creation time,
                                  grace period of the time proof (1.1.1)
        archiv/YYYY/MM/<ID>/      the selected Belege: original, manifest, *.tsr, *.ots
        log/YYYY-MM.jsonl         the COMPLETE log up to the export (the chain needs every month)
        log/seals/, log/reseals/  all seals and re-seals with their timestamp tokens
        tsa-certs/                trust anchors and certificates of the TSAs
        pruefberichte/YYYY/       the newest Prüfbericht (.txt + .json)

Selection: one business year (``--jahr``; the business-year end comes from
``settings.retention``) or a date range, by Belegdatum (current value after
corrections) or by archiving date. Corrections and annotations stay visible:
``INHALT.csv`` shows the current values and "Korrekturen ja (n)", the full
history is in the log. The ZIP gets a sidecar ``<zip>.sha256``. The export
is logged as ``export_created`` {range, count, kind, file, zip_sha256,
target_dir_kind} - the name of the file, never the private target path.

1.1: the check scripts travel inside the package they check, so whoever
could forge the package could also forge the scripts. ``script_hashes()``
gives the SHA-256 of ``pruefen.ps1`` / ``pruefen.py`` of this release; they
are published in docs/Pruefanleitung.md and in the (signed, on paper)
Verfahrensdokumentation, and shown with the export result so the owner can
hand them to the auditor separately. The auditor compares them
(``Get-FileHash``) or uses an own copy of the scripts.
Nothing in the archive is changed besides that log entry (and, if requested,
the Prüfbericht of a check run right before the export). The target folder
must lie outside the archive.
"""

from __future__ import annotations

import csv
import ctypes
import html
import io
import json
import math
import os
import re
import sys
import threading
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import __version__, auditlog, config, evidence, ids, timestamps
from .errors import BelegarchivError, ValidationError
from .hashing import CHUNK_SIZE, sha256_bytes
from .retention import RetentionSettings, business_year_end, retention_until
from .timeutil import format_utc, to_zurich

if TYPE_CHECKING:
    from .app import Network
    from .archive import Archive
    from .verification import VerificationResult

BASIS_BELEGDATUM = "belegdatum"
BASIS_ARCHIVED = "archivierungsdatum"
KIND_ZIP = "zip"
KIND_FOLDER = "ordner"
PACKAGE_SCHEMA = "belegarchiv.pruefpaket/1"
AUDITKIT_DIR = Path(__file__).resolve().with_name("auditkit")
GUIDE_NAME = "Pruefanleitung.md"
AUDIT_SCRIPTS = ("pruefen.ps1", "pruefen.py")
CHECKSUMS_NAME = "PRUEFSUMMEN.sha256"

SOURCE_LABELS = {"digital_original": "Digitales Original", "scan_papier": "Scan von Papier",
                 "foto_papier": "Foto von Papier"}  # fmt: skip
CSV_COLUMNS = (
    "ID", "Belegdatum", "Lieferant", "Betrag", "Währung", "MWST-Betrag", "MWST-Satz", "Kategorie",
    "Buchungsreferenz", "Notiz", "Quelle", "archiviert am", "SHA-256", "Zeitstempel-Status", "Korrekturen",
    "Aufbewahrungspflicht bis", "Ersetzt Beleg", "Ersetzt durch", "Ordner im Paket",
)  # fmt: skip
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


class ExportCancelled(BelegarchivError):
    """The user cancelled the export; nothing was written to the target or logged."""


@dataclass(frozen=True)
class Selection:
    """Which Belege go into the package."""

    date_from: date
    date_to: date
    basis: str = BASIS_BELEGDATUM
    label: str = ""

    def describe(self) -> str:
        what = "Belegdatum" if self.basis == BASIS_BELEGDATUM else "Archivierungsdatum"
        return f"{self.label or 'Zeitraum'}: {self.date_from:%d.%m.%Y} – {self.date_to:%d.%m.%Y} (nach {what})"

    def log_data(self) -> dict[str, str]:
        return {"basis": self.basis, "from": self.date_from.isoformat(), "to": self.date_to.isoformat()}


def business_year(year: int, settings: RetentionSettings | None = None, basis: str = BASIS_BELEGDATUM) -> Selection:
    """Business year ``year`` = the business year that ends in calendar year ``year``."""
    settings = settings or RetentionSettings()
    end = date(year, settings.month, settings.day)
    start = business_year_end(date(year - 1, settings.month, settings.day), settings) + timedelta(days=1)
    label = f"Geschäftsjahr {year}"
    return Selection(start, end, basis, label)


def date_range(date_from: str | date, date_to: str | date, basis: str = BASIS_BELEGDATUM) -> Selection:
    from .manifest import validate_field

    start = date.fromisoformat(validate_field("belegdatum", date_from)) if isinstance(date_from, str) else date_from
    end = date.fromisoformat(validate_field("belegdatum", date_to)) if isinstance(date_to, str) else date_to
    if end < start:
        raise ValidationError("Das Enddatum liegt vor dem Anfangsdatum.")
    return Selection(start, end, basis, "Zeitraum")


@dataclass
class ExportResult:
    """What ``create_pruefpaket`` produced."""

    path: Path
    kind: str
    selection: Selection
    ids: list[str]
    files: int = 0
    sha256: str | None = None  # of the ZIP (KIND_ZIP) or of PRUEFSUMMEN.sha256 (KIND_FOLDER)
    sidecar: Path | None = None
    log_seq: int | None = None
    verification: VerificationResult | None = None
    warnings: list[str] = field(default_factory=list)
    # 1.1: SHA-256 of the check scripts put into the package (to hand over separately)
    script_hashes: dict[str, str] = field(default_factory=dict)

    @property
    def count(self) -> int:
        return len(self.ids)


# ------------------------------------------------------------------ helpers


def docs_dir() -> Path | None:
    """``docs/`` with the Prüfanleitung: ``<bundle>/docs`` when frozen, ``<product>/docs`` from source."""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "docs")
    candidates.append(Path(__file__).resolve().parents[2] / "docs")
    return next((c for c in candidates if (c / GUIDE_NAME).is_file()), None)


def target_dir_kind(path: Path) -> str:
    """Kind of drive of the target (for the log; the private path itself is not logged)."""
    if os.name != "nt":
        return "unbekannt"
    anchor = Path(path).resolve().anchor
    if anchor.startswith("\\\\"):
        return "Netzwerkfreigabe"
    try:
        kind = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(anchor))  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return "unbekannt"
    return {2: "Wechseldatenträger", 3: "lokaler Datenträger", 4: "Netzlaufwerk", 5: "CD/DVD",
            6: "RAM-Disk"}.get(kind, "unbekannt")  # fmt: skip


def _csv_text(value: str | None) -> str:
    """Text cell for Excel; a leading =, +, -, @ would be run as a formula (CSV injection), so it is quoted."""
    text = value or ""
    return "'" + text if text.startswith(_FORMULA_START) else text


def _swiss_date(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return date.fromisoformat(iso).strftime("%d.%m.%Y")
    except ValueError:
        return iso


def inhalt_csv(rows: list[dict[str, Any]]) -> bytes:
    """``INHALT.csv``: ``;``-separated, CRLF, UTF-8 with BOM (Excel in Switzerland opens it directly).

    Amounts with a decimal point and no thousands separator (``1234.50``):
    the Swiss number format, so Excel (de-CH) reads them as numbers; dates as
    ``TT.MM.JJJJ``.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        writer.writerow([row.get(column, "") for column in CSV_COLUMNS])
    return b"\xef\xbb\xbf" + buffer.getvalue().encode("utf-8")


def markdown_html(text: str, title: str) -> str:
    """Small Markdown -> HTML conversion for the guide (headings, lists, tables, code, emphasis, links)."""

    def inline(line: str) -> str:
        parts = re.split(r"(`[^`]*`)", line)
        out = []
        for part in parts:
            if part.startswith("`") and part.endswith("`") and len(part) >= 2:
                out.append(f"<code>{html.escape(part[1:-1])}</code>")
                continue
            part = html.escape(part)
            part = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", part)
            part = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", part)
            part = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', part)
            part = re.sub(r"(?<![\"'>=])(https?://[^\s<)]+)", r'<a href="\1">\1</a>', part)
            out.append(part)
        return "".join(out)

    lines = text.splitlines()
    out = [(f"<!DOCTYPE html>\n<html lang=\"de\"><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title>"
           "<style>body{font-family:Segoe UI,Arial,sans-serif;max-width:60em;margin:2em auto;line-height:1.45}"
           "pre{background:#f4f4f4;padding:.6em;overflow-x:auto}code{background:#f4f4f4}"
           "table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:.2em .5em}</style></head><body>")]  # fmt: skip
    i = 0
    paragraph: list[str] = []
    list_tag: str | None = None

    def flush() -> None:
        nonlocal list_tag
        if paragraph:
            out.append("<p>" + inline(" ".join(paragraph)) + "</p>")
            paragraph.clear()
        if list_tag:
            out.append(f"</{list_tag}>")
            list_tag = None

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            flush()
            block = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            out.append("<pre><code>" + html.escape("\n".join(block)) + "</code></pre>")
        elif re.match(r"^#{1,6} ", stripped):
            flush()
            level = len(stripped) - len(stripped.lstrip("#"))
            out.append(f"<h{level}>{inline(stripped[level:].strip())}</h{level}>")
        elif stripped.startswith("|") and stripped.endswith("|"):
            flush()
            table = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                table.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            i -= 1
            out.append("<table>")
            for number, cells in enumerate(table):
                if number == 1 and all(re.fullmatch(r":?-+:?", c) for c in cells):
                    continue
                tag = "th" if number == 0 else "td"
                out.append("<tr>" + "".join(f"<{tag}>{inline(c)}</{tag}>" for c in cells) + "</tr>")
            out.append("</table>")
        elif re.match(r"^(\*|-|\d+\.) ", stripped):
            if paragraph:
                out.append("<p>" + inline(" ".join(paragraph)) + "</p>")
                paragraph.clear()
            tag = "ol" if stripped[0].isdigit() else "ul"
            if list_tag != tag:
                if list_tag:
                    out.append(f"</{list_tag}>")
                out.append(f"<{tag}>")
                list_tag = tag
            out.append("<li>" + inline(re.sub(r"^(\*|-|\d+\.) ", "", stripped)) + "</li>")
        elif not stripped:
            flush()
        elif list_tag and line.startswith((" ", "\t")):
            out[-1] = out[-1][: -len("</li>")] + " " + inline(stripped) + "</li>"
        else:
            paragraph.append(stripped)
        i += 1
    flush()
    out.append("</body></html>\n")
    return "\n".join(out)


def _stamp_text(record: evidence.BelegRecord, required: int) -> str:
    count = len(record.tokens)
    level = timestamps.LEVEL_COMPLETE if count >= required else (timestamps.LEVEL_PARTIAL if count else timestamps.LEVEL_PENDING)
    names = ", ".join(sorted(record.tokens)) or "keine"
    ots = " + OpenTimestamps (Bitcoin)" if record.ots_heights else (" + OpenTimestamps (ausstehend)" if record.ots_hashes else "")
    return f"{level} ({count}/{required}: {names}){ots}"


def _readme(selection: Selection, count: int, created: datetime, head: auditlog.LogHead, name: str) -> str:
    return f"""PRÜFPAKET BELEGARCHIV
=====================

{selection.describe()}
Belege: {count}
Erstellt: {to_zurich(created):%d.%m.%Y %H:%M} (Zürich) mit Belegarchiv {__version__}
Protokollstand: seq {head.seq}, entry_hash {head.entry_hash}

Inhalt
------
INHALT.csv            Liste der Belege (für Excel: Semikolon, UTF-8). Angaben im aktuellen
                      Stand; «Korrekturen: ja» = im Protokoll nachträglich korrigiert.
archiv/               die Belege: Original (bitgenau), manifest.json, Zeitstempel (*.tsr),
                      OpenTimestamps-Nachweis (*.ots)
log/                  das VOLLSTÄNDIGE Protokoll (Hashkette), die Siegel und Re-Siegel
tsa-certs/            Stammzertifikate und Zertifikate der Zeitstempelstellen
pruefberichte/        der neueste Prüfbericht des Programms
Pruefanleitung.html   Anleitung für die unabhängige Prüfung (auch als .md)
pruefen.ps1           Prüfskript für Windows (keine Installation nötig)
pruefen.py            dasselbe für Python 3.8 oder neuer (nur Standardbibliothek)
PRUEFSUMMEN.sha256    SHA-256 jeder Datei dieses Pakets
paket.json            Angaben zum Paket (maschinenlesbar)

Prüfen (Windows)
----------------
1. Das ZIP entpacken (rechte Maustaste > Alle extrahieren).
2. Im entpackten Ordner ({name}) in der Adresszeile des Explorers «powershell» eingeben
   und Enter drücken. Dann:

   powershell -NoProfile -ExecutionPolicy Bypass -File .\\pruefen.ps1

   Ist OpenSSL installiert (z.B. mit Git for Windows), werden zusätzlich alle
   Zeitstempel kryptografisch geprüft:

   powershell -NoProfile -ExecutionPolicy Bypass -File .\\pruefen.ps1 -OpenSsl "C:\\Program Files\\Git\\usr\\bin\\openssl.exe"

   Ohne OpenSSL prüft pruefen.ps1 die Zeitstempel mit den Bordmitteln von Windows (.NET).

3. Am Ende steht «ERGEBNIS: BESTANDEN», «ERGEBNIS: BESTANDEN MIT WARNUNGEN»,
   «ERGEBNIS: NICHT VOLLSTÄNDIG GEPRÜFT» (Zeitstempel-Signaturen nicht geprüft) oder
   «ERGEBNIS: NICHT BESTANDEN» mit den Gründen. Die Zeile «ZEITNACHWEIS» darüber sagt,
   seit wann der Zeitpunkt der Speicherung lückenlos durch Zeitstempel belegt ist.

Wichtig: Die Prüfskripte liegen im Paket, das sie prüfen. Vor dem Ausführen ihren
SHA-256 (Get-FileHash .\\pruefen.ps1) mit den Werten vergleichen, die die Firma separat
mitteilt bzw. die in ihrer unterschriebenen Verfahrensdokumentation stehen - oder eigene
Kopien der Skripte verwenden (Pruefanleitung.html, Abschnitt 7).

Mit Python: python pruefen.py   (Optionen: --openssl PFAD; ohne OpenSSL: NICHT VOLLSTÄNDIG GEPRÜFT)

Einzelheiten und Befehle für eine Prüfung von Hand: Pruefanleitung.html, Abschnitt 7.
"""


# --------------------------------------------------------------------- main


def select_belege(archive: Archive, selection: Selection, entries: list[dict[str, Any]]) -> list[Any]:
    """Current views of the Belege in the selection, in ID order."""
    chosen = []
    for view in archive.views(entries).values():
        if selection.basis == BASIS_ARCHIVED:
            day = to_zurich(timestamps.parse_utc(view.manifest["archived_at_utc"])).date()
        else:
            value = view.fields.get("belegdatum")
            if not value:
                continue
            day = date.fromisoformat(value)
        if selection.date_from <= day <= selection.date_to:
            chosen.append(view)
    return sorted(chosen, key=lambda v: ids.sort_key(v.id))


def _check_target(archive: Archive, target_dir: Path) -> Path:
    target = Path(target_dir).expanduser().resolve()
    root = archive.root.resolve()
    if target == root or root in target.parents:
        raise ValidationError("Das Prüfpaket darf nicht im Archiv-Ordner gespeichert werden; bitte einen anderen Ordner wählen.")
    if target.exists() and not target.is_dir():
        raise ValidationError(f"{target} ist kein Ordner.")
    target.mkdir(parents=True, exist_ok=True)
    return target


def create_pruefpaket(
    archive: Archive,
    target_dir: str | os.PathLike[str],
    selection: Selection,
    *,
    as_zip: bool = True,
    verify_first: bool = False,
    network: Network | None = None,
    progress: Callable[[str], None] | None = None,
    cancel: Callable[[], bool] | threading.Event | None = None,
) -> ExportResult:
    """Create the Prüfpaket in ``target_dir`` and log ``export_created``."""
    if isinstance(cancel, threading.Event):
        cancel = cancel.is_set

    def say(text: str) -> None:
        if cancel is not None and cancel():
            raise ExportCancelled("Prüfpaket abgebrochen; es wurde nichts gespeichert.")
        if progress is not None:
            progress(text)

    target = _check_target(archive, Path(target_dir))
    guide_dir = docs_dir()
    if guide_dir is None:
        raise BelegarchivError("Die Prüfanleitung (docs/Pruefanleitung.md) wurde nicht gefunden; Programm neu installieren.")
    verification_result = None
    if verify_first:
        from . import verification

        say("Archiv wird geprüft (Prüfbericht für das Paket)")
        verification_result = verification.verify_archive(
            archive, network=network, cancel=cancel,
            progress=(lambda p: progress(f"Archivprüfung: {p.text}")) if progress else None)  # fmt: skip
        if verification_result.cancelled:
            raise ExportCancelled("Prüfpaket abgebrochen; es wurde nichts gespeichert.")

    # Snapshot of the log and all log-related files under the lock (they may grow meanwhile).
    say("Protokoll und Siegel werden gelesen")
    with archive.locked():
        entries = list(archive.log_entries())
        head = archive.log_head()
        snapshot: dict[str, bytes] = {}
        for path in auditlog.month_files(archive.log_dir):
            snapshot[evidence.rel(archive, path)] = path.read_bytes()
    facts = evidence.LogFacts.from_entries(entries)
    views = select_belege(archive, selection, entries)
    if not views:
        raise ValidationError(f"Keine Belege im gewählten Bereich ({selection.describe()}).")
    try:
        retention_settings = RetentionSettings.from_archive(archive)
    except BelegarchivError:
        retention_settings = RetentionSettings()
    ts_settings = timestamps.TimestampSettings.from_archive(archive)
    required = ts_settings.required_tokens

    # Files of the package: (relative path in the package) -> source path or bytes
    sources: dict[str, Path | bytes] = dict(snapshot)
    for item in evidence.seal_files(facts) + evidence.reseal_files(facts) + evidence.certificate_files(archive):
        if (archive.root / item.path).is_file():
            sources[item.path] = archive.root / item.path
    if facts.reports:
        for item in facts.reports[-1]["data"].get("report_files", []):
            if (archive.root / item["path"]).is_file():
                sources[item["path"]] = archive.root / item["path"]
    rows = []
    for view in views:
        record = facts.belege[view.id]
        folder_rel = evidence.rel(archive, archive.beleg_dir(view.id))
        for item in evidence.beleg_files(archive, record):  # only evidence: no unlogged leftovers
            if (archive.root / item.path).is_file():
                sources[item.path] = archive.root / item.path
        belegdatum = view.fields.get("belegdatum")
        rows.append({
            "ID": view.id,
            "Belegdatum": _swiss_date(belegdatum),
            "Lieferant": _csv_text(view.fields.get("lieferant")),
            "Betrag": view.fields.get("betrag") or "",
            "Währung": view.fields.get("waehrung") or "",
            "MWST-Betrag": view.fields.get("mwst_betrag") or "",
            "MWST-Satz": view.fields.get("mwst_satz") or "",
            "Kategorie": _csv_text(view.fields.get("kategorie")),
            "Buchungsreferenz": _csv_text(view.fields.get("buchungsreferenz")),
            "Notiz": _csv_text(view.fields.get("notiz")),
            "Quelle": SOURCE_LABELS.get(view.source, view.source),
            "archiviert am": to_zurich(timestamps.parse_utc(view.manifest["archived_at_utc"])).strftime("%d.%m.%Y %H:%M:%S"),
            "SHA-256": view.manifest["sha256"],
            "Zeitstempel-Status": _stamp_text(record, required),
            "Korrekturen": f"ja ({len(view.history)})" if view.history else "nein",
            "Aufbewahrungspflicht bis": f"{retention_until(belegdatum, retention_settings):%d.%m.%Y}" if belegdatum else "",
            "Ersetzt Beleg": view.manifest.get("supersedes") or "",
            "Ersetzt durch": view.superseded_by or "",
            "Ordner im Paket": folder_rel,
        })  # fmt: skip

    created = archive.now()
    stamp = to_zurich(created).strftime("%Y-%m-%d_%H%M%S")
    label = (f"Geschaeftsjahr-{selection.date_to.year}" if selection.label.startswith("Geschäftsjahr")
             else f"{selection.date_from:%Y%m%d}-{selection.date_to:%Y%m%d}")  # fmt: skip
    name = f"Pruefpaket_{label}_{stamp}"
    guide = (guide_dir / GUIDE_NAME).read_text(encoding="utf-8")
    sources["LIESMICH.txt"] = _readme(selection, len(views), created, head, name).replace("\n", "\r\n").encode("utf-8")
    sources["INHALT.csv"] = inhalt_csv(rows)
    sources[GUIDE_NAME] = guide.encode("utf-8")
    sources["Pruefanleitung.html"] = markdown_html(guide, "Prüfanleitung Belegarchiv").encode("utf-8")
    for script in AUDIT_SCRIPTS:
        sources[script] = (AUDITKIT_DIR / script).read_bytes()
    sources["paket.json"] = (json.dumps({
        "schema": PACKAGE_SCHEMA,
        "created_at_utc": format_utc(created),
        "app_version": __version__,
        "archive_uuid": config.load_config(archive.root).get("archive_uuid"),
        "selection": {**selection.log_data(), "label": selection.label},
        "count": len(views),
        "belege": [v.id for v in views],
        "log_head": {"seq": head.seq, "entry_hash": head.entry_hash},
        "pruefbericht": facts.reports[-1]["data"].get("report_files") if facts.reports else None,
        # 1.1.1: the grace period of the time proof as set in config.json (which
        # is not part of the package: it names the kDrive target). The scripts
        # keep their fixed 7 days and only mention a deviation (Hinweis).
        "time_proof_grace": {"configured": _json_safe(ts_settings.proof_grace_configured),
                             "effective": ts_settings.proof_grace_days,
                             "default": timestamps.PROOF_GRACE_DEFAULT_DAYS},
    }, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")  # fmt: skip

    # Checksums of every file (computed while writing; PRUEFSUMMEN itself is not listed).
    order = sorted(sources)
    result = ExportResult(target / (f"{name}.zip" if as_zip else name), KIND_ZIP if as_zip else KIND_FOLDER,
                          selection, [v.id for v in views])  # fmt: skip
    part = target / f".{name}.{uuid.uuid4().hex[:8]}.part"
    try:
        sums = _write_package(part, name, order, sources, as_zip, say)
        result.files = len(order) + 1
        if as_zip:
            os.replace(part, result.path)
            result.sha256 = _sha256_file(result.path)
            result.sidecar = result.path.with_name(result.path.name + ".sha256")
            result.sidecar.write_bytes(f"{result.sha256} *{result.path.name}\n".encode("ascii"))
        else:
            os.replace(part, result.path)
            result.sha256 = sha256_bytes(sums)
    except BaseException:
        _remove(part)
        raise

    say("Export wird protokolliert")
    with archive.locked():
        entry = archive.append_event("export_created", {
            "range": selection.log_data(),
            "count": len(views),
            "kind": result.kind,
            "file": result.path.name,
            "zip_sha256": result.sha256,
            "target_dir_kind": target_dir_kind(target),
        })  # fmt: skip
        result.log_seq = entry["seq"]
    result.verification = verification_result
    result.script_hashes = {name: sha256_bytes(sources[name]) for name in AUDIT_SCRIPTS}  # type: ignore[arg-type]
    return result


def _json_safe(value: Any) -> Any:
    """A config value for paket.json: NaN/Infinity (accepted by Python's json) become text, others stay."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def script_hashes() -> dict[str, str]:
    """1.1: SHA-256 of the shipped check scripts of this release (``pruefen.ps1``, ``pruefen.py``).

    The same values are published in docs/Pruefanleitung.md and in the signed
    Verfahrensdokumentation (Anhang); a dev test keeps them in sync.
    """
    return {name: sha256_bytes((AUDITKIT_DIR / name).read_bytes()) for name in AUDIT_SCRIPTS}


def script_hash_lines(hashes: dict[str, str]) -> list[str]:
    """German lines naming the script hashes, for the export result (GUI, CLI)."""
    return ["SHA-256 der Prüfskripte (separat an die prüfende Person weitergeben; sie vergleicht sie mit "
            "Get-FileHash oder verwendet eigene Kopien):"] + [f"  {name}: {digest}" for name, digest in hashes.items()]


def _sha256_file(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK_SIZE):
            h.update(chunk)
    return h.hexdigest()


def _remove(path: Path) -> None:
    import shutil
    import stat

    if path.is_dir():
        def on_error(func, target, _exc):  # type: ignore[no-untyped-def]
            os.chmod(target, stat.S_IWRITE)
            func(target)

        shutil.rmtree(path, onexc=on_error)
    else:
        path.unlink(missing_ok=True)


def _write_package(part: Path, name: str, order: list[str], sources: dict[str, Path | bytes], as_zip: bool,
                   say: Callable[[str], None]) -> bytes:  # fmt: skip
    """Write all files (ZIP or folder ``part``); returns the bytes of PRUEFSUMMEN.sha256."""
    lines = []
    total = len(order)
    if as_zip:
        with zipfile.ZipFile(part, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for number, rel in enumerate(order, start=1):
                if number == 1 or number % 25 == 0:
                    say(f"Prüfpaket: Datei {number} von {total}")
                data = sources[rel] if isinstance(sources[rel], bytes) else Path(sources[rel]).read_bytes()  # type: ignore[arg-type]
                lines.append(f"{sha256_bytes(data)} *{rel}\n")
                # Files at the top level of the ZIP: Windows "Alle extrahieren" creates the
                # folder named after the ZIP itself (no doubled folder).
                zf.writestr(rel, data)
            sums = "".join(lines).encode("utf-8")
            zf.writestr(CHECKSUMS_NAME, sums)
        return sums
    part.mkdir()
    for number, rel in enumerate(order, start=1):
        if number == 1 or number % 25 == 0:
            say(f"Prüfpaket: Datei {number} von {total}")
        data = sources[rel] if isinstance(sources[rel], bytes) else Path(sources[rel]).read_bytes()  # type: ignore[arg-type]
        lines.append(f"{sha256_bytes(data)} *{rel}\n")
        dest = part / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    sums = "".join(lines).encode("utf-8")
    (part / CHECKSUMS_NAME).write_bytes(sums)
    return sums


def last_export(entries: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((e for e in reversed(entries) if e["event"] == "export_created"), None)
