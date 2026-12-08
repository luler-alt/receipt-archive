# Änderungsprotokoll

Alle nennenswerten Änderungen an Belegarchiv werden hier festgehalten.

## [Unveröffentlicht]

### Geändert
- **Vorschlag für den Archivordner allgemein:** beim ersten Start wird
  `%USERPROFILE%\Documents\Belegarchiv` vorgeschlagen (bisher ein fester
  Pfad des Entwicklungsrechners). Es ist nur ein Vorschlag: ein bestehendes
  Archiv wird weiterhin über die gespeicherte Wahl in
  `%APPDATA%\Belegarchiv\settings.json` geöffnet.
- **Kommandozeile ohne `--root`** arbeitet jetzt mit dem in der Oberfläche
  gewählten Archiv (`archive_root` aus `settings.json`), erst danach mit dem
  Vorschlag; Reihenfolge `--root` > `BELEGARCHIV_ROOT` > gespeicherte Wahl >
  Vorschlag.
- Beispiele in Dokumentation, Hilfetexten und Bildschirmfotos verwenden einen
  erfundenen Beleg («Muster Elektronik AG») und neutrale Pfade
  (`Firma/Belegarchiv-Backup`, kDrive-ID 1234567).

## [1.1.2] – 2026-12-08

### Behoben
- **Neuer Backup-Zielordner sicherte nichts mehr.** Die Bestätigungen der
  Sicherung im Protokoll galten unabhängig vom Ziel. Nach einem Wechsel von
  kDrive, Bereich oder Zielordner blieb der neue Ordner leer, die Belege
  galten trotzdem als gesichert, und die Regel zur Papiervernichtung stützte
  sich auf Kopien im alten Ordner. Jetzt setzt ein Zielwechsel
  (`backup_configured` mit anderem Ziel) alle Bestätigungen zurück; die
  nächste Sicherung lädt alles in den neuen Ordner. Ein von Hand in
  `config.json` geändertes Ziel wird vor der Sicherung als
  `backup_configured` protokolliert. Der alte Ordner bleibt unverändert.

## [1.1.1] – 2026-12-08

Nachbesserungen aus einer weiteren unabhängigen Prüfung von 1.1.0.

### Geändert (Verhalten)
- **Frist des Zeitnachweises nicht mehr ausschaltbar.** Mit
  `timestamps.proof_grace_days` = 3650 in `config.json` meldete die eigene
  Prüfung des Programms ein neu aufgebautes Archiv ohne Warnung (Änderungen an
  `config.json` werden nicht protokolliert). Wirksam sind jetzt nur noch 1 bis
  30 Tage (ein ungültiger Wert gilt als 7), und jede Abweichung von 7 Tagen
  ist eine **Warnung** «Frist des Zeitnachweises in config.json geändert» mit
  eingestelltem und verwendetem Wert; der Prüfbericht nennt die Frist oben
  («Frist: …»). `paket.json` enthält die Einstellung (`time_proof_grace`); die
  Prüfskripte rechnen weiter mit 7 Tagen und melden eine Abweichung als
  Hinweis.
- **Vergleich mit der kDrive-Kopie:** die Ordner `archiv/`, `log/` (mit
  `seals/`, `reseals/`) und `pruefberichte/` werden auf dem kDrive vollständig
  durchsucht. Eine Beweisdatei (Siegel, Protokoll-Monatsdatei, Re-Siegel,
  Prüfbericht, Original, Manifest, Zeitstempel, OTS), die nur auf dem kDrive
  liegt, ist jetzt ein **Fehler** (bisher eine Warnung, und nur gefunden, wenn
  im selben Ordner noch eine lokale Datei lag): das Protokoll auf dem PC nennt
  sie nicht mehr, wurde also nach der Sicherung gekürzt oder neu geschrieben.
  `backup-vergleich` endet dann mit Exit-Code 3. Die Meldung für eine
  Protokolldatei, deren gesicherte Fassung nicht der Anfang der lokalen ist,
  erklärt das ebenfalls.
- **Prüfberichte:** ein Prüfbericht, dessen Protokollstand (`log_head`) im
  Protokoll nicht mehr vorkommt oder anders lautet, ist ein Fehler
  («Protokoll … nach diesem Prüfbericht gekürzt/umgeschrieben»).
- **Exit-Codes (Achtung bei automatischer Auswertung):** «BESTANDEN MIT
  WARNUNGEN» endet jetzt mit **Exit-Code 4** statt 0 – bei `pruefen.ps1`,
  `pruefen.py` und beim Befehl `pruefen` der Kommandozeile (auch mit
  `--bericht-nur-anzeigen`). Unverändert: 0 = BESTANDEN, 1 = NICHT BESTANDEN
  (Skripte), 2 = NICHT VOLLSTÄNDIG GEPRÜFT (Skripte), 3 = Fehler im Skript bzw.
  Fehler gefunden (`pruefen` der Kommandozeile). Der Selbsttest akzeptiert 0
  und 4.

### Dokumentation
- Verfahrensdokumentation §6.6, Prüfanleitung §3.3, Architektur §11,
  Benutzerhandbuch: die Grenze «jüngster Teil des Protokolls» war zu eng
  beschrieben («nur die laufende Sitzung»). Wer die neuesten Siegel samt
  ihren Einträgen löscht, das Protokoll neu schreibt und neu versiegelt,
  bleibt auf dem PC unbemerkt, solange alles innerhalb der Frist (7 Tage)
  liegt; erkennbar über die kDrive-Kopie oder früher aufbewahrte
  Prüfberichte/Prüfpakete (Vergleich des Protokollstands, Prüfanleitung §3.3).
- Prüfanleitung §7.3 und Verfahrensdokumentation §6.3/§6.6: eine Fälschung
  mit echten, neu geholten Zeitstempeln «scheitert» nicht an den Signaturen;
  die Signaturen beweisen, wann die Daten existierten und dass sie seither
  unverändert sind, aufgedeckt wird die Fälschung durch den Zeitnachweis.
- Prüfanleitung §7.2 (Exit-Codes), §7.1 (`paket.json`), §3.4 (Frist);
  neue SHA-256 der Prüfskripte (§7.5, Verfahrensdokumentation Anhang F; die
  Werte von 1.1.0 bleiben für deren Prüfpakete gültig).

## [1.1.0] – 2026-12-08

Phase 8: Zeitnachweis. Eine unabhängige Prüfung hat gezeigt, dass ein
Archiv mit normalen Programmfunktionen nachträglich neu aufgebaut werden
konnte (PC-Uhr zurückgestellt, offline neu erfasst mit geändertem Betrag und
weggelassenem Beleg, danach online frische Zeitstempel und Siegel) und
trotzdem alle Prüfungen ohne Warnung bestand. Massgebend ist jetzt die
einzige Zeit, die nicht verstellt werden kann: genTime der
Zeitstempelstellen.

### Neu
- **Zeitnachweis** in der vollständigen Prüfung: Ein Beleg, dessen
  Zeitstempel mehr als 7 Tage nach der angegebenen Archivierung liegt (oder
  der nach 7 Tagen noch keinen hat), ist eine **Warnung «Archivierungszeit
  nicht nachgewiesen»** (bisher ein Hinweis; zwischen 1 und 7 Tagen bleibt es
  einer). Jeder Protokolleintrag braucht einen Zeugen innert 7 Tagen: das
  früheste gültige Siegel, Re-Siegel oder den frühesten Beleg-Zeitstempel,
  der einen Protokollstand ab diesem Eintrag festhält (das Manifest nennt den
  Protokollstand bei der Archivierung). Später bestätigte Einträge werden
  abschnittsweise als **Warnung «Zeitnachweis»** gemeldet, ebenso noch nicht
  versiegelte Einträge, die älter als 7 Tage sind. Die Frist ist einstellbar
  (`timestamps.proof_grace_days`).
- Der Prüfbericht nennt oben **«Zeitnachweis: Protokoll lückenlos zeitlich
  nachgewiesen seit …»**; das Ergebnis lautet bei Warnungen «BESTANDEN MIT
  WARNUNGEN», die Statuszeile ist dann orange («keine Fehler, … Warnung(en)»
  bzw. «Zeitnachweis lückenhaft») und nie «in Ordnung».
- **Siegel beim Schliessen:** Beim Schliessen des Programms (und nach jedem
  Befehl der Kommandozeile, der etwas protokolliert hat) werden die Einträge
  seit dem letzten Siegel versiegelt – mit einem Zeitstempel, kurzer
  Wartezeit und kleinem Fenster «Protokoll wird versiegelt …»; ohne Internet
  beim nächsten Start. Einstellungen `seals.on_exit`, `seals.on_exit_timeout_s`.
- **Prüfskripte:** `pruefen.ps1` prüft die Zeitstempel ohne OpenSSL mit den
  .NET-Bordmitteln von Windows (CMS-Signatur, Signer-Zertifikat mit Zweck
  «Zeitstempel» und ESS-Bindung, Zertifikatskette Signatur für Signatur bis
  zum Stammzertifikat des Pakets, gültig zum Zeitpunkt genTime, Hash der
  Daten); Einzelprüfung mit `-Zeitstempel/-Daten/-TsaOrdner`. Beide Skripte
  lesen genTime aus dem Zeitstempel (muss dem Protokoll entsprechen) und
  prüfen den Zeitnachweis (Abschnitt 9, Zeile `ZEITNACHWEIS:` direkt über dem
  Ergebnis). Neue Ergebnisse: «BESTANDEN MIT WARNUNGEN» (Exit-Code 0, die
  Warnungen stehen darunter) und «NICHT VOLLSTÄNDIG GEPRÜFT – Signaturen der
  Zeitstempel nicht geprüft» (Exit-Code 2) statt «BESTANDEN», wenn weder
  OpenSSL noch .NET prüfen konnten; ein Fehler im Skript selbst ergibt
  Exit-Code 3 (bisher 2 bei `pruefen.ps1`). Neue Parameter `-OhneDotNet`,
  `-FristTage` bzw. `--frist-tage`.
- **SHA-256 der Prüfskripte** in der Prüfanleitung (§7.5) und in der
  Verfahrensdokumentation (Anhang F, unterschrieben = unabhängige Referenz);
  das Programm zeigt sie beim Erstellen eines Prüfpakets (zum separaten
  Weitergeben). Ein Test hält die Werte mit den Skripten synchron.

### Geändert
- Verfahrensdokumentation §6.6 «Grenzen» neu gefasst: was Zeitstempel
  beweisen, der Neuaufbau mit zurückgestellter Uhr und wie er jetzt erkannt
  wird, die verbleibende Grenze (Neuaufbau mit ehrlichen, aktuellen Daten
  zeigt nur «spät archiviert» – Abgleich mit Buchhaltung und früher
  übergebenen Prüfpaketen), kDrive als Sicherung und nicht als unabhängiger
  Zeuge. Dazu 6.3, 6.4, 8.1, 9.3 (Störfall «Zeitnachweis»), Checklisten.
- Backup-Beschreibung präzisiert (Dokumentation, Hilfetexte): Belege
  (Original, Manifest, Zeitstempel), Siegel und Prüfberichte werden nie
  überschrieben; wachsende Dateien erhalten eine neue Version nur, wenn die
  neue Fassung die alte nachweislich enthält, und kDrive behält die frühere;
  `config.json` wird als neue Version ersetzt.
- Benutzerhandbuch: Zeitnachweis (was die Warnungen bedeuten, was nach einer
  längeren Offline-Erfassung zu tun ist), Programm schliessen.
- Prüfanleitung: §3.4 Zeitnachweis, Prüfung ohne OpenSSL, Ergebnisse und
  Exit-Codes, Echtheit der Prüfskripte.

### Hinweis zum Update
- Ein mit Version 1.0 geführtes Archiv kann für die Zeit vor dem Update
  Warnungen «Zeitnachweis» zeigen: 1.0 versiegelte die letzten Einträge einer
  Sitzung erst beim nächsten Start. Die Warnungen sind dann mit einer Notiz
  zu erklären; ab dem Update gilt der Nachweis wieder lückenlos. (Das
  produktive Archiv wird erst mit 1.1 angelegt.)

## [1.0.0] – 2026-12-08

Erste produktive Version (Phase 7: Verfahrensdokumentation, Validierung,
Abschlussprüfung).

### Zusammenfassung 1.0
Belegarchiv bewahrt Buchungsbelege nach Art. 958f OR und GeBüV auf:
unveränderte Originale mit Manifest und SHA-256/SHA-512, lückenlose Nummern
`JJJJ-MM-NNN`, hashverkettetes Protokoll mit täglichen Siegeln,
Zeitstempel von zwei unabhängigen Zeitstempelstellen (RFC 3161) und
OpenTimestamps, jährliches Re-Siegel, Texterkennung und Volltextsuche,
Windows-Oberfläche mit Installation, Backup auf Infomaniak kDrive (nur
hochladen, bestätigt durch erneutes Herunterladen), Status «Papieroriginal
darf entsorgt werden», monatliche vollständige Prüfung mit Prüfbericht,
Prüfpaket mit Prüfskript ohne Installation, Aufbewahrungsfrist je Beleg.

### Neu
- **Verfahrensdokumentation** (`docs\Verfahrensdokumentation.md`, GeBüV Art. 4):
  Organisation, Systembeschreibung, Belegfluss, Scannen und Vernichtung von
  Papierbelegen (mit Warteregel und Ausnahmen), Integrität, Protokollierung,
  Datensicherung, Kontrollen und Störfall-Abläufe (inkl. Wiederherstellung
  nach PC-Verlust), Migration, Zugriffsschutz, Aufbewahrung; Checklisten
  (monatlich, jährlich, Jahresabschluss, MWST-Eintragung), Vorlage
  Störfall-Protokoll, Änderungsverzeichnis, Freigabe. Platzhalter für die
  Angaben des Unternehmens.
- **Testprotokoll** (`docs\Testprotokoll.md`): Validierung aus einem echten
  Testlauf mit Abnahme- und Manipulationstests.
- **Notiz ins Protokoll** (Menü Archiv, Kommandozeile `notiz "Text"
  [--beleg Nummer]`): freier Text als neues Protokoll-Ereignis
  `note_added`, z.B. für Störfälle, Massnahmen und vernichtete Papierbelege.
- **Prüfung der PC-Uhr** in der vollständigen Prüfung: rückwärts laufende
  Protokollzeiten (z.B. Rückdatierung durch Zurückstellen der Uhr) und
  protokollierte Abweichungen zu den Zeitstempelstellen sind Warnungen; je
  Beleg ein Hinweis, wenn der Zeitstempel erst lange nach der Archivierung
  eingeholt wurde (Zeitpunkt der Speicherung ab dem Zeitstempel nachgewiesen),
  und ein Fehler, wenn der Monat der Belegnummer nicht zur Archivierungszeit
  passt.
- `.gitattributes` (einheitliche Zeilenenden).

### Geändert
- kDrive-Vergleich: eine Datei, die als gesichert bestätigt war und auf dem
  kDrive fehlt, heisst jetzt «auf kDrive gelöscht» und ist ein Fehler
  (Prüfung mit kDrive-Vergleich; `backup-vergleich` Exit-Code 3). Bisher
  erschien sie als «noch nicht auf dem kDrive» (Hinweis), obwohl das Backup
  bestätigte Dateien nie von selbst neu hochlädt.
- Programmpaket enthält zusätzlich Verfahrensdokumentation und Testprotokoll.
- Dokumentation durchgesehen (Benutzerhandbuch mit Notiz und regelmässigen
  Aufgaben, README mit allen Dokumenten, Architektur §22, Prüfanleitung).

### Behoben
- Meldung «… ist keine Ordner» beim Prüfpaket heisst richtig «… ist kein Ordner».

## [0.7.0] – 2026-12-08

Phase 6: vollständige Prüfung, Prüfpaket, jährliches Re-Siegel, Aufbewahrungsfrist.

### Neu
- **Vollständige Archivprüfung** (`verification.py`; GeBüV Art. 10): Hashkette
  und Siegel; je Beleg Original neu gehasht (SHA-256 **und** SHA-512) gegen
  Manifest und Protokoll, Manifest gegen Protokoll, alle Zeitstempel offline
  nachgeprüft (fest hinterlegte Stammzertifikate, Zeitpunkt genTime),
  OpenTimestamps-Nachweis, Schreibschutz, **Lesbarkeit** (PDF: jede Seite
  darstellbar; Bilder vollständig dekodierbar), unerwartete Dateien und
  Ordner, abgeleiteter Text (nur Warnung), Backup-Stand; optional Vergleich
  mit der kDrive-Kopie (jede Datei heruntergeladen). Schweregrade Fehler /
  Warnung / Hinweis / OK, Fortschritt, abbrechbar.
- **Prüfbericht** `pruefberichte\JJJJ\…_pruefbericht.txt` (Deutsch) und `.json`,
  schreibgeschützt, protokolliert als `archive_verified` mit SHA-256; wird
  mitgesichert und bei jeder späteren Prüfung kontrolliert.
- **Automatisch**: Wartung prüft alle 30 Tage vollständig, jährlich inkl.
  kDrive-Vergleich (einstellbar in `config.json`, Abschnitt `verification`).
  Statuszeile «Letzte Prüfung: …», rot bei Fehlern.
- **Prüfpaket** (`export.py`): Geschäftsjahr oder Zeitraum (nach Belegdatum
  oder Archivierungsdatum) als ZIP (oder Ordner) mit Belegen, vollständigem
  Protokoll, Siegeln, Re-Siegeln, Zertifikaten, neuestem Prüfbericht,
  `INHALT.csv` (Excel CH), Prüfanleitung (MD + HTML), `PRUEFSUMMEN.sha256`,
  `paket.json` und den Prüfskripten **`pruefen.ps1`** (Windows PowerShell 5.1,
  ohne Installation, prüft Dateien, Hashkette, Belege, Siegel, Re-Siegel,
  Stammzertifikate und mit OpenSSL alle Zeitstempel) und `pruefen.py`.
  ZIP mit `.sha256`-Begleitdatei; protokolliert als `export_created`.
- **Jährliches Re-Siegel** (`reseal.py`): Liste aller Beweisdateien mit SHA-256
  und Gesamt-Hash, neu zeitgestempelt (`log\reseals\`, `archive_resealed`);
  einmal pro Kalenderjahr und wenn ein TSA-Zertifikat innert 2 Jahren
  abläuft; nur wenn alle Dateien unverändert sind. Wird geprüft und gesichert.
- **Aufbewahrungsfrist** je Beleg (10 Jahre ab Ende des Geschäftsjahres;
  Geschäftsjahresende in `config.json`, `settings.retention`): Detailansicht,
  `show`, Prüfbericht, INHALT.csv. Keine Löschfunktion.
- Kommandozeile: `pruefen [--kdrive] [--bericht-nur-anzeigen]`, `pruefpaket`,
  `reseal [--force]`; `show` zeigt die Aufbewahrungsfrist.
- Oberfläche: «Archiv prüfen» mit Fortschritt, Abbrechen, Ergebnissen nach
  Schweregrad, «Bericht öffnen» und kDrive-Option; «Prüfpaket erstellen…».
- Selbsttest: vollständige Prüfung, Prüfpaket und `pruefen.ps1` mit Windows
  PowerShell 5.1 (sauber bestanden, verändertes Original erkannt).

### Behoben
- Die Vorschau warf einen Fehler im Hintergrund («Internal C++ object already
  deleted»), wenn die Detailansicht vor dem Ende der Darstellung geschlossen
  wurde. Ergebnisse geschlossener Fenster werden jetzt verworfen.
- Test gegen FreeTSA: lehnt der Dienst selbst ab («rejection: Error during
  serial number generation»), wird der Test mit Begründung übersprungen statt
  rot; eigene Prüffehler lassen ihn weiterhin scheitern.

## [0.6.0] – 2026-12-08

Phase 5 überarbeitet: Backup über die **kDrive-API** statt WebDAV.

### Geändert
- **Transport des Backups**: WebDAV wird mit dem Angebot kSuite Standard von
  Infomaniak abgelehnt (HTTP 403, Infomaniak-Hilfe 2409/2419). Das Backup
  verwendet jetzt die offizielle kDrive-REST-API (`https://api.infomaniak.com`)
  mit einem **API-Token** (Infomaniak Manager › API-Token, Bereich «drive»).
  Die Regeln bleiben gleich: nur hochladen, Belege nie überschreiben,
  Konflikte einmal protokollieren, Bestätigung durch erneutes Herunterladen
  und SHA-256, Hash-Abgleich mit dem Protokoll vor dem Hochladen,
  Präfix-Regel für das Protokoll, OTS-Aktualisierungsregel, Stand nur aus dem
  Protokoll, keine Endlosläufe, keine Protokoll-Flut, Status «Papier
  entsorgen».
- Neue Dateien werden mit `conflict=error` hochgeladen (der Server verweigert
  einen vorhandenen Namen, HTTP 409). Wachsende Dateien (Protokoll des
  laufenden Monats, Zertifikate, aktualisierter OTS-Nachweis, `config.json`)
  werden – nur unter den bisherigen Regeln – als **neue Version derselben
  Datei** hochgeladen (`conflict=version` mit `If-Match` auf die zuvor
  geprüfte Fassung; kDrive behält die alte Fassung in der
  Versionsgeschichte). Die Kopie hat weiterhin genau die Ordnerstruktur des
  Archivs.
- Der Client (`kdrive_api.py`, nur Standardbibliothek) kennt genau fünf
  Anfragen (auflisten, Metadaten, Ordner anlegen, hochladen, herunterladen);
  Löschen, Verschieben, Umbenennen usw. sind technisch ausgeschlossen
  (Positivliste). TLS-Prüfung immer an, höchstens 55 Anfragen pro Minute
  (Infomaniak erlaubt 60), Wiederholungen mit Wartezeit bei Netzfehlern,
  5xx und HTTP 429 (`Retry-After`), seitenweise Ordnerlisten, Umleitungen
  beim Herunterladen ohne Weitergabe des Tokens an fremde Server, klare
  Meldung bei Dateien über 1 GB (API-Grenze).
- **Zielordner = Pfad in einem Bereich**: Einstellungen `drive_id`, `space`
  (`private`/`team`, Bereich «Privat» wird über seine Sichtbarkeit gefunden,
  nicht über den übersetzten Namen) und `folder` (Pfad mit `/`, z.B.
  `Firma/Belegarchiv-Backup`; vorhandene Ordner werden verwendet,
  fehlende angelegt; Leerzeichen, Bindestriche, Umlaute in NFC; `/` am
  Anfang, `..` und leere Teile werden abgelehnt). Vorgabe `Belegarchiv-Backup`.
- Token in der Windows-Anmeldeinformationsverwaltung
  (`Belegarchiv:kDrive-API:<kDrive-ID>`), nie in Dateien oder im Protokoll.
  `backup_configured` protokolliert `{drive_id, space, folder}`.
- Dialog **Archiv › Backup (kDrive)…**: kDrive-ID (ganze Adresse wird
  akzeptiert), Bereich, «Zielordner (Pfad im gewählten Bereich)», API-Token,
  Hilfetext, «Verbindung testen», «Speichern», «Speichern und jetzt
  sichern». Der Verbindungstest legt jedes Mal eine **neue** kleine Datei
  `_verbindungstest/verbindungstest-<Zeit>.txt` an (nichts wird überschrieben).
- Kommandozeile: `backup-einrichten --kdrive-id … --bereich privat|gemeinsam
  --ordner …` (Token unsichtbar abgefragt). `backup-vergleich` legt auch den
  Zielordner nie an.
- Fehlermeldungen: «API-Token ungültig oder abgelaufen», «Keine Berechtigung
  (Token braucht den Bereich 'drive' bzw. Zielordner prüfen)», «kDrive-ID
  nicht gefunden», «Kein Speicherplatz mehr auf dem kDrive», «Zu viele
  Anfragen (HTTP 429)».
- Selbsttest: Backup mit dem echten API-Client gegen eine kleine Nachbildung
  der kDrive-API im Speicher (inkl. verschachteltem Zielordner und neuer
  Protokollversion).
- Dokumentation: Benutzerhandbuch (API-Token, kDrive-ID, Zielpfad, Warnung
  zum synchronisierten kDrive-Ordner auf dem PC), Architektur §17,
  Prüfanleitung §6 (wo die Kopie liegt, neueste Fassung, Versionen).

### Entfernt
- WebDAV-Client `webdav.py`, die WebDAV-Einstellungen (`url`, `username`,
  `remote_folder`, `conditional_put`) und die WebDAV-Tests (in der
  Git-Geschichte erhalten). Ein mit 0.5.0 eingerichtetes Backup gilt als
  «nicht eingerichtet»; beim Neueinrichten werden die alten Angaben und das
  alte App-Passwort aus der Anmeldeinformationsverwaltung entfernt.

## [0.5.0] – 2026-12-06

Phase 5 (Backup auf Infomaniak kDrive, Papier entsorgen).

### Neu
- Backup auf **Infomaniak kDrive** über WebDAV
  (`https://<kDrive-ID>.connect.kdrive.infomaniak.com`, Benutzer = E-Mail des
  Infomaniak-Logins, App-Passwort): Originale, Manifeste, Zeitstempel,
  OpenTimestamps-Nachweise, Protokoll, Siegel, TSA-Zertifikate und
  `config.json` werden in derselben Ordnerstruktur in einen Zielordner
  (Standard `/Belegarchiv-Backup`) hochgeladen. Nicht gesichert:
  `index.sqlite`, `staging\`, `abgeleitet\` (neu erzeugbar).
- **Nur hochladen**: Der WebDAV-Teil kennt kein Löschen/Verschieben.
  Beweisdateien werden einmal hochgeladen (mit `If-None-Match: *`); weicht
  eine Datei auf dem kDrive ab, wird sie nie überschrieben, sondern als
  Konflikt gemeldet und protokolliert. Protokoll- und Zertifikatsdateien
  werden nur ersetzt, wenn die Kopie byte-genau der Anfang der lokalen Datei
  ist; ein OpenTimestamps-Nachweis nur bei der protokollierten
  Bitcoin-Aktualisierung, wenn der neue alle Bestätigungen des alten enthält.
- **Bestätigung**: Jede Datei gilt erst als gesichert, wenn sie nach dem
  Hochladen wieder heruntergeladen wurde und der SHA-256 übereinstimmt.
  Lokal veränderte Beweisdateien (Hash ≠ Protokoll) werden nie gesichert.
- Neue Protokoll-Ereignisse `backup_configured` (nur Server und Ordner, kein
  Benutzername), `backup_confirmed` (je Beleg, Dateien mit SHA-256),
  `backup_files_confirmed`, `backup_conflict`, `backup_failed`. Der Stand
  wird nur aus dem Protokoll abgeleitet; gleiche Fehler/Konflikte werden
  nicht wiederholt protokolliert; ein Lauf ohne Neues sendet keine Anfrage
  und schreibt nichts.
- Auslöser: nach jedem Beleg (nach Zeitstempeln, OTS, Texterkennung,
  Siegel), bei der Wartung (Programmstart, alle 4 Stunden,
  `stamp-pending`), «Jetzt sichern» bzw. CLI `backup`. Ohne Internet oder
  ohne Einrichtung bleibt der Beleg normal archiviert («Backup ausstehend»).
- App-Passwort in der **Windows-Anmeldeinformationsverwaltung**
  (`CredWriteW`/`CredReadW` über ctypes, keine neue Abhängigkeit); nie in
  `config.json`, Protokoll oder Einstellungen.
- **«Papieroriginal darf entsorgt werden»**: nur bei Scan/Foto von Papier
  mit bestätigtem Scan, vollständigen Zeitstempeln (2/2) und bestätigtem
  Backup von Original, Manifest und Zeitstempeln; sonst mit Begründung.
  Angezeigt im Ergebnis nach dem Erfassen (aktualisiert sich nach dem
  Hintergrund-Backup), in der neuen Spalte «Papier», mit dem Filter
  «Papier: entsorgbar», im neuen Reiter «Backup & Papier» der Detailansicht
  und bei `show`/`add`.
- Oberfläche: Dialog **Archiv › Backup (kDrive)…** mit «Verbindung testen»
  (Zielordner prüfen/anlegen, kleine Testdatei
  `_verbindungstest/verbindungstest.txt` schreiben und lesen), «Jetzt
  sichern» (Menü und Werkzeugleiste), Backup-Stand in der Statuszeile,
  Spalte «Backup».
- Kommandozeile: `backup-einrichten`, `backup`, `backup-status`,
  `backup-vergleich [--hashes]`.
- Selbsttest: Windows-Anmeldeinformationsverwaltung (Test-Eintrag, wird
  wieder entfernt) und Backup über WebDAV an einen lokalen Testserver.
- Dokumentation: Benutzerhandbuch-Kapitel «Backup auf kDrive einrichten» und
  «Papier entsorgen – wann ist es erlaubt?», Architektur §17,
  Prüfanleitung §6 (kDrive-Kopie als unabhängiges Beweismittel).

### Geändert
- `config.json` wird atomar geschrieben; neuer Abschnitt `settings.backup`.
- Hauptfenster: Filter «Papier», Spalten «Backup» und «Papier».

## [0.4.0] – 2026-12-06

Phase 4 (grafische Oberfläche und Windows-Paket).

### Neu
- Grafische Oberfläche (PySide6/Qt, deutsch): Hauptfenster mit grosser
  Ablagefläche («Beleg hierher ziehen – PDF oder Foto»), «Datei wählen…»,
  Live-Volltextsuche, Filter Jahr/Monat/Kategorie, Tabelle mit
  Zeitstempel-Ampel (grün/gelb/rot) und Status der Texterkennung,
  Statuszeile mit Archivpfad und Ergebnis der Hintergrund-Wartung.
- «Beleg erfassen»: Vorschau (PDF-Seiten, Fotos mit EXIF-Ausrichtung, Zoom,
  Blättern), Formular mit Vorschlägen der Texterkennung (gelb markiert, mit
  Sicherheit und anklickbaren Alternativen), frühere Lieferanten/Kategorien
  zur Auswahl und vor dem OCR-Vorschlag, Duplikaterkennung vor jeder Eingabe,
  Fehlermeldungen direkt unter den Feldern, Warteschlange für mehrere
  Dateien, Ergebnis mit grosser Belegnummer und «Nummer kopieren».
- Papierbelege (Scan/Foto): Bestätigung «Scan/Foto ist vollständig und gut
  lesbar …» ist Pflicht und wird als neues Protokoll-Ereignis
  `paper_scan_confirmed` festgehalten (Grundlage für Phase 5: Papieroriginal
  darf entsorgt werden). Nachträglich mit «Scan bestätigen…» bzw.
  `Archive.confirm_paper_scan`; CLI: `add … --scan-vollstaendig`.
- Detailansicht: Vorschau, aktuelle Angaben (Korrekturen markiert),
  Änderungsverlauf, Zeitstempel pro Zeitstempelstelle mit Offline-Prüfung,
  OpenTimestamps-Stand, erkannter Text; «Original öffnen» (protokolliert),
  «Korrigieren…» (Begründung Pflicht), «Buchungsreferenz…», «Nummer
  kopieren», «Neue Version erfassen» (ersetzt den Beleg). Kein Löschen.
- «Archiv prüfen» (Hashkette, Manifeste, Siegel, alle Zeitstempel und
  OTS-Nachweise) mit Bericht; Protokoll-Ansicht mit Filter nach Beleg und
  Ereignis; Benutzerhandbuch im Programm (F1).
- Hintergrund-Wartung beim Start und alle 4 Stunden (fehlende Zeitstempel,
  OpenTimestamps, Texterkennung, Tagessiegel), ohne die Oberfläche zu
  blockieren; offline ist kein Fehler.
- Erststart-Dialog (neues Archiv anlegen / bestehendes öffnen), Archivpfad
  in `%APPDATA%\Belegarchiv\settings.json`; ein Programmfenster pro
  Benutzer und Archiv: weitere Starts (Desktop-Verknüpfung, «Senden an»)
  übergeben ihre Dateien an das laufende Fenster; klare Meldung, wenn das
  Archiv durch einen anderen Vorgang gesperrt ist.
- Windows-Paket: PyInstaller-Programmordner (`Belegarchiv.exe` mit Symbol und
  Versionsinfo, `belegarchiv-cli.exe` für die Kommandozeile),
  `packaging\build.ps1`, `packaging\install.ps1` (Installation ohne
  Adminrechte nach `%LOCALAPPDATA%\Programs\Belegarchiv`, Desktop-Verknüpfung,
  «Senden an», `-Uninstall`), Selbsttest `--selftest`.
- Neues Dokument `docs\Benutzerhandbuch.md` mit Bildschirmfotos.

### Geändert
- `app.run_maintenance` meldet den Fortschritt (`progress`-Rückruf).
- `textextract`: alle pdfium-Aufrufe unter einer gemeinsamen Sperre
  (pdfium ist nicht threadsicher; Vorschau und Texterkennung laufen
  gleichzeitig); neue Funktion `render_preview`.
- Neue öffentliche Hilfsfunktionen: `Archive.archived_id_for_sha256`,
  `Archive.paper_scan_confirmation`, `filetypes.default_source`,
  `suggest.rank_known_names`, `manifest.PAPER_SOURCES`.
- Abhängigkeit `PySide6-Essentials` (nur die Grundmodule von Qt).

## [0.3.0] – 2026-12-06

Phase 3 (Texterkennung und Volltextsuche).

### Neu
- Texterkennung für jeden Beleg: eingebetteter Text von PDF-Seiten
  (pypdfium2), sonst Texterkennung von Windows (`Windows.Media.Ocr`, offline)
  für Fotos, Scans und gescannte PDF-Seiten; JPEG, PNG, TIFF (mehrseitig),
  HEIC/HEIF; Ausrichtung aus EXIF, gedrehte Scans werden erkannt.
  Bildvorbereitung für Kassenzettel: Graustufen + Kontrastausgleich, drei
  Auflösungen, Zeilen werden aus den Wortpositionen rekonstruiert.
- Der erkannte Text ist abgeleitete Hilfsdaten, kein Beweismittel: Ablage
  unter `abgeleitet\ocr\JJJJ\MM\<Nummer>.txt` (+ `.json`), nie im
  Beleg-Ordner oder im Manifest; Original und Manifest bleiben unverändert.
- Neue Protokoll-Ereignisse `ocr_completed` (Engine, Sprache, Zeichen, Seiten,
  SHA-256 des Textes, Anlass) und `ocr_failed`.
- Texterkennung läuft nach dem Archivieren (nach den Zeitstempeln) und
  blockiert es nie; Fehlendes wird mit `ocr-pending`, `stamp-pending` bzw.
  beim Programmstart nachgeholt. `ocr ID --neu` erkennt neu (protokolliert).
  Veränderte oder gelöschte Textdateien werden erkannt und neu erzeugt.
- Zwischenspeicher nach SHA-256: der vor dem Archivieren erkannte Text (für
  das Vorausfüllen in der künftigen Oberfläche) wird beim Archivieren
  wiederverwendet.
- Vorschläge für Belegdatum, Betrag, Währung, MWST-Betrag/-Satz und Lieferant
  mit Sicherheit und Fundstelle (Schweizer Formate wie `1'099.95`,
  `649,95`, `28.11.26`, „TOTAL CHF“, „MWST“, „TVA“; MWST-Prüfung über den
  Satz).
- Volltextsuche (SQLite FTS5) über Nummer, Datum, Lieferant, Betrag,
  Kategorie, Notiz, Buchungsreferenz und erkannten Text; Umlaute/Akzente
  egal, Wortanfänge genügen, beliebige Eingaben sicher; Filter nach Datum,
  Betrag, Kategorie, Währung.
- Neue Befehle: `suche`, `ocr ID [--neu]`, `ocr-pending`, `vorschlag DATEI`;
  `show` zeigt Status und Anfang des erkannten Textes, `add` den Status.
- `config.json`: neuer Abschnitt `settings.ocr` (Sprachen, Auflösungen,
  PDF-Einstellungen, Aufbewahrung des Zwischenspeichers).

### Geändert
- Suchindex Schema-Version 2 (wird automatisch neu aufgebaut).
- `Archive.append_event(..., reindex=[...])`, neu `Archive.search()` und
  `Archive.logged_sha256()`.
- Neue Laufzeit-Abhängigkeiten: `Pillow`, `pillow-heif`, `pypdfium2`,
  `winrt-…` (Windows-OCR).

## [0.2.0] – 2026-12-06

Phase 2 (vertrauenswürdige Zeitstempel, GeBüV Art. 8 und 9).

### Neu
- RFC-3161-Zeitstempel über die Bytes jedes `manifest.json` (damit über
  Original-Hash, Angaben und Archivierungszeitpunkt) von zwei unabhängigen
  Zeitstempelstellen: DigiCert und Sectigo, FreeTSA als Ersatz. Ablage als
  `manifest.json.<tsa>.tsr` (schreibgeschützt), Zertifikate unter
  `tsa-certs\<tsa>\` (`root.pem`, `chain.pem`, `signers.pem`).
- Vollständige Prüfung jeder Antwort: Status, Hash, Nonce, Signatur,
  ESS-Zertifikatsbindung, Verwendungszweck „Time Stamping“, Zertifikatskette bis
  zu fest hinterlegten Stammzertifikaten, Gültigkeit zum Zeitstempel-Zeitpunkt,
  Abweichung zur PC-Uhr (Warnung ab 5 Minuten, Ablehnung ab 24 Stunden).
- Zeitstempel-Status je Beleg aus dem Protokoll: ausstehend (rot), teilweise
  (gelb), vollständig (grün, 2 TSAs).
- Fehlende Internetverbindung blockiert nie die Archivierung; fehlende
  Zeitstempel werden mit `stamp-pending` (bzw. beim Programmstart) nachgeholt.
  Pause von 15 Sekunden zwischen Anfragen an Sectigo.
- Protokoll-Siegel: täglich (sofern sich etwas geändert hat) zeitgestempelter
  Protokollstand in `log\seals\`; `verify-log` erkennt damit gekürzte oder
  umgeschriebene Protokolle.
- OpenTimestamps: zusätzlicher, Bitcoin-verankerter Nachweis
  `manifest.json.ots`, wird später automatisch vervollständigt.
- Neue Protokoll-Ereignisse: `timestamp_obtained`, `timestamp_failed`,
  `clock_skew_detected`, `log_sealed`, `ots_stamped`, `ots_upgraded`,
  `ots_failed`.
- Neue Befehle: `stamp-pending`, `seal [--force]`, `zeitstempel ID`,
  `verify-timestamps [ID]`; `show` und `list` zeigen den Zeitstempel-Status;
  globale Option `--offline`.
- `config.json` enthält neu die Einstellungen für Zeitstempelstellen,
  OpenTimestamps und Siegel (fehlende Werte: eingebaute Standardwerte).
- Prüfanleitung für Revisoren (`docs\Pruefanleitung.md`): Prüfung mit OpenSSL,
  Hashkette, Siegel, OpenTimestamps.

### Geändert
- Öffentliche Erweiterungs-Schnittstelle von `Archive` (`locked()`,
  `append_event()`, `log_entries()`, `log_head()`, `now()`, `beleg_dir()`,
  `settings()`, Haken `verify_checks`); bisher privates `_locked()` heisst
  jetzt `locked()`.
- Neue Laufzeit-Abhängigkeiten: `cryptography`, `asn1crypto`, `opentimestamps`.

## [0.1.0] – 2026-12-06

Phase 1 (Kern), erste Version.

### Neu
- Archiv anlegen (`init`) mit fester Ordnerstruktur und `config.json`.
- Belege archivieren (`add`): PDF, JPEG, PNG, HEIC/HEIF, TIFF; Prüfung des
  Dateiinhalts (Signatur), bitgenaue Kopie mit Hash-Prüfung (SHA-256 und
  SHA-512), schreibgeschützte Ablage unter `archiv\JJJJ\MM\<Nummer>\`.
- Lückenlose Beleg-Nummern `JJJJ-MM-NNN` nach Archivierungszeit (Zürich),
  monatlich neu beginnend; Fehlschläge nach Nummernvergabe werden protokolliert.
- `manifest.json` pro Beleg (Schema `belegarchiv.manifest/1`) mit Hashes,
  Herkunft und Buchhaltungsangaben; Beträge als exakte Dezimalwerte.
- Hashverkettetes, nur anfügbares Protokoll (GeBüV Art. 8), eine Datei pro
  Monat, mit Prüfung (`verify-log`) auf Veränderung, Löschung, Einfügung,
  Vertauschung und fehlende Monatsdateien sowie Abgleich der Manifeste.
- Duplikaterkennung über SHA-256.
- Korrekturen (`correct`, mit Pflicht-Begründung) und Buchungsreferenz
  (`buchungsref`) als Protokolleinträge; Original und Manifest bleiben
  unverändert.
- Ersetzen eines Belegs durch eine korrigierte Fassung (`add --ersetzt`).
- SQLite-Suchindex als Zwischenspeicher, jederzeit neu aufbaubar
  (`rebuild-index`), erkennt veraltete Stände selbst.
- Sperre gegen gleichzeitiges Schreiben durch zwei Programminstanzen.
- Kommandozeile mit deutschen Meldungen: `init`, `add`, `list`, `show`,
  `correct`, `buchungsref`, `verify-log`, `rebuild-index`.
