# Verfahrensdokumentation Belegarchiv

**Elektronische Aufbewahrung der Buchungsbelege nach Art. 958f OR und
Geschäftsbücherverordnung (GeBüV, SR 221.431), Art. 4**

| | |
|---|---|
| Unternehmen | [Firma], [Rechtsform], [Adresse] |
| UID | [UID] |
| Verantwortlich | [Inhaber/in] |
| Treuhänder/in | [Name Treuhänder/in, Firma, Telefon] |
| Software | Belegarchiv, Version 1.1.2 |
| Dokumentversion | 1.1.2 vom [Datum] (Änderungen: Anhang D) |
| Gültig ab | [Datum] |

> **Hinweis.** Dieses Dokument beschreibt das Verfahren so, wie es mit dem
> Programm Belegarchiv 1.1 umgesetzt ist. Es ist **keine Rechtsberatung**. Es
> ist vor der Inkraftsetzung von der Treuhänderin bzw. dem Treuhänder zu
> prüfen und von der Inhaberin bzw. dem Inhaber zu unterzeichnen (Anhang E).
> Platzhalter in eckigen Klammern (`[Firma]`, `[Datum]` …) sind auszufüllen.
> Die GeBüV verlangt, dass diese Arbeitsanweisungen aktuell gehalten und
> **gleich lang wie die Belege** aufbewahrt werden (GeBüV Art. 4 Abs. 2): jede
> Fassung (unterschrieben, als PDF oder Papier) bleibt mindestens 10 Jahre nach
> Ende des letzten Geschäftsjahres, in dem sie galt, erhalten.

Weiterführende Dokumente (im Programmordner unter `docs\` und im Quellcode):

* [Benutzerhandbuch](Benutzerhandbuch.md) – Bedienung Schritt für Schritt,
* [Prüfanleitung](Pruefanleitung.md) – unabhängige Prüfung ohne das Programm (für Revision und Steuerbehörden),
* [Architektur](Architektur.md) – technische Beschreibung (englisch),
* [Testprotokoll](Testprotokoll.md) – Validierung des Systems (Abnahme- und Manipulationstests),
* [CHANGELOG](../CHANGELOG.md) – Versionsgeschichte des Programms.

## Inhalt

1. [Zweck, Geltungsbereich, rechtliche Grundlagen](#1-zweck-geltungsbereich-rechtliche-grundlagen)
2. [Organisation und Verantwortlichkeiten](#2-organisation-und-verantwortlichkeiten)
3. [Systembeschreibung](#3-systembeschreibung)
4. [Belegfluss](#4-belegfluss)
5. [Scannen und Vernichtung von Papierbelegen](#5-scannen-und-vernichtung-von-papierbelegen)
6. [Integrität und Unveränderbarkeit](#6-integrität-und-unveränderbarkeit)
7. [Protokollierung](#7-protokollierung)
8. [Datensicherung](#8-datensicherung)
9. [Kontrollen und Störfälle](#9-kontrollen-und-störfälle)
10. [Verfügbarkeit, Lesbarkeit und Migration](#10-verfügbarkeit-lesbarkeit-und-migration)
11. [Zugriffsschutz](#11-zugriffsschutz)
12. [Aufbewahrung und Löschung](#12-aufbewahrung-und-löschung)
13. [Anhänge](#13-anhänge): A Checklisten, B Störfall-Protokoll, C Programmdaten, D Änderungsverzeichnis, E Freigabe, F Prüfskripte (SHA-256)

---

## 1. Zweck, Geltungsbereich, rechtliche Grundlagen

### 1.1 Zweck

Die Buchungsbelege von [Firma] werden **elektronisch** aufbewahrt. Papierbelege
werden gescannt oder fotografiert und danach – unter den Bedingungen von
Kapitel 5 – vernichtet. Dieses Dokument beschreibt Organisation,
Zuständigkeiten, Abläufe, Verfahren und Infrastruktur dieser Aufbewahrung so,
dass eine fachkundige Drittperson (Treuhänder/in, Revisor/in,
Steuerbehörde) die Belege und ihre Aufbewahrung verstehen und prüfen kann
(GeBüV Art. 4 Abs. 1).

### 1.2 Geltungsbereich

* **Erfasst:** alle Buchungsbelege des Unternehmens – Quittungen,
  Kassenzettel, Rechnungen (Papier und elektronisch, z.B. PDF per E-Mail),
  Gutschriften und weitere Unterlagen, die eine Buchung begründen.
  Zugelassene Dateiformate: PDF, JPEG, PNG, HEIC/HEIF und TIFF.
* **Nicht erfasst:** die Geschäftsbücher selbst (Journal, Hauptbuch,
  Jahresabschluss) in der Buchhaltungssoftware [Name der Buchhaltungssoftware];
  deren Aufbewahrung richtet sich nach den Vorgaben jener Software und ist
  [separat dokumentiert / beim Treuhänder geregelt]. Ebenfalls nicht erfasst
  sind unterzeichnete Originale, die nach Kapitel 5.5 auf Papier bleiben
  (z.B. die unterzeichnete Jahresrechnung).
* **Zeitlich:** alle Belege, die ab [Datum] erfasst werden.

### 1.3 Rechtliche Grundlagen

* **Art. 957–958f OR** (kaufmännische Buchführung). Je nach Rechtsform und
  Umsatz gilt die volle Buchführungspflicht (Art. 957 Abs. 1) oder die
  vereinfachte über Einnahmen, Ausgaben und Vermögenslage (Art. 957 Abs. 2);
  die Grundsätze ordnungsmässiger Buchführung (Art. 957a) gelten in beiden
  Fällen (sinngemäss), u.a. der **Belegnachweis für die einzelnen
  Buchungsvorgänge** (Art. 957a Abs. 2 Ziff. 2 OR). **Art. 958f OR:** Geschäftsbücher, Buchungsbelege,
  Geschäfts- und Revisionsbericht sind während **10 Jahren** aufzubewahren;
  die Frist beginnt mit dem Ablauf des Geschäftsjahres. Belege dürfen
  elektronisch aufbewahrt werden, wenn die Übereinstimmung mit den
  Geschäftsvorfällen gewährleistet ist und sie jederzeit wieder lesbar
  gemacht werden können; Geschäftsbericht und Revisionsbericht sind schriftlich und
  unterzeichnet aufzubewahren (Art. 958f Abs. 2 und 3).
* **Geschäftsbücherverordnung (GeBüV, SR 221.431)**: regelt die Führung und
  Aufbewahrung sowie die zulässigen Informationsträger.
* **Steuerrecht:** Aufbewahrung der Unterlagen während 10 Jahren auch für die
  direkten Steuern (Art. 126 Abs. 3 DBG); für die
  Mehrwertsteuer siehe 1.5.

### 1.4 Umsetzung der GeBüV (Übersicht)

| GeBüV | Anforderung (Kurzfassung) | Umsetzung in diesem Verfahren | Kontrolle / Nachweis |
|---|---|---|---|
| Art. 1 | Gegenstand: Führung und Aufbewahrung der Bücher, zulässige Informationsträger | Gilt für die Belegablage dieses Unternehmens (1.2). | – |
| Art. 2 | Grundsätze ordnungsgemässer Führung; bei elektronischer Führung: Grundsätze ordnungsgemässer Datenverarbeitung | Feste Ablagestruktur, eindeutige Belegnummern, Verknüpfung mit der Buchhaltung über die Belegnummer (4.5), dokumentierte Software und Abläufe. | Kapitel 3–4, Testprotokoll |
| Art. 3 | Integrität (Echtheit, Unverfälschbarkeit): Änderungen müssen feststellbar sein | Original bitgenau, SHA-256/SHA-512 im Manifest, Manifest-Prüfsumme im hashverketteten Protokoll, schreibgeschützte Dateien, keine Änderung von Originalen; Korrekturen nur als protokollierte Ereignisse (Kapitel 6). | Monatliche Prüfung mit Prüfbericht (9.1) |
| Art. 4 | Dokumentation von Organisation, Zuständigkeiten, Abläufen, Verfahren und Infrastruktur; aktuell halten und gleich lang aufbewahren | Dieses Dokument mit Änderungsverzeichnis (Anhang D); Programmversion in jedem Protokolleintrag und Manifest (3.2); Benutzerhandbuch, Prüfanleitung, Architektur, Testprotokoll. | Jährliche Überprüfung dieses Dokuments (Anhang A.2) |
| Art. 5 | Sorgfältige, geordnete Aufbewahrung, geschützt vor schädlichen Einwirkungen | Feste Ordnerstruktur `archiv\JJJJ\MM\<Nummer>\`; zweite, räumlich getrennte Kopie auf Infomaniak kDrive (Schweiz); Empfehlung einer zusätzlichen Offline-Sicherung (Kapitel 8). | Backup-Stand in der Statuszeile, Prüfbericht |
| Art. 6 | Verfügbarkeit: Einsicht und Prüfung innert nützlicher Frist; Personal und Hilfsmittel verfügbar halten; ohne Hilfsmittel lesbar machen | Suche, Detailansicht, Prüfpaket für Prüfende mit Prüfskript ohne Installation; Lesbarkeitsprüfung jedes Originals; Standardformate (Kapitel 10). | Lesbarkeit im Prüfbericht; Prüfpaket zum Jahresabschluss |
| Art. 7 | Organisation: archivierte von aktuellen Informationen trennen bzw. kennzeichnen; Zuständigkeit regeln; Zugang innert angemessener Frist | Archiv in eigenem Ordner, getrennt von Arbeitsdateien; Archivkopie ist das massgebliche Original (4.3); Zuständigkeit: Inhaber/in (Kapitel 2). | – |
| Art. 8 | Archiv: systematisch inventarisieren, vor unbefugtem Zugriff schützen; Zugriffe und Zutritte aufzeichnen, Aufzeichnungen gleich lang aufbewahren | Inventar = Protokoll + Manifeste + Suchindex; Windows-Konto, BitLocker (Kapitel 11); Protokoll aller Vorgänge inkl. Öffnen von Originalen im Programm (Kapitel 7); Protokoll ist Teil des Archivs und wird gleich lang aufbewahrt. Grenze: Lesezugriffe ausserhalb des Programms (z.B. Explorer) zeichnet das Programm nicht auf (7.4). | Protokoll-Ansicht, Siegel |
| Art. 9 | Veränderbare Informationsträger zulässig, wenn (1) technische Verfahren die Integrität gewährleisten, (2) der Zeitpunkt der Speicherung unverfälschbar nachweisbar ist, (3) Vorschriften zu diesen Verfahren eingehalten werden, (4) Abläufe dokumentiert und Hilfsinformationen (Protokolle) aufbewahrt werden | (1) Prüfsummen, Hashkette, Siegel; (2) Zeitstempel nach RFC 3161 von zwei unabhängigen Zeitstempelstellen über jedes Manifest, zusätzlich OpenTimestamps (Bitcoin), tägliche Protokoll-Siegel und Siegel beim Schliessen des Programms, jährliches Re-Siegel; die Prüfung verlangt für jeden Beleg und jeden Protokolleintrag eine Bestätigung durch einen Zeitstempel innert 7 Tagen (Zeitnachweis, 6.4/6.6); (3) Standardverfahren (RFC 3161, SHA-256), Prüfung mit OpenSSL möglich; (4) dieses Dokument, Protokoll, Prüfberichte. | Prüfbericht (Zeile «Zeitnachweis»); Prüfanleitung |
| Art. 10 | Regelmässige Prüfung auf Integrität und Lesbarkeit; Datenmigration nur vollständig, richtig, lesbar, und protokolliert | Automatische vollständige Prüfung alle 30 Tage, jährlich mit Vergleich der kDrive-Kopie; Prüfberichte schreibgeschützt und protokolliert (9.1); Migration nach 10.4. | Prüfberichte im Ordner `pruefberichte\` |

Die technische Begründung zu jeder Zeile steht in [Architektur](Architektur.md)
(Einleitung, §10–§21).

### 1.5 Mehrwertsteuer

Das Unternehmen ist **zurzeit nicht** im MWST-Register eingetragen. Die
Belegangaben MWST-Betrag und MWST-Satz werden trotzdem erfasst, soweit sie
auf dem Beleg stehen, damit die Belege bei einer späteren Eintragung
verwendbar sind.

Bei einer Eintragung gelten zusätzlich Art. 70 MWSTG und Art. 122–125 MWSTV
sowie die Praxis der ESTV, insbesondere die **MWST-Info 16 «Buchführung und
Rechnungsstellung»**. Vor bzw. bei der Eintragung ist mit der Treuhänderin
bzw. dem Treuhänder die Checkliste in Anhang A.4 durchzugehen. Diese
Verfahrensdokumentation ist dann nachzuführen (Anhang D).

---

## 2. Organisation und Verantwortlichkeiten

### 2.1 Rollen

| Rolle | Person | Aufgaben |
|---|---|---|
| Inhaber/in, verantwortlich für Buchführung und Aufbewahrung | [Inhaber/in] | Belege erfassen, Buchungsreferenz führen, Papier nach Kapitel 5 vernichten, Kontrollen nach Kapitel 9, Störfälle behandeln, dieses Dokument aktuell halten, Zugangsdaten verwalten |
| Treuhänder/in | [Name] | Prüft dieses Dokument und das Verfahren (vor Inkraftsetzung und bei Änderungen), erhält zum Jahresabschluss das Prüfpaket, berät in Zweifelsfällen (z.B. ob ein Papieroriginal aufbewahrt werden muss) |
| Stellvertretung / Notfallkontakt | [Name, Beziehung, Telefon] | Im Notfall (Krankheit, Unfall, Tod der Inhaberin/des Inhabers) Zugang zum Archiv verschaffen, damit Behörden und Treuhänder Einsicht erhalten |

Das Unternehmen ist eine Einpersonenfirma: alle operativen Aufgaben liegen bei
der Inhaberin bzw. dem Inhaber. Eine Funktionstrennung ist nicht möglich; sie
wird ersetzt durch die technischen Nachweise (Prüfsummen, Zeitstempel,
Protokoll), die eine nachträgliche Veränderung auch durch die Inhaberin bzw.
den Inhaber selbst erkennbar machen, und durch die jährliche Übergabe des
Prüfpakets an die Treuhänderin bzw. den Treuhänder.

### 2.2 Stellvertretung und Notfallzugang

Das Archiv muss auch dann einsehbar sein, wenn die Inhaberin bzw. der Inhaber
ausfällt (GeBüV Art. 6). Dafür ist Folgendes hinterlegt:

* **Notfallblatt** (Papier, verschlossenes Couvert) am Ort: [Ort, z.B.
  Bankschliessfach / bei der Treuhänderin / Notfallordner zuhause]. Inhalt:
  Windows-Anmeldung des PCs (bzw. BitLocker-Wiederherstellungsschlüssel),
  Zugang zum Infomaniak-Konto (Benutzername; Passwort und
  2-Faktor-Wiederherstellungscodes oder Verweis auf den Passwort-Manager und
  dessen Notfallzugang), Hinweis auf dieses Dokument.
* Mit dem Notfallblatt kann die Stellvertretung (a) am PC das Programm
  starten oder den Archivordner (3.1, z.B. `C:\Daten\Buchhaltung\Belegarchiv`)
  kopieren oder (b) – falls der PC nicht verfügbar ist – die Kopie auf dem
  kDrive herunterladen (9.3, Störfall «PC verloren»). Prüfende können beide
  Kopien ohne das Programm prüfen ([Prüfanleitung](Pruefanleitung.md)).
* Das Notfallblatt wird bei jeder Änderung der Zugangsdaten nachgeführt
  (z.B. Passwortwechsel). Das API-Token des Backups gehört nicht darauf: es
  wird bei einer Wiederherstellung neu erstellt (9.4).

---

## 3. Systembeschreibung

### 3.1 Komponenten

| Komponente | Beschreibung |
|---|---|
| PC | Windows 11, [Gerät/Modell], Benutzerkonto [Name] mit Passwort; Archivordner auf der internen SSD |
| Programm Belegarchiv | Eigenentwicklung (Python, als Windows-Programm verpackt), installiert unter `%LOCALAPPDATA%\Programs\Belegarchiv` (ohne Administratorrechte). `Belegarchiv.exe` (Oberfläche) und `belegarchiv-cli.exe` (Kommandozeile). Quellcode: [Ablageort des Quellcodes, z.B. C:\_Daten\Programmierprojekte\Belegarchiv und dessen Sicherung] |
| Archivordner | [Pfad, z.B. `C:\Daten\Buchhaltung\Belegarchiv`], beim ersten Start gewählt und angelegt (Vorschlag des Programms: `%USERPROFILE%\Documents\Belegarchiv`); die Wahl ist in `%APPDATA%\Belegarchiv\settings.json` gespeichert. Aufbau: Anhang C |
| Backup | Infomaniak kDrive (Rechenzentren in der Schweiz), Bereich «Privat», Zielordner [Pfad, z.B. Firma/Belegarchiv-Backup], beim Einrichten des Backups festgelegt; kDrive-ID [Nummer] |
| Buchhaltungssoftware | [Name, Version] – führt die Buchungen; enthält bei jeder Buchung die Belegnummer (4.5) |
| Scanner / Smartphone | [Gerät] für Papierbelege (Kapitel 5) |

### 3.2 Programmversionen

* Die Programmversion steht in **jedem Protokolleintrag** (`app_version`) und
  in **jedem Manifest** (`app_version`). Damit ist für jeden Beleg und jeden
  Vorgang nachvollziehbar, mit welcher Version er bearbeitet wurde.
* Änderungen am Programm sind im [CHANGELOG](../CHANGELOG.md) beschrieben;
  die Gültigkeit für dieses Verfahren wird im Änderungsverzeichnis (Anhang D)
  festgehalten. Eine neue Version wird erst eingesetzt, wenn ihr Selbsttest
  bestanden ist (`belegarchiv-cli.exe --selftest`, Benutzerhandbuch
  «Installation») und das Testprotokoll nachgeführt ist.
* Installation und Update: Benutzerhandbuch «Installation». Ein Update ersetzt
  nur das Programm; das Archiv bleibt unverändert.

### 3.3 Externe Dienste und welche Daten den PC verlassen

| Dienst | Zweck | Was übertragen wird |
|---|---|---|
| DigiCert (`http://timestamp.digicert.com`) | Zeitstempel nach RFC 3161 (primär) | nur die SHA-256-Prüfsumme des Manifests bzw. Siegels (32 Bytes) und eine Zufallszahl |
| Sectigo (`https://timestamp.sectigo.com`) | Zeitstempel nach RFC 3161 (primär) | wie DigiCert |
| FreeTSA (`https://freetsa.org/tsr`) | Ersatz, nur wenn eine der beiden anderen nicht antwortet | wie DigiCert |
| OpenTimestamps-Kalender (`a.pool.opentimestamps.org`, `b.pool.opentimestamps.org`, `a.pool.eternitywall.com`, `ots.btc.catallaxy.com`) | zusätzlicher, von Firmen unabhängiger Nachweis in der Bitcoin-Blockchain | eine Prüfsumme der Manifest-Prüfsumme mit 16 Zufallsbytes (die Kalender sehen nicht einmal die Manifest-Prüfsumme) |
| Infomaniak kDrive API (`https://api.infomaniak.com`) | Backup | die **vollständigen Dateien** des Archivs (Originale, Manifeste, Zeitstempel, Protokoll, Siegel, Prüfberichte, Einstellungen); verschlüsselt übertragen (TLS) |

Die Texterkennung läuft lokal (Windows-Texterkennung); es werden keine
Belegdaten an andere Dienste gesendet, keine Nutzungsdaten erhoben. Bei den
Zeitstempeldiensten erscheint das Programm als `Belegarchiv/<Version>` ohne
Angaben zum Unternehmen. Die Zeitstempeldienste und Kalender sind in
`config.json` im Archivordner eingetragen; die Stammzertifikate der
Zeitstempeldienste sind im Programm fest hinterlegt (eine Änderung von
`config.json` kann keinen gefälschten Zeitstempel gültig machen).

### 3.4 Lokale Programmdaten ausserhalb des Archivs

* `%APPDATA%\Belegarchiv\settings.json` – Ort des Archivs, Fenstergrösse
  (keine Belegdaten),
* `%APPDATA%\Belegarchiv\belegarchiv-gui.log` – technische Fehlermeldungen
  des Programms (keine Belegdaten, kein Ersatz für das Archivprotokoll),
* Windows-Anmeldeinformationsverwaltung: Eintrag
  `Belegarchiv:kDrive-API:<kDrive-ID>` mit dem API-Token (11.3).

---

## 4. Belegfluss

### 4.1 Eingang

| Art | Beispiel | Weg ins Archiv | Quelle im Programm |
|---|---|---|---|
| Digitales Original | PDF-Rechnung per E-Mail, Download aus einem Kundenportal | Datei speichern und ins Programm ziehen; **die erhaltene Datei unverändert** erfassen (nicht ausdrucken und wieder scannen, nicht neu speichern) | «Digitales Original» |
| Papierbeleg, gescannt | Rechnung per Post | Scannen nach 5.1, Datei ins Programm | «Scan von Papier» |
| Papierbeleg, fotografiert | Kassenzettel | Foto nach 5.1, Datei ins Programm | «Foto von Papier» |

Wege ins Programm: auf das Fenster ziehen, «Datei wählen…», auf die
Desktop-Verknüpfung ziehen oder im Explorer «Senden an › Belegarchiv».
Belege werden **zeitnah** erfasst, spätestens [z.B. innert 10 Tagen nach
Eingang bzw. vor der Verbuchung].

### 4.2 Erfassung

Pflichtangaben: **Belegdatum, Lieferant, Betrag** (mit Währung, Vorgabe CHF).
Optional: MWST-Betrag, MWST-Satz, Kategorie, Notiz, Buchungsreferenz.

Das Programm liest den Beleg (Texterkennung) und **schlägt** Datum, Betrag,
Währung, MWST und Lieferant **vor** (gelb hinterlegt). Vorschläge sind
**nur Vorschläge**: die Inhaberin bzw. der Inhaber kontrolliert jede Angabe
am Beleg und korrigiert sie vor dem Archivieren. Nichts wird automatisch
archiviert. Ungültige Eingaben (z.B. mehr als zwei Nachkommastellen) werden
abgewiesen, nie gerundet.

Bei Papierbelegen ist die Bestätigung «Scan/Foto ist vollständig und gut
lesbar» Pflicht (5.2).

### 4.3 Archivierung

Mit «Archivieren» geschieht in dieser Reihenfolge:

1. Prüfung des Dateityps am Inhalt (nicht nur an der Endung) und der Angaben;
2. Duplikatprüfung über die SHA-256-Prüfsumme (dieselbe Datei wird nie zweimal
   archiviert; ein abgelehnter Versuch wird protokolliert);
3. bitgenaue Kopie mit Kontrolle der Prüfsummen, Vergabe der Belegnummer,
   Ablage als `archiv\JJJJ\MM\<Nummer>\<Nummer>.<endung>`, Manifest
   `manifest.json` mit allen Angaben und Prüfsummen, beide schreibgeschützt;
4. Protokolleintrag «Beleg archiviert»;
5. danach im Hintergrund, ohne die Archivierung je rückgängig zu machen:
   Zeitstempel (2 von 2), OpenTimestamps, Texterkennung, Protokoll-Siegel
   (einmal pro Tag), Backup auf kDrive.

Ab der Archivierung ist **die Datei im Archiv das massgebliche Original**. Die
Eingangsdatei (z.B. im Download-Ordner) darf danach gelöscht werden; die
E-Mail mit der Rechnung kann aufbewahrt werden, ist aber nicht mehr nötig.

### 4.4 Belegnummer

Format `JJJJ-MM-NNN`, z.B. `2026-12-004`: Jahr und Monat der **Archivierung**
(Zeit Zürich, nicht das Belegdatum), laufende Nummer pro Monat. Die Nummern
sind lückenlos; fehlt eine Nummer, steht der Grund im Protokoll (z.B.
abgebrochene Archivierung, «Archivierung fehlgeschlagen»). Weil die Nummer
aus der PC-Uhr abgeleitet wird, muss die Uhr stimmen (11.1); eine
Rückdatierung durch Verstellen der Uhr wird erkannt (6.4).

### 4.5 Verbindung zur Buchhaltung

* Die Belegnummer wird bei der Buchung in der Buchhaltungssoftware im Feld
  [z.B. «Beleg»] eingetragen. **Papierbelege:** Nummer zusätzlich von Hand
  auf das Papier schreiben (bis zur Vernichtung).
* Rückverweis: die Nummer des Buchungssatzes wird im Archiv als
  **Buchungsreferenz** eingetragen (beim Erfassen oder später,
  «Buchungsreferenz…»). Damit führt der Weg in beide Richtungen
  (Prüfspur Beleg ↔ Buchung).
* Monatlich wird kontrolliert, dass jede Buchung eine Belegnummer und jeder
  Beleg eine Buchungsreferenz hat (Anhang A.1).

### 4.6 Korrekturen

Original und Manifest werden **nie** verändert. Eine falsche Angabe wird mit
«Korrigieren…» berichtigt: Feld, neuer Wert und eine **Begründung (Pflicht)**.
Die Korrektur wird mit Zeit, altem und neuem Wert und Begründung protokolliert
und überall angezeigt; die ursprüngliche Erfassung bleibt im Manifest
erhalten. Korrigierbar sind alle Angaben ausser der Buchungsreferenz (eigene
Funktion, ebenfalls protokolliert) und die Quelle.

### 4.7 Neue Version eines Belegs

Ist der Beleg selbst falsch oder ersetzt (korrigierte Rechnung, unscharfes
Foto), wird die neue Datei mit «Neue Version erfassen…» als **neuer Beleg mit
neuer Nummer** erfasst, der auf den ersetzten verweist. Der alte Beleg bleibt
archiviert und wird als «ersetzt» angezeigt. In der Buchhaltung wird die
neue Nummer verwendet (bzw. die Buchung entsprechend angepasst).

### 4.8 Duplikate

Dieselbe Datei wird abgewiesen («bereits archiviert als …»). Eine **andere**
Datei desselben Belegs (z.B. ein zweites Foto) erkennt das Programm nicht als
Duplikat: vor dem Erfassen ist mit der Suche (Lieferant, Betrag, Datum) zu
prüfen, ob der Beleg schon erfasst ist. Ist ein Beleg versehentlich doppelt
erfasst, wird dies mit einer Notiz (7.3) zum überzähligen Beleg festgehalten
(«Doppelt erfasst, massgebend ist …») – gelöscht wird nichts.

---

## 5. Scannen und Vernichtung von Papierbelegen

Ziel: Papierbelege werden nach der Digitalisierung vernichtet. Das ist zulässig,
wenn die elektronische Fassung **vollständig, lesbar, unverändert und
nachweisbar** aufbewahrt wird (Art. 958f Abs. 3 OR, GeBüV Art. 9). Die
folgenden Regeln stellen das sicher.

### 5.1 Anforderungen an Scan und Foto

* **Vollständig:** alle Seiten, Vorder- und Rückseite, wenn auf der Rückseite
  etwas steht (z.B. Zahlungsbestätigung, AGB mit Bezug, Notizen); ganzer Beleg
  mit allen Rändern; mehrseitige Belege als **ein** PDF bzw. TIFF.
* **Lesbar:** alle Angaben gut lesbar, insbesondere Datum, Lieferant,
  Beträge, MWST-Angaben, UID/MWST-Nummer, Positionen. Scanner: mindestens
  **300 dpi**, Farbe oder Graustufen (keine reine Schwarz-Weiss-Umwandlung
  bei Kassenzetteln). Foto: Beleg flach, ganz im Bild, scharf, ohne Schatten
  und Spiegelung, gerade aufgenommen; Telefon-Kamera mit Originalauflösung.
* **Unbearbeitet:** keine Retusche, kein Zuschneiden von Inhalt, keine
  nachträglichen Markierungen in der Datei. Automatisches Geradestellen und
  Zuschneiden auf den Belegrand durch die Scan-App ist erlaubt, solange nichts
  vom Beleg fehlt.
* **Thermopapier** (Kassenzettel) verblasst: möglichst **am Tag des Eingangs**
  erfassen.
* Formate: PDF (bevorzugt für Scans), JPEG, PNG, HEIC/HEIF (iPhone), TIFF.

### 5.2 Kontrolle und Bestätigung

Beim Erfassen wird der Scan in der Vorschau gegen das Papier kontrolliert
(Seitenzahl, Lesbarkeit, Beträge). Erst dann wird das Häkchen
**«Scan/Foto ist vollständig und gut lesbar (alle Seiten, Betrag, Datum und
Lieferant erkennbar)»** gesetzt; ohne Häkchen kann ein Papierbeleg nicht
archiviert werden. Die Bestätigung wird protokolliert («Scan als vollständig
bestätigt»). Ist der Scan ungenügend: abbrechen und neu scannen. Wird ein
Mangel erst später bemerkt: neu scannen und mit «Neue Version erfassen…»
ablegen (4.7).

### 5.3 Wann das Papier vernichtet werden darf

Das Programm zeigt bei jedem Papierbeleg den Status «Papieroriginal darf
entsorgt werden» (Spalte **Papier** «✓ entsorgbar», Reiter **Backup &
Papier**, `belegarchiv-cli.exe show <Nummer>`). «✓ entsorgbar» erscheint
**nur**, wenn alle vier Bedingungen erfüllt sind (im Testprotokoll für alle
Kombinationen geprüft):

| Bedingung | Warum |
|---|---|
| 1. Quelle ist «Scan von Papier» oder «Foto von Papier» | Bei digitalen Originalen gibt es kein Papier. |
| 2. Scan/Foto als vollständig und lesbar bestätigt (5.2) | Nur eine geprüfte Kopie darf das Papier ersetzen. |
| 3. Zeitstempel vollständig (2 von 2 Zeitstempelstellen) | Erst dann ist der Zeitpunkt der Speicherung unverfälschbar nachgewiesen (GeBüV Art. 9); vorher wäre die elektronische Fassung beweisrechtlich schwächer als das Papier. |
| 4. Original, Manifest und beide Zeitstempel auf dem kDrive gesichert **und** durch erneutes Herunterladen mit identischer Prüfsumme bestätigt | Vor der Vernichtung des Papiers muss eine zweite, räumlich getrennte Kopie bestehen; sonst würde ein Defekt des PCs den Beleg endgültig vernichten. |

Fehlt eine Bedingung, nennt das Programm den Grund (z.B. «Zeitstempel noch
nicht vollständig (1 von 2)»). Meist erledigt sich das beim nächsten Start
mit Internet von selbst.

### 5.4 Ablauf der Vernichtung (Warteregel)

1. Papierbelege nach dem Erfassen mit der Belegnummer beschriften und in die
   Mappe **«Erfasst – zur Vernichtung»** legen (nach Monat geordnet).
2. **Warteregel:** vernichtet werden die Papierbelege eines Monats erst,
   wenn (a) alle Belege dieses Monats verbucht sind, (b) jeder dieser Belege
   «✓ entsorgbar» zeigt (Filter **Papier: entsorgbar** im Hauptfenster) und
   (c) danach eine vollständige Prüfung ohne Fehler bestanden wurde
   (automatische Monatsprüfung oder «Archiv prüfen», 9.1). Praktisch: im
   Rahmen der Monatsroutine (Anhang A.1) für den **Vormonat**.
3. Vor dem Vernichten Stichprobe: einige Belege in der Detailansicht öffnen
   und mit dem Papier vergleichen.
4. Vernichtung durch **Aktenvernichter** (Partikelschnitt, mindestens
   Sicherheitsstufe P-4 nach DIN 66399) oder über einen
   Datenvernichtungsdienst mit Vernichtungsnachweis; nicht im Altpapier.
5. Optional (empfohlen bei grösseren Mengen): Notiz ins Protokoll
   («Papierbelege 2026-11-001 bis 2026-11-023 vernichtet», 7.3).

### 5.5 Was nicht vernichtet wird

Folgende Unterlagen bleiben **im Original auf Papier** (zusätzlich zum Scan):

* die **unterzeichnete Jahresrechnung bzw. der Geschäftsbericht** und ein
  allfälliger **Revisionsbericht** (Art. 958f Abs. 2 OR: schriftlich und
  unterzeichnet aufzubewahren);
* Dokumente, bei denen die **Originalform** rechtlich von Bedeutung sein kann:
  Verträge mit Unterschriften, Urkunden (z.B. Grundbuch, Handelsregister),
  Wertpapiere, Garantiescheine/Zertifikate, die im Original vorzuweisen sind,
  Bescheinigungen mit Siegel oder Stempel, die eine Behörde im Original
  verlangen kann (z.B. Zollbelege, Steuerbescheinigungen aus dem Ausland);
* Belege, die eine Behörde, Versicherung oder Vertragspartei ausdrücklich im
  Original verlangt;
* Belege, deren Scan nicht vollständig lesbar ist (z.B. stark verblasstes
  Thermopapier) – hier Papier und Scan aufbewahren und dies mit einer Notiz
  festhalten.

**Im Zweifel die Treuhänderin bzw. den Treuhänder fragen und das Papier bis
zur Antwort aufbewahren.** Aufbewahrte Papieroriginale werden geordnet nach
Belegnummer im Ordner [Ort] abgelegt.

---

## 6. Integrität und Unveränderbarkeit

Dieses Kapitel erklärt in einfachen Worten, wie das Programm nachweist, dass
nichts verändert wurde. Die technischen Einzelheiten stehen in
[Architektur](Architektur.md) §3–§12 und §18–§20, die Prüfung ohne das
Programm in der [Prüfanleitung](Pruefanleitung.md).

### 6.1 Prüfsummen («digitaler Fingerabdruck»)

Für jede Originaldatei werden zwei Prüfsummen berechnet (SHA-256 und SHA-512).
Eine Prüfsumme ändert sich vollständig, wenn auch nur ein einziges Bit der
Datei geändert wird; es ist praktisch unmöglich, eine andere Datei mit gleicher
Prüfsumme herzustellen. Die Prüfsummen stehen im **Manifest** des Belegs,
zusammen mit allen Angaben bei der Erfassung, der Archivierungszeit und der
Programmversion.

### 6.2 Protokoll mit Hashkette

Jeder Vorgang wird als Zeile im Protokoll (`log\JJJJ-MM.jsonl`) festgehalten.
Jede Zeile enthält die Prüfsumme der vorhergehenden Zeile («Hashkette») und
eine fortlaufende Nummer. Wird eine Zeile geändert, gelöscht, eingefügt oder
vertauscht, bricht die Kette – das zeigt jede Prüfung. Das Protokoll enthält
auch die Prüfsumme jedes Manifests: ein geändertes Manifest passt nicht mehr
zum Protokoll.

### 6.3 Zeitstempel, Siegel, Re-Siegel

* **Zeitstempel (RFC 3161):** Für jedes Manifest bestätigen zwei unabhängige,
  öffentliche Zeitstempelstellen (DigiCert und Sectigo, Ersatz FreeTSA) mit
  ihrer digitalen Signatur: «Diese Prüfsumme existierte zu diesem Zeitpunkt».
  Damit ist unverfälschbar nachgewiesen, dass Original und Angaben
  spätestens zu diesem Zeitpunkt (genTime) so existierten und seither nicht
  verändert wurden; der Zeitpunkt der Speicherung ist ab genTime belegt
  (GeBüV Art. 9 Abs. 1 lit. b Ziff. 2). Die Archivierungszeit im Manifest
  stammt dagegen von der PC-Uhr; ob sie stimmt, zeigt erst der Vergleich mit
  genTime (Zeitnachweis, 6.4). Die Signaturen kann jede Prüferin mit OpenSSL
  nachprüfen.
* **OpenTimestamps:** zusätzlich wird die Prüfsumme über öffentliche Server
  in der Bitcoin-Blockchain verankert – ein Nachweis, der von keiner einzelnen
  Firma abhängt.
* **Protokoll-Siegel:** einmal pro Tag (wenn sich etwas geändert hat) und
  ab Version 1.1 zusätzlich **beim Schliessen des Programms** (bzw. nach einem
  schreibenden Befehl der Kommandozeile) wird der aktuelle Stand des
  Protokolls zeitgestempelt. Wer später die neuesten Protokollzeilen löscht
  oder das Protokoll neu berechnet, fällt damit auf – ausser innert der
  Frist des Zeitnachweises, wenn auch die neuesten Siegel gelöscht werden
  (Grenze siehe 6.6). Das Siegel beim
  Schliessen braucht nur einen Zeitstempel und wartet höchstens wenige
  Sekunden; ohne Internet folgt es beim nächsten Start.
* **Re-Siegel:** einmal pro Jahr (und wenn ein Zertifikat einer
  Zeitstempelstelle in weniger als zwei Jahren abläuft) wird eine Liste der
  Prüfsummen **aller** Beweisdateien, einschliesslich der bisherigen
  Zeitstempel, neu zeitgestempelt. So bleibt die Beweiskraft über die
  10 Jahre erhalten, auch wenn Zertifikate ablaufen oder Verfahren schwächer
  werden.

### 6.4 Uhrzeit des PCs

Archivierungszeit und Monat der Belegnummer stammen von der PC-Uhr;
massgebend für den Nachweis ist die Zeit der Zeitstempelstellen. Das Programm
vergleicht beide: weicht die PC-Uhr um mehr als 5 Minuten ab, wird das
protokolliert («PC-Uhr weicht ab»); bei mehr als 24 Stunden wird der
Zeitstempel als unplausibel abgelehnt und der Beleg bleibt «ausstehend». Die
vollständige Prüfung meldet zudem eine **rückwärts laufende PC-Uhr** (z.B.
den Versuch, einen Beleg durch Zurückstellen der Uhr in einen früheren Monat
zu datieren) als Warnung, und sie zeigt bei jedem Beleg, wenn der Zeitstempel
erst lange nach der Archivierung eingeholt wurde (z.B. nach einer
Offline-Zeit) – dann ist der Zeitpunkt der Speicherung ab dem Zeitstempel
nachgewiesen.

**Zeitnachweis (ab Version 1.1).** Weil die PC-Uhr verstellt werden kann,
verlangt die vollständige Prüfung für **jeden Beleg und jeden
Protokolleintrag** eine Bestätigung durch einen Zeitstempel innert
**7 Tagen** (Einstellung `timestamps.proof_grace_days` in `config.json`;
ab Version 1.1.1 wirksam nur zwischen 1 und 30 Tagen, ein ungültiger Wert
gilt als 7. Weil Änderungen an `config.json` nicht protokolliert werden,
meldet die Prüfung jede Abweichung von 7 Tagen als **Warnung** mit dem
eingestellten und dem verwendeten Wert, und der Prüfbericht nennt die Frist
oben unter «Frist». Die Prüfskripte des Prüfpakets verwenden immer 7 Tage):

* Beleg: Zeitstempel mehr als 7 Tage nach der angegebenen
  Archivierungszeit (oder nach 7 Tagen noch gar keiner) → **Warnung
  «Archivierungszeit nicht nachgewiesen»**. Zwischen 1 und 7 Tagen bleibt
  es ein Hinweis (normale Offline-Erfassung).
* Protokoll: Ein Eintrag gilt als bestätigt durch das erste Siegel,
  Re-Siegel oder den ersten Beleg-Zeitstempel, das bzw. der einen
  Protokollstand **ab diesem Eintrag** festhält (das Manifest jedes Belegs
  nennt den Protokollstand bei der Archivierung). Liegt diese Bestätigung
  mehr als 7 Tage nach der Zeit des Eintrags, meldet die Prüfung die
  betroffenen Einträge abschnittsweise als **Warnung «Zeitnachweis»**;
  ebenso noch nicht versiegelte Einträge, die älter als 7 Tage sind.
* Oben im Prüfbericht steht die Zeile **«Zeitnachweis: Protokoll lückenlos
  zeitlich nachgewiesen seit …»** – «seit Beginn», wenn alles rechtzeitig
  bestätigt ist, sonst das Datum, ab dem es lückenlos gilt.

Bei normaler Nutzung (online, Programm wird geschlossen) entsteht keine
solche Warnung. Nach einer Offline-Erfassung von mehr als 7 Tagen ist sie zu
erwarten; sie wird dann mit einer Notiz erklärt (9.3).

### 6.5 Schreibschutz, keine Löschfunktion, Korrekturmodell

* Originale, Manifeste, Zeitstempel, Siegel und Prüfberichte sind
  schreibgeschützt. Der Schreibschutz verhindert Versehen; die **Beweiskraft**
  kommt aus den Prüfsummen und Zeitstempeln.
* Das Programm hat **keine Funktion zum Löschen oder Überschreiben** von
  Belegen (auch nicht im Backup).
* Korrekturen und neue Versionen: 4.6 und 4.7.
* Im Archivordner wird **nie von Hand** etwas verändert, verschoben oder
  gelöscht. Jede solche Änderung erkennt die Prüfung.

### 6.6 Grenzen

**Was die Zeitstempel beweisen.** Ein Zeitstempel beweist, dass die
gestempelten Daten (Manifest, Siegel) **zu diesem Zeitpunkt (genTime)
existierten** – nicht, dass sie nicht später ein zweites Mal, anders,
erstellt wurden. Alle übrigen Zeiten (Archivierungszeit, Zeiten im
Protokoll) stammen von der PC-Uhr, die die Inhaberin bzw. der Inhaber
verstellen kann.

**Nachträglicher Neuaufbau.** Bis Version 1.0 konnte ein Archiv mit
normalen Programmfunktionen nachträglich so neu aufgebaut werden, dass alle
Prüfungen bestanden: PC-Uhr auf die ursprünglichen Daten zurückstellen,
Offline-Modus, die Originale in ein neues Archiv erneut erfassen (dabei z.B.
einen Betrag ändern oder einen Beleg weglassen), Uhr zurück auf heute,
online starten – das Programm holt frische Zeitstempel und versiegelt. Die
einzige Spur war ein Hinweis «Zeitstempel erst … Tage nach der
Archivierung». Ab Version 1.1 macht der **Zeitnachweis** (6.4) diesen Fall
sichtbar: jeder so erstellte Beleg erhält die Warnung «Archivierungszeit
nicht nachgewiesen: Speicherung erst ab [Datum] belegt», das Protokoll die
Warnung «Zeitnachweis» für alle betroffenen Einträge, und oben im
Prüfbericht steht «Protokoll lückenlos zeitlich nachgewiesen **erst seit**
[Datum des Neuaufbaus]». Die Prüfskripte des Prüfpakets melden dasselbe und
schliessen nie mit einem einfachen «BESTANDEN» (Prüfanleitung §7).

**Verbleibende Grenze.** Ein Archiv, das mit **ehrlichen, aktuellen Daten**
neu aufgebaut wird (Uhr nicht zurückgestellt), zeigt technisch nur «spät
archiviert»: Belege mit Archivierungsdatum heute für Rechnungen aus früheren
Monaten. Das ist von einer verspäteten Erfassung nicht zu unterscheiden.
Dagegen helfen nur Vergleiche mit Unterlagen ausserhalb der Kontrolle des
Unternehmens: die **Buchhaltung** (jede Buchung nennt die Belegnummer
`JJJJ-MM-NNN`, deren Monat der Archivierungsmonat ist) und **früher
übergebene Prüfberichte und Prüfpakete** bei der Treuhänderin bzw. dem
Treuhänder (A.3): ein neu aufgebautes Archiv hat andere Prüfsummen,
Belegnummern und Protokollstände als das früher übergebene Paket. Deshalb
werden Prüfpaket und Prüfsumme jedes Jahr übergeben.

**kDrive ist eine Sicherung, kein unabhängiger Zeuge.** Die Kopie liegt im
kDrive-Konto des Unternehmens; wer dieses Konto bedient, kann dort über die
Weboberfläche Dateien löschen oder ersetzen. Der Vergleich mit der
kDrive-Kopie erkennt Veränderungen am PC (z.B. ein lokal gekürztes
Protokoll, Schadsoftware, Datenträgerfehler), aber nicht eine Veränderung,
die die Inhaberin bzw. der Inhaber an beiden Orten vornimmt. Unabhängige
Zeugen sind nur die Zeitstempel der Zeitstempelstellen (und OpenTimestamps)
sowie die an Dritte übergebenen Prüfpakete und Prüfberichte.

**Weitere Grenzen.**

* Wer Zugriff auf PC und Archivordner hat, kann Dateien **löschen** oder
  verändern. Das kann kein Programm verhindern, aber es wird erkannt – mit
  einer Ausnahme: der **jüngste Teil des Protokolls, bis zur Frist des
  Zeitnachweises (`proof_grace_days`, 7 Tage) zurück**, kann auf dem PC
  unbemerkt gekürzt oder neu geschrieben werden. Wer die neuesten Siegel
  samt ihren Protokolleinträgen `log_sealed` löscht, das Protokoll ab dort
  neu schreibt (z.B. eine Korrektur oder Notiz weglässt, einen Beleg samt
  Ordner entfernt) und neu versiegelt, erhält gültige Zeitstempel mit
  heutigem Datum; liegen alle neu geschriebenen Einträge innerhalb der
  Frist, besteht auch der Zeitnachweis. Das Siegel beim Schliessen (seit
  1.1) verkleinert dieses Fenster nicht, denn Siegel lassen sich mitlöschen.
  Ältere Einträge sind geschützt: neu geschriebene Einträge mit einer Zeit
  vor mehr als 7 Tagen erhalten die Warnung «Zeitnachweis». Erkennbar ist
  eine solche Änderung nur ausserhalb des PCs:
  * mit dem **Vergleich mit der kDrive-Kopie** (vollständige Prüfung mit
    kDrive-Vergleich, `backup-vergleich --hashes`), sofern das Backup den
    früheren Stand schon hochgeladen hat (nach jedem Archivieren, beim
    Programmstart und alle 4 Stunden) und die Kopie nicht ebenfalls
    verändert wurde (siehe oben). Ab Version 1.1.1 ist es ein **Fehler**,
    wenn auf dem kDrive ein Siegel, eine Protokolldatei, ein Re-Siegel, ein
    Prüfbericht oder eine Beleg-Datei liegt, die auf dem PC bzw. in dessen
    Protokoll fehlt, und wenn die gesicherte Fassung einer
    Protokoll-Monatsdatei nicht der Anfang der Datei auf dem PC ist
    (Testprotokoll);
  * mit einem **früheren Prüfbericht oder Prüfpaket, das ausserhalb des
    Archivs aufbewahrt wurde** (z.B. bei der Treuhänderin bzw. dem
    Treuhänder): es nennt den damaligen Protokollstand (`seq` und
    `entry_hash`); fehlt dieser Eintrag im Protokoll oder hat er einen
    anderen `entry_hash`, wurde das Protokoll danach gekürzt oder neu
    geschrieben (Prüfanleitung §3.3). Bleibt ein solcher Prüfbericht im
    Archiv liegen, meldet die Prüfung das ab Version 1.1.1 als Fehler; in
    der Regel löscht ihn die Fälschung aber mit.
* Ein neuer Beleg, der am Ende des Protokolls korrekt angefügt wird, ist von
  einer normalen Erfassung nicht zu unterscheiden; sein Zeitstempel belegt
  aber den tatsächlichen Zeitpunkt.
* Ohne Prüfung der Zeitstempel-Signaturen erkennt ein Prüfskript eine
  vollständig in sich stimmige Fälschung mit **selbst erzeugten**
  Zeitstempeln nicht. `pruefen.ps1` prüft die Signaturen deshalb ab
  Version 1.1 auch ohne OpenSSL (mit .NET von Windows); ist keine
  Signaturprüfung möglich, lautet das Ergebnis «NICHT VOLLSTÄNDIG GEPRÜFT»,
  nie «BESTANDEN» (Prüfanleitung §7.3; im Testprotokoll nachgewiesen). Gegen
  eine Fälschung mit **echten, neu geholten** Zeitstempeln helfen die
  Signaturen nicht: sie sind gültig, tragen aber das Datum der Fälschung.
  Die Signaturen beweisen, wann die Daten existierten und dass sie seither
  unverändert sind; aufgedeckt wird eine solche Fälschung durch den
  **Zeitnachweis** (6.4), der diesen Zeitpunkt mit den angegebenen Zeiten
  vergleicht – mit der oben beschriebenen Grenze von 7 Tagen.
* Die Prüfskripte liegen im Prüfpaket, das sie prüfen. Ihre SHA-256-Werte
  stehen in **Anhang F** dieser (unterschriebenen) Dokumentation; Prüfende
  vergleichen sie oder verwenden eigene Kopien der Skripte.

---

## 7. Protokollierung

### 7.1 Was protokolliert wird

Jeder Vorgang am Archiv, mit Zeit (UTC), fortlaufender Nummer und
Programmversion, u.a.:

* Archiv angelegt; Beleg archiviert; Duplikat abgelehnt; Archivierung
  fehlgeschlagen;
* Angabe korrigiert (alt, neu, Begründung); Buchungsreferenz gesetzt; Scan als
  vollständig bestätigt; Original im Programm geöffnet;
* Zeitstempel erhalten / fehlgeschlagen; PC-Uhr weicht ab; Protokoll
  versiegelt; OpenTimestamps eingereicht / in Bitcoin verankert; Re-Siegel;
* Text erkannt / Texterkennung fehlgeschlagen; Suchindex neu aufgebaut;
* Backup eingerichtet (Ziel, nie das Token) / bestätigt / Konflikt /
  fehlgeschlagen;
* Archiv geprüft (mit Prüfsumme des Prüfberichts); Prüfpaket erstellt (ohne
  Speicherort);
* **Notiz** (freier Text, 7.3).

Die vollständige Liste mit allen Feldern: [Architektur](Architektur.md) §4.

### 7.2 Aufbewahrung und Ansicht

Das Protokoll ist Teil des Archivs, wird mitgesichert, in jedes Prüfpaket
übernommen und **gleich lang wie die Belege** aufbewahrt (GeBüV Art. 8). Es
kann nur gelesen werden: Menü **Archiv › Protokoll anzeigen** (Filter nach
Beleg und Ereignis) bzw. mit einem Texteditor (eine Zeile JSON pro Vorgang).

### 7.3 Notizen (Störfälle, Massnahmen)

Mit **Archiv › Notiz ins Protokoll…** (Kommandozeile:
`belegarchiv-cli.exe notiz "Text" [--beleg Nummer]`) wird ein freier Text mit
Zeit ins Protokoll geschrieben, optional zu einem Beleg. Notizen sind wie
alle Protokolleinträge unveränderbar, werden versiegelt und gesichert.
Verwendet werden sie für: Störfälle und Massnahmen (Kapitel 9, Anhang B),
Vernichtung von Papierbelegen (5.4), aufbewahrte Papieroriginale (5.5),
doppelt erfasste Belege (4.8), Änderungen an `config.json` (z.B.
Geschäftsjahresende), Programm-Updates.

### 7.4 Grenzen

Lesezugriffe ausserhalb des Programms (z.B. Öffnen einer Datei im Explorer)
und die Vorschau im Programm werden nicht protokolliert. Veränderungen werden
in jedem Fall durch die Prüfung erkannt (Kapitel 6). Änderungen an
`config.json` (Einstellungen, kein Beweismittel) werden nicht automatisch
protokolliert; sie sind deshalb mit einer Notiz festzuhalten.

---

## 8. Datensicherung

### 8.1 Backup auf Infomaniak kDrive

* Nach jedem neuen Beleg, bei jedem Programmstart und alle 4 Stunden lädt das
  Programm alles noch nicht Gesicherte über die kDrive-API in den Zielordner
  [Pfad] im Bereich «Privat» des kDrive [kDrive-ID]. Die Kopie hat dieselbe
  Ordnerstruktur wie das Archiv und ist für sich allein prüfbar.
* **Nur hochladen:** das Programm löscht und verschiebt auf dem kDrive nie
  etwas (es kennt diese Befehle nicht). Originale, Manifeste, Zeitstempel,
  Siegel, Re-Siegel und Prüfberichte werden **einmal** hochgeladen und **nie
  überschrieben**: weicht eine solche Datei auf dem kDrive ab, wird das als
  **Konflikt** gemeldet und protokolliert.
* **Bestätigung:** eine Datei gilt erst als gesichert, wenn sie nach dem
  Hochladen wieder heruntergeladen wurde und die Prüfsumme übereinstimmt.
  Eine lokal veränderte Datei (Prüfsumme ≠ Protokoll) wird nie hochgeladen.
* **Neue Version nur für wachsende Dateien:** das Protokoll des laufenden
  Monats und die Zertifikatsdateien wachsen nur; sie werden als neue Version
  derselben Datei hochgeladen, **nur wenn der bisherige Inhalt auf dem kDrive
  byte-genau der Anfang der neuen Fassung ist**. Ein OpenTimestamps-Nachweis
  erhält einmal eine neue Version, wenn er von «ausstehend» auf «in Bitcoin
  verankert» ergänzt wurde (nur wenn er alle bisherigen Angaben enthält und
  beide Fassungen im Protokoll stehen). Einzige Ausnahme ist `config.json`
  (Einstellungen, kein Beweismittel): sie wird bei einer Änderung als neue
  Version ersetzt. kDrive behält die vorherige Version in der
  Versionsgeschichte (je nach Angebot, z.B. kSuite Standard 100 Versionen
  während 120 Tagen).
* Das Backup ist eine **Sicherung, kein unabhängiger Zeuge** (6.6): es liegt
  im eigenen kDrive-Konto des Unternehmens.
* Nicht gesichert werden Suchindex und erkannter Text (`index.sqlite`,
  `abgeleitet\`): sie werden jederzeit neu erzeugt.

### 8.2 Synchronisierter kDrive-Ordner auf dem PC

Die kDrive-App kann den Bereich «Privat» auf den PC synchronisieren. Der
Backup-Ordner erscheint dann auch im Explorer (z.B. unter
`C:\Users\<Name>\kDrive <Konto>\…`). **Dateien darin werden nie geöffnet,
geändert, verschoben oder gelöscht** – die kDrive-App würde jede Änderung auf
die Kopie übertragen. Empfehlung: den Backup-Ordner in der kDrive-App von der
Synchronisierung ausnehmen oder «nur online» halten. Eine Veränderung der
Kopie zeigt der jährliche Vergleich (9.1).

### 8.3 Zusätzliche Offline-Sicherung (Empfehlung)

Empfohlen wird **einmal jährlich** (beim Jahresabschluss) und vor grösseren
Änderungen am PC eine zusätzliche Kopie des ganzen Archivordners auf eine
**externe Festplatte**, die danach getrennt vom PC aufbewahrt wird
[Ort]: Explorer › Archivordner kopieren, oder
`robocopy "C:\Daten\Buchhaltung\Belegarchiv" "E:\Belegarchiv-<Jahr>" /E /COPY:DAT`.
Die Kopie ist ein Stand zu einem Zeitpunkt; sie schützt z.B. gegen den
gleichzeitigen Verlust von PC und kDrive-Konto. Alternativ dient das
Prüfpaket des Geschäftsjahres auf einem USB-Stick als Offline-Kopie der Belege
dieses Jahres. Die Offline-Sicherung wird mit einer Notiz festgehalten.

---

## 9. Kontrollen und Störfälle

### 9.1 Regelmässige Kontrollen

| Kontrolle | Wann | Wie | Nachweis |
|---|---|---|---|
| Vollständige Prüfung (Integrität und Lesbarkeit, GeBüV Art. 10) | automatisch alle 30 Tage bei der Wartung, auch offline; jederzeit von Hand | Programm: Originale neu gehasht, Zeitstempel offline nachgeprüft, Lesbarkeit jeder Datei, Protokoll, Siegel, Re-Siegel, frühere Prüfberichte, Backup-Stand, PC-Uhr | Prüfbericht `pruefberichte\JJJJ\…_pruefbericht.txt`/`.json`, schreibgeschützt, protokolliert, gesichert |
| Vergleich mit der kDrive-Kopie | automatisch jährlich (sobald das Backup ein Jahr eingerichtet ist und Internet besteht); von Hand vor einer Revision | «Archiv prüfen» mit «inkl. kDrive-Vergleich» bzw. `belegarchiv-cli.exe pruefen --kdrive`; Kurzform `backup-vergleich --hashes` | Prüfbericht mit Umfang «lokal+kdrive» |
| Re-Siegel | automatisch bei der ersten Wartung im neuen Jahr | – | Protokoll «Re-Siegel erstellt», `log\reseals\` |
| Monatsroutine | monatlich, z.B. am [5.] des Folgemonats | Checkliste Anhang A.1 | Notiz (optional) |
| Jahresabschluss | nach Ende des Geschäftsjahres, vor Übergabe an den Treuhänder | Checkliste Anhang A.3 | Prüfpaket, Prüfbericht, Notiz |

Die Statuszeile des Programms zeigt jederzeit «Letzte Prüfung: … – in
Ordnung», **orange** «… keine Fehler, n Warnung(en)» bzw. «… Zeitnachweis
lückenhaft» oder **rot** «… FEHLER gefunden». Die Bedeutung der Schweregrade
(Fehler / Warnung / Hinweis) erklärt das Benutzerhandbuch («Den Prüfbericht
verstehen»).

### 9.2 Grundregeln bei Störfällen

1. **Nichts im Archivordner und im Backup-Ordner verändern oder löschen**
   (auch nicht «reparieren»). Die Beweise bleiben so erhalten.
2. Prüfbericht lesen; Ursache klären.
3. Jeden Störfall dokumentieren: **Notiz ins Protokoll** (7.3) mit Datum,
   Beschreibung, Ursache, Massnahme; bei schwerwiegenden Fällen zusätzlich
   das Störfall-Protokoll (Anhang B) ausfüllen und bei dieser Dokumentation
   ablegen.
4. Bei Fehlern, deren Ursache nicht eindeutig harmlos ist, und bei Verdacht
   auf Manipulation: Treuhänder/in bzw. eine IT-Fachperson beiziehen.

### 9.3 Störfälle und Massnahmen

| Störfall | Erkennbar an | Massnahme |
|---|---|---|
| **Prüfbericht mit Fehler** (z.B. «Original wurde verändert», «Hashkette unterbrochen», «Protokoll wurde gekürzt», «Original nicht lesbar») | Statuszeile rot; Prüfbericht «NICHT BESTANDEN» | Nichts ändern. Prüfen, ob die Kopie auf dem kDrive unverändert ist (`belegarchiv-cli.exe backup-vergleich --hashes` bzw. Prüfung mit kDrive-Vergleich). Ursache klären (wer/was hat im Archivordner etwas verändert: Virenscanner, Synchronisierungsprogramm, Bedienfehler, Datenträgerfehler?). Treuhänder/in informieren. Ein beschädigtes Original wird **nicht** ersetzt: die unveränderte Datei aus der kDrive-Kopie wird von Hand in einen separaten Ordner heruntergeladen und als Nachweis aufbewahrt; über das weitere Vorgehen (z.B. Wiederherstellung des Archivs nach «PC verloren» aus dem Backup) wird mit der Fachperson entschieden und das Ergebnis mit Notiz und Anhang B dokumentiert. |
| **Warnung** (z.B. «Schreibschutz fehlt», «Unerwartete Datei», «PC-Uhr wich ab», «PC-Uhr lief rückwärts») | Prüfbericht | Ursache klären und mit Notiz festhalten. PC-Uhr: Windows-Zeitsynchronisierung einschalten (Einstellungen › Zeit und Sprache › Datum und Uhrzeit › «Uhrzeit automatisch festlegen»). |
| **Warnung «Archivierungszeit nicht nachgewiesen» / «Zeitnachweis»** | Prüfbericht (Zeile «Zeitnachweis» oben), Statuszeile orange | Ursache klären: War das Programm länger als 7 Tage offline (Erfassung ohne Internet) bzw. wurde es lange nicht mit Internet gestartet? Dann ist die Warnung erklärt: Notiz mit Zeitraum und Grund. Ab der nächsten Erfassung mit Internet ist das Protokoll wieder lückenlos nachgewiesen. Ist keine solche Ursache bekannt (Verdacht, dass Belege oder Protokoll nachträglich erstellt wurden), gilt die Zeile «Verdacht auf Manipulation». |
| **Backup-Konflikt** | Spalte Backup rot «Konflikt»; Statuszeile | Nichts löschen. `backup-vergleich --hashes` ausführen: Weicht die Datei auf dem kDrive ab (z.B. über den synchronisierten Ordner geändert), die frühere Fassung in der kDrive-Versionsgeschichte bzw. im Papierkorb suchen und von Hand wiederherstellen; weicht die lokale Datei ab, gilt die Zeile «Prüfbericht mit Fehler». Notiz. |
| **Datei auf dem kDrive gelöscht** («auf kDrive gelöscht» im Vergleich) | Vergleich / Prüfung mit kDrive: Fehler | Im kDrive-Papierkorb wiederherstellen (das Programm lädt eine bereits bestätigte Datei nicht von selbst neu hoch). Danach erneut vergleichen. Notiz. |
| **Zeitstempelstelle nicht erreichbar** | Zeitstempel gelb/rot, «ausstehend» | Kein Fehler: wird automatisch nachgeholt. Dauert es mehr als [7] Tage, Internetverbindung prüfen; fällt eine Stelle dauerhaft aus, springt FreeTSA ein. Fällt auch diese aus, mit Fachperson eine andere Zeitstempelstelle in `config.json` eintragen (Architektur §10.3) und mit Notiz festhalten. Papier wird erst nach 2/2 Zeitstempeln vernichtet (5.3). |
| **Backup schlägt fehl** (kein Internet, «API-Token ungültig oder abgelaufen») | Statuszeile «… ausstehend», Hinweis beim Darüberfahren | Internet prüfen bzw. neues API-Token erstellen und unter Archiv › Backup (kDrive)… eintragen (Benutzerhandbuch). Papier wird erst nach bestätigtem Backup vernichtet. |
| **PC verloren, gestohlen oder defekt** | – | Wiederherstellung nach 9.4. Bei Diebstahl: Infomaniak-Passwort ändern und das API-Token im Infomaniak Manager widerrufen (11.3). |
| **Verdacht auf Manipulation** (unerklärliche Fehler, fremde Dateien, Hinweis eines Prüfers) | Prüfbericht, Vergleich | Nichts ändern; vollständige Prüfung **mit** kDrive-Vergleich durchführen; Prüfpaket erstellen und mit `pruefen.ps1 -OpenSsl` (bzw. durch die Treuhänderin) unabhängig prüfen lassen; Zugangsdaten (Windows, Infomaniak, API-Token) ändern; Treuhänder/in informieren; Anhang B ausfüllen. |
| **Programmfehler** («Unerwarteter Fehler») | Meldung | Das Archiv wird dadurch nicht beschädigt. Datei `%APPDATA%\Belegarchiv\belegarchiv-gui.log` sichern, Fehler melden, danach «Archiv prüfen». |

### 9.4 Wiederherstellung nach Verlust des PCs

1. Neuen PC einrichten (Windows-Konto mit Passwort, BitLocker, 11.1);
   Belegarchiv installieren (Benutzerhandbuch «Installation»).
2. Im Browser bei Infomaniak anmelden, kDrive öffnen, Bereich «Privat», den
   Zielordner [Pfad] auswählen › **Herunterladen** (ZIP-Datei).
3. ZIP entpacken in den Archivordner (3.1, z.B. `C:\Daten\Buchhaltung\Belegarchiv`; der Ordner
   muss danach direkt `archiv\`, `log\`, `tsa-certs\`, `config.json` enthalten).
   Den Unterordner `_verbindungstest\` (Testdateien der Funktion «Verbindung
   testen») löschen – er gehört nicht zum Archiv.
4. Programm starten › **Bestehendes Archiv öffnen** › diesen Ordner wählen.
   Suchindex und erkannter Text werden automatisch neu erzeugt.
5. **Archiv › Archiv prüfen**: es dürfen keine Fehler erscheinen. Warnungen
   «Schreibschutz fehlt» sind nach dem Herunterladen zu erwarten (die
   Beweiskraft hängt an den Prüfsummen und Zeitstempeln, nicht am
   Schreibschutz). Zusätzlich unabhängig prüfen: **Prüfpaket erstellen** und
   im entpackten Paket `pruefen.ps1` ausführen (Ergebnis «BESTANDEN»).
6. Backup neu einrichten (neues API-Token, **derselbe** Zielordner): das
   Programm erkennt das eigene Archiv und lädt nur Neues hoch.
7. Belege, die nach der letzten Sicherung erfasst wurden, sind verloren:
   anhand der Buchhaltung und der Papierbelege (Mappe 5.4) feststellen und neu
   erfassen. Notiz «Wiederherstellung aus kDrive vom [Datum], Stand bis
   seq …» und Anhang B.

Ist das Programm nicht verfügbar, können Prüfende die heruntergeladene Kopie
direkt mit OpenSSL prüfen ([Prüfanleitung](Pruefanleitung.md) §2–§6). Dieser
Ablauf ist im [Testprotokoll](Testprotokoll.md) nachgewiesen.

---

## 10. Verfügbarkeit, Lesbarkeit und Migration

### 10.1 Formate

Archiviert werden nur verbreitete, offen dokumentierte Formate: PDF, JPEG,
PNG, TIFF und HEIC/HEIF. Das Original wird bitgenau aufbewahrt, nie
umgewandelt. Die Programmdaten (Manifeste, Protokoll, Siegel, Prüfberichte)
sind Textdateien (JSON, UTF-8), die Zeitstempel im Standardformat RFC 3161,
die Bitcoin-Nachweise im Standardformat von OpenTimestamps.

### 10.2 Lesbarkeit

Die vollständige Prüfung öffnet jedes PDF und stellt jede Seite dar bzw.
dekodiert jedes Bild vollständig (GeBüV Art. 6, Art. 10). Ein nicht lesbares
Original ist ein Fehler im Prüfbericht. HEIC-Bilder (iPhone) lassen sich unter
Windows mit der Erweiterung «HEIF-Bilderweiterungen» anzeigen; im Zweifel ist
JPEG zu bevorzugen (Telefon-Einstellung «Maximale Kompatibilität»).

### 10.3 Lesbarkeit ohne das Programm

Das Archiv ist ein normaler Ordner. Originale öffnen sich mit jedem
PDF-Reader bzw. Bildprogramm; Manifeste und Protokoll mit jedem Texteditor.
Für Prüfende erzeugt das Programm das **Prüfpaket** (Belege eines
Geschäftsjahres, vollständiges Protokoll, Siegel, Zertifikate, Prüfbericht,
Liste `INHALT.csv` für Excel und Prüfskripte `pruefen.ps1` für Windows
PowerShell ohne Installation bzw. `pruefen.py`). Für die Einsicht genügt ein
Windows-PC; ein Ausdruck einzelner Belege ist jederzeit möglich.

### 10.4 PC-Wechsel, Programm-Ende, Migration

* **PC-Wechsel:** Archivordner vollständig kopieren (oder aus dem kDrive
  wiederherstellen, 9.4), Programm installieren, «Bestehendes Archiv
  öffnen», Archiv prüfen, Backup neu einrichten. Notiz.
* **Programm nicht mehr weiterentwickelt / nicht mehr lauffähig:** die Daten
  bleiben ohne das Programm lesbar und prüfbar (10.3). Für neue Belege ist
  dann ein anderes, gleichwertiges Verfahren einzuführen und hier zu
  dokumentieren; die bestehenden Belege bleiben im bisherigen Ordner.
* **Datenmigration** (andere Formate oder Datenträger, GeBüV Art. 10 Abs. 2
  und 3): nur wenn Vollständigkeit, Richtigkeit, Verfügbarkeit und Lesbarkeit
  gewährleistet bleiben. Vorgehen: vor der Migration Prüfung ohne Fehler und
  Prüfpaket; Dateien unverändert kopieren; danach Prüfung ohne Fehler am
  neuen Ort; Migration mit Notiz im Protokoll **und** Anhang B
  (Migrationsprotokoll: Datum, von/nach, Anzahl Belege, Prüfberichte vorher
  und nachher) dokumentieren. Eine Formatumwandlung von Originalen ist nicht
  vorgesehen; sollte sie je nötig werden, bleibt das Original zusätzlich
  erhalten.
* **Zertifikate und Algorithmen:** die fest hinterlegten Stammzertifikate der
  Zeitstempelstellen laufen 2038–2041 ab; vorher ist eine neue
  Programmversion mit neuen Stammzertifikaten nötig (Architektur §13). Das
  jährliche Re-Siegel erhält die Beweiskraft der bestehenden Zeitstempel.

---

## 11. Zugriffsschutz

### 11.1 PC

* Windows-Benutzerkonto nur für [Inhaber/in], mit Passwort bzw. PIN/Windows
  Hello; automatische Sperre nach [5] Minuten.
* **BitLocker-Laufwerkverschlüsselung** eingeschaltet (Empfehlung; schützt
  bei Diebstahl). Wiederherstellungsschlüssel auf dem Notfallblatt (2.2) bzw.
  im Microsoft-Konto.
* Windows-Updates und Virenschutz (Microsoft Defender) aktiv; Uhrzeit
  automatisch synchronisiert (6.4).
* Keine weiteren Personen mit Zugriff auf den Archivordner. Kein Freigeben
  des Archivordners im Netzwerk; der Archivordner liegt **nicht** in einem
  synchronisierten Cloud-Ordner (OneDrive, kDrive-Sync).

### 11.2 Infomaniak-Konto

* Starkes Passwort (Passwort-Manager) und **Zwei-Faktor-Authentifizierung**
  eingeschaltet; Wiederherstellungscodes auf dem Notfallblatt.
* Keine Freigabe des Backup-Ordners an Dritte (Prüfende erhalten das
  Prüfpaket bzw. eine heruntergeladene Kopie).

### 11.3 API-Token für das Backup

* Erstellt im Infomaniak Manager (API-Token, Bereich «drive»); im Programm
  eingetragen und in der **Windows-Anmeldeinformationsverwaltung** gespeichert
  (Eintrag `Belegarchiv:kDrive-API:<kDrive-ID>`, nur für dieses
  Windows-Konto) – nie in Dateien des Archivs, nie im Protokoll.
* Das Token wird nirgends notiert. Bei Verdacht auf Missbrauch, bei Verlust
  des PCs oder beim PC-Wechsel wird es im Infomaniak Manager **widerrufen**
  und ein neues erstellt (Benutzerhandbuch «Token abgelaufen / neues Token?»).
  Ein Token, das ein Jahr nicht benutzt wird, schaltet Infomaniak ab.
* Hinweis: ein Token mit Bereich «drive» könnte technisch auch löschen; das
  Programm tut es nicht. Der Schutz des Tokens ist daher wichtig.

### 11.4 Wer hat Zugriff

| Person | PC / Archiv | kDrive / Backup |
|---|---|---|
| [Inhaber/in] | ja | ja |
| Stellvertretung | nur im Notfall über das Notfallblatt | nur im Notfall |
| Treuhänder/in | nein; erhält Prüfpakete | nein |

---

## 12. Aufbewahrung und Löschung

* Aufbewahrungsfrist: **10 Jahre ab Ende des Geschäftsjahres**, in dem der
  Beleg datiert ist (Art. 958f OR). Das Programm zeigt das Datum bei jedem
  Beleg (Detailansicht, `show`, Prüfbericht, `INHALT.csv`). Geschäftsjahr:
  [Kalenderjahr / abweichend: Ende am TT.MM.] – bei abweichendem
  Geschäftsjahr ist es in `config.json` eingetragen
  (`settings.retention.business_year_end`) und mit einer Notiz festgehalten.
* Längere Fristen gehen vor (z.B. MWST bei Liegenschaften, 1.5; laufende
  Verfahren oder Streitigkeiten).
* Das Programm hat **keine Löschfunktion** und löscht nie etwas, auch nicht
  nach Ablauf der Frist. Eine spätere Löschung abgelaufener Belege wäre ein
  eigener, dokumentierter Vorgang (neue Programmfunktion oder dokumentiertes
  manuelles Verfahren mit Protokolleintrag und anschliessendem Re-Siegel),
  frühestens nach Ablauf der Frist und nach Rücksprache mit der
  Treuhänderin bzw. dem Treuhänder; er ist vor der Einführung in diesem
  Dokument zu beschreiben.
* Diese Verfahrensdokumentation, die Prüfberichte und das Protokoll werden
  gleich lang wie die Belege aufbewahrt, zu denen sie gehören.

---

## 13. Anhänge

### Anhang A – Checklisten

#### A.1 Monatlich (z.B. am [5.] des Folgemonats)

- [ ] Alle Belege des Vormonats erfasst (Mappe, E-Mails, Kundenportale)?
- [ ] Alle Belege verbucht; jede Buchung hat eine Belegnummer, jeder Beleg
      eine Buchungsreferenz (Spalte «Buchungsref.» in `belegarchiv-cli.exe list`
      bzw. `INHALT.csv` eines Prüfpakets)?
- [ ] Statuszeile: «Letzte Prüfung: … – in Ordnung» (nicht älter als 30 Tage);
      bei Fehlern oder Warnungen 9.3. Im Prüfbericht steht «Protokoll
      lückenlos zeitlich nachgewiesen seit Beginn» (sonst 9.3).
- [ ] Zeitstempel aller Belege grün; Backup «aktuell», keine Konflikte.
- [ ] Papierbelege des Vormonats nach 5.4 vernichtet (nur «✓ entsorgbar»),
      Ausnahmen nach 5.5 abgelegt.
- [ ] Optional: Notiz «Monatskontrolle [Monat] erledigt».

#### A.2 Jährlich

- [ ] Re-Siegel im Januar erstellt (Protokoll «Re-Siegel erstellt»).
- [ ] Prüfung mit kDrive-Vergleich ohne Fehler (automatisch jährlich, sonst
      «Archiv prüfen» mit «inkl. kDrive-Vergleich»).
- [ ] Offline-Sicherung auf externe Festplatte (8.3), Notiz.
- [ ] Diese Verfahrensdokumentation durchgesehen und nachgeführt (Anhang D);
      Notfallblatt aktuell (2.2).
- [ ] Zugänge geprüft: Infomaniak 2FA aktiv, BitLocker aktiv, Token nur im
      Programm.
- [ ] Programm-Updates eingespielt? Dann Selbsttest und Testprotokoll.

#### A.3 Jahresabschluss (nach Ende des Geschäftsjahres)

- [ ] Alle Belege des Geschäftsjahres erfasst und verbucht.
- [ ] Alle Belege des Jahres grün (Zeitstempel 2/2, Backup gesichert).
- [ ] **Archiv › Prüfpaket erstellen…**: Geschäftsjahr wählen, «vorher Archiv
      prüfen» eingeschaltet, Ziel USB-Stick bzw. Ordner ausserhalb des
      Archivs; Prüfung bestanden.
- [ ] Prüfpaket (ZIP und `.sha256`-Datei) an Treuhänder/in übergeben bzw.
      aufbewahren [Ort]; Prüfsumme der ZIP-Datei und die SHA-256 der
      Prüfskripte (im Ergebnis des Exports angezeigt, Anhang F) separat
      mitteilen. Die Treuhänderin bzw. der Treuhänder bewahrt die Pakete der
      Vorjahre auf: sie sind der unabhängige Vergleich gegen einen späteren
      Neuaufbau des Archivs (6.6).
- [ ] Unterzeichnete Jahresrechnung auf Papier aufbewahren (5.5) und
      zusätzlich als Scan archivieren.
- [ ] Notiz «Jahresabschluss [Jahr]: Prüfpaket erstellt und übergeben».

#### A.4 Bei Eintragung ins MWST-Register

Mit der Treuhänderin bzw. dem Treuhänder prüfen und hier dokumentieren:

- [ ] Anforderungen von Art. 70 MWSTG, Art. 122–125 MWSTV und MWST-Info 16
      «Buchführung und Rechnungsstellung» der ESTV mit diesem Verfahren
      abgeglichen (insbesondere Aufbewahrung elektronischer Belege, Nachweis
      von Integrität und Herkunft).
- [ ] Rechnungsangaben (Art. 26 MWSTG) werden beim Erfassen kontrolliert:
      MWST-Nummer des Lieferanten, Satz und Betrag.
- [ ] MWST-Betrag und -Satz werden ab Eintragung bei jedem Beleg erfasst;
      Kategorie/Buchungsreferenz erlauben die Zuordnung zur Abrechnung.
- [ ] Aufbewahrungsfristen: 10 Jahre; für Unterlagen zu unbeweglichen
      Gegenständen gilt eine längere Frist (Art. 70 Abs. 3 MWSTG) – ggf.
      Liste dieser Belege führen.
- [ ] Prüfpakete pro Abrechnungsperiode bzw. Geschäftsjahr für eine
      MWST-Kontrolle vorgesehen.
- [ ] Diese Verfahrensdokumentation nachgeführt (1.5, Anhang D) und von der
      Treuhänderin bzw. dem Treuhänder geprüft.

### Anhang B – Störfall-Protokoll (Vorlage)

Für schwerwiegende Störfälle, Wiederherstellungen und Migrationen ausfüllen,
unterschreiben und bei dieser Dokumentation ablegen (zusätzlich zur Notiz im
Protokoll).

| | |
|---|---|
| Nr. / Datum, Zeit | |
| Erkannt durch | (Prüfbericht vom …, Meldung, Person) |
| Betroffene Belege / Dateien | |
| Beschreibung | |
| Ursache | |
| Sofortmassnahmen | |
| Weitere Massnahmen / Entscheid (mit wem) | |
| Prüfung danach (Prüfbericht vom …, Ergebnis) | |
| Notiz im Protokoll (seq / Datum) | |
| Abgeschlossen am / Unterschrift | |

### Anhang C – Aufbau des Archivordners

```
C:\Daten\Buchhaltung\Belegarchiv\      (Beispiel, siehe 3.1)
  archiv\JJJJ\MM\<Nummer>\      Original, manifest.json, Zeitstempel (*.tsr), OpenTimestamps (*.ots)
  log\JJJJ-MM.jsonl             Protokoll (eine Datei pro Monat, UTC)
  log\seals\                    tägliche Protokoll-Siegel mit Zeitstempeln
  log\reseals\                  jährliche Re-Siegel mit Zeitstempeln
  pruefberichte\JJJJ\           Prüfberichte (.txt zum Lesen, .json)
  tsa-certs\                    Zertifikate der Zeitstempelstellen
  config.json                   Einstellungen (kein Beweismittel)
  abgeleitet\, index.sqlite     erkannter Text und Suchindex (kein Beweismittel, neu erzeugbar)
  staging\, archive.lock        technische Hilfsdateien
```

Einzelheiten: [Architektur](Architektur.md) §2, [Prüfanleitung](Pruefanleitung.md) §1.

### Anhang D – Änderungsverzeichnis dieser Dokumentation

| Version | Datum | Änderung | Programmversion | Visum |
|---|---|---|---|---|
| 1.0 | [Datum] | Erstfassung | Belegarchiv 1.0.0 | [Visum] |
| 1.1 | [Datum] | Zeitnachweis (6.4, 6.6 neu gefasst: Neuaufbau mit zurückgestellter Uhr, verbleibende Grenze, kDrive kein unabhängiger Zeuge), Siegel beim Schliessen (6.3), Backup-Regeln präzisiert (8.1), Störfall «Zeitnachweis» (9.3), Checklisten A.1/A.3, Anhang F (SHA-256 der Prüfskripte) | Belegarchiv 1.1.0 | [Visum] |
| 1.1.1 | [Datum] | Frist des Zeitnachweises begrenzt und Abweichung als Warnung (6.4); Grenze «jüngster Teil des Protokolls» richtiggestellt: bis 7 Tage zurück, Erkennung über kDrive-Kopie und frühere Prüfberichte (6.3, 6.6); Rolle der Signaturen präzisiert (6.6); Exit-Code 4 der Prüfskripte; Anhang F | Belegarchiv 1.1.1 | [Visum] |
| 1.1.2 | [Datum] | Wechsel des Backup-Zielordners: alle Belege werden erneut gesichert, Papier erst nach Bestätigung im neuen Ordner vernichtbar | Belegarchiv 1.1.2 | [Visum] |
| | | | | |

### Anhang E – Freigabe

Die Verfahrensdokumentation wurde von der Treuhänderin bzw. dem Treuhänder
geprüft:

[Name Treuhänder/in], [Ort], [Datum] ______________________ [Unterschrift]

Sie ist ab dem [Datum] verbindlich für die Aufbewahrung der Buchungsbelege von
[Firma]:

[Inhaber/in], [Ort], [Datum] ______________________ [Unterschrift]

### Anhang F – Prüfskripte dieser Programmversion (SHA-256)

Die Prüfskripte `pruefen.ps1` und `pruefen.py` werden in jedes Prüfpaket
kopiert – also in das Paket, das sie prüfen. Wer das Paket fälschen könnte,
könnte auch die Skripte fälschen. Diese unterschriebene Dokumentation ist
deshalb die **unabhängige Referenz**: Prüfende vergleichen den SHA-256 der
Skripte im Paket mit diesen Werten (PowerShell:
`Get-FileHash .\pruefen.ps1`; Python: `python -c "import hashlib;
print(hashlib.sha256(open('pruefen.py','rb').read()).hexdigest())"`) oder
verwenden eigene Kopien der Skripte dieser Version. Dieselben Werte stehen
in der [Prüfanleitung](Pruefanleitung.md) §7 und werden beim Erstellen eines
Prüfpakets angezeigt (zum separaten Weitergeben).

| Datei | Programmversion | SHA-256 |
|---|---|---|
| `pruefen.ps1` | 1.1.0 | `4d2b0bd0f28d308c660420c54cb66e8940ea614453c3e05fab4d3b5080b5952a` |
| `pruefen.py` | 1.1.0 | `9e8c537751a5660bd3bda29d59aac301d98f8ec2b5fa24574371ac3acaf6347c` |
| `pruefen.ps1` | 1.1.1 | `13bfcfc833624d808eaf9bb12c56f378ba7bf8622e2df4c1ad0af1d58d849265` |
| `pruefen.ps1` | 1.1.2 | `13bfcfc833624d808eaf9bb12c56f378ba7bf8622e2df4c1ad0af1d58d849265` |
| `pruefen.py` | 1.1.1 | `73eb605244f592519af3507021cf8e7513949124a37bb79236212ee9b44c3f61` |
| `pruefen.py` | 1.1.2 | `73eb605244f592519af3507021cf8e7513949124a37bb79236212ee9b44c3f61` |

Bei jeder neuen Programmversion mit geänderten Prüfskripten wird diese
Tabelle nachgeführt (neue Zeilen; die Werte früherer Versionen bleiben für
deren Prüfpakete gültig) und die Dokumentation neu unterschrieben (Anhang D).
