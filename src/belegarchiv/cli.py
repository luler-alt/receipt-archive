"""Command line interface (German user output).

Usage: ``python -m belegarchiv [--root PFAD] [--offline] <befehl> ...``.
Commands map 1:1 to ``Archive`` / Phase-2/3 functions; this module only
parses arguments and formats output. Archives are opened through ``app.py``
so timestamps, OpenTimestamps, text recognition, log seals and the kDrive backup are attached.
Errors derived from
``BelegarchivError`` are printed as German messages with exit code 1; a failed
verification (log, seals or timestamps; Phase 6: ``pruefen`` with Fehler)
exits with 3. 1.1.1: ``pruefen`` without Fehler but with Warnungen
("BESTANDEN MIT WARNUNGEN") exits with 4, like the check scripts of the
Prüfpaket, so a scheduled check can tell it from a clean pass (until 1.1.0: 0).

Phase 6: ``pruefen`` (full verification + Prüfbericht, GeBüV Art. 10),
``pruefpaket`` (audit export), ``reseal`` (yearly re-seal), ``show`` with the
retention period. 1.0: ``notiz`` (free-text note in the log, e.g. for the
Störfall-Protokoll of the Verfahrensdokumentation). 1.1: every command that
wrote to the log ends with a best-effort seal of the new entries
(``app.seal_on_exit``), so their time is proven by a TSA right away.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import (
    __version__,
    app,
    auditlog,
    backup,
    config,
    export,
    filetypes,
    fulltext,
    ots,
    reseal,
    seals,
    suggest,
    timestamps,
    verification,
)
from .errors import ArchiveStateError, BelegarchivError, ValidationError
from .manifest import (
    CORRECTABLE_FIELDS,
    MANIFEST_FILENAME,
    PAPER_SOURCES,
    SOURCES,
    field_label,
)
from .retention import RetentionSettings, retention_text
from .timeutil import format_local, to_zurich

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_VERIFY_FAILED = 3
EXIT_WARNINGS = 4  # 1.1.1: pruefen "BESTANDEN MIT WARNUNGEN" (same code as pruefen.ps1/pruefen.py)
SHOW_TEXT_LINES = 8


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="belegarchiv",
        description="GeBüV-konformes Belegarchiv, Kommandozeile (grafische Oberfläche: belegarchiv-gui).",
    )
    parser.add_argument("--version", action="version", version=f"belegarchiv {__version__}")
    parser.add_argument(
        "--root",
        help="Archiv-Ordner (Standard: Umgebungsvariable BELEGARCHIV_ROOT, sonst der in der Oberfläche "
        "gewählte Ordner, sonst %%USERPROFILE%%\\Documents\\Belegarchiv).",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Keine Netzwerkzugriffe (Zeitstempel bleiben ausstehend und werden später nachgeholt).",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="befehl")

    sub.add_parser("init", help="Neues, leeres Archiv anlegen.")

    add = sub.add_parser("add", help="Beleg archivieren (inkl. Zeitstempel).")
    add.add_argument("datei", help="Pfad zur Datei (PDF, JPEG, PNG, HEIC/HEIF, TIFF).")
    add.add_argument("--datum", required=True, help="Belegdatum (JJJJ-MM-TT oder TT.MM.JJJJ).")
    add.add_argument("--lieferant", required=True, help="Lieferant / Aussteller.")
    add.add_argument("--betrag", required=True, help="Bruttobetrag, z.B. 389.90.")
    add.add_argument("--waehrung", default="CHF", help="Währung (Standard: CHF).")
    add.add_argument("--mwst-betrag", help="MWST-Betrag, z.B. 29.22.")
    add.add_argument("--mwst-satz", help="MWST-Satz in Prozent, z.B. 8.1.")
    add.add_argument("--kategorie", help="Kategorie, z.B. IT-Hardware.")
    add.add_argument("--notiz", help="Freitext-Notiz.")
    add.add_argument("--buchungsref", help="Buchungsreferenz (kann auch später gesetzt werden).")
    add.add_argument(
        "--quelle",
        choices=SOURCES,
        help="Herkunft (Standard: digital_original bei PDF, foto_papier bei Bildern).",
    )
    add.add_argument("--ersetzt", metavar="ID", help="Dieser Beleg ersetzt den Beleg ID (korrigierte Fassung).")
    add.add_argument(
        "--scan-vollstaendig",
        action="store_true",
        help="Nur bei Scan/Foto von Papier: bestätigt, dass Scan/Foto vollständig und gut lesbar ist "
        "(alle Seiten, Betrag, Datum und Lieferant erkennbar); wird protokolliert.",
    )

    sub.add_parser("list", help="Alle Belege auflisten.")

    show = sub.add_parser("show", help="Einen Beleg mit allen Angaben anzeigen.")
    show.add_argument("id", help="Beleg-Nummer, z.B. 2026-12-001.")

    correct = sub.add_parser("correct", help="Feld korrigieren (wird protokolliert, Original bleibt unverändert).")
    correct.add_argument("id", help="Beleg-Nummer.")
    correct.add_argument("feld", choices=CORRECTABLE_FIELDS, help="Zu korrigierendes Feld.")
    correct.add_argument("wert", help="Neuer Wert.")
    correct.add_argument("--grund", required=True, help="Begründung der Korrektur (Pflicht).")

    ref = sub.add_parser("buchungsref", help="Buchungsreferenz setzen oder ändern.")
    ref.add_argument("id", help="Beleg-Nummer.")
    ref.add_argument("wert", help="Buchungsreferenz.")

    sub.add_parser("verify-log", help="Protokoll-Hashkette, Manifeste und Protokoll-Siegel prüfen.")
    sub.add_parser("rebuild-index", help="Suchindex vollständig neu aufbauen.")

    sub.add_parser(
        "stamp-pending",
        help="Fehlende Zeitstempel nachholen, OpenTimestamps einreichen/aktualisieren, Texterkennung nachholen, "
        "Protokoll versiegeln (falls fällig).",
    )
    seal = sub.add_parser("seal", help="Protokoll versiegeln (Zeitstempel über den aktuellen Protokollstand).")
    seal.add_argument("--force", action="store_true", help="Auch versiegeln, wenn kein Siegel fällig ist.")

    zs = sub.add_parser("zeitstempel", help="Zeitstempel eines Belegs anzeigen.")
    zs.add_argument("id", help="Beleg-Nummer.")

    vt = sub.add_parser("verify-timestamps", help="Gespeicherte Zeitstempel offline neu prüfen.")
    vt.add_argument("id", nargs="?", help="Nur diesen Beleg prüfen (Standard: alle).")

    suche = sub.add_parser("suche", help="Volltextsuche (Angaben und erkannter Text) mit Filtern.")
    suche.add_argument("text", nargs="?", default="", help='Suchbegriffe (Wortanfänge genügen; "…" = genaue Wortfolge).')
    suche.add_argument("--von", help="Belegdatum ab (JJJJ-MM-TT oder TT.MM.JJJJ).")
    suche.add_argument("--bis", help="Belegdatum bis (JJJJ-MM-TT oder TT.MM.JJJJ).")
    suche.add_argument("--kategorie", help="Nur diese Kategorie.")
    suche.add_argument("--betrag-min", help="Betrag mindestens, z.B. 100.")
    suche.add_argument("--betrag-max", help="Betrag höchstens, z.B. 1'000.")
    suche.add_argument("--waehrung", help="Nur diese Währung, z.B. CHF.")
    suche.add_argument("--max", type=int, default=50, help="Höchstens so viele Treffer anzeigen (Standard 50).")

    ocr_cmd = sub.add_parser("ocr", help="Erkannten Text eines Belegs anzeigen (fehlt er, wird er jetzt erkannt).")
    ocr_cmd.add_argument("id", help="Beleg-Nummer.")
    ocr_cmd.add_argument("--neu", action="store_true", help="Text neu erkennen (ersetzt den bisherigen; wird protokolliert).")
    sub.add_parser("ocr-pending", help="Texterkennung für alle Belege ohne Text nachholen.")

    vorschlag = sub.add_parser("vorschlag", help="Text einer (noch nicht archivierten) Datei erkennen und Angaben vorschlagen.")
    vorschlag.add_argument("datei", help="Pfad zur Datei (PDF, JPEG, PNG, HEIC/HEIF, TIFF).")
    vorschlag.add_argument("--volltext", action="store_true", help="Den ganzen erkannten Text ausgeben.")

    # Phase 5: off-site backup on kDrive (REST API with API token, upload only)
    einrichten = sub.add_parser(
        "backup-einrichten",
        help="Backup auf Infomaniak kDrive einrichten (kDrive-ID, Bereich, Zielordner, API-Token; fragt fehlende Angaben ab).",
    )
    einrichten.add_argument("--kdrive-id", help="kDrive-ID: die Zahl nach /drive/ in der Adresse von kDrive im Browser.")
    einrichten.add_argument("--bereich", choices=["privat", "gemeinsam"],
                            help="Bereich des Zielordners: privat (Standard) oder gemeinsam (Gemeinsame Dokumente).")  # fmt: skip
    einrichten.add_argument("--ordner", help=f"Zielordner: Pfad im gewählten Bereich, z.B. \"{backup.EXAMPLE_FOLDER}\" "
                            f"(Standard {backup.DEFAULT_FOLDER}; fehlende Ordner werden angelegt).")  # fmt: skip
    einrichten.add_argument("--ohne-test", action="store_true", help="Ohne Verbindungstest speichern.")
    sub.add_parser("backup", help="Jetzt sichern: alles noch nicht Gesicherte auf das kDrive hochladen (nur hochladen, nie löschen).")
    sub.add_parser("backup-status", help="Stand des Backups anzeigen (ohne Netzwerk).")
    vergleich = sub.add_parser("backup-vergleich", help="Lokale Dateien mit dem kDrive vergleichen (liest nur, ändert nichts).")
    vergleich.add_argument("--hashes", action="store_true", help="Dateien herunterladen und SHA-256 vergleichen (langsamer, genauer).")
    vergleich.add_argument("--alle", action="store_true", help="Auch identische Dateien auflisten.")

    # Phase 6: full verification, audit export, re-seal
    pruefen = sub.add_parser(
        "pruefen",
        help="Archiv vollständig prüfen (Originale neu hashen, Zeitstempel, Siegel, Lesbarkeit …) und Prüfbericht "
        "speichern (GeBüV Art. 10). Exit-Code 0 = bestanden, 4 = bestanden mit Warnungen, 3 = Fehler gefunden.",
    )
    pruefen.add_argument("--kdrive", action="store_true",
                         help="Zusätzlich mit der Kopie auf dem kDrive vergleichen (lädt alle Dateien herunter, langsam).")  # fmt: skip
    pruefen.add_argument("--bericht-nur-anzeigen", action="store_true",
                         help="Nichts prüfen: nur den neuesten gespeicherten Prüfbericht anzeigen.")  # fmt: skip
    paket = sub.add_parser("pruefpaket", help="Prüfpaket (ZIP) für Steuerprüfung oder Treuhänder erstellen.")
    auswahl = paket.add_mutually_exclusive_group(required=True)
    auswahl.add_argument("--jahr", type=int, help="Geschäftsjahr, z.B. 2026.")
    auswahl.add_argument("--von", help="Zeitraum ab (JJJJ-MM-TT oder TT.MM.JJJJ); zusammen mit --bis.")
    paket.add_argument("--bis", help="Zeitraum bis (JJJJ-MM-TT oder TT.MM.JJJJ).")
    paket.add_argument("--nach-archivierungsdatum", action="store_true",
                       help="Belege nach dem Archivierungsdatum statt nach dem Belegdatum auswählen.")  # fmt: skip
    paket.add_argument("--ziel", required=True, help="Zielordner (ausserhalb des Archivs, z.B. ein USB-Stick).")
    paket.add_argument("--ordner", action="store_true", help="Als Ordner statt als ZIP-Datei speichern.")
    paket.add_argument("--ohne-pruefung", action="store_true",
                       help="Vorher keine Archivprüfung (dann liegt der letzte gespeicherte Prüfbericht bei).")  # fmt: skip
    rs = sub.add_parser("reseal", help="Re-Siegel: neuer Zeitstempel über alle Beweisdateien (jährlich automatisch).")
    rs.add_argument("--force", action="store_true", help="Auch erstellen, wenn kein Re-Siegel fällig ist.")

    # 1.0: free-text note in the log (Störfall-Protokoll, manual actions)
    notiz = sub.add_parser("notiz", help="Notiz ins Protokoll eintragen (z.B. Störfall, Massnahme); "
                                         "nicht änderbar, wird mitgesichert.")  # fmt: skip
    notiz.add_argument("text", help="Text der Notiz (in Anführungszeichen).")
    notiz.add_argument("--beleg", metavar="ID", help="Die Notiz betrifft diesen Beleg.")
    return parser


def _cmd_init(args: argparse.Namespace) -> int:
    archive = app.init_archive(args.root)
    print(f"Belegarchiv angelegt in: {archive.root}")
    return EXIT_OK


def _cmd_add(args: argparse.Namespace) -> int:
    path = Path(args.datei)
    source = args.quelle or filetypes.default_source(path)
    fields = {
        "belegdatum": args.datum,
        "lieferant": args.lieferant,
        "betrag": args.betrag,
        "waehrung": args.waehrung,
        "mwst_betrag": args.mwst_betrag,
        "mwst_satz": args.mwst_satz,
        "kategorie": args.kategorie,
        "notiz": args.notiz,
        "buchungsreferenz": args.buchungsref,
    }
    archive = app.open_archive(args.root)
    result = archive.ingest(
        path, fields, source, supersedes=args.ersetzt, paper_scan_confirmed=args.scan_vollstaendig
    )
    line = "=" * 44
    print(line)
    print(f"   BELEG ARCHIVIERT:   {result.id}")
    print(line)
    print("   Bitte diese Nummer auf dem Papierbeleg bzw. in der Buchhaltung vermerken.")
    print(f"   Quelle:   {result.source}" + ("" if args.quelle else "  (automatisch bestimmt)"))
    print(f"   Datei:    {result.stored_path}")
    print(f"   SHA-256:  {result.sha256}")
    print(f"   Zeitstempel: {timestamps.beleg_status(archive, result.id).summary()}")
    print(f"   Texterkennung: {fulltext.beleg_state(archive, result.id).summary()}")
    print(f"   Backup (kDrive): {_beleg_backup_text(archive, result.id)}")
    if result.source in PAPER_SOURCES:
        print(f"   Papieroriginal: {backup.disposal_status(archive, result.id).summary()}")
    if args.scan_vollstaendig:
        print("   Scan/Foto als vollständig und lesbar bestätigt (protokolliert).")
    for warning in result.warnings:
        print(f"   WARNUNG: {warning}")
    return EXIT_OK


def _fmt_amount(currency: str | None, amount: str | None) -> str:
    return f"{currency} {amount}" if amount is not None else ""


def _statuses(archive: Any) -> dict[str, timestamps.StampStatus]:
    required = timestamps.TimestampSettings.from_archive(archive).required_tokens
    return timestamps.statuses_from_entries(archive.log_entries(), required)


def _cmd_list(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    rows = archive.list()
    if not rows:
        print("Das Archiv enthält noch keine Belege.")
        return EXIT_OK
    statuses = _statuses(archive)
    header = ("Nummer", "Belegdatum", "Lieferant", "Betrag", "Kategorie", "Buchungsref.", "Zeitstempel")
    table = [
        (
            r["id"] + (" (ersetzt)" if r["superseded_by"] else ""),
            r["belegdatum"],
            (r["lieferant"] or "")[:32],
            _fmt_amount(r["waehrung"], r["betrag"]),
            r["kategorie"] or "",
            r["buchungsreferenz"] or "",
            statuses[r["id"]].level if r["id"] in statuses else "",
        )
        for r in rows
    ]
    widths = [max(len(str(row[i])) for row in (header, *table)) for i in range(len(header))]
    for row in (header, tuple("-" * w for w in widths), *table):
        print("  ".join(str(cell).ljust(w) for cell, w in zip(row, widths)).rstrip())
    print(f"\n{len(rows)} Beleg(e).")
    return EXIT_OK


def _cmd_show(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    view = archive.get(args.id)
    m = view.manifest
    corrected = view.corrected_fields()

    def line(label: str, value: Any, name: str | None = None) -> None:
        mark = " *" if name in corrected else ""
        print(f"  {label + ':':<20}{'' if value is None else value}{mark}")

    print(f"Beleg {view.id}")
    for name in ("belegdatum", "lieferant"):
        line(field_label(name), view.value(name), name)
    line("Betrag", _fmt_amount(view.value("waehrung"), view.value("betrag")), "betrag")
    line("MWST-Betrag", view.value("mwst_betrag"), "mwst_betrag")
    line("MWST-Satz (%)", view.value("mwst_satz"), "mwst_satz")
    for name in ("kategorie", "notiz", "buchungsreferenz", "source"):
        line(field_label(name), view.value(name), name)
    line("Originaldateiname", m["original_filename"])
    line("Gespeichert als", view.stored_file(archive.archive_dir))
    line("Medientyp / Grösse", f"{m['media_type']} / {m['size_bytes']} Bytes")
    line("SHA-256", m["sha256"])
    line("Archiviert", f"{m['archived_at_local']} ({m['archived_at_utc']})")
    line("Aufbewahrung", retention_text(view.value("belegdatum"), RetentionSettings.from_archive(archive))
         + " (Art. 958f OR: 10 Jahre ab Ende des Geschäftsjahres)")
    line("Zeitstempel", timestamps.beleg_status(archive, view.id).summary())
    line("OpenTimestamps", ots.states_from_entries(archive.log_entries())[view.id].summary())
    ocr_state = fulltext.beleg_state(archive, view.id)
    line("Texterkennung", ocr_state.summary())
    line("Backup (kDrive)", _beleg_backup_text(archive, view.id))
    if view.source in PAPER_SOURCES:
        confirmed = archive.paper_scan_confirmation(view.id)
        line("Scan vollständig", f"bestätigt {confirmed['ts_utc']}" if confirmed else "nicht bestätigt")
    disposal = backup.disposal_status(archive, view.id)
    if disposal.level == backup.DISPOSAL_ALLOWED:
        line("Papieroriginal", "darf entsorgt werden ✓")
    elif disposal.level == backup.DISPOSAL_KEEP:
        line("Papieroriginal", "noch NICHT entsorgen:")
        for reason in disposal.reasons:
            print(f"  {'':<20}- {reason}")
    if m["supersedes"]:
        line("Ersetzt Beleg", m["supersedes"])
    if view.superseded_by:
        line("Ersetzt durch", view.superseded_by)
    if view.history:
        print("\n  Änderungen laut Protokoll (* = geänderter Wert, Original-Manifest unverändert):")
        for h in view.history:
            kind = "Korrektur" if h["event"] == "metadata_corrected" else "Anmerkung"
            reason = f"  Grund: {h['reason']}" if h["reason"] else ""
            print(
                f"    seq {h['seq']}  {h['ts_utc']}  {kind}  {field_label(h['field'])}: "
                f"'{h['old'] or ''}' -> '{h['new']}'{reason}"
            )
    text = fulltext.stored_text(archive, view.id)
    if text:
        lines = [ln for ln in text.replace("\f", "\n").splitlines() if ln.strip()]
        print(f"\n  Erkannter Text (erste {min(SHOW_TEXT_LINES, len(lines))} von {len(lines)} Zeilen; ganz: 'ocr {view.id}'):")
        for ln in lines[:SHOW_TEXT_LINES]:
            print(f"    {ln}")
    return EXIT_OK


def _cmd_correct(args: argparse.Namespace) -> int:
    entry = app.open_archive(args.root).correct_metadata(args.id, args.feld, args.wert, args.grund)
    print(
        f"Korrektur protokolliert (seq {entry['seq']}): {args.id} {field_label(args.feld)} "
        f"'{entry['data']['old'] or ''}' -> '{entry['data']['new']}'."
    )
    return EXIT_OK


def _cmd_buchungsref(args: argparse.Namespace) -> int:
    entry = app.open_archive(args.root).set_buchungsreferenz(args.id, args.wert)
    print(f"Buchungsreferenz für {args.id} gesetzt: '{entry['data']['new']}' (seq {entry['seq']}).")
    return EXIT_OK


def _cmd_notiz(args: argparse.Namespace) -> int:
    entry = app.open_archive(args.root).add_note(args.text, args.beleg)
    about = f" zu Beleg {entry['data']['id']}" if entry["data"]["id"] else ""
    print(f"Notiz{about} ins Protokoll eingetragen (seq {entry['seq']}, {entry['ts_utc']}).")
    return EXIT_OK


def _cmd_verify_log(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    report = archive.verify_log()
    chain = report.chain
    if chain.ok:
        print(f"Protokoll-Hashkette in Ordnung: {chain.entries_checked} Einträge (bis seq {chain.last_seq}).")
    else:
        where = f"{chain.file}, Zeile {chain.line_no}" if chain.file else "?"
        print(f"FEHLER: Protokoll-Hashkette unterbrochen bei seq {chain.first_broken_seq} ({where}).")
        print(f"  Grund: {chain.reason}")
    for problem in report.problems:
        print(f"FEHLER: {problem}")
    newest = seals.newest_seal(archive)
    if newest is not None:
        print(
            f"Neuestes Protokoll-Siegel: {newest.path.name} (seq {newest.seq}, "
            f"Zeitstempel {', '.join(newest.gen_times)} von {', '.join(newest.valid_tokens)})."
        )
    else:
        print("Hinweis: noch kein gültiges Protokoll-Siegel vorhanden.")
    if report.ok:
        print("Manifeste und Protokoll-Siegel stimmen mit dem Protokoll überein.")
        return EXIT_OK
    return EXIT_VERIFY_FAILED


def _cmd_rebuild_index(args: argparse.Namespace) -> int:
    count = app.open_archive(args.root).rebuild_index()
    print(f"Suchindex neu aufgebaut: {count} Beleg(e).")
    return EXIT_OK


def _print_seal(result: seals.SealResult | None) -> None:
    if result is None:
        print("Protokoll-Siegel: nicht fällig (heute bereits versiegelt oder keine neuen Einträge).")
    elif result.ok:
        names = ", ".join(t.tsa for t in result.tokens)
        print(f"Protokoll versiegelt: {result.seal_file.name} (seq {result.seq}; Zeitstempel von {names}).")
    else:
        print(f"Protokoll-Siegel fehlgeschlagen: {'; '.join(result.errors)}")


def _cmd_stamp_pending(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    report = app.run_maintenance(archive)
    required = timestamps.TimestampSettings.from_archive(archive).required_tokens
    ts = report.timestamps
    if ts.checked == 0:
        print("Zeitstempel: alle Belege vollständig.")
    else:
        done = ts.checked - len(ts.still_incomplete(required))
        print(f"Zeitstempel: {ts.checked} Beleg(e) unvollständig, davon jetzt {done} vervollständigt.")
        for outcome in ts.still_incomplete(required):
            print(f"  {outcome.id}: {outcome.total}/{required} – {'; '.join(outcome.errors)}")
    for error in ts.errors:
        print(f"  FEHLER: {error}")
    o = report.ots
    print(
        f"OpenTimestamps: {len(o.stamped)} eingereicht, {len(o.upgraded)} in Bitcoin verankert, "
        f"{len(o.still_pending)} noch ausstehend."
    )
    for error in o.errors:
        print(f"  WARNUNG: {error}")
    _print_ocr_pending(report.ocr)
    _print_seal(report.seal)
    _print_backup(report.backup)
    return EXIT_OK


def _cmd_seal(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    stamper = app.make_stamper(archive)
    result = seals.seal_log(archive, stamper=stamper) if args.force else seals.seal_if_due(archive, stamper=stamper)
    _print_seal(result)
    return EXIT_OK if result is None or result.ok else EXIT_ERROR


def _cmd_zeitstempel(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    report = timestamps.verify_beleg_timestamps(archive, args.id)
    status = report.status
    print(f"Zeitstempel für Beleg {args.id}: {status.summary()}")
    manifest = archive.beleg_dir(args.id) / MANIFEST_FILENAME
    for check in report.checks:
        info = status.tokens[check.tsa]
        local = format_local(timestamps.parse_utc(info["gen_time"]))
        verdict = "gültig" if check.ok else f"UNGÜLTIG: {check.message}"
        print(f"  {check.tsa:<10} genTime {info['gen_time']} ({local})  Seriennr. {info['serial']}")
        print(f"  {'':<10} Datei {timestamps.token_path(manifest, check.tsa).name}  Prüfung: {verdict}")
    if status.failures:
        last = status.failures[-1]
        print(f"  Fehlversuche laut Protokoll: {len(status.failures)} (zuletzt {last['ts_utc']} {last['tsa']}: {last['error']})")
    for problem in report.problems:
        print(f"  FEHLER: {problem}")
    info = ots.inspect(archive, args.id)
    print(f"  OpenTimestamps: {info.message}" + ("" if info.ok else "  (FEHLER)"))
    if status.tokens:
        key = sorted(status.tokens)[0]
        print("\n  Unabhängige Prüfung mit OpenSSL (im Archiv-Ordner ausführen):")
        rel = manifest.relative_to(archive.root).as_posix()
        print(
            f"    openssl ts -verify -data {rel} -in {rel}.{key}.tsr "
            f"-CAfile tsa-certs/{key}/root.pem -untrusted tsa-certs/{key}/chain.pem"
        )
    return EXIT_OK if report.ok and info.ok else EXIT_VERIFY_FAILED


def _cmd_verify_timestamps(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    if args.id:
        reports = [timestamps.verify_beleg_timestamps(archive, args.id)]
    else:
        reports = timestamps.verify_all_timestamps(archive)
    failed = False
    counts = {timestamps.LEVEL_COMPLETE: 0, timestamps.LEVEL_PARTIAL: 0, timestamps.LEVEL_PENDING: 0}
    for report in reports:
        counts[report.status.level] += 1
        info = ots.inspect(archive, report.id)
        bad = [c for c in report.checks if not c.ok]
        if bad or report.problems or not info.ok:
            failed = True
            print(f"FEHLER {report.id}:")
            for check in bad:
                print(f"  {check.tsa}: {check.message}")
            for problem in report.problems:
                print(f"  {problem}")
            if not info.ok:
                print(f"  OpenTimestamps: {info.message}")
        else:
            print(f"OK     {report.id}: {len(report.checks)} Zeitstempel gültig – {report.status.summary()}")
    if not args.id:
        for problem in timestamps.check_anchor_files(archive):
            failed = True
            print(f"FEHLER: {problem}")
    print(
        f"\n{len(reports)} Beleg(e): {counts[timestamps.LEVEL_COMPLETE]} vollständig, "
        f"{counts[timestamps.LEVEL_PARTIAL]} teilweise, {counts[timestamps.LEVEL_PENDING]} ausstehend."
    )
    if failed:
        print("Prüfung FEHLGESCHLAGEN.")
        return EXIT_VERIFY_FAILED
    print("Alle gespeicherten Zeitstempel sind gültig.")
    return EXIT_OK


def _print_ocr_pending(report: fulltext.OcrPendingReport) -> None:
    if report.disabled:
        print("Texterkennung: ausgeschaltet (config.json, settings.ocr.enabled).")
        return
    if report.checked == 0:
        print("Texterkennung: alle Belege haben Text.")
    else:
        print(f"Texterkennung: {report.checked} Beleg(e) ohne Text, davon jetzt {len(report.done)} erkannt.")
    for beleg_id, error in report.failed.items():
        print(f"  {beleg_id}: {error}")


def _cmd_suche(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    rows = archive.search(
        args.text,
        date_from=args.von,
        date_to=args.bis,
        kategorie=args.kategorie,
        amount_min=args.betrag_min,
        amount_max=args.betrag_max,
        waehrung=args.waehrung,
    )
    if not rows:
        print("Keine Treffer.")
        return EXIT_OK
    for r in rows[: max(1, args.max)]:
        mark = " (ersetzt)" if r["superseded_by"] else ""
        print(
            f"{r['id']}{mark}  {r['belegdatum']}  {(r['lieferant'] or '')[:32]}  "
            f"{_fmt_amount(r['waehrung'], r['betrag'])}  {r['kategorie'] or ''}".rstrip()
        )
        if r.get("snippet"):
            print(f"    … {r['snippet']}")
    shown = min(len(rows), max(1, args.max))
    print(f"\n{len(rows)} Treffer" + (f" (die ersten {shown} angezeigt)." if shown < len(rows) else "."))
    return EXIT_OK


def _cmd_ocr(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    state = fulltext.beleg_state(archive, args.id)
    if args.neu:
        entry = fulltext.rerun(archive, args.id)
        print(f"Text neu erkannt und protokolliert (seq {entry['seq']}).")
    elif state.level != fulltext.LEVEL_DONE:
        entry = fulltext.recognize_beleg(archive, args.id, trigger=fulltext.TRIGGER_PENDING)
        print(f"Text erkannt und protokolliert (seq {entry['seq']}).")
    print(f"Texterkennung {args.id}: {fulltext.beleg_state(archive, args.id).summary()}")
    text = fulltext.stored_text(archive, args.id) or ""
    print("-" * 60)
    print(text.replace("\f", "\n--- neue Seite ---\n"))
    print("-" * 60)
    return EXIT_OK


def _cmd_ocr_pending(args: argparse.Namespace) -> int:
    _print_ocr_pending(fulltext.ocr_pending(app.open_archive(args.root)))
    return EXIT_OK


def _cmd_vorschlag(args: argparse.Namespace) -> int:
    try:
        archive = app.open_archive(args.root)
    except ArchiveStateError:
        archive = None  # no archive yet: default settings, no cache
    prepared = fulltext.prepare_file(args.datei, archive)
    result = prepared.result
    methods = ", ".join(sorted(set(result.methods))) or "-"
    print(f"Datei: {args.datei}")
    print(
        f"Text: {result.chars} Zeichen, {len(result.pages)} Seite(n), Verfahren: {methods}, "
        f"Engine: {result.engine}{', Sprache ' + result.language if result.language else ''}, "
        f"{result.duration_s:.1f} s" + (" (aus Zwischenspeicher)" if prepared.from_cache else "")
    )
    print("\nVorschläge (bitte prüfen, nichts wird automatisch übernommen):")
    labels = {"belegdatum": "Belegdatum", "betrag": "Betrag", "waehrung": "Währung", "mwst_betrag": "MWST-Betrag",
              "mwst_satz": "MWST-Satz (%)", "lieferant": "Lieferant"}  # fmt: skip
    for name in suggest.FIELDS:
        s = prepared.suggestions.get(name)
        if s is None:
            print(f"  {labels[name] + ':':<16}(nicht erkannt)")
            continue
        print(f"  {labels[name] + ':':<16}{s.value}  (Sicherheit {round(s.confidence * 100)} %; {s.reason})")
        if s.snippet:
            print(f"  {'':<16}Quelle: {s.snippet}")
        if s.alternatives:
            print(f"  {'':<16}Alternativen: {', '.join(v for v, _ in s.alternatives)}")
    lines = [ln for ln in result.text.replace("\f", "\n").splitlines() if ln.strip()]
    shown = lines if args.volltext else lines[:15]
    print(f"\nErkannter Text ({'alle' if args.volltext else 'erste ' + str(len(shown))} von {len(lines)} Zeilen):")
    for ln in shown:
        print(f"    {ln}")
    return EXIT_OK


def _beleg_backup_text(archive: Any, beleg_id: str) -> str:
    settings = backup.BackupSettings.from_archive(archive)
    if not settings.configured:
        return "nicht eingerichtet ('backup-einrichten')"
    state = backup.beleg_backup_state(archive, beleg_id)
    if state.level == backup.LEVEL_DONE:
        return f"gesichert auf {settings.location}"
    if state.level == backup.LEVEL_CONFLICT:
        return "KONFLIKT: " + ", ".join(state.conflicts) + " ('backup-vergleich --hashes')"
    return "ausstehend: " + ", ".join(state.missing())


def _print_backup(report: backup.BackupReport) -> None:
    if report.not_configured:
        print("Backup: nicht eingerichtet (Befehl 'backup-einrichten').")
        return
    print(report.summary() + ".")
    for outcome in report.conflicts:
        print(f"  KONFLIKT {outcome.file.path}: {outcome.conflict} (nichts überschrieben)")
    for outcome in report.failed:
        print(f"  FEHLER {outcome.file.path}: {outcome.error}")
    for error in report.errors:
        print(f"  FEHLER: {error}")


def _ask(prompt: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{prompt}{suffix}: ").strip()
    return value or (default or "")


def _cmd_backup_einrichten(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    network = app.Network()  # injectable transport and secret store (tests: local fake API)
    current = backup.BackupSettings.from_archive(archive)
    print("Backup auf Infomaniak kDrive einrichten (kDrive-API, nur hochladen – auf dem kDrive wird nie etwas "
          "gelöscht, Belege werden nie überschrieben; wachsende Dateien wie das Protokoll erhalten eine neue "
          "Version, kDrive behält die frühere).")  # fmt: skip
    print("Das API-Token (Infomaniak Manager → API-Token, Bereich «drive») wird in der Windows-"
          "Anmeldeinformationsverwaltung gespeichert, nicht im Archiv.")  # fmt: skip
    drive_id = backup.normalize_drive_id(
        args.kdrive_id or _ask("kDrive-ID (Zahl nach /drive/ in der kDrive-Adresse)", current.drive_id or None))
    default_space = "gemeinsam" if current.space == backup.SPACE_TEAM else "privat"
    space = backup.normalize_space(args.bereich or _ask("Bereich (privat oder gemeinsam)", default_space))
    folder = backup.normalize_folder(
        args.ordner or _ask(f"Zielordner (Pfad im Bereich, z.B. {backup.EXAMPLE_FOLDER})", current.folder))
    settings = backup.BackupSettings(drive_id=drive_id, space=space, folder=folder, timeout_s=current.timeout_s,
                                     retries=current.retries, requests_per_minute=current.requests_per_minute)  # fmt: skip
    token = getpass.getpass("API-Token (Eingabe unsichtbar; leer = gespeichertes behalten): ").strip()
    keep = not token
    if keep:
        token = backup.stored_token(settings, network.credentials) or ""
        if not token:
            print("Fehler: Für dieses kDrive ist noch kein API-Token gespeichert.", file=sys.stderr)
            return EXIT_ERROR
    else:
        token = backup.validate_token(token)
    if not args.ohne_test:
        print(f"Verbindung zu kDrive {drive_id} wird getestet …")
        uuid = config.load_config(archive.root).get("archive_uuid")
        result = backup.check_connection(settings, token, client_factory=network.kdrive_factory, archive_uuid=uuid)
        print(result.text())
        if not result.ok:
            print("Nichts gespeichert. Bitte Angaben prüfen (oder --ohne-test).", file=sys.stderr)
            return EXIT_ERROR
    backup.configure(archive, drive_id=drive_id, token=None if keep else token, space=space, folder=folder,
                     store=network.credentials)
    print(f"Gespeichert: Backup nach {settings.location}.")
    print("Mit 'backup' jetzt sichern; danach sichert das Programm nach jedem Beleg und bei jedem Start.")
    return EXIT_OK


def _cmd_backup(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    report = app.run_backup(archive, progress=lambda text: print(f"  … {text}"))
    _print_backup(report)
    if report.not_configured:
        return EXIT_ERROR
    return EXIT_OK if report.ok or report.offline else EXIT_ERROR


def _cmd_backup_status(args: argparse.Namespace) -> int:
    def format_ts_local(ts: str) -> str:
        return to_zurich(timestamps.parse_utc(ts)).strftime("%d.%m.%Y %H:%M")

    archive = app.open_archive(args.root)
    status = backup.backup_status(archive)
    print(status.summary())
    if not status.configured:
        print("Einrichten mit 'backup-einrichten' (siehe Benutzerhandbuch, Kapitel 'Backup auf kDrive einrichten').")
        return EXIT_OK
    print(f"  Ziel:               {status.settings.location}")
    print(f"  Letzte Sicherung:   {format_ts_local(status.last_success) if status.last_success else 'noch nie'}")
    if status.pending_belege:
        shown = ", ".join(status.pending_belege[:10]) + (" …" if len(status.pending_belege) > 10 else "")
        print(f"  Belege ausstehend:  {len(status.pending_belege)} ({shown})")
    if status.pending_files:
        print(f"  Weitere Dateien:    {len(status.pending_files)} ausstehend ({', '.join(f.path for f in status.pending_files[:5])})")
    for path, info in status.conflicts.items():
        print(f"  KONFLIKT {path}: kDrive SHA-256 {str(info.get('remote_sha256'))[:16]}… ≠ lokal {str(info.get('local_sha256'))[:16]}…")
    if status.failure is not None:
        print(f"  Letzter Fehler ({format_ts_local(status.failure['ts_utc'])}): {status.failure['error']}")
    return EXIT_OK


def _cmd_backup_vergleich(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    network = app.Network()
    report = backup.compare_remote(archive, hashes=args.hashes, client_factory=network.kdrive_factory,
                                   store=network.credentials)
    order = (backup.COMPARE_DIFFERENT, backup.COMPARE_LOST, backup.COMPARE_MISSING, backup.COMPARE_OLDER,
             backup.COMPARE_ONLY_REMOTE, backup.COMPARE_SAME_SIZE, backup.COMPARE_IDENTICAL)  # fmt: skip
    for state in order:
        lines = [ln for ln in report.lines if ln.state == state]
        if not lines or (state in (backup.COMPARE_IDENTICAL, backup.COMPARE_SAME_SIZE) and not args.alle):
            continue
        print(f"{state} ({len(lines)}):")
        for ln in lines:
            print(f"  {ln.path}" + (f"  – {ln.detail}" if ln.detail else ""))
    counts = ", ".join(f"{report.count(s)} {s}" for s in order if report.count(s))
    print(f"\n{len(report.lines)} Datei(en): {counts or 'keine'}."
          + ("" if args.hashes else " (Inhalte nicht heruntergeladen; genauer mit --hashes)"))  # fmt: skip
    # Exit 3 if the copy on the kDrive was changed or a confirmed file was removed there,
    # or (1.1.1) an evidence file is only on the kDrive (local log truncated or rewritten).
    damaged = report.damaged()
    for line in damaged:
        if line.state == backup.COMPARE_ONLY_REMOTE:
            print(f"FEHLER: {line.path} liegt nur auf dem kDrive – das lokale Protokoll nennt diese Beweisdatei nicht "
                  "mehr (gekürzt oder neu geschrieben).")  # fmt: skip
    return EXIT_VERIFY_FAILED if damaged else EXIT_OK


def _print_progress(step: verification.Progress) -> None:
    if step.text.startswith("Beleg ") and step.done % 25 not in (0, 1):
        return  # many Belege: one line per 25
    print(f"  … {step}", flush=True)


def _cmd_pruefen(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    if args.bericht_nur_anzeigen:
        latest = verification.latest_report(archive)
        if latest is None or latest[1] is None:
            print("Es gibt noch keinen Prüfbericht. Prüfen mit: pruefen")
            return EXIT_OK
        entry, path = latest
        print(path.read_text(encoding="utf-8"))
        print(f"(Bericht vom {entry['ts_utc']}, Datei {path})")
        if not entry["data"].get("ok"):
            return EXIT_VERIFY_FAILED
        return EXIT_WARNINGS if (entry["data"].get("counts") or {}).get(verification.SEV_WARN) else EXIT_OK
    print("Archiv wird vollständig geprüft" + (" (inkl. Vergleich mit der kDrive-Kopie)" if args.kdrive else "") + " …")
    result = verification.verify_archive(archive, remote=args.kdrive, network=app.Network(), progress=_print_progress)
    for severity in (verification.SEV_ERROR, verification.SEV_WARN, verification.SEV_HINT):
        for finding in result.by_severity(severity):
            print(f"{severity.upper():<8} {finding.text()}")
    print(result.summary() + ".")
    if result.time_proof:
        print(f"Zeitnachweis: {result.time_proof}")  # 1.1: from when the time of storage is proven
    if result.report_txt is not None:
        print(f"Prüfbericht: {result.report_txt}")
        print(f"             {result.report_json}")
    if result.log_error:
        print(f"WARNUNG: Prüfung konnte nicht protokolliert werden: {result.log_error}")
    if not result.ok:
        return EXIT_VERIFY_FAILED
    return EXIT_WARNINGS if result.counts.get(verification.SEV_WARN) else EXIT_OK


def _cmd_pruefpaket(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    basis = export.BASIS_ARCHIVED if args.nach_archivierungsdatum else export.BASIS_BELEGDATUM
    if args.jahr is not None:
        if args.bis:
            raise ValidationError("--bis gehört zu --von, nicht zu --jahr.")
        selection = export.business_year(args.jahr, RetentionSettings.from_archive(archive), basis)
    else:
        if not args.bis:
            raise ValidationError("Bitte mit --von auch --bis angeben.")
        selection = export.date_range(args.von, args.bis, basis)
    print(f"Prüfpaket: {selection.describe()}")
    result = export.create_pruefpaket(archive, Path(args.ziel), selection, as_zip=not args.ordner,
                                      verify_first=not args.ohne_pruefung, network=app.Network(),
                                      progress=lambda text: print(f"  … {text}", flush=True))  # fmt: skip
    if result.verification is not None:
        print(result.verification.summary() + ".")
    print(f"Prüfpaket erstellt: {result.path}")
    print(f"  {result.count} Beleg(e), {result.files} Dateien" + (f", SHA-256 {result.sha256}" if result.kind == export.KIND_ZIP else ""))
    if result.sidecar is not None:
        print(f"  Prüfsumme: {result.sidecar}")
    print("  Prüfen ohne Installation: entpacken, dann im Ordner")
    print("    powershell -NoProfile -ExecutionPolicy Bypass -File .\\pruefen.ps1")
    for line in export.script_hash_lines(result.script_hashes):
        print(f"  {line}")
    return EXIT_OK


def _cmd_reseal(args: argparse.Namespace) -> int:
    archive = app.open_archive(args.root)
    stamper = app.make_stamper(archive)
    if args.force:
        result = reseal.reseal(archive, stamper=stamper, reason=reseal.REASON_MANUAL)
    else:
        reason = reseal.reseal_due(archive)
        if reason is None:
            print("Re-Siegel: nicht fällig (dieses Jahr bereits erstellt, kein Zertifikat läuft bald ab). "
                  "Mit --force trotzdem erstellen.")  # fmt: skip
            return EXIT_OK
        if config.network_disabled():
            print("Re-Siegel fällig, aber Offline-Modus: es wird nichts angefordert.")
            return EXIT_OK
        result = reseal.reseal(archive, stamper=stamper, reason=reason)
    print(result.summary() + f" (Grund: {result.reason}).")
    return EXIT_OK if result.ok else EXIT_ERROR


_COMMANDS = {
    "init": _cmd_init,
    "add": _cmd_add,
    "list": _cmd_list,
    "show": _cmd_show,
    "correct": _cmd_correct,
    "buchungsref": _cmd_buchungsref,
    "verify-log": _cmd_verify_log,
    "rebuild-index": _cmd_rebuild_index,
    "stamp-pending": _cmd_stamp_pending,
    "seal": _cmd_seal,
    "zeitstempel": _cmd_zeitstempel,
    "verify-timestamps": _cmd_verify_timestamps,
    "suche": _cmd_suche,
    "ocr": _cmd_ocr,
    "ocr-pending": _cmd_ocr_pending,
    "vorschlag": _cmd_vorschlag,
    "backup-einrichten": _cmd_backup_einrichten,
    "backup": _cmd_backup,
    "backup-status": _cmd_backup_status,
    "backup-vergleich": _cmd_backup_vergleich,
    "pruefen": _cmd_pruefen,
    "pruefpaket": _cmd_pruefpaket,
    "reseal": _cmd_reseal,
    "notiz": _cmd_notiz,
}


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point; returns the process exit code."""
    for stream in (sys.stdout, sys.stderr):
        # Never crash on a console that cannot print umlauts.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = _build_parser().parse_args(argv)
    if args.offline:
        os.environ[config.ENV_OFFLINE] = "1"
    seq_before = _log_seq(args.root)
    try:
        code = _COMMANDS[args.command](args)
    except BelegarchivError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        code = EXIT_ERROR
    _seal_on_exit(args.root, seq_before)
    return code


def _log_seq(root_arg: str | None) -> int | None:
    """Seq of the newest log entry (cheap: reads the file tail), None if there is no readable archive."""
    try:
        log_dir = config.resolve_root(root_arg) / "log"
        return auditlog.AuditLog(log_dir).head().seq if log_dir.is_dir() else None
    except (BelegarchivError, OSError, ValueError):
        return None


def _seal_on_exit(root_arg: str | None, seq_before: int | None) -> None:
    """1.1: a command that wrote to the log ends with a seal of the new entries (best effort).

    Without it, the newest entries of a CLI session would stay unsealed - i.e.
    without a TSA witness of their time - until the next start. Read-only
    commands (log unchanged) never seal. Offline mode, an unreachable TSA or a
    locked archive only mean that the seal follows at the next start.
    """
    seq_after = _log_seq(root_arg)
    if seq_after is None or seq_after == (seq_before or 0) or config.network_disabled():
        return
    try:
        archive = app.open_archive(root_arg, lock_timeout=5)
    except (BelegarchivError, OSError):
        return
    result = app.seal_on_exit(archive, network=app.Network())
    if result is not None:
        if result.ok:
            print(f"Protokoll versiegelt (seq {result.seq}; Zeitstempel von {', '.join(t.tsa for t in result.tokens)}).")
        else:
            print("Protokoll-Siegel beim Beenden nicht möglich (" + "; ".join(result.errors) + "); "
                  "wird beim nächsten Start nachgeholt.")  # fmt: skip
