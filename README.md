# Belegarchiv (receipt-archive)

**English summary.** Belegarchiv is a free, local Windows desktop application
for a small Swiss company (KMU) to archive its accounting receipts (Belege).
It is designed to meet the Swiss Ordinance on Keeping Business Records
(GeBüV, SR 221.431) and Art. 958f of the Code of Obligations (OR); see
[kmu.admin.ch – electronic bookkeeping](https://www.kmu.admin.ch/en/electronic-bookkeeping).
Every receipt is stored unchanged and read-only, gets a gapless number
`YYYY-MM-NNN`, RFC 3161 timestamps from two public timestamp authorities plus
an OpenTimestamps proof, and every action is recorded in a hash-chained log.
Changes cannot go unnoticed: a full verification and a stand-alone audit
package (`pruefen.ps1`, runs on stock Windows PowerShell) detect them. Backup
is an upload-only copy to Infomaniak kDrive. The user interface and the
documentation are in German.

**Status:** compliance with Swiss law has **not been officially verified**
(no audit or certification). Use at your own risk and have your
Verfahrensdokumentation reviewed by your accountant (Treuhänder). License: MIT.

---

## Deutsch

Revisionssicheres Archiv für Buchhaltungsbelege einer Einzelperson-Firma in der
Schweiz, ausgerichtet auf die Geschäftsbücherverordnung (GeBüV, SR 221.431) und
Art. 958f OR.

Was das Programm macht:

- Belege (PDF, JPEG, PNG, HEIC/HEIF, TIFF) werden **unverändert** abgelegt,
  bitgenau geprüft (SHA-256/SHA-512) und schreibgeschützt gespeichert.
- Jeder Beleg erhält eine fortlaufende, lückenlose Nummer `JJJJ-MM-NNN`
  (z.B. `2026-12-001`) und ein `manifest.json` mit allen Angaben.
- Jede Änderung (Korrektur, Buchungsreferenz, abgelehnte Duplikate,
  Fehlschläge) wird in einem **hashverketteten Protokoll** festgehalten
  (GeBüV Art. 8). Originale und Manifeste werden nie überschrieben.
- Eine SQLite-Datenbank dient nur als Suchindex und kann jederzeit aus
  Manifesten und Protokoll neu erzeugt werden.
- Jedes Manifest erhält **vertrauenswürdige Zeitstempel** (RFC 3161) von zwei
  unabhängigen Zeitstempelstellen (DigiCert und Sectigo, Ersatz: FreeTSA) und
  zusätzlich einen **OpenTimestamps-Nachweis** in der Bitcoin-Blockchain
  (GeBüV Art. 9: Zeitpunkt der Speicherung unverfälschbar nachweisbar).
- Das Protokoll wird täglich und beim Schliessen des Programms **versiegelt**
  (zeitgestempelter Protokollstand), damit auch das Löschen der neuesten
  Einträge auffällt. Die Prüfung verlangt, dass jeder Beleg und jeder
  Protokolleintrag innert 7 Tagen durch einen Zeitstempel bestätigt ist
  (**Zeitnachweis**): ein nachträglich mit zurückgestellter PC-Uhr neu
  aufgebautes Archiv fällt so auf.
- Alles ist ohne dieses Programm mit OpenSSL prüfbar:
  [docs/Pruefanleitung.md](docs/Pruefanleitung.md).
- Der Text jedes Belegs wird erkannt (eingebettete PDF-Texte, sonst die
  **Texterkennung von Windows**) und ist per **Volltextsuche** auffindbar.
  Aus dem Text schlägt das Programm Belegdatum, Betrag, Währung, MWST und
  Lieferant vor. Der erkannte Text ist eine Hilfe für die Suche, kein
  Beweismittel: er liegt getrennt unter `abgeleitet\` und verändert weder
  Original noch Manifest.
- **Backup auf Infomaniak kDrive** (kDrive-API mit API-Token): alle Belege, Zeitstempel, Protokoll
  und Siegel werden zusätzlich in einen Zielordner im kDrive kopiert (z.B.
  `Firma/Belegarchiv-Backup` im Bereich «Privat») – **nur hochladen**,
  nie löschen, Belege nie überschreiben (wachsende Dateien wie das Protokoll
  erhalten eine neue Version, nur wenn sie die alte enthalten; kDrive behält
  die frühere); eine Sicherung, kein unabhängiger Zeuge; jede Datei wird nach dem Hochladen
  wieder heruntergeladen und per SHA-256 bestätigt. Das API-Token liegt in
  der Windows-Anmeldeinformationsverwaltung.
- Für jeden Papierbeleg zeigt das Programm, ob das **Papieroriginal entsorgt
  werden darf** (Scan bestätigt, Zeitstempel vollständig, Backup bestätigt).
- **Regelmässige Prüfung** (GeBüV Art. 10): alle 30 Tage automatisch (und von
  Hand mit «Archiv prüfen») werden alle Originale neu gehasht (SHA-256 und
  SHA-512), alle Zeitstempel, Siegel und Re-Siegel offline nachgeprüft und
  die **Lesbarkeit** jeder Datei kontrolliert; einmal jährlich zusätzlich der
  Vergleich mit der kDrive-Kopie. Jede Prüfung ergibt einen schreibgeschützten,
  protokollierten **Prüfbericht** (`pruefberichte\`).
- **Prüfpaket** für Steuerprüfung oder Treuhänder: die Belege eines
  Geschäftsjahres mit vollständigem Protokoll, Siegeln, Zertifikaten,
  Prüfbericht, einer Excel-Liste (`INHALT.csv`) und dem Prüfskript
  **`pruefen.ps1`**, das auf jedem Windows-PC ohne Installation alles nachprüft
  (die Zeitstempel mit OpenSSL oder, ohne OpenSSL, mit .NET von Windows).
- **Jährliches Re-Siegel**: ein neuer Zeitstempel über die Prüfsummen aller
  Beweisdateien hält die Beweiskraft über die 10 Jahre aufrecht, auch wenn
  Zertifikate ablaufen (Idee von RFC 4998).
- Zu jedem Beleg wird die **Aufbewahrungsfrist** angezeigt (10 Jahre ab Ende
  des Geschäftsjahres, Art. 958f OR). Gelöscht wird nie etwas.
- **Notizen ins Protokoll** (Störfälle, Massnahmen, vernichtete Papierbelege)
  und eine Plausibilitätsprüfung der PC-Uhr (z.B. Rückdatierung durch
  Zurückstellen der Uhr).

## Stand

**Version 1.1.1** – Nachbesserungen aus einer weiteren Prüfung: die Frist
des Zeitnachweises lässt sich über `config.json` nicht mehr ausschalten
(1–30 Tage, jede Abweichung von 7 Tagen ist eine Warnung), der Vergleich mit
der kDrive-Kopie meldet Siegel und andere Beweisdateien, die nur noch auf dem
kDrive liegen, als Fehler, «BESTANDEN MIT WARNUNGEN» endet mit Exit-Code 4
(Prüfskripte und `pruefen`). **Version 1.1.0** – Zeitnachweis: Archivierungszeit und Protokoll müssen
innert 7 Tagen durch einen Zeitstempel bestätigt sein (deckt den
nachträglichen Neuaufbau eines Archivs mit zurückgestellter PC-Uhr auf),
Siegel beim Schliessen, `pruefen.ps1` prüft die Zeitstempel auch ohne OpenSSL
(.NET), Ergebnis «NICHT VOLLSTÄNDIG GEPRÜFT» ohne Signaturprüfung, SHA-256
der Prüfskripte in Prüfanleitung und Verfahrensdokumentation (siehe
[CHANGELOG](CHANGELOG.md)). Version 1.0.0 war die erste produktive Version
(Verfahrensdokumentation, Abnahme- und Manipulationstests mit Testprotokoll,
Notizen ins Protokoll, Prüfung der PC-Uhr). Enthalten: Archivierung, Nummerierung, Manifeste, Protokoll mit Hashkette und
Prüfung, Korrekturen, Buchungsreferenzen, Suchindex, Kommandozeile (Phase 1);
RFC-3161-Zeitstempel von zwei TSAs mit vollständiger Prüfung, Nachholen bei
fehlender Verbindung, Protokoll-Siegel, OpenTimestamps, Prüfanleitung für
Revisoren (Phase 2); Texterkennung (PDF-Text, Windows-OCR für Fotos und
Scans), Volltextsuche mit Filtern, Vorschläge für die Belegangaben (Phase 3);
deutsche Windows-Oberfläche mit Ablagefläche, Vorschau, vorausgefülltem
Formular, grosser Belegnummer, Detailansicht, Protokoll-Ansicht,
Hintergrund-Wartung, Bestätigung vollständiger Scans, Programmpaket mit
Installation, Desktop-Verknüpfung und «Senden an» (Phase 4); Backup auf
Infomaniak kDrive über die kDrive-API, Status «Papieroriginal darf entsorgt
werden» (Phase 5); vollständige Archivprüfung (Originale neu gehasht,
Lesbarkeit, Zeitstempel, Siegel, Re-Siegel, Backup-Stand, optional
kDrive-Vergleich) mit Prüfbericht und automatischem Zeitplan, Prüfpaket mit
`pruefen.ps1`/`pruefen.py`, jährliches Re-Siegel, Aufbewahrungsfrist
(Phase 6); Verfahrensdokumentation, Abnahmetests, Notizen, Prüfung der
PC-Uhr (Phase 7, Version 1.0); Zeitnachweis, Siegel beim Schliessen,
.NET-Prüfung im Prüfskript (Phase 8, Version 1.1).

Nicht vorgesehen: eine Löschfunktion (auch nicht nach Ablauf der Frist; das
wäre eine spätere, bewusste und protokollierte Funktion).

Dokumentation:

- [Verfahrensdokumentation](docs/Verfahrensdokumentation.md) – das Verfahren
  nach GeBüV Art. 4 (Organisation, Belegfluss, Papier vernichten, Kontrollen,
  Störfälle, Checklisten); vor dem produktiven Einsatz ausfüllen, vom
  Treuhänder prüfen lassen und unterschreiben
- [Benutzerhandbuch](docs/Benutzerhandbuch.md) – Bedienung
- [Prüfanleitung](docs/Pruefanleitung.md) – unabhängige Prüfung für Revision und Steuerbehörden
- [Testprotokoll](docs/Testprotokoll.md) – Validierung (Abnahme- und Manipulationstests)
- [Architektur](docs/Architektur.md) – Technik (englisch)
- [CHANGELOG](CHANGELOG.md) – Versionsgeschichte

## Schnellstart (Programm mit Oberfläche)

```powershell
# Im Quellcode-Ordner ausführen. Die Ausgabe landet standardmässig im Ordner
# «Belegarchiv-dev» neben dem Quellcode-Ordner (Parameter -DevDir), damit der
# Quellcode-Ordner sauber bleibt.
# 1. Programmpaket bauen
powershell -ExecutionPolicy Bypass -File .\packaging\build.ps1
# 2. Für den aktuellen Benutzer installieren (Programm, Desktop-Verknüpfung, «Senden an»)
powershell -ExecutionPolicy Bypass -File ..\Belegarchiv-dev\dist\Belegarchiv\install.ps1
```

Danach «Belegarchiv» auf dem Desktop starten; beim ersten Start wird das
Archiv angelegt (Vorschlag `%USERPROFILE%\Documents\Belegarchiv`, frei
wählbar) oder ein bestehendes geöffnet. Danach das Backup einrichten (Menü Archiv ›
Backup (kDrive)…: kDrive-ID, Bereich «Privat», Zielordner, API-Token). Belege auf das Fenster, auf
die Desktop-Verknüpfung oder über «Senden an» übergeben. Details im
[Benutzerhandbuch](docs/Benutzerhandbuch.md). Entfernen: `install.ps1
-Uninstall` (das Archiv bleibt unberührt).

Aus dem Quellcode (Entwicklung): `belegarchiv-gui` bzw.
`python -m belegarchiv.gui [--root ORDNER] [--offline] [DATEI ...]`;
Selbsttest: `python -m belegarchiv.gui --selftest`.

## Installation aus dem Quellcode

Voraussetzung: Windows 10/11, Python 3.13 oder neuer und
[uv](https://docs.astral.sh/uv/). Für die Texterkennung muss in Windows
mindestens eine Sprache mit Texterkennung installiert sein (Einstellungen >
Zeit und Sprache > Sprache, z.B. Deutsch (Schweiz/Deutschland)); fehlt sie,
werden Belege trotzdem archiviert und der Text später nachgeholt.

```powershell
uv venv C:\Pfad\zu\venv
uv pip install --python C:\Pfad\zu\venv\Scripts\python.exe C:\Pfad\zu\Belegarchiv
```

## Verwendung (Kommandozeile)

Alle Funktionen gibt es auch auf der Kommandozeile (`python -m belegarchiv`
bzw. im Programmpaket `belegarchiv-cli.exe`). Ohne Angabe arbeitet sie mit
dem Archiv, das in der Oberfläche gewählt wurde (gespeichert in
`%APPDATA%\Belegarchiv\settings.json`), sonst mit
`%USERPROFILE%\Documents\Belegarchiv`. Ein anderer Ort kann mit `--root PFAD`
oder der Umgebungsvariable `BELEGARCHIV_ROOT` gewählt werden.

```powershell
# Archiv einmalig anlegen
python -m belegarchiv init

# Beleg archivieren (die vergebene Nummer wird gross angezeigt)
python -m belegarchiv add C:\Scans\quittung.jpeg --datum 2026-12-05 `
    --lieferant "Muster Elektronik AG" --betrag 389.90 `
    --mwst-betrag 29.22 --mwst-satz 8.1 --kategorie IT-Hardware --quelle foto_papier

# Übersicht und Details
python -m belegarchiv list
python -m belegarchiv show 2026-12-001

# Tippfehler korrigieren (wird protokolliert, Manifest bleibt unverändert)
python -m belegarchiv correct 2026-12-001 lieferant "Muster Elektronik" --grund "Tippfehler"

# Buchungsreferenz nachtragen
python -m belegarchiv buchungsref 2026-12-001 B-2026-0417

# Protokoll prüfen (inkl. Siegel), Suchindex neu aufbauen
python -m belegarchiv verify-log
python -m belegarchiv rebuild-index

# Zeitstempel eines Belegs anzeigen, alle Zeitstempel offline neu prüfen
python -m belegarchiv zeitstempel 2026-12-001
python -m belegarchiv verify-timestamps

# Fehlende Zeitstempel nachholen, OpenTimestamps aktualisieren, versiegeln
# (regelmässig ausführen, z.B. täglich oder nach einer Offline-Phase)
python -m belegarchiv stamp-pending

# Protokoll sofort versiegeln (sonst automatisch einmal täglich)
python -m belegarchiv seal --force

# Vor dem Archivieren: Text einer Datei erkennen und Angaben vorschlagen lassen
python -m belegarchiv vorschlag C:\Scans\quittung.jpeg

# Volltextsuche (Wortanfänge genügen, Umlaute egal) mit Filtern
python -m belegarchiv suche "zurich"
python -m belegarchiv suche "dockingstation" --von 01.12.2026 --bis 31.12.2026 --betrag-min 100
python -m belegarchiv suche --kategorie IT-Hardware

# Erkannten Text anzeigen; mit --neu neu erkennen (wird protokolliert)
python -m belegarchiv ocr 2026-12-001
python -m belegarchiv ocr 2026-12-001 --neu

# Fehlende Texterkennung nachholen (passiert auch mit stamp-pending)
python -m belegarchiv ocr-pending

# Backup auf Infomaniak kDrive einrichten (fragt kDrive-ID, Bereich, Zielordner
# und API-Token ab, testet die Verbindung), jetzt sichern, Stand, Vergleich
python -m belegarchiv backup-einrichten
python -m belegarchiv backup-einrichten --kdrive-id 1234567 --bereich privat --ordner "Firma/Belegarchiv-Backup"
python -m belegarchiv backup
python -m belegarchiv backup-status
python -m belegarchiv backup-vergleich --hashes

# Vollständige Prüfung mit Prüfbericht (Exit-Code 3 bei Fehlern, 4 bei Warnungen, 0 bestanden); inkl. kDrive-Vergleich;
# neuesten Bericht anzeigen
python -m belegarchiv pruefen
python -m belegarchiv pruefen --kdrive
python -m belegarchiv pruefen --bericht-nur-anzeigen

# Prüfpaket für Steuerprüfung/Treuhänder (ZIP mit pruefen.ps1), Geschäftsjahr oder Zeitraum
python -m belegarchiv pruefpaket --jahr 2026 --ziel E:\
python -m belegarchiv pruefpaket --von 01.10.2026 --bis 31.12.2026 --ziel E:\ --nach-archivierungsdatum

# Re-Siegel (läuft jährlich automatisch; --force = sofort)
python -m belegarchiv reseal --force

# Notiz ins Protokoll (z.B. Störfall, Massnahme), optional zu einem Beleg
python -m belegarchiv notiz "Papierbelege November vernichtet" --beleg 2026-11-023
```

Prüfen eines Prüfpakets ohne Installation (im entpackten Ordner):
`powershell -NoProfile -ExecutionPolicy Bypass -File .\pruefen.ps1` – siehe
[Prüfanleitung](docs/Pruefanleitung.md), Abschnitt 7.

Das Backup läuft nach jedem Beleg und mit `stamp-pending` (bzw. bei jedem
Programmstart) automatisch. Es lädt nur hoch: auf dem kDrive wird nie etwas
gelöscht, und Originale, Manifeste, Zeitstempel, Siegel und Prüfberichte
werden nie überschrieben (eine abweichende Datei dort ist ein Konflikt);
nur wachsende Dateien (Protokoll des laufenden Monats, Zertifikate,
OpenTimestamps-Nachweis nach der Bitcoin-Bestätigung) erhalten eine neue
Version, und nur wenn die neue Fassung die alte nachweislich vollständig
enthält; `config.json` (Einstellungen, kein Beweismittel) wird bei einer
Änderung als neue Version ersetzt. kDrive behält jeweils die vorherige
Version.
Nicht gesichert werden `index.sqlite` und `abgeleitet\` (jederzeit neu
erzeugbar). Einrichtung Schritt für Schritt: Benutzerhandbuch, Kapitel
«Backup auf kDrive einrichten».

Die Texterkennung läuft nach dem Archivieren automatisch (nach den
Zeitstempeln) und braucht kein Internet. Schlägt sie fehl, bleibt der Beleg
archiviert; der Status steht bei `show`, nachgeholt wird mit `ocr-pending`
bzw. `stamp-pending`. Sprachen und Einstellungen: `config.json`, Abschnitt
`settings.ocr`. Der Ordner `abgeleitet\` (erkannter Text) und
`index.sqlite` sind keine Geschäftsunterlagen und können jederzeit neu
erzeugt werden.

Zeitstempel brauchen eine Internetverbindung. Fehlt sie, wird der Beleg
trotzdem archiviert; der Status ist dann „ausstehend“ (rot) bzw. „teilweise“
(gelb), und `stamp-pending` holt die Zeitstempel später nach. Mit `--offline`
(oder `BELEGARCHIV_OFFLINE=1`) greift das Programm gar nicht aufs Netz zu.
Die Zeitstempelstellen und OpenTimestamps-Server sind in `config.json` im
Archiv-Ordner eingetragen (Abschnitt `settings`).

Quellen (`--quelle`): `digital_original` (digital erhaltenes Original, z.B.
PDF-Rechnung), `scan_papier` (Scan eines Papierbelegs), `foto_papier` (Foto
eines Papierbelegs). Ohne Angabe gilt `digital_original` für PDF und
`foto_papier` für Bilder.

Wird ein Beleg durch eine korrigierte Fassung ersetzt, wird die neue Datei mit
`add ... --ersetzt 2026-12-001` archiviert; der alte Beleg bleibt erhalten.
