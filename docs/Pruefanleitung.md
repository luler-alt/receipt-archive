# Prüfanleitung – unabhängige Prüfung des Belegarchivs

Erste Fassung (Version 0.2.0), ergänzt in 0.3.0 (Hinweis zu `abgeleitet/`), 0.5.0 (Kopie auf kDrive, §6), 0.6.0 (kDrive-API, Dateiversionen, §6), 0.7.0 (Prüfberichte, Re-Siegel, **Prüfpaket mit Prüfskript `pruefen.ps1`, §7**) 1.0.0 (Notizen im Protokoll, Prüfung der PC-Uhr, gelöschte Dateien in der kDrive-Kopie, §3.1, §5, §6) und 1.1.0 (**Zeitnachweis**, Prüfung der Zeitstempel ohne OpenSSL mit .NET, Ergebnis «NICHT VOLLSTÄNDIG GEPRÜFT», SHA-256 der Prüfskripte, kDrive kein unabhängiger Zeuge; §3.4, §6, §7) sowie 1.1.1 (Frist des Zeitnachweises fest begrenzt, Vergleich mit früheren Prüfberichten, kDrive-Vergleich der Siegel, Exit-Code 4 bei Warnungen; §3.3, §3.4, §6, §7). Das Verfahren als Ganzes beschreibt die Verfahrensdokumentation des Unternehmens (Vorlage: `docs\Verfahrensdokumentation.md` im Programm).

**Kurzfassung für ein Prüfpaket:** ZIP entpacken, den SHA-256 von
`pruefen.ps1` mit dem Wert in §7.5 bzw. in der unterschriebenen
Verfahrensdokumentation (Anhang F) vergleichen, dann im entpackten Ordner
`powershell -NoProfile -ExecutionPolicy Bypass -File .\pruefen.ps1` ausführen
(§7). Das Skript braucht keine Installation und prüft alles, was in §2–§3
von Hand beschrieben ist, einschliesslich der Signaturen aller Zeitstempel
(mit OpenSSL oder, ohne OpenSSL, mit den .NET-Bordmitteln von Windows) und
des **Zeitnachweises** (§3.4): die Zeile `ZEITNACHWEIS` über dem Ergebnis
sagt, seit wann der Zeitpunkt der Speicherung lückenlos belegt ist.
Diese Anleitung richtet sich an Revisorinnen,
Treuhänder und Steuerbehörden. Sie zeigt, wie die Unverändertheit eines Belegs
und der Zeitpunkt seiner Archivierung **ohne das Programm Belegarchiv** geprüft
werden können – nur mit OpenSSL, einem Texteditor und (für OpenTimestamps)
einem Webbrowser. Grundlage: Geschäftsbücherverordnung (GeBüV, SR 221.431),
insbesondere Art. 8 (Protokollierung) und Art. 9 (bei veränderbaren
Informationsträgern muss der Zeitpunkt der Speicherung unverfälschbar
nachweisbar sein).

Alle Befehle wurden am 6.12.2026 mit OpenSSL 4.1.0 (aus Git for Windows:
`...\Git\usr\bin\openssl.exe` und `...\Git\ucrt64\bin\openssl.exe`) in
PowerShell an einem echten Archiv getestet. Mit OpenSSL ab Version 1.1.1
funktionieren sie gleich. Alle Pfade sind relativ zum Archiv-Ordner; vorher
also `cd <Archiv-Ordner>` ausführen. Beispiel-Beleg: `2026-12-001`.

## 1. Was im Archiv liegt

```
archiv/2026/12/2026-12-001/
    2026-12-001.jpeg                 Original (bitgenau, schreibgeschützt)
    manifest.json                    Angaben zum Beleg inkl. SHA-256/SHA-512 des Originals
    manifest.json.digicert.tsr       Zeitstempel (RFC 3161) von DigiCert über manifest.json
    manifest.json.sectigo.tsr        Zeitstempel (RFC 3161) von Sectigo über manifest.json
    manifest.json.ots                OpenTimestamps-Nachweis (Bitcoin) über manifest.json
log/2026-12.jsonl                    hashverkettetes Protokoll (eine Zeile je Ereignis)
log/seals/2026-12-06_seq5.json       Protokoll-Siegel (Stand des Protokolls bei seq 5)
log/seals/2026-12-06_seq5.json.<tsa>.tsr   Zeitstempel über das Siegel
tsa-certs/<tsa>/root.pem             Stammzertifikat (Vertrauensanker) der Zeitstempelstelle
tsa-certs/<tsa>/chain.pem            Zwischenzertifikate der Zeitstempelstelle
log/reseals/2027-01-02_reseal.json   Re-Siegel: Liste aller Beweisdateien mit SHA-256 (jährlich)
log/reseals/2027-01-02_reseal.json.<tsa>.tsr   Zeitstempel über das Re-Siegel
pruefberichte/2026/…_pruefbericht.txt / .json  Prüfberichte der regelmässigen Prüfung (GeBüV Art. 10)
abgeleitet/ocr/2026/12/2026-12-001.txt   erkannter Text (Texterkennung) – KEIN Beweismittel
index.sqlite                         Suchindex – KEIN Beweismittel
```

`abgeleitet/` und `index.sqlite` enthalten nur aus den Originalen berechnete
Hilfsdaten für die Suche (erkannter Text, Suchindex). Sie gehören nicht zu den
Geschäftsunterlagen, werden für die Prüfung nicht gebraucht und können vom
Programm jederzeit neu erzeugt werden. Massgeblich ist immer das Original.
Welcher Text wann erkannt wurde, steht trotzdem im Protokoll (Ereignis
`ocr_completed` mit SHA-256 des Textes).

Beweiskette in Kurzform: Das **Original** hat einen SHA-256-Wert. Dieser steht
im **Manifest**. Über die exakten Bytes des Manifests haben zwei unabhängige
**Zeitstempelstellen (TSA)** einen signierten Zeitstempel ausgestellt. Wer das
Original oder das Manifest nachträglich ändert, macht die Zeitstempel ungültig.
Das **Protokoll** hält jede spätere Änderung (z.B. Korrekturen) fest; seine
Vollständigkeit sichern täglich zeitgestempelte **Siegel**.

## 2. Beleg prüfen (nur OpenSSL)

```powershell
$openssl = "C:\Program Files\Git\usr\bin\openssl.exe"   # Pfad zur eigenen OpenSSL-Installation anpassen
$B = "archiv/2026/12/2026-12-001"
```

### 2.1 Original gegen Manifest

```powershell
& $openssl dgst -sha256 "$B/2026-12-001.jpeg"
& $openssl dgst -sha512 "$B/2026-12-001.jpeg"
```

Die ausgegebenen Werte müssen mit `"sha256"` bzw. `"sha512"` in
`manifest.json` übereinstimmen (Datei mit einem Texteditor öffnen; sie
besteht aus einer einzigen Zeile JSON).

### 2.2 Zeitstempel über das Manifest

Für jede vorhandene Datei `manifest.json.<tsa>.tsr` (`digicert`, `sectigo`,
ggf. `freetsa`):

```powershell
& $openssl ts -verify -data "$B/manifest.json" -in "$B/manifest.json.digicert.tsr" -CAfile "tsa-certs/digicert/root.pem" -untrusted "tsa-certs/digicert/chain.pem"
& $openssl ts -verify -data "$B/manifest.json" -in "$B/manifest.json.sectigo.tsr" -CAfile "tsa-certs/sectigo/root.pem" -untrusted "tsa-certs/sectigo/chain.pem"
```

Erwartete Ausgabe: `Verification: OK`. (Die Zeile „Using configuration from …“
ist ein Hinweis von OpenSSL, kein Fehler.) Die Zeitstempel enthalten ihre
Zertifikatskette selbst; `-untrusted ...chain.pem` ist eine Absicherung und kann
weggelassen werden. OpenSSL prüft dabei: die Signatur der TSA, die
Zertifikatskette bis zum angegebenen Stammzertifikat, den Verwendungszweck
„Time Stamping“ des TSA-Zertifikats und dass der Zeitstempel genau den
SHA-256-Wert von `manifest.json` bestätigt.

Gegenprobe (muss scheitern): eine Kopie des Manifests mit geändertem Betrag
prüfen – Ausgabe `Verification: FAILED` mit „message imprint mismatch“.

### 2.3 Inhalt eines Zeitstempels anzeigen

```powershell
& $openssl ts -reply -in "$B/manifest.json.digicert.tsr" -text
& $openssl dgst -sha256 "$B/manifest.json"
```

Wichtig sind `Status: Granted.`, `Hash Algorithm: sha256`, `Message data`
(muss dem SHA-256 von `manifest.json` entsprechen) und `Time stamp:` – das ist
der von der TSA bestätigte Zeitpunkt (UTC). Er liegt typischerweise wenige
Sekunden neben `archived_at_utc` im Manifest; kleine Abweichungen in beide
Richtungen stammen von der PC-Uhr. Grössere Abweichungen (über 5 Minuten)
protokolliert das Programm als `clock_skew_detected`.

### 2.4 Vertrauensanker prüfen

Die Prüfung ist nur so gut wie das Stammzertifikat in `-CAfile`. Es muss
unabhängig vom Archiv bestätigt werden:

```powershell
& $openssl x509 -in "tsa-certs/digicert/root.pem" -noout -subject -fingerprint -sha256
```

| TSA | Stammzertifikat | SHA-256-Fingerabdruck |
|---|---|---|
| digicert | DigiCert Trusted Root G4 | `55:2F:7B:DC:F1:A7:AF:9E:6C:E6:72:01:7F:4F:12:AB:F7:72:40:C7:8E:76:1A:C2:03:D1:D9:D2:0A:C8:99:88` |
| sectigo | USERTrust RSA Certification Authority | `E7:93:C9:B0:2F:D8:AA:13:E2:1C:31:22:8A:CC:B0:81:19:64:3B:74:9C:89:89:64:B1:74:6D:46:C3:D4:CB:D2` |
| freetsa | www.freetsa.org Root CA | `A6:37:9E:7C:EC:C0:5F:AA:3C:BF:07:60:13:D7:45:E3:27:BB:BA:A3:8C:0B:9A:F2:24:69:D4:70:1D:18:AA:BC` |

Unabhängige Quellen: DigiCert und USERTrust sind im Windows-Zertifikatspeicher
(`certlm.msc` → Vertrauenswürdige Stammzertifizierungsstellen) und im
Mozilla/Firefox-Zertifikatspeicher enthalten; DigiCert und Sectigo
veröffentlichen ihre Stammzertifikate zudem auf ihren Webseiten. Das FreeTSA-Stammzertifikat
ist unter https://freetsa.org/files/cacert.pem abrufbar.

### 2.5 Nach Ablauf der TSA-Zertifikate

OpenSSL prüft die Gültigkeit der Zertifikate standardmässig zum *heutigen*
Datum. Die Signaturzertifikate der TSAs laufen 2037/2038 ab; danach meldet
OpenSSL „certificate has expired“, obwohl der Zeitstempel weiterhin gültig ist.
Dann wird zum Zeitpunkt des Zeitstempels geprüft:

```powershell
# Zeitpunkt aus 2.3 ("Time stamp") als Unix-Zeit, z.B. 6.12.2026 17:10:25 UTC:
[DateTimeOffset]::Parse("2026-12-06T17:10:25Z").ToUnixTimeSeconds()   # -> 1796577025
& $openssl ts -verify -data "$B/manifest.json" -in "$B/manifest.json.digicert.tsr" -CAfile "tsa-certs/digicert/root.pem" -untrusted "tsa-certs/digicert/chain.pem" -attime 1796577025
```

## 3. Protokoll und Siegel prüfen

### 3.1 Beleg im Protokoll

`log/JJJJ-MM.jsonl` enthält je Zeile ein Ereignis (JSON). Zur Archivierung
gehört ein Eintrag `"event":"beleg_archived"` mit `"id":"2026-12-001"` und
`"manifest_sha256"` – dieser Wert muss dem SHA-256 von `manifest.json` (2.3)
entsprechen. Die Einträge `"event":"timestamp_obtained"` nennen je TSA den
Zeitpunkt (`gen_time`) und den SHA-256 der `.tsr`-Datei (`tsr_sha256`, prüfbar
mit `openssl dgst -sha256 <datei>.tsr`). Spätere Korrekturen stehen als
`"event":"metadata_corrected"` mit altem und neuem Wert und Begründung im
Protokoll; Manifest und Original bleiben dabei unverändert. Bei Scans und
Fotos von Papierbelegen hält `"event":"paper_scan_confirmed"` fest, dass beim
Erfassen bestätigt wurde, dass Scan bzw. Foto vollständig und lesbar ist.
`"event":"note_added"` ist eine Notiz der Inhaberin bzw. des Inhabers (z.B.
zu einem Störfall oder zu vernichteten Papierbelegen); `"event":"clock_skew_detected"`
hält fest, dass die PC-Uhr beim Einholen eines Zeitstempels um mehr als
5 Minuten von der Zeitstempelstelle abwich.

```powershell
Select-String -Path log/*.jsonl -SimpleMatch -Pattern '"id":"2026-12-001"'
```

### 3.2 Hashkette (Konzept)

Jede Zeile hat die Felder `seq`, `ts_utc`, `event`, `data`, `app_version`,
`prev_hash`, `entry_hash`:

* `seq` zählt lückenlos ab 1 (über alle Monatsdateien, in Namensreihenfolge);
* `entry_hash` = SHA-256 über die Zeile **ohne** das Feld `entry_hash`, in
  kanonischer Form (Schlüssel alphabetisch sortiert, keine Leerzeichen, UTF-8);
* `prev_hash` = `entry_hash` der vorherigen Zeile (beim ersten Eintrag 64 Nullen).

Eine Änderung, Löschung, Einfügung oder Vertauschung einer Zeile bricht damit
die Kette. Unabhängige Nachrechnung mit Python (ohne Belegarchiv), Ordner des
Archivs als Argument:

```python
import glob, hashlib, json, sys

prev, seq = "0" * 64, 0
for name in sorted(glob.glob(sys.argv[1] + "/log/[0-9][0-9][0-9][0-9]-[0-9][0-9].jsonl")):
    for line in open(name, "rb").read().split(b"\n")[:-1]:
        e = json.loads(line)
        body = {k: v for k, v in e.items() if k != "entry_hash"}
        h = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False,
                                      separators=(",", ":")).encode("utf-8")).hexdigest()
        seq += 1
        assert e["seq"] == seq, f"Sequenzbruch bei {seq}"
        assert e["prev_hash"] == prev, f"Kette unterbrochen bei seq {seq}"
        assert e["entry_hash"] == h, f"Eintrag seq {seq} verändert"
        prev = h
print(f"OK: {seq} Einträge, letzter entry_hash {prev}")
```

Im Programm selbst: `python -m belegarchiv verify-log`.

### 3.3 Siegel: Schutz gegen gekürzte Protokolle

Eine Hashkette allein zeigt nicht, ob die *neuesten* Zeilen gelöscht wurden.
Deshalb wird das Protokoll täglich (sofern sich etwas geändert hat) versiegelt.
Ein Siegel ist eine kleine Datei, z.B. `log/seals/2026-12-06_seq5.json`:

```json
{"archive_uuid":"…","created_at_utc":"2026-12-06T17:27:20.051Z","entry_hash":"370d6e44…","schema":"belegarchiv.seal/1","seq":5}
```

Prüfung:

1. Zeitstempel des Siegels prüfen (wie 2.2):
   ```powershell
   & $openssl ts -verify -data log/seals/2026-12-06_seq5.json -in log/seals/2026-12-06_seq5.json.digicert.tsr -CAfile tsa-certs/digicert/root.pem -untrusted tsa-certs/digicert/chain.pem
   ```
2. Im Protokoll muss es die Zeile mit derselben `seq` und demselben
   `entry_hash` geben:
   ```powershell
   Select-String -Path log/*.jsonl -SimpleMatch -Pattern '"seq":5,"ts_utc"'
   ```
   Fehlt die Zeile oder hat sie einen anderen `entry_hash`, wurde das
   Protokoll nach dem bestätigten Zeitpunkt gekürzt oder umgeschrieben.
3. Das neueste Siegel zeigt, bis zu welchem Eintrag das Protokoll zu welchem
   Zeitpunkt nachweislich bestand. Einträge *nach* dem neuesten Siegel sind
   durch Siegel noch nicht geschützt (wohl aber durch die Hashkette gegen
   Veränderung). Ein Abgleich mit der Kopie der Siegel-Dateien auf dem kDrive
   (§6) zeigt zudem, ob Siegel gelöscht wurden.

**Grenze: der jüngste Teil des Protokolls.** Wer Zugriff auf den PC hat,
kann die neuesten Siegel *samt* ihren Einträgen `log_sealed` löschen, das
Protokoll ab dort neu schreiben und neu versiegeln. Die neuen Siegel haben
gültige Zeitstempel (mit dem Datum der Änderung); liegen alle neu
geschriebenen Einträge innerhalb der Frist des Zeitnachweises (7 Tage,
§3.4), fällt das im Archiv selbst nicht auf. Ältere Einträge lassen sich so
nicht unbemerkt neu schreiben (Warnung «Zeitnachweis»). Aufgedeckt wird eine
solche Änderung durch:

* die **Kopie auf dem kDrive** (§6), sofern sie den früheren Stand enthält:
  ein Siegel, das dort liegt und auf dem PC fehlt, oder eine
  Protokoll-Monatsdatei, deren gesicherte Fassung nicht der Anfang der
  lokalen Datei ist, meldet die Prüfung mit kDrive-Vergleich (ab 1.1.1) als
  Fehler;
* einen **früher erstellten Prüfbericht oder ein früheres Prüfpaket**, das
  ausserhalb des Archivs aufbewahrt wurde: Der Prüfbericht nennt in der
  Zeile «Protokoll» den damaligen neuesten Eintrag (`seq` und `entry_hash`;
  in der `.json`-Datei unter `log_head`), das Prüfpaket in `paket.json` und
  `LIESMICH.txt` («Protokollstand»). Im aktuellen Protokoll muss dieser
  Eintrag mit genau diesem `entry_hash` vorkommen (Suche wie in Schritt 2,
  `entry_hash` vergleichen). Fehlt er oder lautet er anders, wurde das
  Protokoll nach diesem Bericht gekürzt oder neu geschrieben. Bleibt ein
  solcher Prüfbericht im Archiv liegen, meldet das Programm ab 1.1.1 einen
  Fehler («… wurde nach diesem Prüfbericht umgeschrieben» bzw. «… gekürzt»).

### 3.4 Zeitnachweis: seit wann ist der Zeitpunkt der Speicherung belegt?

Alle Zeiten im Archiv – die Archivierungszeit im Manifest (`archived_at_utc`)
und die Zeit jedes Protokolleintrags (`ts_utc`) – stammen von der **PC-Uhr**
des Unternehmens; sie kann zurückgestellt werden. Fälschungssicher ist nur
die Zeit der Zeitstempelstelle (**genTime**, §2.3). Ein Zeitstempel beweist,
dass die gestempelten Daten zu diesem Zeitpunkt existierten.

Darum gilt (Programm ab 1.1 und Prüfskripte): jeder Beleg und jeder
Protokolleintrag muss innert **7 Tagen** nach seiner (PC-)Zeit durch einen
Zeitstempel bestätigt sein.

Die Frist ist im Programm einstellbar (`timestamps.proof_grace_days` in
`config.json`). Weil Änderungen an `config.json` nicht protokolliert
werden, gilt ab Version 1.1.1: wirksam sind nur 1 bis 30 Tage (ein
ungültiger Wert gilt als 7), und jede Abweichung von 7 Tagen ist im
Prüfbericht eine **Warnung** «Frist des Zeitnachweises in config.json
geändert» mit dem eingestellten und dem verwendeten Wert (oben im Bericht
zusätzlich die Zeile «Frist»). Die Prüfskripte verwenden immer 7 Tage
(anders nur mit `-FristTage` bzw. `--frist-tage`) und melden eine
abweichende Einstellung als Hinweis (Angabe in `paket.json`,
`time_proof_grace`; `config.json` selbst liegt nicht im Paket).

* **Beleg:** genTime des frühesten gültigen Zeitstempels über das Manifest
  minus `archived_at_utc`. Mehr als 7 Tage: **Warnung «Archivierungszeit
  nicht nachgewiesen»**; mehr als 1 Tag: Hinweis (z.B. offline erfasst).
* **Protokolleintrag mit Nummer n:** bestätigt durch das früheste von
  (a) einem gültigen **Siegel** mit `seq` ≥ n (`log/seals/…json` nennt `seq`
  und `entry_hash` eines Eintrags; der Hash schliesst über die Hashkette
  alle früheren Einträge ein), (b) einem gültigen **Re-Siegel**, dessen
  `log_head` ≥ n ist, (c) einem gültigen **Beleg-Zeitstempel**, dessen
  Manifest unter `log_head_at_ingest` einen Protokollstand ≥ n nennt (das
  Manifest enthält dessen `entry_hash`, der zur Hashkette passen muss).
  Liegt dieser Zeitpunkt mehr als 7 Tage nach `ts_utc`, ist der Eintrag nicht
  rechtzeitig nachgewiesen; zusammenhängende Einträge werden als ein
  Abschnitt gemeldet (**Warnung «Zeitnachweis»** mit Nummern, behaupteten
  Zeiten und dem Zeitpunkt, ab dem sie belegt sind). Einträge nach dem
  neuesten Siegel gelten bis 7 Tage nach ihrer Zeit als «noch nicht
  versiegelt» (Bezugszeit beim Prüfpaket: seine Erstellung laut
  `paket.json`), danach als nicht nachgewiesen. Die Einträge, die das
  Versiegeln selbst schreibt (`log_sealed`, fehlgeschlagene Siegel-Anfragen),
  und die Quittungen des Backups (`backup_confirmed`, `backup_files_confirmed`,
  `backup_failed`) brauchen keine eigene Bestätigung: sie enthalten keine
  Angaben zu Belegen.
* **Zusammenfassung:** «Protokoll lückenlos zeitlich nachgewiesen **seit
  Beginn** (…)» – alles ist rechtzeitig bestätigt – oder «… **erst seit**
  [Datum]» – davor gibt es Abschnitte ohne rechtzeitige Bestätigung.

**Wie lesen?** Eine solche Warnung ist kein Beweis einer Fälschung: sie
entsteht auch, wenn das Programm länger als 7 Tage ohne Internet benutzt
wurde (dann hat das Unternehmen das mit einer Notiz im Protokoll erklärt,
Ereignis `note_added`). Sie ist aber genau das Bild eines **nachträglich neu
aufgebauten Archivs** (PC-Uhr zurückgestellt, Belege neu erfasst, danach
frische Zeitstempel): dann liegt der Nachweis für alle älteren Einträge erst
beim Datum des Neuaufbaus. Für Zeiträume ohne lückenlosen Nachweis sind die
Belege mit der Buchhaltung und mit **früher übergebenen Prüfpaketen und
Prüfberichten** zu vergleichen (andere Prüfsummen, Nummern oder
Protokollstände zeigen einen Neuaufbau). Ein Archiv, das mit ehrlichen,
aktuellen Daten neu aufgebaut wurde, zeigt nur «spät archiviert» – auch
dagegen hilft nur dieser Vergleich.

## 4. OpenTimestamps (Bitcoin)

`manifest.json.ots` ist ein zusätzlicher, von jeder Firma unabhängiger
Nachweis: Der SHA-256 von `manifest.json` ist (über einen Merkle-Baum) in
einer Bitcoin-Transaktion verankert. Die Datei ist im Standardformat von
OpenTimestamps.

* **Webbrowser:** https://opentimestamps.org öffnen, „Stamp & Verify“, zuerst
  `manifest.json.ots` und dann `manifest.json` hineinziehen. Bei Erfolg zeigt
  die Seite die Bitcoin-Blocknummer und das bestätigte Datum an.
* **Kommandozeile** (falls vorhanden): `ots verify manifest.json.ots` aus dem
  Paket `opentimestamps-client`; die vollständige Prüfung benötigt Zugriff auf
  Bitcoin-Blockdaten (eigener Bitcoin-Knoten).
* Direkt nach der Archivierung ist der Nachweis noch „ausstehend“ (pending):
  Die Verankerung in Bitcoin dauert einige Stunden. Das Programm holt die
  Bestätigung mit `python -m belegarchiv stamp-pending` ab und protokolliert
  sie als `ots_upgraded` mit der Blocknummer.

## 5. Prüfung mit dem Programm (Kurzfassung)

```powershell
python -m belegarchiv zeitstempel 2026-12-001     # Zeitstempel eines Belegs, inkl. OpenSSL-Befehl
python -m belegarchiv verify-timestamps           # alle Zeitstempel offline neu prüfen
python -m belegarchiv verify-log                  # Hashkette, Manifeste, Siegel
python -m belegarchiv pruefen                     # vollständige Prüfung (Originale neu gehasht, Lesbarkeit,
                                                  # Re-Siegel …) mit gespeichertem Prüfbericht
```

Das Programm prüft das Archiv zudem **alle 30 Tage automatisch** vollständig
(einmal jährlich mit Vergleich der kDrive-Kopie) und legt jeden Prüfbericht
schreibgeschützt unter `pruefberichte/JJJJ/` ab; die SHA-256-Werte der
Berichte stehen im Protokoll (Ereignis `archive_verified`). Die Berichte
belegen damit die regelmässige Prüfung nach GeBüV Art. 10.

Seit Version 1.0 prüft `pruefen` auch die **PC-Uhr**: Protokolleinträge,
deren Zeit deutlich vor einem früheren Eintrag liegt (Uhr zurückgestellt,
z.B. um einen Beleg in einen früheren Monat zu datieren), und protokollierte
Abweichungen zu den Zeitstempelstellen erscheinen als Warnung; bei jedem
Beleg wird gemeldet, wenn der Zeitstempel erst lange nach der Archivierung
eingeholt wurde (dann ist der Zeitpunkt der Speicherung ab dem Zeitstempel
nachgewiesen). Massgebend ist immer die Zeit im Zeitstempel (§2.3).

Status je Beleg: **vollständig** (grün, Zeitstempel von 2 unabhängigen TSAs),
**teilweise** (gelb, 1 TSA), **ausstehend** (rot, noch keiner – z.B. weil der PC
offline war; wird automatisch nachgeholt). Der OpenTimestamps-Nachweis ist
zusätzlich und für den Status nicht erforderlich.

```powershell
python -m belegarchiv backup-status               # Stand der Kopie auf kDrive (ohne Netzwerk)
python -m belegarchiv backup-vergleich --hashes   # Archiv mit der kDrive-Kopie vergleichen (liest nur)
```

## 6. Die Kopie auf kDrive (Sicherung, kein unabhängiger Zeuge)

Seit Version 0.5.0 lädt das Programm das Archiv zusätzlich auf ein Infomaniak
kDrive hoch, seit 0.6.0 über die kDrive-Schnittstelle (API) von Infomaniak.
**Wo liegt die Kopie?** Im eingerichteten Bereich des kDrive (normalerweise
«Privat», in der kDrive-Weboberfläche oben links; in englischer Oberfläche
«Private») im eingerichteten **Zielordner**, z.B.
`Firma/Belegarchiv-Backup` (Vorgabe `Belegarchiv-Backup`). kDrive-ID, Bereich und Zielordner
stehen in `config.json` unter `settings.backup` (`drive_id`, `space`,
`folder`) und im Protokoll beim Ereignis `backup_configured`;
`python -m belegarchiv backup-status` zeigt das Ziel ebenfalls an. Die
Kopie hat **dieselbe Ordnerstruktur** wie das Archiv (§1) und enthält alles,
was für die Prüfung nach §2–§4 nötig ist: Originale, Manifeste, Zeitstempel
(`*.tsr`), OpenTimestamps-Nachweise, das Protokoll (`log/*.jsonl`), die
Siegel (`log/seals/`) und die Zertifikate (`tsa-certs/`), dazu `config.json`.
Nicht kopiert werden `index.sqlite` und `abgeleitet/` (keine Beweismittel,
siehe §1).

Regeln (vom Programm durchgesetzt und protokolliert):

* Es wird **nur hochgeladen**. Das Programm löscht und verschiebt auf dem
  kDrive nie etwas; der kDrive-Teil des Programms kennt diese Befehle gar
  nicht (er kann nur auflisten, Ordner anlegen, hochladen, eine neue Version
  hochladen und herunterladen).
* Originale, Manifeste, Zeitstempel und Siegel werden **einmal** hochgeladen.
  Liegt dort schon eine abweichende Datei, wird sie nicht überschrieben,
  sondern als Konflikt protokolliert (`backup_conflict` mit beiden
  SHA-256-Werten).
* Protokoll-Monatsdateien und Zertifikatsdateien wachsen nur: die Kopie
  erhält nur dann eine **neue Version**, wenn ihr bisheriger Inhalt
  **byte-genau der Anfang** der lokalen Datei ist. Ein lokal gekürztes oder
  umgeschriebenes Protokoll kann die Kopie daher nicht überschreiben
  (Konflikt).
* Ein OpenTimestamps-Nachweis erhält genau einmal eine neue Version: wenn er
  von «ausstehend» auf «in Bitcoin verankert» aktualisiert wurde – und nur,
  wenn die neue Datei alle Bestätigungen der alten enthält und beide
  Fassungen im Protokoll stehen. Einzige Ausnahme ohne diese Bedingung:
  `config.json` (Einstellungen, kein Beweismittel) wird bei einer Änderung
  als neue Version ersetzt. Kurz: Belege (Original, Manifest, Zeitstempel)
  werden nie überschrieben; wachsende Dateien erhalten eine neue Version nur,
  wenn die neue Fassung die alte nachweislich enthält, und kDrive behält die
  vorherige Version.
* **Neueste Fassung = die Datei unter ihrem normalen Namen.** Es gibt keine
  zusätzlichen Kopien mit Datum oder Nummer im Namen: jede Datei liegt auf
  dem kDrive genau einmal, unter demselben Pfad wie im Archiv, in ihrer
  neuesten Fassung. Frühere Fassungen der wachsenden Dateien hält kDrive in
  der **Versionsgeschichte** der Datei (in der kDrive-Weboberfläche bei der
  Datei unter «Versionen», Infomaniak-Hilfe 2384; Aufbewahrung je nach
  Angebot, z.B. kSuite Standard 100 Versionen während 120 Tagen, einzelne
  Versionen können unbegrenzt behalten werden). Für die Prüfung werden die früheren Fassungen nicht
  gebraucht, denn die neueste enthält sie vollständig; ihre SHA-256-Werte
  stehen im Protokoll (`replaced_sha256`).
* Jede Datei gilt erst als gesichert, nachdem sie hochgeladen **und wieder
  heruntergeladen** wurde und der SHA-256 übereinstimmt. Das Protokoll hält
  das je Beleg fest (`backup_confirmed` mit Pfad und SHA-256 jeder Datei;
  `backup_files_confirmed` für Protokoll, Siegel, Zertifikate).

**Sicherung, kein unabhängiger Zeuge.** Die Kopie liegt im kDrive-Konto
des Unternehmens. Wer dieses Konto bedient, kann dort über die
Weboberfläche von kDrive Dateien löschen, ersetzen oder frühere Versionen
wiederherstellen – unabhängig vom Programm. Die Kopie zeigt deshalb
Veränderungen **am PC** (z.B. ein lokal gekürztes Protokoll, Schadsoftware,
Datenträgerfehler), aber nicht eine Veränderung, die an beiden Orten
vorgenommen wurde. Unabhängige Zeugen sind nur die Zeitstempel (genTime,
§3.4), OpenTimestamps und an Dritte übergebene Prüfpakete und Prüfberichte.

**Prüfen mit der kDrive-Kopie** (ohne den PC des Unternehmens):

1. Den Zielordner vom kDrive herunterladen (Weboberfläche von kDrive: den
   Bereich und den Zielordner öffnen, Ordner auswählen › Herunterladen, ergibt
   eine ZIP-Datei), entpacken und in PowerShell in den Ordner wechseln. Der
   Unterordner `_verbindungstest/` (falls vorhanden) enthält nur kleine
   Testdateien der Funktion «Verbindung testen» und gehört nicht zum Archiv.
2. Belege, Zeitstempel, Protokoll, Siegel und OpenTimestamps genau wie in
   §2–§4 prüfen. Die Kopie braucht dafür weder das Programm noch den PC.
3. **Abgleich mit dem Archiv auf dem PC**: Die SHA-256-Werte der Dateien
   müssen übereinstimmen (z.B. `& $openssl dgst -sha256 <Datei>` auf beiden
   Seiten, oder `python -m belegarchiv backup-vergleich --hashes`). Die
   neueste Protokoll-Monatsdatei darf auf dem kDrive **kürzer** sein (sie wird
   bei der nächsten Sicherung ergänzt), muss aber Zeile für Zeile mit dem
   Anfang der lokalen Datei übereinstimmen. `backup-vergleich` meldet eine
   Datei, die laut Protokoll schon bestätigt war und auf dem kDrive fehlt,
   als «auf kDrive gelöscht» (Exit-Code 3, wie «abweichend»). Fehlt auf dem PC ein Siegel, eine
   Protokollzeile oder ein Beleg, der auf dem kDrive liegt, wurde das Archiv
   auf dem PC nachträglich verändert. Ab Version 1.1.1 durchsucht der
   Vergleich dafür die Ordner `archiv/`, `log/` (mit `seals/`, `reseals/`)
   und `pruefberichte/` auf dem kDrive vollständig: eine Beweisdatei (Siegel,
   Protokoll-Monatsdatei, Re-Siegel, Prüfbericht, Original, Manifest,
   Zeitstempel), die nur auf dem kDrive liegt, ist ein Fehler (Exit-Code 3;
   in der Prüfung mit kDrive-Vergleich: «Siegel … liegt auf dem kDrive,
   fehlt aber auf dem PC …»), denn das Programm lädt nur Dateien hoch, die
   das Protokoll auf dem PC nennt. Andere Dateien nur auf dem kDrive sind
   eine Warnung.
4. Die Siegel-Zeitstempel (§3.3) beweisen dabei, dass das Protokoll zum
   Siegelzeitpunkt bis zu dem genannten Eintrag bestand – auch wenn jemand auf
   dem PC Protokoll **und** Siegel gelöscht hätte.

Grenzen: Die Kopie wird nach dem Hochladen nicht bei jeder Sicherung erneut
heruntergeladen. Veränderungen direkt auf dem kDrive – auch über den mit der
kDrive-App synchronisierten Ordner auf einem PC – zeigt erst
`backup-vergleich --hashes` (empfohlen: einmal jährlich und vor einer
Revision); «Archiv prüfen» prüft nur das Archiv auf dem PC. kDrive bewahrt
zusätzlich eigene Dateiversionen und einen Papierkorb auf.

## 7. Prüfpaket und Prüfskript `pruefen.ps1`

Für eine Steuerprüfung oder den Treuhänder erstellt das Programm ein
**Prüfpaket** (Menü *Archiv › Prüfpaket erstellen…* bzw. `pruefpaket --jahr
2026 --ziel E:\`): eine ZIP-Datei mit den Belegen eines Geschäftsjahres oder
Zeitraums und allem, was für die Prüfung nötig ist. Neben der ZIP-Datei liegt
`<name>.zip.sha256` mit ihrer Prüfsumme (prüfen mit
`Get-FileHash <name>.zip -Algorithm SHA256`).

### 7.1 Inhalt

```
LIESMICH.txt             Kurzanleitung
INHALT.csv               Liste der Belege (Excel: Semikolon, UTF-8 mit BOM): Nummer, Belegdatum,
                         Lieferant, Betrag, Währung, MWST, Kategorie, Buchungsreferenz, Notiz, Quelle,
                         archiviert am, SHA-256, Zeitstempel-Status, Korrekturen, Aufbewahrungspflicht bis
pruefen.ps1, pruefen.py  Prüfskripte (Windows PowerShell 5.1+ bzw. Python 3.8+ ohne Zusatzpakete)
Pruefanleitung.md/.html  diese Anleitung
PRUEFSUMMEN.sha256       SHA-256 jeder Datei des Pakets ("<hash> *<pfad>")
paket.json               Auswahl, Belegnummern, Protokollstand, Erstellungszeit; ab 1.1.1 die im Programm
                         eingestellte Frist des Zeitnachweises (time_proof_grace: configured, effective, default)
archiv/JJJJ/MM/<Nummer>/ die ausgewählten Belege (Original, manifest.json, *.tsr, *.ots)
log/JJJJ-MM.jsonl        das VOLLSTÄNDIGE Protokoll bis zur Erstellung (die Hashkette braucht alle Monate)
log/seals/, log/reseals/ alle Siegel und Re-Siegel mit Zeitstempeln
tsa-certs/               Stammzertifikate und Zertifikate der Zeitstempelstellen
pruefberichte/JJJJ/      der neueste Prüfbericht des Programms
```

Die Angaben in INHALT.csv sind der **aktuelle** Stand. «Korrekturen: ja (n)»
bedeutet: n Korrekturen bzw. Buchungsreferenzen stehen im Protokoll (Ereignisse
`metadata_corrected` / `annotation_set` mit altem und neuem Wert und
Begründung); das Manifest enthält die ursprüngliche Erfassung. Zellen, die mit
`=`, `+`, `-` oder `@` beginnen würden, sind mit `'` versehen (Schutz gegen
Formeln in Excel). Das Protokoll enthält auch die Belege, die nicht im Paket
sind (es kann nicht gekürzt werden, ohne die Kette zu brechen); deren Ordner
fehlen im Paket absichtlich.

### 7.2 Prüfskript ausführen (getestet mit Windows PowerShell 5.1)

ZIP entpacken (Explorer: rechte Maustaste › *Alle extrahieren*), dann im
entpackten Ordner PowerShell öffnen (in der Adresszeile des Explorers
`powershell` eingeben) und:

```powershell
# 1. Echtheit des Skripts: SHA-256 mit §7.5 bzw. der Verfahrensdokumentation (Anhang F) vergleichen
Get-FileHash .\pruefen.ps1
# 2. Prüfen (Zeitstempel mit OpenSSL, falls vorhanden, sonst mit .NET von Windows):
powershell -NoProfile -ExecutionPolicy Bypass -File .\pruefen.ps1
# OpenSSL ausdrücklich angeben:
powershell -NoProfile -ExecutionPolicy Bypass -File .\pruefen.ps1 -OpenSsl "C:\Program Files\Git\usr\bin\openssl.exe"
# einen einzelnen Zeitstempel ohne OpenSSL prüfen:
powershell -NoProfile -ExecutionPolicy Bypass -File .\pruefen.ps1 -Zeitstempel archiv\2026\12\2026-12-001\manifest.json.digicert.tsr -Daten archiv\2026\12\2026-12-001\manifest.json -TsaOrdner tsa-certs\digicert
```

`-ExecutionPolicy Bypass` gilt nur für diesen einen Aufruf (aus dem Internet
geladene Skripte sind sonst gesperrt). Ohne `-OpenSsl` sucht das Skript
OpenSSL in der Umgebungsvariable `OPENSSL` und im `PATH`; findet es keines,
prüft es die Zeitstempel mit .NET (siehe 8. unten). Weitere Parameter:
`-OhneOpenSsl` (nur .NET), `-OhneDotNet` (keine .NET-Prüfung),
`-FristTage 7` (Frist des Zeitnachweises). Alternativ mit Python:
`python pruefen.py` bzw. `python pruefen.py --openssl <pfad>` – `pruefen.py`
prüft die Signaturen **nur mit OpenSSL** (ohne OpenSSL: «NICHT VOLLSTÄNDIG
GEPRÜFT»).

Das Skript verändert nichts und prüft:

1. **Vollständigkeit:** jede Datei aus `PRUEFSUMMEN.sha256` vorhanden und
   unverändert; zusätzliche Dateien werden gemeldet.
2. **Protokoll:** `seq` lückenlos ab 1 über alle Monatsdateien, `prev_hash`,
   und für jede Zeile `entry_hash` = SHA-256 der gespeicherten Zeile ohne das
   Feld `entry_hash` (die Zeilen sind kanonisches JSON, siehe §3.2; das
   Skript rechnet über die gespeicherten Bytes, `pruefen.py` prüft zusätzlich
   die kanonische Form).
3. **Belege:** SHA-256 und SHA-512 des Originals = Manifest; SHA-256 des
   Originals und des Manifests = Protokoll (`beleg_archived`); jede
   Zeitstempel-Datei und der OpenTimestamps-Nachweis = Protokoll; jeder Beleg
   aus `paket.json` ist vorhanden.
4. **Siegel:** jedes protokollierte Siegel vorhanden, sein `seq`/`entry_hash`
   passt zur Hashkette (sonst «Protokoll wurde gekürzt/verändert»).
5. **Re-Siegel:** Datei = Protokoll, Gesamt-Hash der Liste stimmt, jede
   aufgeführte Datei im Paket unverändert (Protokoll und Zertifikate dürfen
   nur gewachsen sein).
6. **Prüfbericht** = Protokoll (`archive_verified`); sein Ergebnis wird angezeigt.
7. **Stammzertifikate** `tsa-certs/<tsa>/root.pem` = bekannte Fingerabdrücke (§2.4).
8. **Zeitstempel** (Belege, Siegel, Re-Siegel) kryptografisch, geprüft zum
   Zeitpunkt des Zeitstempels (damit auch nach Ablauf der Zertifikate, §2.5),
   und genTime im Zeitstempel = Protokoll:
   * **mit OpenSSL** (falls vorhanden): `openssl ts -verify … -attime <genTime>`;
   * **ohne OpenSSL mit .NET** (nur `pruefen.ps1`, Windows-Bordmittel, keine
     Installation): CMS-Signatur (`SignedCms.CheckSignature`), das
     Signer-Zertifikat ist für Zeitstempel bestimmt (Verwendungszweck
     *timeStamping*) und durch das ESS-Attribut an die Signatur gebunden,
     die Zertifikatskette wird **Signatur für Signatur** bis zum
     Stammzertifikat `tsa-certs/<tsa>/root.pem` aufgebaut (bewusst nicht über
     den Zertifikatsspeicher von Windows, dessen Pfadwahl je nach PC bei einem
     anderen, quer-zertifizierten Stammzertifikat endet), jedes Zertifikat
     muss zum Zeitpunkt genTime gültig sein, und der Hash der Daten muss dem
     `messageImprint` entsprechen. Geprüft mit den echten Zeitstempeln von
     DigiCert, Sectigo und FreeTSA sowie mit veränderten Daten, veränderten
     Zeitstempeln und falschen Stammzertifikaten (Testprotokoll).
   * Ist keine der beiden Prüfungen möglich, werden die OpenSSL-Befehle
     angezeigt und das Ergebnis lautet «NICHT VOLLSTÄNDIG GEPRÜFT».
9. **Zeitnachweis** (§3.4): Archivierungszeit jedes Belegs und jeder
   Protokolleintrag gegen genTime; Zeugen sind die Siegel, Re-Siegel und die
   Zeitstempel der Belege **im Paket** (Belege ausserhalb des Pakets fehlen
   als Zeugen – das Programm selbst prüft mit allen Belegen). Ohne
   Signaturprüfung gilt der Zeitnachweis nur unter Vorbehalt.

Am Ende stehen die Zeile **`ZEITNACHWEIS:`** (seit wann das Protokoll
lückenlos durch Zeitstempel bestätigt ist) und das Ergebnis:

| Ergebnis | Bedeutung | Exit-Code |
|---|---|---|
| `ERGEBNIS: BESTANDEN` | keine Fehler, keine Warnungen, alle Signaturen geprüft | 0 |
| `ERGEBNIS: BESTANDEN MIT WARNUNGEN` | keine Fehler, alle Signaturen geprüft, aber Warnungen (z.B. «Archivierungszeit nicht nachgewiesen», «Zeitnachweis»); die Warnungen stehen direkt darunter und sind zu beurteilen (§3.4) | 4 (bis 1.1.0: 0) |
| `ERGEBNIS: NICHT VOLLSTÄNDIG GEPRÜFT – Signaturen der Zeitstempel nicht geprüft` | keine Fehler gefunden, aber die Signaturen der Zeitstempel konnten nicht geprüft werden (weder OpenSSL noch .NET); eine in sich stimmige Fälschung mit selbst erzeugten Zeitstempeln wäre so nicht erkennbar | 2 |
| `ERGEBNIS: NICHT BESTANDEN` | Fehler, mit allen Gründen | 1 |
| (Fehler im Skript selbst) | die Prüfung konnte nicht abgeschlossen werden | 3 |

Wer das Skript automatisch auswertet (Exit-Code), muss 4 wie ein Ergebnis
mit Warnungen behandeln, nicht wie «BESTANDEN». Dieselben Codes gelten für
`pruefen.ps1` und `pruefen.py`; die Kommandozeile des Programms
(`python -m belegarchiv pruefen`) endet mit 0 (bestanden), 4 (bestanden mit
Warnungen) bzw. 3 (Fehler).

Zeilen «(laut damaligem Prüfbericht)» zitieren den Prüfbericht des Programms
im Paket; sie sind nie das Ergebnis dieser Prüfung. Beispiele für Meldungen
bei Veränderungen (alle getestet):

| Veränderung | Meldung |
|---|---|
| ein Byte eines Originals geändert | `FEHLER   2026-12-002: Original wurde verändert (SHA-256 stimmt nicht mit dem Manifest überein).` |
| Betrag im Manifest geändert | `FEHLER   2026-12-002: Manifest wurde verändert (SHA-256 von manifest.json stimmt nicht mit dem Protokoll überein).` |
| eine Protokollzeile geändert | `FEHLER   log/2026-12.jsonl Zeile 17 (seq 18): Eintrag wurde verändert (entry_hash stimmt nicht).` |
| eine Protokollzeile gelöscht | `FEHLER   log/2026-12.jsonl Zeile 17: Sequenzbruch - erwartet seq 18, gefunden seq 19 …` |
| ein Siegel gelöscht | `FEHLER   Siegel log/seals/2026-12-06_seq6.json fehlt (protokolliert in seq 8).` |
| Stammzertifikat ersetzt (ohne OpenSSL) | `FEHLER   2026-12-001 fakea: Zeitstempel ungültig - keine Zertifikatskette bis zum Stammzertifikat (tsa-certs/<tsa>/root.pem)` |
| Archiv nachträglich mit zurückgestellter Uhr neu aufgebaut | `WARNUNG  2026-02-001: Archivierungszeit nicht nachgewiesen: Speicherung erst ab 08.12.2026 10:00 UTC belegt (307 Tage nach der angegebenen Archivierung …)` und `ZEITNACHWEIS: Protokoll lückenlos zeitlich nachgewiesen erst seit 08.12.2026 10:00 UTC …` |

### 7.3 Was das Paket nicht ersetzt

* Die Echtheit der Stammzertifikate muss unabhängig bestätigt werden (§2.4):
  das Skript vergleicht sie mit den bekannten Fingerabdrücken.
* OpenTimestamps (Bitcoin) wird wie in §4 geprüft (Webbrowser).
* Die Signaturen der Zeitstempel (§2, §3.3) beweisen, **wann** die
  gestempelten Daten existierten (genTime) und dass sie seither nicht
  verändert wurden – nicht, dass die Daten echt sind. Wer Paket, Protokoll
  und Siegel konsistent fälscht und dazu **neue, echte** Zeitstempel holt,
  erhält vollkommen gültige Signaturen mit dem Datum der Fälschung. Was eine
  solche Fälschung aufdeckt, ist der **Zeitnachweis** (§3.4): er vergleicht
  diese Zeitpunkte mit den angegebenen Zeiten (Archivierung, Protokoll) und
  meldet, was nicht innert 7 Tagen bestätigt ist; Änderungen innerhalb der
  letzten 7 Tage zeigt nur der Vergleich mit früheren Prüfberichten,
  Prüfpaketen oder der kDrive-Kopie (§3.3, §6). Die Signaturprüfung selbst
  verhindert, dass jemand Zeitstempel mit einem früheren Datum **selbst
  erzeugt**: diese prüft `pruefen.ps1` mit OpenSSL oder .NET; ohne
  Signaturprüfung lautet das Ergebnis «NICHT VOLLSTÄNDIG GEPRÜFT», nie
  «BESTANDEN».
* Wer das ganze Archiv nachträglich neu aufbaut, erhält nur neue
  Zeitstempel: der Zeitnachweis (§3.4) zeigt, dass ältere Einträge erst ab
  dem Neuaufbau belegt sind. Ein mit ehrlichen, aktuellen Daten neu
  aufgebautes Archiv zeigt nur «spät archiviert»; dagegen hilft der
  Vergleich mit der Buchhaltung und mit früher übergebenen Prüfpaketen.
* Die Prüfskripte liegen im Paket, das sie prüfen: SHA-256 vergleichen
  (§7.5) oder eigene Kopien verwenden.
* Ein Vergleich mit der Kopie auf dem kDrive (§6) zeigt zusätzlich, ob seit
  der Sicherung etwas am PC gelöscht wurde – nicht aber eine Veränderung,
  die auch an der Kopie vorgenommen wurde (§6: Sicherung, kein unabhängiger
  Zeuge).

### 7.4 Re-Siegel (jährliche Erneuerung) von Hand prüfen

`log/reseals/<Datum>_reseal.json` ist kanonisches JSON mit `entries` (Pfad,
SHA-256, Grösse jeder Beweisdatei) und `root_hash` = SHA-256 des Textes mit
einer Zeile `<sha256> <grösse> <pfad>` (LF) je Eintrag in der gespeicherten
Reihenfolge. Der Zeitstempel darüber wird wie in §2.2 geprüft:

```powershell
& $openssl ts -verify -data log/reseals/2027-01-02_reseal.json -in log/reseals/2027-01-02_reseal.json.digicert.tsr -CAfile tsa-certs/digicert/root.pem -untrusted tsa-certs/digicert/chain.pem
```

Ein gültiges Re-Siegel beweist, dass alle aufgeführten Dateien – auch die
älteren Zeitstempel – zum Zeitpunkt des Re-Siegels mit genau diesem Inhalt
existierten. Das hält die Beweiskraft über die 10 Jahre aufrecht, auch wenn
Zertifikate ablaufen oder Verfahren schwächer werden (Idee von RFC 4998,
«Evidence Record Syntax»).

### 7.5 Echtheit der Prüfskripte (SHA-256)

Die Prüfskripte werden in jedes Prüfpaket kopiert. Vor dem Ausführen den
SHA-256 der Skripte im Paket mit diesen Werten vergleichen
(`Get-FileHash .\pruefen.ps1`, `Get-FileHash .\pruefen.py`) – oder eigene,
früher erhaltene Kopien der Skripte dieser Version verwenden (sie prüfen
jedes Paket dieser Version). Da diese Anleitung ebenfalls im Paket liegt,
gilt als unabhängige Referenz die **unterschriebene Verfahrensdokumentation
des Unternehmens (Anhang F)** bzw. die Mitteilung des Unternehmens beim
Übergeben des Pakets (das Programm zeigt die Werte beim Erstellen an).

| Datei | Programmversion | SHA-256 |
|---|---|---|
| `pruefen.ps1` | 1.1.0 | `4d2b0bd0f28d308c660420c54cb66e8940ea614453c3e05fab4d3b5080b5952a` |
| `pruefen.py` | 1.1.0 | `9e8c537751a5660bd3bda29d59aac301d98f8ec2b5fa24574371ac3acaf6347c` |
| `pruefen.ps1` | 1.1.1 | `13bfcfc833624d808eaf9bb12c56f378ba7bf8622e2df4c1ad0af1d58d849265` |
| `pruefen.ps1` | 1.1.2 | `13bfcfc833624d808eaf9bb12c56f378ba7bf8622e2df4c1ad0af1d58d849265` |
| `pruefen.py` | 1.1.1 | `73eb605244f592519af3507021cf8e7513949124a37bb79236212ee9b44c3f61` |
| `pruefen.py` | 1.1.2 | `73eb605244f592519af3507021cf8e7513949124a37bb79236212ee9b44c3f61` |
