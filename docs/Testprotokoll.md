# Testprotokoll Belegarchiv

Dieses Protokoll dokumentiert die **Validierung** des Programms Belegarchiv
(GeBüV Art. 4: Abläufe, Verfahren und Infrastruktur sind zu dokumentieren;
Art. 9/10: die technischen Verfahren müssen die Integrität gewährleisten).
Es wird aus einem tatsächlichen Testlauf erzeugt
(`Belegarchiv-dev\tools\make_testprotokoll.py`); alle Ergebnisse stammen aus
diesem Lauf. Die Tests selbst liegen ausserhalb des Programmordners
(`Belegarchiv-dev\tests`).

**Datum des Testlaufs:** 08.12.2026 19:17  
**Ergebnis:** 512 bestanden, 1 übersprungen, 0 fehlgeschlagen (Dauer 11.1 Minuten)

## 1. Testumgebung

| | |
|---|---|
| Betriebssystem | Windows 11 (10.0.26300, Build 26300), AMD64 |
| Python | 3.15.2 |
| Belegarchiv | 1.1.1 |
| PySide6 (Qt) | 6.12.1 |
| pytest | 9.2.0 |
| Windows PowerShell | 5.1.26100.10068 |
| OpenSSL | OpenSSL 4.1.0 23 Oct 2026 (Library: OpenSSL 4.1.0 23 Oct 2026) |

Alle Tests arbeiten in temporären Ordnern; ein Schutz lässt jeden Test
scheitern, der das produktive Archiv des Testrechners oder den vorgeschlagenen
Archivordner berühren würde. Zeitstempel und kDrive werden in den Offline-Tests durch
Nachbildungen ersetzt (eigene Test-Zertifizierungsstelle mit echten
RFC-3161-Strukturen; Nachbildung der kDrive-API auf 127.0.0.1); die
Netzwerk-Tests sprechen mit den echten Zeitstempelstellen.

## 2. Abnahme- und Manipulationstests

End-to-End-Szenarien auf vollständigen Testarchiven; geprüft wird jeweils das
Ergebnis auf Systemebene: der Prüfbericht der vollständigen Archivprüfung
und – beim Prüfpaket – das Urteil der Prüfskripte `pruefen.ps1` (Windows
PowerShell 5.1) und `pruefen.py`. Bei den Manipulationen im Prüfpaket
berechnet der «Angreifer» die Prüfsummenliste neu, damit die jeweilige
Einzelprüfung die Veränderung finden muss. Ab Version 1.1 gehören dazu
der nachträgliche Neuaufbau eines Archivs mit zurückgestellter PC-Uhr
(Befund einer unabhängigen Prüfung), der Zeitnachweis ohne Fehlalarme bei
ehrlicher Nutzung, das Siegel beim Schliessen und die Prüfung der
Zeitstempel durch `pruefen.ps1` ohne OpenSSL (.NET). Ab Version 1.1.1
kommen hinzu: die begrenzte Frist des Zeitnachweises (Einstellung in
`config.json`), ein neu geschriebenes jüngstes Protokollstück mit
gelöschten Siegeln (erkannt über die kDrive-Kopie bzw. einen
liegengebliebenen Prüfbericht) und Exit-Code 4 bei «BESTANDEN MIT
WARNUNGEN».

| Nr. | Szenario | Erwartetes Ergebnis | Ergebnis | Test-ID |
|---|---|---|---|---|
| 1 | Sauberes Archiv (2 Belege, Korrektur, Buchungsreferenz, Siegel, Re-Siegel, Prüfbericht); Prüfpaket mit pruefen.ps1/pruefen.py | Prüfung bestanden ohne Fehler und Warnungen; pruefen.ps1 und pruefen.py: BESTANDEN | bestanden | `test_clean_archive_and_package_pass` |
| 2 | Ein Byte im Original verändert | Fehler «Original wurde verändert»; Prüfung NICHT BESTANDEN | bestanden | `test_tamper_in_archive_is_detected[original-byte]` |
| 3 | Original durch eine andere, gültige Bilddatei ersetzt | Fehler «Original wurde verändert» | bestanden | `test_tamper_in_archive_is_detected[original-replaced]` |
| 4 | Betrag im Manifest geändert | Fehler «Manifest wurde verändert»; Zeitstempel passen nicht mehr | bestanden | `test_tamper_in_archive_is_detected[manifest-edited]` |
| 5 | Zeitstempel-Datei durch die eines anderen Belegs ersetzt | Fehler «Zeitstempel-Datei wurde verändert» | bestanden | `test_tamper_in_archive_is_detected[token-swapped]` |
| 6 | Ganzer Beleg-Ordner gelöscht | Fehler «Ordner … fehlt» | bestanden | `test_tamper_in_archive_is_detected[beleg-folder-deleted]` |
| 7 | Gefälschter Beleg-Ordner (PDF + Manifest) eingeschleust | Fehler «hat keinen Protokolleintrag» | bestanden | `test_tamper_in_archive_is_detected[beleg-folder-forged]` |
| 8 | Protokollzeile geändert (Buchungsreferenz) | Fehler «Hashkette unterbrochen» | bestanden | `test_tamper_in_archive_is_detected[log-line-edited]` |
| 9 | Protokollzeile gelöscht | Fehler «Hashkette unterbrochen» | bestanden | `test_tamper_in_archive_is_detected[log-line-deleted]` |
| 10 | Protokollzeile eingefügt (verdoppelt) | Fehler «Hashkette unterbrochen» | bestanden | `test_tamper_in_archive_is_detected[log-line-inserted]` |
| 11 | Zwei Protokollzeilen vertauscht | Fehler «Hashkette unterbrochen» | bestanden | `test_tamper_in_archive_is_detected[log-lines-reordered]` |
| 12 | Protokoll ab einer Zeile neu berechnet (Kette in sich stimmig) und Siegel-Datei angepasst | Hashkette scheinbar in Ordnung, aber Fehler: Zeitstempel des Siegels ungültig | bestanden | `test_tamper_in_archive_is_detected[log-rewritten-consistently]` |
| 13 | Neueste, bereits versiegelte Protokolleinträge gelöscht | Fehler «Protokoll wurde gekürzt» (Siegel) | bestanden | `test_tamper_in_archive_is_detected[log-tail-deleted-sealed]` |
| 14 | Neueste Protokolleinträge eines nach dem Siegel erfassten Belegs gelöscht | Fehler: Beleg-Ordner «hat keinen Protokolleintrag» | bestanden | `test_tamper_in_archive_is_detected[log-tail-deleted-beleg]` |
| 15 | Siegel-Datei gelöscht | Fehler «Siegel-Datei … fehlt» | bestanden | `test_tamper_in_archive_is_detected[seal-deleted]` |
| 16 | Re-Siegel-Dokument geändert | Fehler «Re-Siegel … wurde verändert» | bestanden | `test_tamper_in_archive_is_detected[reseal-edited]` |
| 17 | Früheren Prüfbericht geändert | Fehler «Prüfbericht … wurde verändert» | bestanden | `test_tamper_in_archive_is_detected[report-edited]` |
| 18 | Prüfpaket: Byte im Original geändert, Prüfsummenliste angepasst | pruefen.ps1/pruefen.py: «Original wurde verändert», NICHT BESTANDEN (Exit-Code 1) | bestanden | `test_tamper_in_package_is_detected[original-byte]` |
| 19 | Prüfpaket: Original durch andere gültige Datei ersetzt, Prüfsummenliste angepasst | «Original wurde verändert», NICHT BESTANDEN | bestanden | `test_tamper_in_package_is_detected[original-replaced]` |
| 20 | Prüfpaket: Manifest geändert, Prüfsummenliste angepasst | «Manifest wurde verändert», NICHT BESTANDEN | bestanden | `test_tamper_in_package_is_detected[manifest-edited]` |
| 21 | Prüfpaket: Zeitstempel-Datei vertauscht, Prüfsummenliste angepasst | «Zeitstempel … wurde verändert», NICHT BESTANDEN | bestanden | `test_tamper_in_package_is_detected[token-swapped]` |
| 22 | Prüfpaket: Beleg-Ordner entfernt, Prüfsummenliste angepasst | «Beleg … fehlt im Paket», NICHT BESTANDEN | bestanden | `test_tamper_in_package_is_detected[beleg-folder-deleted]` |
| 23 | Prüfpaket: gefälschter Beleg-Ordner, Prüfsummenliste angepasst | «hat keinen Protokolleintrag», NICHT BESTANDEN | bestanden | `test_tamper_in_package_is_detected[beleg-folder-forged]` |
| 24 | Prüfpaket: Protokollzeile geändert | «Eintrag wurde verändert (entry_hash stimmt nicht)», NICHT BESTANDEN | bestanden | `test_tamper_in_package_is_detected[log-line-edited]` |
| 25 | Prüfpaket: Protokollzeile gelöscht | «Sequenzbruch», NICHT BESTANDEN | bestanden | `test_tamper_in_package_is_detected[log-line-deleted]` |
| 26 | Prüfpaket: Protokollzeile eingefügt | «Sequenzbruch», NICHT BESTANDEN | bestanden | `test_tamper_in_package_is_detected[log-line-inserted]` |
| 27 | Prüfpaket: Protokollzeilen vertauscht | «Sequenzbruch», NICHT BESTANDEN | bestanden | `test_tamper_in_package_is_detected[log-lines-reordered]` |
| 28 | Prüfpaket: neueste Protokollzeilen gelöscht | «Protokoll ist kürzer als beim Erstellen des Pakets» | bestanden | `test_tamper_in_package_is_detected[log-tail-deleted]` |
| 29 | Prüfpaket: Siegel-Datei gelöscht | «Siegel … fehlt», NICHT BESTANDEN | bestanden | `test_tamper_in_package_is_detected[seal-deleted]` |
| 30 | Prüfpaket: Re-Siegel geändert | «Re-Siegel … wurde verändert», NICHT BESTANDEN | bestanden | `test_tamper_in_package_is_detected[reseal-edited]` |
| 31 | Prüfpaket: Prüfbericht geändert | «Prüfbericht … wurde verändert», NICHT BESTANDEN | bestanden | `test_tamper_in_package_is_detected[report-edited]` |
| 32 | Prüfpaket: ein Byte geändert, Prüfsummenliste NICHT angepasst | «Datei im Paket verändert», NICHT BESTANDEN | bestanden | `test_package_without_checksum_fix_fails_on_checksums` |
| 33 | Prüfpaket: Protokoll + Siegel + Prüfsummen stimmig neu berechnet (Fälschung ohne Zugriff auf die TSA) | nur mit Signaturprüfung erkennbar: pruefen.ps1 (.NET, ohne OpenSSL) und beide Skripte mit OpenSSL: Zeitstempel ungültig, NICHT BESTANDEN; pruefen.py ohne OpenSSL: NICHT VOLLSTÄNDIG GEPRÜFT (Exit-Code 2), nie BESTANDEN | bestanden | `test_consistent_rewrite_in_package_needs_openssl` |
| 34 | Rückdatierung: PC-Uhr 3 Wochen zurück (in den Vormonat) gestellt, Beleg erfasst; später Uhr korrigiert | Zeitstempel abgelehnt (> 24 h), Nummer im Vormonat, Prüfung: Warnung «PC-Uhr lief rückwärts»; nach Korrektur: genTime belegt den echten Zeitpunkt (ab 1.1 Warnung «Archivierungszeit nicht nachgewiesen»), Warnung bleibt sichtbar | bestanden | `test_backdating_with_clock_set_back_weeks` |
| 35 | PC-Uhr 1 Stunde nach bzw. vor | Zeitstempel angenommen, clock_skew_detected protokolliert, Prüfung: Warnung | bestanden (2 Varianten) | `test_clock_off_by_an_hour_is_logged_and_reported` |
| 36 | Manifest + Protokoll stimmig auf einen früheren Monat gefälscht | Fehler: Nummer passt nicht zum Archivierungsmonat, Zeitstempel gehören nicht zum Manifest, Siegel ungültig | bestanden | `test_manifest_and_log_forged_to_earlier_month` |
| 37 | kDrive-Kopie: eine Datei verändert, eine gelöscht | backup-vergleich --hashes Exit-Code 3 (abweichend / gelöscht); Prüfung mit kDrive: Fehler; Backup überschreibt nichts | bestanden | `test_remote_tampering_is_reported_and_never_overwritten` |
| 38 | Lokal verändertes Original vor dem ersten Backup; lokal gekürztes Protokoll nach dem Backup | Original wird nicht hochgeladen; Protokoll: Konflikt, kDrive-Kopie unverändert; Vergleich: Fehler | bestanden | `test_local_tampering_is_never_uploaded` |
| 39 | Störfall PC-Verlust: kDrive-Zielordner von Hand heruntergeladen, in neuen Ordner entpackt, geöffnet | Archiv öffnet (Suchindex neu aufgebaut), Prüfung ohne Fehler (nur Schreibschutz-Warnungen), Prüfpaket BESTANDEN | bestanden | `test_restore_from_kdrive_after_pc_loss` |
| 40 | Papier entsorgen: alle Kombinationen der vier Bedingungen | «entsorgbar» nur wenn Papierquelle, Scan bestätigt, 2/2 Zeitstempel und Backup von Original/Manifest/2 Zeitstempeln bestätigt | bestanden | `test_disposal_rule_exhaustive` |
| 41 | Papier entsorgen im echten Ablauf (Bedingung um Bedingung erfüllt) | erst nach der letzten Bedingung «entsorgbar» | bestanden | `test_disposal_step_by_step_in_real_archive` |
| 42 | Offline-Tag: 2 Belege ohne Internet, nächster Start mit Internet | offline: nichts gesendet, Status ausstehend; danach Zeitstempel, Siegel, Backup vollständig, Prüfung (inkl. kDrive) ohne Fehler/Warnungen, Papier entsorgbar, Prüfpaket BESTANDEN | bestanden | `test_offline_day_then_maintenance_completes_everything` |
| 43 | Nachträglich neu aufgebautes Archiv (Review-PoC): PC-Uhr auf die ursprünglichen Daten zurückgestellt, offline neu erfasst (ein Betrag geändert, ein Beleg weggelassen), dann online gestartet (frische Zeitstempel, Siegel) | Prüfung: Warnungen «Archivierungszeit nicht nachgewiesen» je Beleg und «Zeitnachweis» für das Protokoll, «lückenlos nachgewiesen erst seit 08.12.2026»; pruefen.py/pruefen.ps1: BESTANDEN MIT WARNUNGEN bzw. NICHT VOLLSTÄNDIG GEPRÜFT – nie ein sauberes BESTANDEN; ehrliches Archiv: keine Warnung | bestanden | `test_rebuilt_archive_is_flagged_everywhere` |
| 44 | Ehrliche Nutzung: 4 Sitzungen mit je 3 Wochen Abstand (online, Belege, Notiz, Programm schliessen = Siegel) | Keine Warnung «Zeitnachweis»; «lückenlos zeitlich nachgewiesen seit Beginn» | bestanden | `test_honest_daily_use_with_seal_on_close_has_no_time_warnings` |
| 45 | Gleiche Nutzung ohne Siegel beim Schliessen (wie bis Version 1.0) | Warnung «Zeitnachweis» für die letzten Einträge jeder Sitzung – Grund für das Siegel beim Schliessen | bestanden | `test_without_seal_on_close_the_session_tail_is_late` |
| 46 | Zwei Tage offline erfasst, danach online gestartet | Nur Hinweise («Zeitstempel erst … nach der Archivierung») | bestanden | `test_offline_two_days_is_only_a_hint` |
| 47 | Zehn Tage offline erfasst, danach online gestartet | Warnungen «Archivierungszeit nicht nachgewiesen» und «Zeitnachweis» (dokumentiert, Benutzerhandbuch) | bestanden | `test_offline_ten_days_is_a_warning` |
| 48 | Neueste Protokolleinträge noch ohne Siegel: 3 bzw. 10 Tage alt | 3 Tage: keine Warnung («werden mit dem nächsten Siegel nachgewiesen»); 10 Tage: Warnung | bestanden | `test_unsealed_tail_young_ok_old_warning` |
| 49 | Siegel beim Beenden: nur bei neuen Einträgen, nur online, ein Zeitstempel, kein Warten auf den Abstand, nach Fehlschlag 1 h Ruhe | Verhalten wie beschrieben; nie Fehler beim Beenden | bestanden | `test_seal_on_exit_policy` |
| 50 | Kommandozeile: schreibender Befehl (notiz) und lesender Befehl (list) | Nach «notiz» versiegelt, nach «list» kein neues Siegel | bestanden | `test_cli_seals_after_a_writing_command_only` |
| 51 | Programmfenster schliessen mit neuen, unversiegelten Einträgen | Fenster verschwindet, «Protokoll wird versiegelt …», danach Siegel über alle Einträge, dann Programmende | bestanden | `test_gui_close_seals_the_new_entries` |
| 52 | pruefen.ps1 ohne OpenSSL (.NET): echte Zeitstempel von DigiCert, Sectigo, FreeTSA und Test-Zeitstempel; veränderte Daten, veränderter Zeitstempel, falsches Stammzertifikat, abgelaufener oder ungeeigneter Signer | Echte und Test-Zeitstempel gültig; jede Veränderung: ungültig (Exit-Code 1) | bestanden | `test_pruefen_ps1_dotnet_verifies_tokens_without_openssl` |
| 53 | Prüfpaket ohne OpenSSL und ohne .NET-Prüfung (pruefen.py ohne OpenSSL, pruefen.ps1 -OhneOpenSsl -OhneDotNet) | ERGEBNIS: NICHT VOLLSTÄNDIG GEPRÜFT – Signaturen der Zeitstempel nicht geprüft, Exit-Code 2 | bestanden | `test_pruefen_without_any_signature_check_is_not_complete` |
| 54 | SHA-256 der Prüfskripte in Prüfanleitung und Verfahrensdokumentation | Stimmen mit den ausgelieferten pruefen.ps1 und pruefen.py überein | bestanden | `test_documented_script_hashes_match_the_shipped_scripts` |
| 55 | Neu aufgebautes Archiv (Review-PoC), dazu in config.json timestamps.proof_grace_days = 3650 (Änderungen an config.json werden nicht protokolliert) | Frist auf 30 Tage begrenzt: weiterhin Warnungen «Archivierungszeit nicht nachgewiesen» (307 Tage) und «Zeitnachweis», zusätzlich Warnung «Frist des Zeitnachweises in config.json geändert» mit 3650 und 30 Tagen; im Prüfbericht oben «Frist: … ABWEICHEND» | bestanden | `test_grace_setting_cannot_switch_off_the_time_proof` |
| 56 | Ehrliches Archiv mit proof_grace_days 7, 14, ungültig («abc») bzw. 0 | 7: keine Warnung; 14: nur die Warnung zur Frist (14 statt 7 Tage); «abc»: Warnung, es gelten 7 Tage; 0: Warnung, es gilt 1 Tag | bestanden | `test_grace_setting_on_an_honest_archive` |
| 57 | Prüfpaket eines Archivs mit proof_grace_days 14 bzw. 7 | pruefen.ps1/pruefen.py: 14 → HINWEIS «Frist … abweichend eingestellt», geprüft mit 7 Tagen, Ergebnis BESTANDEN; 7 → kein Hinweis | bestanden | `test_scripts_mention_the_grace_setting_and_keep_seven_days` |
| 58 | Neueste Siegel samt «log_sealed»-Einträgen gelöscht, Protokoll ab dort neu geschrieben und neu versiegelt (innerhalb der Frist), kDrive-Kopie von vorher vorhanden | Lokale Prüfung: keine Fehler, kein Zeitnachweis-Problem (dokumentierte Grenze); Prüfung mit kDrive-Vergleich: Fehler «Siegel … liegt auf dem kDrive, fehlt aber auf dem PC» und «Protokoll … gekürzt oder umgeschrieben»; backup-vergleich Exit-Code 3 | bestanden | `test_rewritten_log_tail_with_new_seal_is_caught_by_the_kdrive_copy` |
| 59 | kDrive-Kopie enthält eine Protokoll-Monatsdatei, ein Siegel, einen Prüfbericht und eine Beleg-Datei, die auf dem PC fehlen (auch in Ordnern ohne lokale Datei), sowie eine fremde Datei | Beweisdateien: Fehler; fremde Datei: Warnung «liegt nur auf dem kDrive» | bestanden | `test_evidence_only_on_the_kdrive_is_an_error` |
| 60 | Protokoll nach einem Prüfbericht gekürzt bzw. neu geschrieben, der Prüfbericht bleibt liegen | Fehler «nennt den Protokollstand seq … das Protokoll endet aber bei …» bzw. «… wurde nach diesem Prüfbericht umgeschrieben» | bestanden | `test_left_behind_report_exposes_a_rewritten_log` |
| 61 | Prüfskripte und Kommandozeile «pruefen» bei BESTANDEN MIT WARNUNGEN (neu aufgebautes Archiv) und bei BESTANDEN (ehrliches Archiv) | Exit-Code 4 bzw. 0 (pruefen.ps1, pruefen.py, belegarchiv pruefen, pruefen --bericht-nur-anzeigen) | bestanden | `test_exit_code_4_for_passed_with_warnings` |

## 3. Alle automatischen Tests nach Bereich

| Testdatei | Inhalt | bestanden | übersprungen | fehlgeschlagen |
|---|---|---|---|---|
| `test_acceptance.py` | Acceptance and tamper tests (release 1.0): end-to-end scenarios that validate the system (GeBüV Art. | 43 | 0 | 0 |
| `test_auditlog.py` | Tests for the hash-chained audit log and its tamper detection. | 15 | 0 | 0 |
| `test_backup.py` | Off-site backup (`belegarchiv.backup` / `kdrive_api` / `credentials`) against a local fake kDrive REST API. | 48 | 0 | 0 |
| `test_cli.py` | CLI smoke tests: run `python -m belegarchiv` as a real subprocess. | 3 | 0 | 0 |
| `test_cli_backup.py` | Phase-5 CLI commands: `backup-einrichten` (interactive), `backup`, `backup-status`, `backup-vergleich`, plus the backup / paper-disposal lines of `show` and `add` and of … | 2 | 0 | 0 |
| `test_cli_phase2.py` | Phase-2 CLI commands: `stamp-pending`, `seal`, `zeitstempel`, `verify-timestamps`, `show`/`list`. | 4 | 0 | 0 |
| `test_cli_phase3.py` | Phase-3 CLI commands: `suche`, `ocr [--neu]`, `ocr-pending`, `vorschlag`, `show`/`add` text status. | 5 | 0 | 0 |
| `test_cli_phase6.py` | Phase 6: retention period (`belegarchiv.retention`) and the CLI commands `pruefen`, `pruefpaket`, `reseal`, `show`. | 10 | 0 | 0 |
| `test_corrections_and_index.py` | Tests for metadata corrections, Buchungsreferenz annotations and the SQLite index. | 6 | 0 | 0 |
| `test_export.py` | Prüfpaket (`belegarchiv.export`) and its stand-alone check scripts `pruefen.ps1` / `pruefen.py`. | 19 | 0 | 0 |
| `test_fulltext.py` | Text recognition inside the archive (Phase 3, `fulltext.py` + `app.py` wiring). | 14 | 0 | 0 |
| `test_gui.py` | GUI tests (pytest-qt, Qt `offscreen` platform, offline unless stated). | 30 | 0 | 0 |
| `test_gui_backup.py` | GUI of the kDrive backup (pytest-qt, offscreen): settings dialog with connection test, "Jetzt sichern", status bar, table columns "Backup"/"Papier", the "Papier" filter, the … | 4 | 0 | 0 |
| `test_ids_and_time.py` | Tests for Beleg ID rules and time handling. | 6 | 0 | 0 |
| `test_ingest.py` | Tests for ingesting documents into the archive. | 16 | 0 | 0 |
| `test_init_and_config.py` | Tests for archive initialisation, opening and root resolution (incl. | 7 | 0 | 0 |
| `test_install_script.py` | packaging/install.ps1, run against temp folders only (never the real desktop, SendTo or LOCALAPPDATA). | 3 | 0 | 0 |
| `test_lock.py` | Tests for the exclusive archive write lock. | 3 | 0 | 0 |
| `test_network.py` | Network integration tests against the real TSAs and OpenTimestamps calendars. | 4 | 1 | 0 |
| `test_notes.py` | Free-text notes in the log (1.0): `Archive.add_note`, CLI `notiz`, GUI "Notiz ins Protokoll…". | 5 | 0 | 0 |
| `test_ocr_pipeline.py` | Text extraction pipeline (Phase 3): Windows OCR on images, PDF text layer, scanned PDFs. | 25 | 0 | 0 |
| `test_ots.py` | OpenTimestamps integration (`belegarchiv.ots`) with fake calendars, offline. | 8 | 0 | 0 |
| `test_phase4_library.py` | Phase 4 additions below the GUI: paper-scan confirmation, duplicate lookup, default source, known-name ranking, preview rendering + pdfium lock, maintenance progress, GUI … | 15 | 0 | 0 |
| `test_phase6_gui.py` | Phase 6 GUI tests (pytest-qt, offscreen, offline): verification dialog, Prüfpaket dialog, status bar, fixes. | 7 | 0 | 0 |
| `test_pruefanleitung.py` | Keeps docs/Pruefanleitung.md honest: its stand-alone Python chain check must work. | 1 | 0 | 0 |
| `test_rebuild_attack.py` | Time proof (release 1.1): the rebuild attack of the review and the checks that expose it. | 14 | 0 | 0 |
| `test_reseal.py` | Yearly re-seal (`belegarchiv.reseal`): long-term validity of the evidence (RFC 4998 idea), fake TSAs. | 10 | 0 | 0 |
| `test_review_111.py` | Release 1.1.1: follow-up review - grace period in config.json, rewritten log tail, exit code 4. | 9 | 0 | 0 |
| `test_seals.py` | Log seals (`belegarchiv.seals`) with fake TSAs, offline. | 9 | 0 | 0 |
| `test_search.py` | Full-text search (FTS5 in `index.sqlite`, `Archive.search`). | 37 | 0 | 0 |
| `test_suggest.py` | Field suggestions (`suggest.py`) on synthetic Swiss receipt and invoice texts. | 23 | 0 | 0 |
| `test_timestamps.py` | Archive-level RFC 3161 timestamping (`belegarchiv.timestamps`) with fake TSAs, offline. | 22 | 0 | 0 |
| `test_tsa_verify.py` | RFC 3161 request building and response validation (`belegarchiv.tsa`), offline. | 33 | 0 | 0 |
| `test_validation_and_hashing.py` | Tests for field validation/normalisation and the hashing primitives. | 29 | 0 | 0 |
| `test_verification.py` | Full archive verification (`belegarchiv.verification`, GeBüV Art. | 23 | 0 | 0 |
| **Total** | | **512** | **1** | **0** |

Übersprungene bzw. fehlgeschlagene Tests:

* `test_network::test_freetsa_fallback_works` – übersprungen: FreeTSA lehnt die Anfrage selbst ab (Dienststörung, nicht unser Fehler): rejection: Error during serial number generation.

## 4. Tests mit den echten Diensten

### 4.1 Zeitstempelstellen (in diesem Lauf)

`test_network.py` holt echte Zeitstempel bei DigiCert, Sectigo und FreeTSA
sowie OpenTimestamps-Nachweise und prüft die gespeicherten Zeitstempel
zusätzlich unabhängig mit der OpenSSL-Kommandozeile (`openssl ts -verify`).

| Test | Ergebnis |
|---|---|
| `test_real_ingest_gets_two_tsa_tokens_ots_and_seal` | bestanden |
| `test_openssl_verifies_stored_tokens[digicert]` | bestanden |
| `test_openssl_verifies_stored_tokens[sectigo]` | bestanden |
| `test_maintenance_ots_upgrade_check_is_harmless` | bestanden |
| `test_freetsa_fallback_works` | übersprungen: FreeTSA lehnt die Anfrage selbst ab (Dienststörung, nicht unser Fehler): rejection: Error during serial number generation. |

Erstmals wurden alle drei Zeitstempelstellen am 06.12.2026 mit OpenSSL 4.1
geprüft (Architektur §10.3, Prüfanleitung). FreeTSA lehnt seit Dezember 2026
Anfragen zeitweise selbst ab («Error during serial number generation»); der
Test wird dann mit Begründung übersprungen. FreeTSA ist nur Ersatz, wenn
DigiCert oder Sectigo nicht antworten.

### 4.2 Infomaniak kDrive (von Hand, 08.12.2026)

Smoke-Test `tools\kdrive_smoketest.py` gegen das echte kDrive des
Unternehmens (neuer Testordner im Bereich «Privat»):
**16 von 16 Prüfschritten bestanden** – Verbindungstest, verschachtelte
Ordner mit Leerzeichen/Umlaut, Hoch- und Herunterladen mit identischem
SHA-256, Ablehnung eines vorhandenen Namens (HTTP 409), ETag, neue Version
mit richtigem `If-Match` angenommen und mit falschem abgelehnt (HTTP 412),
Archivierung des echten Testbelegs mit Backup, zweiter Lauf ohne Anfrage,
gewachsenes Protokoll als genau eine neue Version, `backup-vergleich
--hashes`, Status «Papier entsorgen», Token in keiner Datei.

## Beurteilung

Die Abnahme- und Manipulationstests zeigen: jede geprüfte Veränderung von
Originalen, Manifesten, Zeitstempeln, Protokoll, Siegeln, Re-Siegeln und
Prüfberichten wird von der Archivprüfung als Fehler gemeldet (dokumentierte
Ausnahme: die neuesten, noch nicht versiegelten Protokollzeilen ohne neuen
Beleg – sie zeigt der Vergleich mit der kDrive-Kopie, Test «Lokal
verändertes Original … gekürztes Protokoll»); die
Prüfskripte des Prüfpakets erkennen sie ebenfalls (eine in sich stimmige
Neuberechnung von Protokoll und Siegel nur mit Prüfung der Signaturen –
OpenSSL oder .NET; ohne sie lautet das Ergebnis «NICHT VOLLSTÄNDIG
GEPRÜFT», Prüfanleitung §7.3). Rückdatierung über die PC-Uhr wird abgelehnt
bzw. als Warnung sichtbar; ein nachträglich mit zurückgestellter PC-Uhr
neu aufgebautes Archiv zeigt die Warnungen «Archivierungszeit nicht
nachgewiesen» und «Zeitnachweis», und die Prüfskripte schliessen dann nie
mit einem einfachen «BESTANDEN» (ohne Signaturprüfung: «NICHT VOLLSTÄNDIG
GEPRÜFT»); ehrliche Nutzung mit Internet erzeugt keine solche Warnung.
Veränderungen der kDrive-Kopie werden gemeldet
und nie überschrieben; das Papier gilt nur bei erfüllten Bedingungen als
entsorgbar.

Bei jeder neuen Programmversion wird der Testlauf wiederholt und dieses
Protokoll neu erzeugt (Verfahrensdokumentation 3.2).
