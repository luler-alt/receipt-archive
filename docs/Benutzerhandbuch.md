# Belegarchiv – Benutzerhandbuch

Version 1.1.2 · Stand Dezember 2026

Das Belegarchiv bewahrt Quittungen, Rechnungen und andere Buchhaltungsbelege
so auf, wie es die Geschäftsbücherverordnung (GeBüV) verlangt: **unverändert,
lückenlos nummeriert, mit Protokoll und mit Zeitstempeln**, 10 Jahre lang
prüfbar. Sie ziehen einen Beleg ins Programm, kontrollieren die vorgeschlagenen
Angaben und erhalten eine Belegnummer wie `2026-12-004`. Diese Nummer
schreiben Sie in die Buchhaltung (und bei Papierbelegen auf das Papier).
Zusätzlich kopiert das Programm alles auf Ihr **Infomaniak kDrive** und sagt
Ihnen, wann ein Papierbeleg **entsorgt werden darf**. Es prüft sich
regelmässig selbst (Prüfbericht) und stellt für Steuerprüfung oder
Treuhänder ein **Prüfpaket** zusammen, das man ohne dieses Programm prüfen kann.

Wie Belege im Unternehmen erfasst, geprüft und gesichert werden und wann
Papierbelege vernichtet werden dürfen, regelt die
[Verfahrensdokumentation](Verfahrensdokumentation.md) (mit Checklisten für die
monatlichen und jährlichen Aufgaben). Dieses Handbuch beschreibt die Bedienung.

Inhalt: [Installation](#installation) · [Erster Start](#erster-start) ·
[Hauptfenster](#das-hauptfenster) · [Beleg erfassen](#beleg-erfassen) ·
[Nummer in der Buchhaltung](#die-nummer-in-der-buchhaltung) ·
[Suchen](#suchen-und-filtern) · [Beleg ansehen](#beleg-ansehen) ·
[Korrigieren](#angaben-korrigieren-und-buchungsreferenz) ·
[Neue Version](#neue-version-erfassen) · [Archiv prüfen](#archiv-prüfen) ·
[Prüfbericht verstehen](#den-prüfbericht-verstehen) ·
[Prüfpaket](#prüfpaket-für-steuerprüfung-oder-treuhänder) ·
[Aufbewahrungsfrist](#aufbewahrungsfrist) · [Re-Siegel](#re-siegel-die-jährliche-erneuerung) ·
[Protokoll](#protokoll) · [Notiz](#notiz-ins-protokoll) · [Backup auf kDrive](#backup-auf-kdrive-einrichten) ·
[Papier entsorgen](#papier-entsorgen--wann-ist-es-erlaubt) · [Offline](#ohne-internet-offline) ·
[Programm schliessen](#programm-schliessen) ·
[Regelmässige Aufgaben](#regelmässige-aufgaben) ·
[Fehlermeldungen](#fehlermeldungen-und-was-zu-tun-ist) ·
[Tastenkürzel](#tastenkürzel)

---

## Installation

Voraussetzung: Windows 10 oder 11. Administratorrechte sind nicht nötig.

1. Den Programmordner `Belegarchiv` (enthält `Belegarchiv.exe`,
   `belegarchiv-cli.exe`, `install.ps1` und den Ordner `_internal`) auf den PC
   kopieren.
2. Im Startmenü «PowerShell» öffnen und eingeben (Pfad anpassen):

   ```powershell
   powershell -ExecutionPolicy Bypass -File C:\Pfad\zum\Ordner\Belegarchiv\install.ps1
   ```

Das Installationsprogramm

* kopiert das Programm nach `%LOCALAPPDATA%\Programs\Belegarchiv`,
* legt auf dem Desktop die Verknüpfung **Belegarchiv** an,
* richtet im Kontextmenü **Senden an › Belegarchiv** ein.

Eine neue Version wird genau gleich installiert (die alte wird ersetzt; das
Archiv bleibt unberührt). Entfernen:

```powershell
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\Belegarchiv\install.ps1" -Uninstall
```

Dabei werden nur Programm und Verknüpfungen entfernt – **nie das Archiv** mit
den Belegen und nicht die persönlichen Einstellungen.

Für die Texterkennung nutzt das Programm die eingebaute Texterkennung von
Windows. Sie braucht mindestens eine installierte Windows-Sprache mit
Texterkennung (Einstellungen › Zeit und Sprache › Sprache, z.B. Deutsch). Ohne
sie funktioniert alles andere trotzdem; die Angaben werden dann von Hand
eingetragen.

## Erster Start

Beim allerersten Start fragt das Programm, wo das Archiv liegt:

![Erster Start](bilder/erststart.png)

* **Neues Archiv anlegen** – vorgeschlagen ist der Ordner `Belegarchiv` im
  Benutzerprofil (`C:\Users\<Name>\Documents\Belegarchiv`); jeder andere Ort
  auf einer internen Festplatte ist ebenso möglich (z.B.
  `C:\Daten\Buchhaltung\Belegarchiv`, «Durchsuchen…»), aber kein
  synchronisierter Cloud-Ordner. Der Ordner muss leer sein oder wird neu
  erstellt.
* **Bestehendes Archiv öffnen** – z.B. nach einer Neuinstallation des PCs oder
  wenn das Archiv auf ein anderes Laufwerk verschoben wurde.

Die Wahl wird gespeichert (`%APPDATA%\Belegarchiv\settings.json`); danach
startet das Programm direkt. Findet es das Archiv später nicht mehr (Laufwerk
nicht verbunden, Ordner verschoben), erscheint derselbe Dialog mit einem
Hinweis.

## Das Hauptfenster

![Hauptfenster](bilder/hauptfenster.png)

* Oben die **Ablagefläche** «Beleg hierher ziehen – PDF oder Foto» und die
  Schaltfläche **Datei wählen…**.
* Darunter **Suche** und **Filter** (Jahr, Monat, Kategorie, Papier).
* Die **Tabelle** zeigt alle Belege, die neuesten oben. Doppelklick (oder
  Enter) öffnet einen Beleg.
* Spalte **Zeitstempel**:
  grün = vollständig (2 von 2 Zeitstempeln),
  gelb = teilweise (1 von 2),
  rot = ausstehend (noch keiner, z.B. weil offline). Fehlende Zeitstempel holt
  das Programm automatisch nach.
* Spalte **Text**: grün = Text erkannt (der Beleg ist per Volltextsuche
  auffindbar), grau = ausstehend, orange = Texterkennung nicht möglich.
* Spalte **Backup**: grün «gesichert» = auf dem kDrive gesichert und geprüft,
  grau «ausstehend» = noch nicht (vollständig) gesichert, rot «Konflikt» =
  eine Datei auf dem kDrive weicht ab (siehe [Backup](#backup-auf-kdrive-einrichten)),
  «–» = Backup nicht eingerichtet.
* Spalte **Papier**: «✓ entsorgbar» = das Papieroriginal darf entsorgt werden,
  «⏳ aufbewahren» = noch nicht (der Grund steht im Hinweis beim
  Darüberfahren), «—» = digitales Original, es gibt kein Papier. Siehe
  [Papier entsorgen](#papier-entsorgen--wann-ist-es-erlaubt).
* Die **Statuszeile** zeigt den Archiv-Ordner, die **letzte Prüfung** (z.B.
  «Letzte Prüfung: 08.12.2026 – in Ordnung»; **rot und fett**, wenn die
  letzte Prüfung Fehler gefunden hat), den Stand des Backups (z.B.
  «Backup: aktuell» oder «Backup: 2 Beleg(e) ausstehend») und das Ergebnis der
  letzten Hintergrund-Wartung (z.B. «Wartung 21:00: Zeitstempel für 1 Beleg(e)
  nachgeholt»). Die Wartung läuft bei jedem Start und alle paar Stunden im
  Hintergrund; man kann währenddessen normal weiterarbeiten.

Menü **Archiv**: *Archiv prüfen*, *Prüfpaket erstellen…*, *Protokoll anzeigen*,
*Notiz ins Protokoll…*, *Wartung jetzt ausführen*, *Backup (kDrive)…*, *Jetzt sichern*. Menü **Datei**:
*Archiv-Ordner öffnen* (zeigt den Ordner im Explorer – bitte dort nichts von
Hand ändern).

## Beleg erfassen

Es gibt vier Wege, einen Beleg ins Programm zu bringen:

1. Datei(en) auf die Ablagefläche im Hauptfenster ziehen,
2. **Datei wählen…** (oder `Ctrl+O`),
3. Datei(en) auf die **Desktop-Verknüpfung** Belegarchiv ziehen,
4. im Explorer Rechtsklick › **Senden an › Belegarchiv**.

Ist das Programm schon offen, landen die Dateien im offenen Fenster. Mehrere
Dateien werden nacheinander erfasst («Datei 1 von 3»).

Erlaubt sind PDF, JPEG, PNG, HEIC/HEIF (iPhone-Fotos) und TIFF.

![Beleg erfassen](bilder/erfassen.png)

Links sehen Sie den Beleg (bei PDFs mit mehreren Seiten mit «Seite ▶»
blättern; **+**/**−** zoomen, **Ganze Seite** einpassen). Rechts das
Formular:

* Das Programm liest den Beleg (dauert etwa eine Sekunde) und **schlägt
  Angaben vor**. Vorgeschlagene Werte sind **gelb hinterlegt**, darunter steht,
  wie sicher der Vorschlag ist. Bitte immer kontrollieren! Klicken Sie auf
  eine der «anderen Möglichkeiten», um sie zu übernehmen.
* **Lieferant**: Hat man denselben Laden schon einmal erfasst, wird die
  eigene frühere Schreibweise vorgeschlagen (z.B. «Muster Elektronik
  Zürich» statt der Firma «Muster Handel AG», die auf dem Kassenzettel
  steht). Beim Tippen erscheinen frühere Lieferanten zur Auswahl.
* **Kategorie**: frühere Kategorien zur Auswahl; für einen bekannten
  Lieferanten wird die zuletzt verwendete vorgeschlagen.
* Pflichtfelder (*): Belegdatum (`TT.MM.JJJJ`, oder über «Kalender»),
  Lieferant, Betrag (z.B. `1'234.50` oder `1234,50`). Optional: Währung (CHF
  vorgegeben), MWST-Betrag, MWST-Satz, Kategorie, Notiz, Buchungsreferenz.
* **Quelle**: *Digitales Original* (z.B. PDF-Rechnung per E-Mail), *Scan von
  Papier* oder *Foto von Papier*. Vorgabe: PDF = digitales Original, Bild =
  Foto von Papier.
* **Bei Papierbelegen (Scan oder Foto)** muss das Häkchen **«Scan/Foto ist
  vollständig und gut lesbar (alle Seiten, Betrag, Datum und Lieferant
  erkennbar)»** gesetzt werden. Ist das Bild unscharf, abgeschnitten oder fehlt
  eine Seite: Abbrechen und neu scannen/fotografieren. Die Bestätigung wird im
  Protokoll festgehalten.

Fehlerhafte Eingaben werden rot direkt unter dem Feld erklärt (z.B. «Betrag:
'12.345' hat mehr als 2 Nachkommastellen»). Nichts wird archiviert, bevor
alles stimmt.

**Archivieren** (oder Enter) speichert den Beleg unveränderlich. Dabei werden
Zeitstempel bei zwei unabhängigen Zeitstempeldiensten eingeholt; das dauert
meist ein paar Sekunden, beim ersten Beleg des Tages bis etwa 30 Sekunden.
Das Fenster bleibt dabei bedienbar.

Ist die gleiche Datei schon archiviert, meldet das Programm das sofort
(«bereits archiviert als 2026-12-001») – ein Beleg wird nie doppelt abgelegt.

### Das Ergebnis: die Belegnummer

![Ergebnis mit Belegnummer](bilder/ergebnis.png)

Die Nummer erscheint gross. **Nummer kopieren** legt sie in die
Zwischenablage. Darunter steht, ob die Zeitstempel schon vollständig sind
(bei fehlender Internetverbindung: «ausstehend – wird automatisch
nachgeholt»; der Beleg ist trotzdem sicher archiviert), ob der Beleg schon
auf dem kDrive gesichert ist und – bei Papierbelegen – ob das **Papier
entsorgt werden darf** («✓ Das Papieroriginal darf entsorgt werden» oder
«⏳ Papieroriginal noch aufbewahren: …» mit dem Grund). Läuft das Backup erst
später (z.B. weil das Internet fehlte), wechselt die Anzeige von selbst auf
✓, sobald es geklappt hat.

## Die Nummer in der Buchhaltung

* Die Belegnummer (z.B. `2026-12-004`) im Buchungssatz vermerken
  (z.B. im Feld «Beleg» der Buchhaltungssoftware).
* **Papierbelege:** die Nummer zusätzlich von Hand auf das Papier schreiben.
  So findet man vom Papier zum Archiv und umgekehrt.
* Die **Buchungsreferenz** (z.B. die Nummer des Buchungssatzes) kann man beim
  Erfassen oder später im Beleg eintragen – dann findet man auch vom Archiv
  zur Buchung.

Die Nummern sind fortlaufend pro Monat (Jahr-Monat-Nummer des
Archivierungsdatums) und lückenlos. Fehlt einmal eine Nummer, steht im
Protokoll warum (z.B. Absturz während der Archivierung).

## Suchen und filtern

Ins Suchfeld (`Ctrl+F`) tippen – die Liste filtert sofort. Gesucht wird in
allen Angaben **und im erkannten Text** des Belegs: Lieferant, Betrag
(`389.90`, `1'099` …), Belegnummer, Notiz, Buchungsreferenz, Wörter auf dem
Kassenzettel. Wortanfänge genügen (`swissc` findet Swisscom), Gross/Klein und
Akzente spielen keine Rolle. Mehrere Wörter müssen alle vorkommen; mit
"Anführungszeichen" sucht man eine genaue Wortfolge.

Mit **Jahr**/**Monat** (nach Belegdatum) und **Kategorie** schränkt man
zusätzlich ein. Fährt man mit der Maus über einen Treffer, zeigt ein Hinweis
die Fundstelle.

## Beleg ansehen

Doppelklick auf einen Beleg öffnet die Detailansicht:

![Detailansicht](bilder/detail.png)

* links die Vorschau des Originals,
* **Angaben**: alle aktuellen Werte; geänderte Werte sind markiert (die
  ursprüngliche Angabe zeigt ein Hinweis beim Darüberfahren), dazu
  die **Aufbewahrungspflicht** (z.B. «31.12.2036», siehe
  [Aufbewahrungsfrist](#aufbewahrungsfrist)), Archivierungszeit, Dateiname,
  Prüfsumme (SHA-256),
* **Änderungen**: alle Korrekturen mit Zeit und Begründung,
* **Zeitstempel**: pro Zeitstempeldienst Zeit, Seriennummer und das Ergebnis
  der Prüfung; dazu der Stand des OpenTimestamps-Nachweises (Bitcoin),
* **Erkannter Text**: der gelesene Text zum Kopieren (nur Suchhilfe –
  massgebend ist immer das Original),
* **Backup & Papier**: ob das Papieroriginal entsorgt werden darf (sonst die
  Liste, was noch fehlt) und für jede Datei des Belegs (Original, Manifest,
  Zeitstempel, OpenTimestamps-Nachweis), ob und wann sie auf dem kDrive
  gesichert wurde.

Schaltflächen: **Original öffnen** (öffnet die archivierte Datei im
Standardprogramm, z.B. im PDF-Reader; jedes Öffnen wird protokolliert),
**Korrigieren…**, **Buchungsreferenz…**, **Nummer kopieren**, **Neue Version
erfassen…** und bei Papierbelegen ohne Bestätigung **Scan bestätigen…**.

Die archivierte Datei ist schreibgeschützt. Wenn Sie sie im PDF-Reader oder
Bildprogramm öffnen, speichern Sie bitte **keine** Änderungen (das Programm
würde eine Veränderung bei der Prüfung erkennen).

## Angaben korrigieren und Buchungsreferenz

**Korrigieren…**: Feld wählen, neuen Wert eingeben und eine **Begründung**
angeben (Pflicht, z.B. «Tippfehler beim Erfassen»). Das Original und die
ursprünglichen Angaben bleiben unverändert erhalten; die Korrektur wird mit
Datum, altem und neuem Wert und Begründung protokolliert und überall
angezeigt. Korrigierbar sind alle Angaben ausser der Buchungsreferenz, auch
die Quelle.

**Buchungsreferenz…**: setzt oder ändert die Buchungsreferenz (ohne
Begründung; wird ebenfalls protokolliert).

**Scan bestätigen…** (nur Papierbelege, die ohne Bestätigung erfasst wurden,
z.B. über die Kommandozeile): bestätigt nachträglich, dass Scan/Foto
vollständig und lesbar ist.

Einen Beleg **löschen** kann man nicht – auch nicht versehentlich. Belege
müssen 10 Jahre aufbewahrt werden (Art. 958f OR).

## Neue Version erfassen

Ist ein Beleg falsch oder unvollständig (z.B. es kommt eine korrigierte
Rechnung, oder ein Foto war unscharf), erfasst man in der Detailansicht mit
**Neue Version erfassen…** die neue Datei. Die Angaben des alten Belegs sind
vorausgefüllt. Der neue Beleg erhält eine neue Nummer und vermerkt, welchen
Beleg er ersetzt; der alte bleibt archiviert und ist in der Liste als
«(ersetzt)» grau markiert.

## Archiv prüfen

Die Geschäftsbücherverordnung verlangt, dass Integrität und Lesbarkeit der
Unterlagen **regelmässig geprüft** werden (GeBüV Art. 10). Das Programm
erledigt das selbst: **alle 30 Tage automatisch** im Hintergrund (bei der
Wartung, auch ohne Internet), und einmal im Jahr zusätzlich mit einem
Vergleich der Kopie auf dem kDrive. Von Hand: Menü **Archiv › Archiv
prüfen**, dann **Prüfung starten**.

![Archiv prüfen](bilder/pruefung.png)

Geprüft wird alles:

* jedes **Original** wird neu eingelesen und seine Prüfsummen (SHA-256 und
  SHA-512) mit Manifest und Protokoll verglichen – ein einziges verändertes
  Bit fällt auf;
* jedes **Manifest**, alle **Zeitstempel** (offline nachgeprüft, mit den fest
  hinterlegten Stammzertifikaten) und die OpenTimestamps-Nachweise;
* die **Lesbarkeit**: jedes PDF lässt sich öffnen und jede Seite darstellen,
  jedes Bild lässt sich vollständig dekodieren (GeBüV Art. 6);
* das **Protokoll** (Hashkette), die täglichen **Siegel** und die
  **Re-Siegel**, frühere Prüfberichte;
* der **Zeitnachweis**: ob jeder Beleg und jeder Protokolleintrag innert
  7 Tagen durch einen Zeitstempel bestätigt wurde (siehe [Prüfbericht
  verstehen](#den-prüfbericht-verstehen));
* der **Schreibschutz** der Dateien, unbekannte Dateien und Ordner im Archiv,
  der Stand des **Backups**.

Mit **inkl. kDrive-Vergleich** (nur wenn das Backup eingerichtet ist) wird
zusätzlich jede Datei vom kDrive heruntergeladen und verglichen. Das dauert
länger (Infomaniak erlaubt 60 Anfragen pro Minute).

Ein Fortschrittsbalken zeigt den Stand; **Abbrechen** beendet die Prüfung
(dann wird nichts gespeichert). Am Ende steht «Prüfung bestanden», «Prüfung
bestanden mit … Warnung(en)» (orange) oder «Prüfung NICHT bestanden», darunter
die Zeile zum Zeitnachweis und die Ergebnisse nach Schweregrad. **Bericht
öffnen** zeigt den gespeicherten Prüfbericht.

## Den Prüfbericht verstehen

Jede vollständige Prüfung wird als **Prüfbericht** gespeichert, im
Archiv-Ordner unter `pruefberichte\2026\2026-12-08_153012_pruefbericht.txt`
(zum Lesen) und `….json` (für Programme). Die Berichte sind schreibgeschützt,
ihre Prüfsummen stehen im Protokoll, und sie werden mit auf das kDrive
gesichert – sie belegen gegenüber der Revision, dass regelmässig geprüft
wurde.

Die Ergebnisse haben vier Schweregrade:

| Schweregrad | Bedeutung | Was tun |
|---|---|---|
| **Fehler** | Ein Beweis ist verändert, fehlt oder ist unlesbar (z.B. «Original wurde verändert», «Hashkette unterbrochen», «Protokoll wurde gekürzt», «Original nicht lesbar»). | Nichts weiter ändern. Backup bereithalten (die Kopie auf dem kDrive ist unverändert) und die Meldung fachkundig prüfen lassen. |
| **Warnung** | Auffällig, aber kein Beweis verloren (z.B. «Schreibschutz fehlt», «Unerwartete Datei», «Erkannter Text verändert», Backup-Konflikt, «PC-Uhr wich … ab», «PC-Uhr lief rückwärts», «Archivierungszeit nicht nachgewiesen», «Zeitnachweis»). | Ursache klären (wer hat im Archiv-Ordner etwas angefasst? stimmt die Uhr des PCs? war das Programm länger offline?) und mit einer [Notiz](#notiz-ins-protokoll) festhalten. Der erkannte Text wird mit *Wartung jetzt ausführen* neu erzeugt. |
| **Hinweis** | Normaler, vorübergehender Zustand (z.B. «Zeitstempel ausstehend», «Bitcoin-Bestätigung ausstehend», «noch nicht auf dem kDrive», «Backup nicht eingerichtet», «Zeitstempel erst … nach der Archivierung» nach einer Zeit ohne Internet). | Nichts; wird automatisch nachgeholt. |
| **OK** | Geprüft und in Ordnung. | – |

Der Bericht beginnt mit dem Ergebnis («BESTANDEN», «BESTANDEN MIT
WARNUNGEN» oder «NICHT BESTANDEN»), Zeitpunkt, Umfang, einer Zusammenfassung
und der Zeile **Zeitnachweis** (siehe unten); danach alle Fehler, Warnungen
und Hinweise und zum Schluss jeder Beleg mit seinen einzelnen Prüfungen und
der Aufbewahrungsfrist. Kommandozeile: `belegarchiv-cli.exe pruefen`
(mit `--kdrive` inkl. Vergleich, `--bericht-nur-anzeigen` zeigt den
neuesten gespeicherten Bericht ohne neue Prüfung). Exit-Code (für
automatische Auswertungen): 0 = bestanden, 4 = bestanden mit Warnungen (ab
Version 1.1.1; vorher 0), 3 = Fehler gefunden.

### Zeitnachweis: «Archivierungszeit nicht nachgewiesen»

Archivierungszeit und Protokollzeiten kommen von der Uhr des PCs – und die
lässt sich verstellen. Fälschungssicher ist nur die Zeit der
Zeitstempelstellen. Darum verlangt die Prüfung (ab Version 1.1), dass jeder
Beleg und jeder Protokolleintrag **innert 7 Tagen** durch einen Zeitstempel
bestätigt wird (Zeitstempel des Belegs, tägliches Siegel, Siegel beim
Schliessen des Programms). Oben im Bericht steht dazu z.B.:

> Zeitnachweis: Protokoll lückenlos zeitlich nachgewiesen seit Beginn (04.02.2026 10:00) …

Bei normaler Arbeit mit Internetverbindung ist das immer so. Zwei Warnungen
können erscheinen:

* **«Archivierungszeit nicht nachgewiesen: Speicherung erst ab … belegt»**
  bei einem Beleg: sein Zeitstempel kam mehr als 7 Tage nach der Erfassung
  (oder er hat nach 7 Tagen noch keinen).
* **«Zeitnachweis: Protokolleinträge seq … sind zeitlich erst ab …
  nachgewiesen»**: Protokolleinträge wurden erst mehr als 7 Tage später
  versiegelt; die Zeile oben lautet dann «… erst seit [Datum]».

**Was tun?** Meist ist der Grund harmlos: Sie haben länger als 7 Tage ohne
Internet erfasst, oder das Programm wurde nach einer Erfassung lange nicht
mit Internetverbindung gestartet. Dann

1. das Programm mit Internetverbindung starten (die Wartung holt Zeitstempel
   und Siegel nach; ab dann ist alles wieder nachgewiesen),
2. eine [Notiz](#notiz-ins-protokoll) schreiben, z.B. «Vom 02.06. bis
   14.06.2026 offline erfasst (Ferien ohne Internet); Zeitstempel am
   15.06.2026 nachgeholt»,
3. weiterarbeiten. Die Warnung bleibt in späteren Berichten für diesen
   Zeitraum stehen – sie dokumentiert ehrlich, dass der Zeitpunkt dort erst
   später belegt ist; die Notiz erklärt sie.

**Die Frist von 7 Tagen nicht ändern.** Technisch steht sie in `config.json`
(`timestamps.proof_grace_days`). Weil Änderungen an dieser Datei nicht
protokolliert werden, gilt ab Version 1.1.1: das Programm verwendet höchstens
30 und mindestens 1 Tag (ein ungültiger Wert gilt als 7), und **jede
Abweichung von 7 Tagen ist im Prüfbericht eine Warnung** («Frist des
Zeitnachweises in config.json geändert»); oben im Bericht steht dann bei
«Frist» ABWEICHEND. Die Prüfskripte im Prüfpaket rechnen ohnehin immer mit
7 Tagen und weisen auf die abweichende Einstellung hin.

Kennen Sie keinen solchen Grund, kann die Warnung bedeuten, dass Belege oder
Protokoll nachträglich (z.B. mit zurückgestellter PC-Uhr) erstellt wurden:
nichts ändern und die Treuhänderin bzw. den Treuhänder beiziehen. Damit es
gar nicht so weit kommt: **längere Erfassungen ohne Internet vermeiden** und
nach einer Offline-Zeit das Programm bald einmal mit Internet starten.

**Grenze.** Was in den **letzten 7 Tagen** ins Protokoll kam, kann jemand mit
Zugriff auf den PC samt den neuesten Siegeln löschen, anders neu schreiben und
neu versiegeln, ohne dass die Prüfung auf dem PC allein das bemerkt (die
neuen Zeitstempel sind echt und liegen innerhalb der Frist). Das zeigt nur
ein Vergleich mit Kopien ausserhalb des PCs: die **Prüfung mit
kDrive-Vergleich** (ab Version 1.1.1 ist ein Siegel, eine Protokolldatei,
ein Prüfbericht oder eine Beleg-Datei, die nur noch auf dem kDrive liegt,
ein **Fehler**) und früher übergebene Prüfberichte und Prüfpakete.

## Prüfpaket für Steuerprüfung oder Treuhänder

Menü **Archiv › Prüfpaket erstellen…** stellt alles zusammen, was eine
Steuerprüferin, ein Treuhänder oder eine Revisionsstelle für die Prüfung
braucht – als eine ZIP-Datei, z.B. auf einem USB-Stick:

![Prüfpaket erstellen](bilder/pruefpaket.png)

1. **Geschäftsjahr** wählen (z.B. 2026 = 01.01.–31.12.2026) – oder einen
   **Zeitraum**. Normalerweise nach Belegdatum; mit «nach
   Archivierungsdatum» z.B. alles, was im November erfasst wurde.
2. **Zielordner** wählen (nicht im Archiv-Ordner).
3. «vorher Archiv prüfen» eingeschaltet lassen: dann liegt ein frischer
   Prüfbericht im Paket.
4. **Prüfpaket erstellen**. Am Ende zeigt **Ordner öffnen** die Datei.

Im Paket: die Belege des Zeitraums (Original, Manifest, Zeitstempel), das
**vollständige** Protokoll mit Siegeln und Re-Siegeln, die Zertifikate der
Zeitstempelstellen, der neueste Prüfbericht, eine Liste **INHALT.csv**
(öffnet sich direkt in Excel: Nummer, Datum, Lieferant, Betrag, MWST,
Kategorie, Buchungsreferenz, Zeitstempel-Status, Korrekturen,
Aufbewahrungsfrist), die Prüfanleitung und das Prüfskript **pruefen.ps1**.
Damit kann die Prüferin auf jedem Windows-PC **ohne dieses Programm und ohne
Installation** nachprüfen, dass nichts verändert wurde (Anleitung im Paket:
`LIESMICH.txt`). Neben der ZIP-Datei liegt eine `.sha256`-Datei mit ihrer
Prüfsumme – diese kann man z.B. per E-Mail separat mitteilen.

Am Ende zeigt das Programm auch die **SHA-256 der Prüfskripte**
(`pruefen.ps1`, `pruefen.py`). Weil die Skripte im Paket liegen, das sie
prüfen, teilen Sie diese Werte ebenfalls separat mit (z.B. in derselben
E-Mail); sie stehen auch in Ihrer unterschriebenen Verfahrensdokumentation
(Anhang F). Die Prüferin vergleicht sie vor dem Ausführen.

Korrekturen sind sichtbar: INHALT.csv zeigt die aktuellen Angaben mit
«Korrekturen: ja», das Protokoll im Paket enthält alle Änderungen mit
Begründung. Das Erstellen eines Prüfpakets ändert am Archiv nichts; es wird
nur protokolliert. Kommandozeile: `belegarchiv-cli.exe pruefpaket --jahr 2026
--ziel E:\`.

## Aufbewahrungsfrist

Buchungsbelege müssen **10 Jahre** aufbewahrt werden; die Frist beginnt **mit
dem Ende des Geschäftsjahres** (Art. 958f OR). Ein Beleg vom 28.11.2026 muss
also bis mindestens **31.12.2036** aufbewahrt werden. Die Detailansicht, die
Kommandozeile (`show`), der Prüfbericht und INHALT.csv zeigen das Datum.

Weicht das Geschäftsjahr vom Kalenderjahr ab, trägt man das Ende in
`config.json` im Archiv-Ordner ein (`settings.retention.business_year_end`,
z.B. `"06-30"` für ein Geschäftsjahr Juli–Juni).

Das Programm **löscht nie etwas**, auch nach Ablauf der Frist nicht. Belege
nach der Frist gezielt zu löschen wäre eine spätere, eigene Funktion
(bewusst ausgelöst und protokolliert) – heute bleibt alles archiviert.

## Re-Siegel: die jährliche Erneuerung

Ein Zeitstempel ist so lange stark wie die Technik dahinter (Zertifikate der
Zeitstempelstelle, Verschlüsselungsverfahren). Zertifikate laufen nach einigen
Jahren ab, Verfahren können in 10 Jahren schwächer werden. Deshalb erstellt
das Programm **einmal im Jahr** (bei der ersten Wartung im neuen Jahr) ein
**Re-Siegel**: eine Liste mit den Prüfsummen **aller** Beweisdateien –
Originale, Manifeste, alle bisherigen Zeitstempel, Protokoll, Siegel,
frühere Re-Siegel, Prüfberichte – und lässt diese Liste neu zeitstempeln.
So ist belegt, dass die alten Zeitstempel schon existierten, als die
Technik noch einwandfrei war. Zusätzlich wird erneuert, wenn ein Zertifikat
einer Zeitstempelstelle in weniger als zwei Jahren abläuft.

Sie müssen nichts tun. Die Re-Siegel liegen unter `log\reseals\`, werden mit
gesichert und bei jeder Prüfung kontrolliert. Ein Re-Siegel wird nur erstellt,
wenn alle Dateien unverändert sind (sonst meldet die Wartung «Re-Siegel nicht
möglich – bitte Archiv prüfen»). Von Hand: `belegarchiv-cli.exe reseal --force`.

## Protokoll

Menü **Archiv › Protokoll anzeigen** zeigt alle Vorgänge (Archivierungen,
Korrekturen, Öffnen von Originalen, Zeitstempel, Prüfungen …), neueste zuoberst.
Mit **Beleg-Nr.** und **Ereignis** lässt sich filtern; ist im Hauptfenster
ein Beleg ausgewählt, ist er schon eingetragen. Das Protokoll kann man nur
lesen.

![Protokoll](bilder/protokoll.png)

## Notiz ins Protokoll

Menü **Archiv › Notiz ins Protokoll…** schreibt einen freien Text mit Datum
und Zeit ins Protokoll – wenn ein Beleg ausgewählt ist, mit dessen Nummer
(kann geändert oder geleert werden). Gedacht für alles, was nachvollziehbar
festgehalten werden soll: ein Störfall und was unternommen wurde, eine
Kontrolle von Hand, vernichtete oder aufbewahrte Papieroriginale, eine
Änderung in `config.json` (siehe
[Verfahrensdokumentation](Verfahrensdokumentation.md), Kapitel 7.3 und 9).
Eine Notiz kann wie alles im Protokoll nicht mehr geändert werden; eine
Ergänzung oder Berichtigung ist eine weitere Notiz. Die Notiz ändert nichts am
Beleg (sein Feld «Notiz» wird mit *Korrigieren…* geändert). Kommandozeile:
`belegarchiv-cli.exe notiz "Text" --beleg 2026-12-004`.

## Backup auf kDrive einrichten

Das Programm kopiert das ganze Archiv zusätzlich auf Ihr **Infomaniak
kDrive** – eine zweite, räumlich getrennte Kopie (GeBüV: sichere
Aufbewahrung). Es wird **nur hochgeladen**: auf dem kDrive löscht das
Programm nie etwas und überschreibt nie einen Beleg; wachsende Dateien wie das
Protokoll erhalten eine neue Version (siehe «Was dann passiert»). Die Kopie auf dem kDrive
ist für sich allein prüfbar (siehe Prüfanleitung).

Das Programm spricht direkt mit der **kDrive-Schnittstelle (API)** von
Infomaniak und braucht dafür ein **API-Token**. WebDAV wird nicht verwendet:
mit dem Angebot **kSuite Standard** ist WebDAV nicht verfügbar (Infomaniak
lehnt den Zugang ab, siehe Infomaniak-Hilfe 2409), die API dagegen schon.
Voraussetzung ist nur ein kDrive und Internet.

### 1. API-Token bei Infomaniak erstellen

1. Im Browser bei Infomaniak anmelden und die Seite der API-Token öffnen:
   <https://manager.infomaniak.com/v3/ng/profile/user/token/list>
   (Infomaniak-Hilfe «API-Token hinzufügen und verwalten»:
   <https://www.infomaniak.com/de/support/faq/2582>).
2. **Token erstellen** klicken, als Anwendung/Bereich (Scope) **drive**
   wählen, Gültigkeit **unbegrenzt**, mit dem Infomaniak-Passwort bestätigen.
3. Das angezeigte Token kopieren. Infomaniak zeigt es **nur einmal** an. Sie
   brauchen es gleich im Programm; aufschreiben ist nicht nötig (das Programm
   speichert es sicher, siehe unten). Geht es verloren, einfach ein neues
   erstellen und im Programm eintragen.

Ein Token, das ein Jahr lang nicht benutzt wird, schaltet Infomaniak
automatisch ab; da das Programm bei jedem Start sichert, passiert das im
normalen Betrieb nicht.

### 2. kDrive-ID herausfinden

kDrive im Browser öffnen (bei Infomaniak angemeldet, Anwendung kDrive). In der
Adresszeile steht z.B. `…/drive/1234567/…` – die Zahl **nach `/drive/`** ist
die kDrive-ID (hier `1234567`). Man kann auch die ganze Adresse ins Programm
kopieren; es nimmt die Zahl heraus.

### 3. Im Programm eintragen und testen

Menü **Archiv › Backup (kDrive)…**:

![Backup einrichten](bilder/backup.png)

* **kDrive-ID**: die Zahl aus Schritt 2.
* **Bereich**: **Privat** (Ihr persönlicher Bereich auf dem kDrive,
  empfohlen) oder «Gemeinsame Dokumente» (nur bei Angeboten mit einem
  gemeinsamen Team-Bereich).
* **Zielordner (Pfad im gewählten Bereich)**: der Ordner, in den gesichert
  wird, Unterordner mit `/` getrennt, z.B. `Firma/Belegarchiv-Backup`
  (ohne `/` am Anfang). Vorgabe ist `Belegarchiv-Backup`. Fehlende Ordner
  werden angelegt; ein vorhandener, leerer Ordner wird verwendet.
  Leerzeichen, Bindestriche und Umlaute sind erlaubt.
* **API-Token**: aus Schritt 1 einfügen.

**Verbindung testen** meldet sich mit dem Token an, sucht den Bereich, sucht
bzw. legt den Zielordner an, prüft, dass darin nicht das Backup eines anderen
Archivs liegt, und schreibt, liest und prüft eine kleine Testdatei
`_verbindungstest/verbindungstest-<Datum-Zeit>.txt`. Da das Programm auf dem
kDrive nie etwas überschreibt oder löscht, entsteht **bei jedem Test eine
neue kleine Datei** (nur wenn Sie testen, nie bei der normalen Sicherung). Man
kann sie stehen lassen oder im kDrive von Hand löschen.

![Verbindungstest](bilder/backup_test.png)

**Speichern und jetzt sichern** übernimmt die Angaben und startet sofort die
erste Sicherung; **Speichern** übernimmt sie nur (gesichert wird dann beim
nächsten Beleg, Programmstart oder mit «Jetzt sichern»). Das API-Token liegt
danach in der **Windows-Anmeldeinformationsverwaltung** (Systemsteuerung ›
Anmeldeinformationsverwaltung › Windows-Anmeldeinformationen, Eintrag
`Belegarchiv:kDrive-API:<kDrive-ID>`) – nie im Archiv, nie im Protokoll. Im
Protokoll steht nur, wohin gesichert wird (kDrive-ID, Bereich, Ordner). Beim
erneuten Öffnen des Dialogs bleibt das Tokenfeld leer; leer lassen = das
gespeicherte Token behalten.

**Zielordner später ändern** (ab Version 1.1.2): einfach im Dialog den neuen
Ordner eintragen und **Speichern und jetzt sichern**. Das Programm sichert
dann **alles erneut** in den neuen Ordner; Belege gelten erst wieder als
gesichert (und Papier erst wieder als vernichtbar), wenn sie dort bestätigt
sind. Der alte Ordner bleibt auf dem kDrive unverändert stehen – das Programm
löscht nie etwas. Sobald der neue Ordner vollständig ist (Anzeige «Backup
aktuell»), können Sie den alten Ordner im kDrive von Hand löschen.

Kommandozeile: `belegarchiv-cli.exe backup-einrichten` fragt kDrive-ID,
Bereich, Zielordner und (unsichtbar) das Token ab, testet die Verbindung und
speichert; z.B. `backup-einrichten --kdrive-id 1234567 --bereich privat
--ordner "Firma/Belegarchiv-Backup"`.

> **Achtung – den Backup-Ordner auf dem PC nie anfassen.** Die kDrive-App
> für Windows synchronisiert den Bereich «Privat» auch auf den PC, z.B. nach
> `C:\Users\<Name>\kDrive <Konto>\`. Der Zielordner erscheint dort also
> ebenfalls – beim Beispiel oben als
> `C:\Users\<Name>\kDrive <Konto>\Firma\Belegarchiv-Backup`.
> **Dateien darin nie löschen, umbenennen, öffnen und speichern
> oder verschieben:** die kDrive-App überträgt jede solche Änderung auf die
> Kopie im kDrive, und die unabhängige zweite Kopie wäre beschädigt. Das
> Programm erkennt das mit `belegarchiv-cli.exe backup-vergleich --hashes`
> (Abweichung/fehlt) bzw. als Konflikt, aber reparieren muss man es von Hand
> (kDrive-Papierkorb bzw. Dateiversionen). Gearbeitet wird nur im Programm;
> das eigentliche Archiv liegt im Archivordner, nicht im kDrive-Ordner.
> Tipp: In der kDrive-App den Backup-Ordner nur online halten (je nach
> Version der App «Lite Sync» / «Nur online verfügbar» bzw. «Speicherplatz
> freigeben» per Rechtsklick auf den Ordner im Explorer, oder den Ordner in
> den Synchronisierungs-Einstellungen der kDrive-App von der Synchronisierung
> ausnehmen) – dann belegt er keinen Platz auf dem PC und liegt nicht offen
> im Explorer. Die Kopie im kDrive bleibt davon unberührt.

### 4. Was dann passiert

* Nach **jedem neuen Beleg** wird er samt Zeitstempeln gesichert, dazu
  Protokoll und Siegel.
* Bei **jedem Programmstart** und alle paar Stunden holt die Wartung nach, was
  noch fehlt (z.B. nach einer Zeit ohne Internet, oder neue Zeitstempel).
* **Archiv › Jetzt sichern** (auch in der Werkzeugleiste) sichert sofort.
* Jede Datei gilt erst als gesichert, wenn sie hochgeladen **und zur Kontrolle
  wieder heruntergeladen** wurde und Byte für Byte übereinstimmt (Prüfsumme
  SHA-256). Das steht im Protokoll («Backup bestätigt»).
* Infomaniak erlaubt 60 Anfragen pro Minute. Das Programm bleibt darunter;
  die **erste** Sicherung eines Archivs mit vielen Belegen dauert deshalb
  etwas (etwa 5 Belege pro Minute) und läuft im Hintergrund. Danach geht es
  nur noch um die neuen Belege.

Auf dem kDrive liegt im Zielordner dieselbe Ordnerstruktur wie im Archiv
(`archiv/`, `log/`, `tsa-certs/`, `config.json`). Nicht kopiert werden der
Suchindex und die erkannten Texte (`abgeleitet/`) – beides erzeugt das
Programm jederzeit neu aus den Originalen.

Belege, Manifeste und Zeitstempel (ebenso Siegel und Prüfberichte) werden
**genau einmal** hochgeladen und nie ersetzt. Nur Dateien, die von Natur aus
wachsen – die Protokolldatei des laufenden Monats, die Zertifikatsdateien und
ein OpenTimestamps-Nachweis, der später die Bitcoin-Bestätigung erhält –
werden als **neue Version derselben Datei** hochgeladen, und nur wenn die
neue Fassung die alte nachweislich vollständig enthält. Einzige Ausnahme sind
die Einstellungen (`config.json`, kein Beweismittel): sie werden bei einer
Änderung als neue Version ersetzt. kDrive bewahrt die vorherige Fassung in
der Versionsgeschichte der Datei auf.

Das Backup ist eine **Sicherung**, kein unabhängiger Zeuge: es liegt in
Ihrem eigenen kDrive-Konto, und wer dieses Konto bedient, kann dort Dateien
von Hand löschen oder ersetzen. Unabhängige Nachweise sind die Zeitstempel
und die Prüfpakete, die Sie jedes Jahr der Treuhänderin bzw. dem Treuhänder
übergeben.

### Was die Anzeigen bedeuten

| Anzeige | Bedeutung / was tun |
|---|---|
| Backup: **aktuell** / «gesichert» | Alles ist auf dem kDrive und geprüft. |
| Backup: **… ausstehend** | Noch nicht alles gesichert, z.B. ohne Internet. Wird automatisch nachgeholt; sofort mit **Jetzt sichern**. Kein Fehler. |
| Backup: **nicht eingerichtet** | Siehe oben. Belege werden trotzdem normal archiviert. |
| «letzter Versuch fehlgeschlagen» | Die Statuszeile zeigt beim Darüberfahren den Grund (z.B. kein Internet, API-Token ungültig). |
| «nur auf kDrive» / Fehler «Siegel … liegt auf dem kDrive, fehlt aber auf dem PC» | Eine Beweisdatei (Siegel, Protokolldatei, Prüfbericht, Beleg-Datei) liegt auf dem kDrive, das Protokoll auf dem PC nennt sie aber nicht mehr: das Archiv auf dem PC wurde nach der Sicherung gekürzt oder umgeschrieben (`backup-vergleich` Exit-Code 3). Nichts ändern, fachkundig prüfen lassen (Störfall). Andere Dateien nur auf dem kDrive sind eine Warnung. |
| «auf kDrive gelöscht» (bei `backup-vergleich`) | Eine Datei, die schon als gesichert bestätigt war, fehlt auf dem kDrive (z.B. im synchronisierten kDrive-Ordner gelöscht). Das Programm lädt sie **nicht** von selbst neu hoch. Im kDrive-Papierkorb wiederherstellen, danach erneut vergleichen. |
| **Konflikt** (rot) | Auf dem kDrive liegt an dieser Stelle bereits eine **andere** Datei. Das Programm überschreibt sie nie. Nichts löschen; mit `belegarchiv-cli.exe backup-vergleich --hashes` die Abweichung anzeigen lassen und fachkundig prüfen (wurde auf dem kDrive – oder im synchronisierten kDrive-Ordner auf dem PC – etwas verändert, oder im Archiv?). |

Zur Kontrolle der ganzen Kopie (z.B. einmal im Jahr):
`belegarchiv-cli.exe backup-vergleich --hashes` lädt alle Dateien vom kDrive
und vergleicht sie mit dem Archiv (ändert nichts, legt nichts an). Weitere
Befehle: `backup-einrichten`, `backup` (jetzt sichern), `backup-status`.

**Token abgelaufen / neues Token?** Archiv › Backup (kDrive)…, das neue
API-Token eintragen, Speichern. Ein Token, das man bei Infomaniak widerruft
oder das abläuft, funktioniert nicht mehr – dann meldet das Programm «API-Token
ungültig oder abgelaufen».

## Papier entsorgen – wann ist es erlaubt?

Ein gescannter oder fotografierter Papierbeleg darf elektronisch aufbewahrt
werden, wenn die elektronische Fassung vollständig, lesbar, unverändert und
nachweisbar ist (Art. 958f OR, GeBüV). Das Programm zeigt bei jedem
Papierbeleg an, ob das Papier **entsorgt werden darf**. Erst wenn **alle**
Bedingungen erfüllt sind, steht dort «✓ entsorgbar»:

1. Es ist ein **Scan oder Foto von Papier** (bei digitalen Originalen gibt es
   kein Papier: «—»).
2. Sie haben bestätigt, dass **Scan/Foto vollständig und gut lesbar** ist
   (Häkchen beim Erfassen oder «Scan bestätigen…» in der Detailansicht).
3. Die **Zeitstempel sind vollständig** (2 von 2, grün).
4. Original, Manifest und diese Zeitstempel sind **auf dem kDrive gesichert
   und geprüft** (es gibt also eine zweite, unabhängige Kopie).

Wo sehen Sie es? Im Ergebnis nach dem Erfassen, in der Spalte **Papier** der
Liste, im Reiter **Backup & Papier** der Detailansicht (mit der Liste, was
noch fehlt) und mit `belegarchiv-cli.exe show <Nummer>`.

![Detailansicht, Reiter Backup & Papier](bilder/detail_backup.png)
 Mit dem Filter
**Papier: entsorgbar** listet das Hauptfenster alle Papierbelege, die weg
dürfen.

Fehlt etwas («⏳ aufbewahren»), steht der Grund dabei, z.B. «Zeitstempel noch
nicht vollständig (1 von 2)» oder «Backup auf kDrive noch nicht bestätigt für:
Original, Manifest». Meist erledigt sich das von selbst beim nächsten Start
mit Internet.

Hinweise: Vor dem Entsorgen kurz in der Vorschau kontrollieren, dass alles
lesbar ist. Wann genau entsorgt wird (Warteregel: Papier eines Monats nach
der nächsten bestandenen Prüfung), wie (Aktenvernichter) und welche Papiere
immer aufbewahrt werden, regelt die
[Verfahrensdokumentation](Verfahrensdokumentation.md), Kapitel 5. Ausgenommen sind Dokumente, die das Gesetz ausdrücklich
unterschrieben auf Papier verlangt (z.B. die unterzeichnete Jahresrechnung /
der Geschäftsbericht) und Belege, für die eine andere Stelle das Original
verlangt – im Zweifel die Treuhänderin/den Treuhänder fragen.

## Ohne Internet (offline)

Offline arbeiten ist normal und kein Fehler:

* Belege werden auch ohne Internet sofort archiviert und nummeriert.
* Nur die Zeitstempel fehlen dann (rot in der Liste) und das Backup auf dem
  kDrive (Spalte Backup «ausstehend»). Das Programm holt beides beim nächsten
  Start mit Internetverbindung automatisch nach (oder sofort mit **Archiv ›
  Wartung jetzt ausführen** bzw. **Jetzt sichern**).
* Die Statuszeile zeigt z.B. «1 Beleg(e) mit ausstehendem Zeitstempel (keine
  Verbindung, wird später nachgeholt)».

Bitte das Programm nach einer längeren Offline-Zeit einmal mit
Internetverbindung starten, damit die Zeitstempel zeitnah nachgeholt werden.
Kommen Zeitstempel oder Siegel erst **mehr als 7 Tage** nach der Erfassung,
meldet die Prüfung eine Warnung «Archivierungszeit nicht nachgewiesen» bzw.
«Zeitnachweis» (siehe [Zeitnachweis](#zeitnachweis-archivierungszeit-nicht-nachgewiesen));
dann eine Notiz mit dem Offline-Zeitraum schreiben.

## Programm schliessen

Beim Schliessen (Fenster schliessen oder `Ctrl+Q`) versiegelt das Programm
die Einträge seit dem letzten Siegel, damit ihr Zeitpunkt sofort durch einen
Zeitstempel belegt ist und nicht erst beim nächsten Start. Ein kleines
Fenster «Protokoll wird versiegelt …» erscheint für einige Sekunden; laufende
Arbeiten im Hintergrund (z.B. ein Backup) werden vorher noch beendet. Ohne
Internet (oder im Offline-Modus) wird nichts versucht; das Siegel folgt beim
nächsten Start mit Internetverbindung. Die Kommandozeile versiegelt ebenso
nach jedem Befehl, der etwas ins Protokoll geschrieben hat.

## Regelmässige Aufgaben

Das Programm prüft, sichert und versiegelt selbst. Von Hand bleiben (Details
und Checklisten: [Verfahrensdokumentation](Verfahrensdokumentation.md),
Anhang A):

* **Monatlich:** Belege des Vormonats vollständig erfasst und verbucht
  (Nummer in der Buchhaltung, Buchungsreferenz im Archiv); Statuszeile
  «Letzte Prüfung: … – in Ordnung» (im Bericht «Protokoll lückenlos zeitlich
  nachgewiesen seit Beginn»); Zeitstempel grün, Backup aktuell;
  Papierbelege des Vormonats entsorgen, die «✓ entsorgbar» zeigen.
* **Jährlich:** prüfen, dass im Januar das Re-Siegel erstellt wurde und die
  jährliche Prüfung mit kDrive-Vergleich bestanden ist; zusätzliche Kopie des
  Archiv-Ordners auf eine externe Festplatte; Verfahrensdokumentation
  durchsehen.
* **Jahresabschluss:** *Prüfpaket erstellen…* für das Geschäftsjahr (mit
  «vorher Archiv prüfen») und der Treuhänderin bzw. dem Treuhänder übergeben.

Jede besondere Beobachtung oder Massnahme mit einer
[Notiz](#notiz-ins-protokoll) festhalten.

## Fehlermeldungen und was zu tun ist

| Meldung | Bedeutung / was tun |
|---|---|
| «Diese Datei ist bereits archiviert als …» | Dieselbe Datei ist schon im Archiv. Mit «Beleg anzeigen» öffnen; nichts weiter nötig. |
| «Dateityp … wird nicht unterstützt» | Nur PDF, JPEG, PNG, HEIC/HEIF und TIFF. Datei z.B. als PDF speichern. |
| «Die Endung … passt nicht zum Inhalt» | Die Datei ist falsch benannt (z.B. ein PNG mit `.jpg`). Richtig umbenennen. |
| «… ist ein Pflichtfeld» / «Ungültiges Belegdatum» | Eingabe ergänzen bzw. Datum als `TT.MM.JJJJ` eingeben. |
| «Bitte bestätigen, dass der Scan … vollständig und gut lesbar ist» | Häkchen setzen – oder bei schlechtem Bild neu scannen. |
| «Das Belegarchiv ist im Moment durch einen anderen Vorgang gesperrt» | Ein anderes Programm (z.B. die Kommandozeile) schreibt gerade ins Archiv. Kurz warten, dann erneut versuchen. Es wurde nichts verändert. |
| «Zeitstempel ausstehend» / rote Punkte | Keine Internetverbindung. Wird automatisch nachgeholt. |
| «Texterkennung nicht möglich …» | Windows-Texterkennung fehlt (siehe Installation) oder das Bild ist unlesbar. Angaben von Hand eintragen. |
| «Unter … wurde kein Belegarchiv gefunden» | Laufwerk verbinden bzw. den richtigen Ordner mit «Bestehendes Archiv öffnen» wählen. |
| Prüfung: «… wurde verändert», «Hashkette unterbrochen», «Protokoll wurde gekürzt» | Archivdateien wurden ausserhalb des Programms verändert. Nichts weiter ändern, Datensicherung bereithalten, fachkundig prüfen lassen. |
| Prüfung: «Original nicht lesbar (GeBüV Art. 6)» | Die Datei lässt sich nicht mehr öffnen (schon beim Erfassen defekt oder beschädigt). Original aus dem Backup holen bzw. Beleg neu beschaffen und als neue Version erfassen. |
| Statuszeile rot «Letzte Prüfung: … FEHLER gefunden» | Die automatische Prüfung hat etwas gefunden: Archiv › Archiv prüfen öffnen, Bericht lesen (siehe [Prüfbericht verstehen](#den-prüfbericht-verstehen)). |
| «Re-Siegel nicht möglich – bitte «Archiv prüfen»» | Eine Beweisdatei stimmt nicht mehr mit dem Protokoll überein; eine veränderte Datei erhält nie einen neuen Zeitstempel. Archiv prüfen. |
| «Das Prüfpaket darf nicht im Archiv-Ordner gespeichert werden» | Einen anderen Zielordner wählen (z.B. USB-Stick oder Dokumente). |
| «API-Token ungültig oder abgelaufen (HTTP 401)» | Backup: Token bei Infomaniak widerrufen, abgelaufen oder falsch eingefügt. Neues API-Token (Bereich «drive») erstellen und unter Archiv › Backup (kDrive)… eintragen. |
| «kDrive nicht erreichbar (… keine Internetverbindung?)» | Backup: kein Internet oder Infomaniak gestört. Wird automatisch nachgeholt. |
| «kDrive-ID nicht gefunden (HTTP 404)» | Backup: kDrive-ID falsch eingetragen (Zahl nach `/drive/` prüfen). |
| «Keine Berechtigung (… Token braucht den Bereich 'drive' bzw. Zielordner prüfen)» | Backup: das Token wurde ohne den Bereich «drive» erstellt, oder der Zielordner ist nicht beschreibbar (z.B. direkt in der obersten Ebene des kDrive). Neues Token mit «drive» erstellen bzw. Bereich/Zielordner prüfen. |
| «Zu viele Anfragen (HTTP 429)» | Backup: Infomaniak bremst (60 Anfragen pro Minute). Wird automatisch später fortgesetzt. |
| «Kein Speicherplatz mehr auf dem kDrive» | Backup: kDrive voll. Platz schaffen oder Speicher erweitern; danach «Jetzt sichern». |
| «Im Zielordner … liegt das Backup eines anderen Archivs» | Ein anderer Zielordner muss gewählt werden; nichts wurde übertragen. |
| «Das API-Token für das kDrive fehlt in der Windows-Anmeldeinformationsverwaltung» | Z.B. nach einem Wechsel des PCs/Windows-Kontos: Backup neu einrichten (Token neu eintragen). |
| Backup «Konflikt» | Siehe [Backup](#was-die-anzeigen-bedeuten). Nichts wurde überschrieben. |
| Prüfung: «Archivierungszeit nicht nachgewiesen» / «Zeitnachweis» | Zeitstempel oder Siegel kamen mehr als 7 Tage nach der Erfassung (meist: länger offline). Siehe [Zeitnachweis](#zeitnachweis-archivierungszeit-nicht-nachgewiesen): mit Internet starten, Notiz schreiben. |
| Statuszeile orange «Letzte Prüfung: … keine Fehler, … Warnung(en)» | Die Prüfung hat keine Fehler, aber Warnungen gefunden: Archiv › Archiv prüfen öffnen und die Warnungen ansehen. |
| Prüfung: «PC-Uhr lief rückwärts» / «PC-Uhr wich … ab» | Die Uhr des PCs war falsch (oder wurde verstellt). Windows-Zeitsynchronisierung einschalten (Einstellungen › Zeit und Sprache › Datum und Uhrzeit › «Uhrzeit automatisch festlegen»), Ursache mit einer Notiz festhalten. Massgebend ist die Zeit der Zeitstempel; die Warnung bleibt in späteren Berichten sichtbar. |
| `backup-vergleich`: «auf kDrive gelöscht» | Siehe [Was die Anzeigen bedeuten](#was-die-anzeigen-bedeuten). |
| «Unerwarteter Fehler» | Programmfehler. Das Archiv ist dadurch nicht beschädigt. Details stehen in `%APPDATA%\Belegarchiv\belegarchiv-gui.log`. |

## Tastenkürzel

| Taste | Funktion |
|---|---|
| `Ctrl+O` | Beleg erfassen (Datei wählen) |
| `Ctrl+F` | in die Suche springen |
| `Enter` | in der Liste: Beleg öffnen; im Erfassen-Fenster: archivieren |
| `Esc` | Dialog schliessen |
| `Bild auf` / `Bild ab` | in der Vorschau blättern |
| `F1` | dieses Handbuch |
| `Ctrl+Q` | Programm beenden |

## Gut zu wissen

* Das Archiv ist ein normaler Ordner. Bitte darin **nichts von Hand
  verschieben, umbenennen oder löschen** – das Programm erkennt jede Änderung
  bei der Prüfung als Fehler.
* Datensicherung: das Backup auf kDrive (siehe oben) ist die Kopie ausser
  Haus. Eine zusätzliche Sicherung des PCs (z.B. auf eine externe Festplatte)
  schadet nicht.
* Prüfberichte (`pruefberichte\`) und Re-Siegel (`log\reseals\`) gehören
  zum Archiv; bitte nicht löschen.
* Für Fachleute gibt es zusätzlich die Kommandozeile `belegarchiv-cli.exe`
  im Programmordner (z.B. `belegarchiv-cli.exe list`; Hilfe mit `--help`).
