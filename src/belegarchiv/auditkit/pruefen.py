"""Prüft ein Prüfpaket des Belegarchivs - nur Python-Standardbibliothek (Python 3.8 oder neuer).

Gleiche Prüfungen wie ``pruefen.ps1`` (GeBüV Art. 3 Integrität, Art. 8
Protokoll, Art. 9 Zeitpunkt der Speicherung), zusätzlich mit der exakten
Prüfung der kanonischen Form jeder Protokollzeile (JSON mit sortierten
Schlüsseln, ohne Leerzeichen, UTF-8)::

    python pruefen.py                      # Paket = Ordner dieses Skripts
    python pruefen.py PAKETORDNER --openssl "C:\\Program Files\\Git\\usr\\bin\\openssl.exe"

1. Vollständigkeit (PRUEFSUMMEN.sha256), 2. Hashkette des Protokolls,
3. Belege (SHA-256/SHA-512 des Originals = Manifest, Manifest und
Zeitstempel-Dateien = Protokoll), 4. Siegel, 5. Re-Siegel, 6. Prüfbericht,
7. Stammzertifikate, 8. Zeitstempel mit OpenSSL (falls vorhanden; geprüft
zum Zeitpunkt des Zeitstempels mit -attime; genTime im Zeitstempel =
Protokoll), 9. Zeitnachweis (ab Version 1.1): Archivierungszeit jedes Belegs
und jeder Protokolleintrag müssen innert ``--frist-tage`` (7) Tagen durch
einen Zeitstempel (genTime) bestätigt sein - die Zeiten im Protokoll stammen
von der PC-Uhr und könnten zurückgestellt worden sein, genTime nicht.
Zeugen: Siegel und Re-Siegel (sie nennen einen Protokollstand) sowie die
Zeitstempel der Belege im Paket (ihr Manifest nennt den Protokollstand bei der
Archivierung). Ohne kryptografische Prüfung (OpenSSL) zählen diese Zeugen
nur unter Vorbehalt.

Die Frist ist fest 7 Tage (nur mit ``--frist-tage`` änderbar). Ist im
Programm in config.json eine andere Frist eingestellt (paket.json,
``time_proof_grace``), wird das als Hinweis gemeldet; geprüft wird trotzdem
mit 7 Tagen.

Ergebnis und Exit-Code:
  0 = BESTANDEN (keine Fehler, keine Warnungen),
  1 = NICHT BESTANDEN (Fehler),
  2 = NICHT VOLLSTÄNDIG GEPRÜFT - keine Fehler, aber die Signaturen der
      Zeitstempel wurden nicht geprüft (kein OpenSSL; pruefen.ps1 prüft sie
      ohne Installation mit .NET),
  3 = das Skript selbst konnte die Prüfung nicht abschliessen,
  4 = BESTANDEN MIT WARNUNGEN - keine Fehler, aber Warnungen (z.B. fehlender
      Zeitnachweis), direkt unter der Ergebniszeile aufgelistet (ab 1.1.1;
      bis 1.1.0 Exit-Code 0).
Das Skript verändert nichts. Es liegt im Paket, das es prüft: seinen
SHA-256 mit dem Wert in der unterschriebenen Verfahrensdokumentation bzw.
der Prüfanleitung der Version vergleichen oder eine eigene Kopie verwenden.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

GENESIS = "0" * 64
ENTRY_KEYS = {"seq", "ts_utc", "event", "data", "app_version", "prev_hash", "entry_hash"}
KNOWN_ROOTS = {
    "digicert": "552f7bdcf1a7af9e6ce672017f4f12abf77240c78e761ac203d1d9d20ac89988",
    "sectigo": "e793c9b02fd8aa13e21c31228accb08119643b749c898964b1746d46c3d4cbd2",
    "freetsa": "a6379e7cecc05faa3cbf076013d745e327bbbaa38c0b9af22469d4701d18aabc",
}
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])\.jsonl$")
GRACE_DAYS = 7  # Frist für den Zeitnachweis (Standard von timestamps.proof_grace_days im Programm)
LATE_HINT_S = 86400  # ab hier ein Hinweis (wie timestamps.clock_skew_reject_s)
MAX_FINDINGS = 10
EXIT_WARNINGS = 4  # BESTANDEN MIT WARNUNGEN: distinguishable from a clean pass (1.1.1)
HASH_OIDS = {"2.16.840.1.101.3.4.2.1": "sha256", "2.16.840.1.101.3.4.2.2": "sha384", "2.16.840.1.101.3.4.2.3": "sha512"}


class Checker:
    def __init__(self, root):
        self.root = root
        self.errors, self.warnings, self.notes, self.unchecked = [], [], [], []

    def path(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def out(self, text):
        print(text, flush=True)

    def ok(self, text):
        self.out("OK       " + text)

    def info(self, text):
        self.out("         " + text)

    def fail(self, text):
        self.errors.append(text)
        self.out("FEHLER   " + text)

    def warn(self, text):
        self.warnings.append(text)
        self.out("WARNUNG  " + text)

    def note(self, text):
        self.notes.append(text)
        self.out("HINWEIS  " + text)

    def not_checked(self, text):
        self.unchecked.append(text)
        self.out("NICHT GEPRÜFT  " + text)

    def section(self, text):
        self.out("")
        self.out("== " + text)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def file_hash(path, algorithm="sha256"):
    h = hashlib.new(algorithm)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def prefix_hash(path, size):
    try:
        with open(path, "rb") as fh:
            data = fh.read(size)
    except OSError:
        return None
    return hashlib.sha256(data).hexdigest() if len(data) == size else None


def unix_time(iso):
    try:
        return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def parse_utc(iso):
    """ISO time with Z (as written by the program) -> aware UTC datetime, None if unreadable."""
    try:
        text = iso.replace("Z", "+00:00")
        # Python 3.8: fromisoformat accepts only 3 or 6 fractional digits.
        m = re.match(r"^(.*T\d\d:\d\d:\d\d)\.(\d+)(\+00:00)$", text)
        if m:
            text = m.group(1) + "." + (m.group(2) + "000000")[:6] + m.group(3)
        return datetime.fromisoformat(text).astimezone(timezone.utc)
    except (AttributeError, ValueError):
        return None


def fmt_utc(dt):
    return dt.strftime("%d.%m.%Y %H:%M") + " UTC"


def duration(seconds):
    seconds = abs(seconds)
    if seconds < 2 * 3600:
        return "%d Minuten" % max(1, round(seconds / 60))
    if seconds < 2 * 86400:
        return "%d Stunden" % round(seconds / 3600)
    return "%d Tage" % round(seconds / 86400)


# ------------------------------------------------------------------ DER (RFC 3161 token)
# A small reader for the parts of a TimeStampResp that are needed here: the
# TSTInfo inside the signed token (hash algorithm, hash of the data, genTime).
# The signature itself is checked by OpenSSL (section 8); this reader only
# extracts the values the signature covers.


def der_node(b, pos):
    """(tag, content start, content end) of the DER element at ``pos``."""
    if pos + 2 > len(b):
        raise ValueError("DER: abgeschnitten")
    tag, length, p = b[pos], b[pos + 1], pos + 2
    if length & 0x80:
        n = length & 0x7F
        if n == 0 or n > 4:
            raise ValueError("DER: Längenangabe nicht unterstützt")
        length = int.from_bytes(b[p:p + n], "big")
        p += n
    if p + length > len(b):
        raise ValueError("DER: abgeschnitten")
    return tag, p, p + length


def der_children(b, start, end):
    items, p = [], start
    while p < end:
        node = der_node(b, p)
        items.append(node)
        p = node[2]
    return items


def oid_text(b, start, end):
    parts, value, first = [], 0, True
    for i in range(start, end):
        value = (value << 7) | (b[i] & 0x7F)
        if not b[i] & 0x80:
            if first:
                parts += [str(min(value // 40, 2)), str(value - 40 * min(value // 40, 2))]
                first = False
            else:
                parts.append(str(value))
            value = 0
    return ".".join(parts)


def tst_info(tsr):
    """genTime, hash algorithm and hash of the data from a TimeStampResp (bytes of a .tsr file)."""
    tag, start, end = der_node(tsr, 0)
    resp = der_children(tsr, start, end)
    if tag != 0x30 or len(resp) < 2:
        raise ValueError("keine TimeStampResp mit Zeitstempel")
    content_info = der_children(tsr, resp[1][1], resp[1][2])
    signed = der_node(tsr, content_info[1][1])  # [0] EXPLICIT SignedData
    encap = der_children(tsr, signed[1], signed[2])[2]
    econtent = der_children(tsr, encap[1], encap[2])
    if oid_text(tsr, econtent[0][1], econtent[0][2]) != "1.2.840.113549.1.9.16.1.4":
        raise ValueError("Inhalt ist kein TSTInfo")
    octets = der_node(tsr, econtent[1][1])
    if octets[0] != 0x04:
        raise ValueError("TSTInfo nicht als einfacher OCTET STRING kodiert")
    tst = tsr[octets[1]:octets[2]]
    fields = der_children(tst, *der_node(tst, 0)[1:])
    imprint = der_children(tst, fields[2][1], fields[2][2])
    algorithm = der_children(tst, imprint[0][1], imprint[0][2])
    gen = fields[4]
    if gen[0] != 0x18:
        raise ValueError("genTime fehlt")
    text = tst[gen[1]:gen[2]].decode("ascii")
    m = re.match(r"^(\d{14})(?:\.(\d+))?Z$", text)
    if not m:
        raise ValueError("genTime unlesbar: " + text)
    gen_time = datetime.strptime(m.group(1), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    if m.group(2):
        gen_time = gen_time.replace(microsecond=int((m.group(2) + "000000")[:6]))
    return {"gen_time": gen_time, "hash": HASH_OIDS.get(oid_text(tst, algorithm[0][1], algorithm[0][2])),
            "imprint": tst[imprint[1][1]:imprint[1][2]]}


SEAL_TARGET_EVENTS = ("timestamp_failed", "clock_skew_detected")
BACKUP_RECEIPTS = ("backup_confirmed", "backup_files_confirmed", "backup_failed")


def seal_bookkeeping(entry):
    """Entries written by sealing itself and the backup's receipts need no witness (as in the program)."""
    data = entry.get("data") or {}
    return (entry["event"] in ("log_sealed",) + BACKUP_RECEIPTS
            or (entry["event"] in SEAL_TARGET_EVENTS and data.get("target") == "seal"))


def time_proof(c, entries, witnesses, belege, grace_s, reference):
    """Section 9: archiving time of the Belege and every log entry against the TSA genTimes.

    ``witnesses``: (covered log seq, genTime, label); ``belege``: id -> (archived_at, [genTimes]).
    Returns the summary line (ZEITNACHWEIS).
    """
    days = "%g" % (grace_s / 86400)
    for beleg_id in sorted(belege):
        archived, times = belege[beleg_id]
        if archived is None:
            continue
        if not times:
            if (reference - archived).total_seconds() > grace_s:
                c.warn("%s: Archivierungszeit nicht nachgewiesen: kein gültiger Zeitstempel, archiviert am %s."
                       % (beleg_id, fmt_utc(archived)))
            continue
        first = min(times)
        delta = (first - archived).total_seconds()
        if delta > grace_s:
            c.warn("%s: Archivierungszeit nicht nachgewiesen: Speicherung erst ab %s belegt (%s nach der angegebenen "
                   "Archivierung am %s). Möglich bei langer Offline-Erfassung - sonst ein Hinweis auf nachträglich "
                   "erstellte Belege." % (beleg_id, fmt_utc(first), duration(delta), fmt_utc(archived)))
        elif delta > LATE_HINT_S:
            c.note("%s: Zeitstempel erst %s nach der Archivierung (z.B. offline erfasst); Speicherung nachgewiesen ab %s."
                   % (beleg_id, duration(delta), fmt_utc(first)))
    timed = []
    for e in entries:
        ts = parse_utc(e.get("ts_utc", ""))
        if ts is not None and not seal_bookkeeping(e):
            timed.append((e, ts))
    if not timed:
        return "kein Protokoll"
    ordered = sorted(witnesses, key=lambda w: w[0], reverse=True)
    cover, best, i = {}, None, 0
    for e, _ts in reversed(timed):
        while i < len(ordered) and ordered[i][0] >= e["seq"]:
            if best is None or ordered[i][1] < best[1]:
                best = ordered[i]
            i += 1
        cover[e["seq"]] = best
    states = []
    for e, ts in timed:
        w = cover[e["seq"]]
        if w is None:
            states.append("late" if (reference - ts).total_seconds() > grace_s else "pending")
        else:
            states.append("late" if (w[1] - ts).total_seconds() > grace_s else "ok")
    stretches = []
    for n, state in enumerate(states):
        if state == "late":
            if stretches and stretches[-1][1] == n - 1:
                stretches[-1][1] = n
            else:
                stretches.append([n, n])
    for first, last in stretches[:MAX_FINDINGS]:
        (e1, t1), (e2, t2) = timed[first], timed[last]
        span = "seq %d" % e1["seq"] if first == last else "seq %d-%d" % (e1["seq"], e2["seq"])
        claimed = fmt_utc(t1) if first == last else "%s bis %s" % (fmt_utc(t1), fmt_utc(t2))
        w = cover[e1["seq"]]
        if w is None:
            proof = "durch keinen Zeitstempel im Paket nachgewiesen"
        else:
            proof = "zeitlich erst ab %s nachgewiesen (%s; %s nach dem ersten Eintrag)" % (
                fmt_utc(w[1]), w[2], duration((w[1] - t1).total_seconds()))
        ids = [e["data"].get("id") for e, _ in timed[first:last + 1] if e["event"] == "beleg_archived"]
        belege_text = (" Betroffene Belege: " + ", ".join(ids[:10]) + (" ..." if len(ids) > 10 else "") + ".") if ids else ""
        c.warn("Zeitnachweis: Protokolleinträge %s (Zeit laut PC-Uhr %s) sind %s.%s Möglich nach langer "
               "Offline-Erfassung - sonst ein Hinweis, dass diese Einträge nachträglich (z.B. mit zurückgestellter "
               "PC-Uhr) erstellt wurden." % (span, claimed, proof, belege_text))
    if len(stretches) > MAX_FINDINGS:
        c.warn("Zeitnachweis: ... und %d weitere Abschnitte ohne rechtzeitigen Zeitnachweis." % (len(stretches) - MAX_FINDINGS))
    young = [ts for (_e, ts), state in zip(timed, states) if state == "pending"]
    tail = ("; die neuesten %d Einträge (seit %s) sind noch durch kein Siegel bestätigt (jünger als %s Tage)"
            % (len(young), fmt_utc(young[0]), days)) if young else ""
    if not stretches:
        text = "Protokoll lückenlos zeitlich nachgewiesen seit Beginn (%s): jeder Eintrag innert %s Tagen durch einen " \
               "Zeitstempel bestätigt%s." % (fmt_utc(timed[0][1]), days, tail)
        c.ok("Zeitnachweis: " + text)
        return text
    after = stretches[-1][1] + 1
    if after < len(timed):
        text = "Protokoll lückenlos zeitlich nachgewiesen erst seit %s - davor %d Abschnitt(e) ohne Zeitstempel innert %s " \
               "Tagen (siehe WARNUNG Zeitnachweis)%s." % (fmt_utc(timed[after][1]), len(stretches), days, tail)
    else:
        text = "Protokoll zeitlich NICHT lückenlos nachgewiesen: die neuesten Einträge (seit %s) sind nicht innert %s " \
               "Tagen durch einen Zeitstempel bestätigt." % (fmt_utc(timed[stretches[-1][0]][1]), days)
    c.info("=> " + text)
    return text


def grace_note(c, info, used_days):
    """Hinweis if the program's config.json sets another grace period than 7 days (paket.json, 1.1.1).

    config.json can be edited without a trace in the log; the program then
    warns in its own Prüfbericht. This script keeps its fixed 7 days (or
    --frist-tage) and only mentions the setting.
    """
    grace = (info or {}).get("time_proof_grace")
    if not isinstance(grace, dict) or "configured" not in grace:
        return
    configured = grace.get("configured")
    if isinstance(configured, (int, float)) and not isinstance(configured, bool) and float(configured) == GRACE_DAYS:
        return
    effective = grace.get("effective")
    if isinstance(effective, (int, float)) and not isinstance(effective, bool):
        effective = "%g" % effective
    c.note("Im Programm ist die Frist des Zeitnachweises abweichend eingestellt (config.json: "
           "timestamps.proof_grace_days = %s, vom Programm verwendet: %s Tage; Standard %g). Dieses Skript prüft "
           "mit %g Tagen%s." % (json.dumps(configured, ensure_ascii=False), effective, GRACE_DAYS,
                                 used_days, "" if used_days == GRACE_DAYS else " (--frist-tage)"))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prüft ein Prüfpaket des Belegarchivs.")
    parser.add_argument("paket", nargs="?", default=os.path.dirname(os.path.abspath(__file__)))
    parser.add_argument("--openssl", help="Pfad zu openssl.exe (Standard: OPENSSL oder PATH)")
    parser.add_argument("--ohne-openssl", action="store_true", help="Zeitstempel nicht mit OpenSSL prüfen")
    parser.add_argument("--frist-tage", type=float, default=GRACE_DAYS,
                        help="Frist für den Zeitnachweis in Tagen (Standard 7 = Standard des Programms)")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    c = Checker(os.path.abspath(args.paket))
    c.out(f"Prüfung eines Prüfpakets des Belegarchivs (pruefen.py, Python {sys.version.split()[0]})")
    c.out("Paket: " + c.root)

    # 1. checksums
    c.section("1. Vollständigkeit des Pakets (PRUEFSUMMEN.sha256)")
    listed = {}
    sums = c.path("PRUEFSUMMEN.sha256")
    if not os.path.isfile(sums):
        c.fail("PRUEFSUMMEN.sha256 fehlt.")
    else:
        bad = 0
        with open(sums, encoding="utf-8") as fh:
            for line in fh.read().splitlines():
                m = re.match(r"^([0-9a-f]{64}) \*(.+)$", line)
                if not m:
                    if line:
                        c.fail(f"PRUEFSUMMEN.sha256: unlesbare Zeile {line!r}")
                        bad += 1
                    continue
                listed[m.group(2)] = m.group(1)
                full = c.path(m.group(2))
                if not os.path.isfile(full):
                    c.fail("Datei fehlt im Paket: " + m.group(2))
                    bad += 1
                elif file_hash(full) != m.group(1):
                    c.fail(f"Datei im Paket verändert: {m.group(2)} (SHA-256 stimmt nicht mit PRUEFSUMMEN.sha256)")
                    bad += 1
        for folder, _dirs, files in os.walk(c.root):
            for name in files:
                rel = os.path.relpath(os.path.join(folder, name), c.root).replace(os.sep, "/")
                if rel != "PRUEFSUMMEN.sha256" and rel not in listed:
                    c.warn("Zusätzliche Datei, nicht in PRUEFSUMMEN.sha256: " + rel)
        if not bad:
            c.ok("%d Dateien vorhanden und unverändert." % len(listed))
    info = None
    if os.path.isfile(c.path("paket.json")):
        with open(c.path("paket.json"), encoding="utf-8") as fh:
            info = json.load(fh)
        sel = info.get("selection", {})
        c.info("Auswahl: {} {} bis {} (nach {}), {} Beleg(e)".format(sel.get("label"), sel.get("from"), sel.get("to"),
                                                                    sel.get("basis"), info.get("count")))
    else:
        c.fail("paket.json fehlt.")

    # 2. log chain
    c.section("2. Protokoll (Hashkette)")
    log_dir = c.path("log")
    months = sorted(n for n in os.listdir(log_dir) if MONTH_RE.match(n)) if os.path.isdir(log_dir) else []
    if not months:
        c.fail("Kein Protokoll im Paket (log/JJJJ-MM.jsonl fehlt).")
    prev, expected, chain_ok, count = GENESIS, 1, bool(months), 0
    entries, hash_by_seq = [], {}
    for name in months:
        with open(os.path.join(log_dir, name), "rb") as fh:
            content = fh.read()
        lines = content.split(b"\n")
        if lines[-1] != b"" and chain_ok:
            c.fail(f"log/{name}: letzte Zeile unvollständig (abgebrochener Schreibvorgang oder gekürzt).")
            chain_ok = False
        for number, raw in enumerate(lines[:-1], start=1):
            where = "log/%s Zeile %d" % (name, number)
            try:
                entry = json.loads(raw.decode("utf-8"))
                if not isinstance(entry, dict) or set(entry) != ENTRY_KEYS:
                    raise ValueError
            except ValueError:
                if chain_ok:
                    c.fail(where + ": hat nicht das Format eines Protokolleintrags (verändert, leer oder beschädigt).")
                    chain_ok = False
                continue
            entries.append(entry)
            hash_by_seq[entry["seq"]] = entry["entry_hash"]
            if not chain_ok:
                continue
            body = {k: v for k, v in entry.items() if k != "entry_hash"}
            if entry["seq"] != expected:
                c.fail("%s: Sequenzbruch - erwartet seq %d, gefunden seq %s (Eintrag oder Monatsdatei gelöscht, "
                       "eingefügt oder vertauscht)." % (where, expected, entry["seq"]))
                chain_ok = False
            elif entry["prev_hash"] != prev:
                c.fail("%s (seq %d): prev_hash passt nicht zum vorherigen Eintrag (Kette unterbrochen)." % (where, expected))
                chain_ok = False
            elif hashlib.sha256(canonical(body)).hexdigest() != entry["entry_hash"]:
                c.fail("%s (seq %d): Eintrag wurde verändert (entry_hash stimmt nicht)." % (where, expected))
                chain_ok = False
            elif canonical(entry) != raw:
                c.fail("%s (seq %d): Eintrag ist nicht in kanonischer Form (Datei verändert)." % (where, expected))
                chain_ok = False
            else:
                prev = entry["entry_hash"]
                expected += 1
                count += 1
    last_seq = expected - 1
    if chain_ok:
        c.ok("Hashkette ununterbrochen: %d Einträge (seq 1 bis %d), letzter entry_hash %s." % (count, last_seq, prev))
        if info and info.get("log_head", {}).get("seq", 0) > last_seq:
            c.fail("Protokoll ist kürzer als beim Erstellen des Pakets (endet bei seq %d)." % last_seq)

    archived, tokens, ots, seals, reseals, reports = {}, {}, {}, [], [], {}
    belege_time = {}  # Beleg-ID -> {"archived": datetime, "head": log seq named by the manifest (if in the chain)}
    for e in entries:
        ev, d = e["event"], e["data"]
        if ev == "beleg_archived":
            archived[d["id"]] = d
        elif ev == "timestamp_obtained" and d.get("target") == "manifest":
            tokens.setdefault(d["id"], {}).setdefault(d["tsa"], d)
        elif ev in ("ots_stamped", "ots_upgraded") and d.get("target") == "manifest":
            ots.setdefault(d["id"], []).append(d["ots_sha256"])
        elif ev == "log_sealed":
            seals.append((e["seq"], d))
        elif ev == "archive_resealed":
            reseals.append((e["seq"], d))
        elif ev == "archive_verified":
            for item in d.get("report_files", []):
                reports[item["path"]] = item["sha256"]

    # 3. Belege
    c.section("3. Belege (Original, Manifest, Zeitstempel-Dateien)")
    checks = []  # (label, data, tsr, tsa, gen_time, unlogged)
    folders = {}
    archiv = c.path("archiv")
    if os.path.isdir(archiv):
        for year in sorted(os.listdir(archiv)):
            for month in sorted(os.listdir(os.path.join(archiv, year))) if os.path.isdir(os.path.join(archiv, year)) else []:
                base = os.path.join(archiv, year, month)
                for beleg in sorted(os.listdir(base)) if os.path.isdir(base) else []:
                    if os.path.isdir(os.path.join(base, beleg)):
                        folders[beleg] = os.path.join(base, beleg)
    for beleg_id in (info or {}).get("belege", []):
        if beleg_id not in folders:
            c.fail(f"Beleg {beleg_id} fehlt im Paket (laut paket.json enthalten).")
    ok_belege = 0
    for beleg_id, folder in sorted(folders.items()):
        rec = archived.get(beleg_id)
        if rec is None:
            c.fail(f"{beleg_id}: Beleg-Ordner hat keinen Protokolleintrag (beleg_archived).")
            continue
        before = len(c.errors)
        manifest_path = os.path.join(folder, "manifest.json")
        if not os.path.isfile(manifest_path):
            c.fail(f"{beleg_id}: manifest.json fehlt.")
            continue
        if file_hash(manifest_path) != rec["manifest_sha256"]:
            c.fail(f"{beleg_id}: Manifest wurde verändert (SHA-256 von manifest.json stimmt nicht mit dem Protokoll überein).")
        try:
            with open(manifest_path, encoding="utf-8") as fh:
                manifest = json.load(fh)
        except ValueError:
            c.fail(f"{beleg_id}: manifest.json ist kein gültiges JSON.")
            continue
        original = os.path.join(folder, str(manifest.get("stored_filename")))
        if not os.path.isfile(original):
            c.fail("{}: Original {} fehlt.".format(beleg_id, manifest.get("stored_filename")))
        else:
            sha = file_hash(original)
            if sha != manifest.get("sha256"):
                c.fail(f"{beleg_id}: Original wurde verändert (SHA-256 stimmt nicht mit dem Manifest überein).")
            if sha != rec["sha256"]:
                c.fail(f"{beleg_id}: SHA-256 des Originals stimmt nicht mit dem Protokoll überein.")
            if file_hash(original, "sha512") != manifest.get("sha512"):
                c.fail(f"{beleg_id}: SHA-512 des Originals stimmt nicht mit dem Manifest überein.")
        head = manifest.get("log_head_at_ingest") or {}
        head_seq = head.get("seq") if isinstance(head.get("seq"), int) else None
        # The manifest names the log head at archiving time; only a head that is in the chain is a witness.
        belege_time[beleg_id] = {"archived": parse_utc(str(manifest.get("archived_at_utc"))),
                                 "head": head_seq if head_seq and hash_by_seq.get(head_seq) == head.get("entry_hash") else None,
                                 "manifest_ok": file_hash(manifest_path) == rec["manifest_sha256"]}
        logged = set()
        for tsa, t in sorted(tokens.get(beleg_id, {}).items()):
            name = f"manifest.json.{tsa}.tsr"
            logged.add(name)
            tsr = os.path.join(folder, name)
            if not os.path.isfile(tsr):
                c.fail(f"{beleg_id}: Zeitstempel {name} fehlt.")
            elif file_hash(tsr) != t["tsr_sha256"]:
                c.fail(f"{beleg_id}: Zeitstempel {name} wurde verändert (SHA-256 ≠ Protokoll).")
            else:
                checks.append({"label": f"{beleg_id} {tsa}", "data": manifest_path, "tsr": tsr, "tsa": tsa,
                               "gen_time": t["gen_time"], "unlogged": False, "kind": "beleg", "ref": beleg_id})
        for name in sorted(os.listdir(folder)):
            if name.startswith("manifest.json.") and name.endswith(".tsr") and name not in logged:
                c.warn(f"{beleg_id}: {name} ist nicht im Protokoll verzeichnet.")
        if beleg_id in ots:
            path = os.path.join(folder, "manifest.json.ots")
            if not os.path.isfile(path):
                c.fail(f"{beleg_id}: OpenTimestamps-Nachweis fehlt.")
            elif file_hash(path) != ots[beleg_id][-1]:
                c.fail(f"{beleg_id}: OpenTimestamps-Nachweis wurde verändert (SHA-256 ≠ Protokoll).")
        if len(c.errors) == before:
            ok_belege += 1
            c.ok("%s: Original (SHA-256 und SHA-512), Manifest und %d Zeitstempel-Datei(en) stimmen mit Manifest und "
                 "Protokoll überein." % (beleg_id, len(tokens.get(beleg_id, {}))))
    if not folders:
        c.fail("Das Paket enthält keine Belege (Ordner archiv/ leer).")

    # 4. seals
    c.section("4. Protokoll-Siegel (Schutz gegen ein gekürztes Protokoll)")
    sealed_files = set()
    for entry_seq, d in seals:
        sealed_files.add(d["seal_file"])
        path = c.path(d["seal_file"])
        if not os.path.isfile(path):
            c.fail("Siegel %s fehlt (protokolliert in seq %d)." % (d["seal_file"], entry_seq))
            continue
        with open(path, "rb") as fh:
            raw = fh.read()
        try:
            doc = json.loads(raw.decode("utf-8"))
        except ValueError:
            doc = {}
        if doc.get("seq") != d["seq"] or doc.get("entry_hash") != d["entry_hash"] or canonical(doc) != raw:
            c.fail("Siegel %s passt nicht zum Protokolleintrag seq %d (verändert)." % (d["seal_file"], entry_seq))
            continue
        if d["seq"] > last_seq or d["seq"] not in hash_by_seq:
            c.fail("Protokoll wurde gekürzt: Siegel %s bestätigt Eintrag seq %d, das Protokoll endet bei seq %d."
                   % (d["seal_file"], d["seq"], last_seq))
        elif hash_by_seq[d["seq"]] != d["entry_hash"]:
            c.fail("Protokoll wurde verändert: Eintrag seq %d passt nicht zum Siegel %s." % (d["seq"], d["seal_file"]))
        for t in d.get("tsas", []):
            tsr = path + "." + t["tsa"] + ".tsr"
            if not os.path.isfile(tsr):
                c.fail("Zeitstempel {}.{}.tsr des Siegels fehlt.".format(d["seal_file"], t["tsa"]))
            elif file_hash(tsr) != t["tsr_sha256"]:
                c.fail("Zeitstempel {}.{}.tsr des Siegels wurde verändert.".format(d["seal_file"], t["tsa"]))
            else:
                checks.append({"label": "Siegel {} {}".format(d["seal_file"], t["tsa"]), "data": path, "tsr": tsr,
                               "tsa": t["tsa"], "gen_time": t["gen_time"], "unlogged": False, "kind": "seal",
                               "ref": d["seq"] if hash_by_seq.get(d["seq"]) == d["entry_hash"] else None})
    seal_dir = c.path("log/seals")
    if os.path.isdir(seal_dir):
        for name in sorted(os.listdir(seal_dir)):
            rel = "log/seals/" + name
            if name.endswith(".json") and rel not in sealed_files:
                c.warn(f"Siegel {rel} ist nicht im Protokoll verzeichnet; mit gültigem Zeitstempel (siehe 8.) beweist es "
                       "ein gekürztes Protokoll.")
                for tsr in sorted(os.listdir(seal_dir)):
                    if tsr.startswith(name + ".") and tsr.endswith(".tsr"):
                        checks.append({"label": f"Siegel {rel}", "data": os.path.join(seal_dir, name),
                                       "tsr": os.path.join(seal_dir, tsr), "tsa": tsr[len(name) + 1:-4], "gen_time": "",
                                       "unlogged": True, "kind": "unlogged", "ref": None})
    if not seals:
        c.note("Kein Protokoll-Siegel im Paket (das Programm versiegelt täglich, sobald es online ist).")
    else:
        c.ok("%d Siegel geprüft; das neueste bestätigt das Protokoll bis seq %d." % (len(seals), max(d["seq"] for _, d in seals)))

    # 5. re-seals
    c.section("5. Re-Siegel (jährliche Erneuerung der Zeitstempel)")
    for entry_seq, d in reseals:
        path = c.path(d["file"])
        if not os.path.isfile(path):
            c.fail("Re-Siegel {} fehlt.".format(d["file"]))
            continue
        if file_hash(path) != d["file_sha256"]:
            c.fail("Re-Siegel {} wurde verändert (SHA-256 ≠ Protokoll).".format(d["file"]))
            continue
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        before = len(c.errors)
        text = "".join("{} {} {}\n".format(e["sha256"], e["size"], e["path"]) for e in doc["entries"])
        root = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if root != doc.get("root_hash") or root != d["root_hash"]:
            c.fail("Re-Siegel {}: Gesamt-Hash stimmt nicht mit der Liste bzw. dem Protokoll überein.".format(d["file"]))
        checked = skipped = 0
        for e in doc["entries"]:
            rel, full = e["path"], c.path(e["path"])
            if rel.startswith("archiv/") and rel.split("/")[3] not in folders:
                skipped += 1
                continue
            if rel.startswith("pruefberichte/") and not os.path.isfile(full):
                skipped += 1
                continue
            checked += 1
            if (rel.startswith("log/") and rel.endswith(".jsonl")) or rel.startswith("tsa-certs/"):
                if prefix_hash(full, e["size"]) != e["sha256"]:
                    c.fail("{} ist kürzer oder anders als beim Re-Siegel {} (nur Anhängen erlaubt).".format(rel, d["file"]))
                continue
            if not os.path.isfile(full):
                c.fail("{} fehlt (im Re-Siegel {} aufgeführt).".format(rel, d["file"]))
                continue
            current = file_hash(full)
            if current != e["sha256"]:
                versions = ots.get(rel.split("/")[3], []) if rel.endswith("/manifest.json.ots") else []
                if not (e["sha256"] in versions and versions and current == versions[-1]):
                    c.fail("{} wurde nach dem Re-Siegel {} verändert.".format(rel, d["file"]))
        for t in d.get("tsas", []):
            tsr = path + "." + t["tsa"] + ".tsr"
            if not os.path.isfile(tsr):
                c.fail("Zeitstempel {}.{}.tsr des Re-Siegels fehlt.".format(d["file"], t["tsa"]))
            elif file_hash(tsr) != t["tsr_sha256"]:
                c.fail("Zeitstempel {}.{}.tsr des Re-Siegels wurde verändert.".format(d["file"], t["tsa"]))
            else:
                head = doc.get("log_head") or {}
                covers = head.get("seq") if hash_by_seq.get(head.get("seq")) == head.get("entry_hash") else None
                checks.append({"label": "Re-Siegel {} {}".format(d["file"], t["tsa"]), "data": path, "tsr": tsr,
                               "tsa": t["tsa"], "gen_time": t["gen_time"], "unlogged": False, "kind": "reseal",
                               "ref": covers})
        if len(c.errors) == before:
            c.ok("Re-Siegel %s: %d Einträge, Gesamt-Hash stimmt; %d im Paket enthaltene Dateien unverändert (%d betreffen "
                 "Belege ausserhalb des Pakets)." % (d["file"], len(doc["entries"]), checked, skipped))
    if not reseals:
        c.note("Kein Re-Siegel im Paket (wird jährlich erstellt).")

    # 6. report
    c.section("6. Prüfbericht des Programms")
    report_dir = c.path("pruefberichte")
    found = 0
    for folder, _dirs, files in os.walk(report_dir) if os.path.isdir(report_dir) else []:
        for name in sorted(files):
            found += 1
            full = os.path.join(folder, name)
            rel = os.path.relpath(full, c.root).replace(os.sep, "/")
            if rel not in reports:
                c.warn(f"Prüfbericht {rel} ist nicht im Protokoll verzeichnet.")
            elif file_hash(full) != reports[rel]:
                c.fail(f"Prüfbericht {rel} wurde verändert (SHA-256 ≠ Protokoll).")
            else:
                c.ok(f"Prüfbericht {rel} stimmt mit dem Protokoll überein.")
                if rel.endswith(".txt"):
                    with open(full, encoding="utf-8") as fh:
                        for line in fh:
                            if line.startswith(("Ergebnis:", "Geprüft:", "Zeitnachweis:")):
                                # Labelled quote of the earlier report, never this check's result.
                                c.info("(laut damaligem Prüfbericht) " + line.rstrip())
    if not found:
        c.note("Kein Prüfbericht im Paket.")

    # 7. trust anchors
    c.section("7. Stammzertifikate der Zeitstempelstellen (tsa-certs/<tsa>/root.pem)")
    cert_dir = c.path("tsa-certs")
    for tsa in sorted(os.listdir(cert_dir)) if os.path.isdir(cert_dir) else []:
        pem = os.path.join(cert_dir, tsa, "root.pem")
        if not os.path.isfile(pem):
            continue
        with open(pem, encoding="ascii", errors="replace") as fh:
            blocks = re.findall(r"-----BEGIN CERTIFICATE-----([A-Za-z0-9+/=\s]+)-----END CERTIFICATE-----", fh.read())
        prints = [hashlib.sha256(base64.b64decode("".join(b.split()))).hexdigest() for b in blocks]
        if tsa in KNOWN_ROOTS:
            if KNOWN_ROOTS[tsa] in prints:
                c.ok(f"{tsa}: Stammzertifikat entspricht dem bekannten Fingerabdruck {KNOWN_ROOTS[tsa][:16]}…")
            else:
                c.fail("{}: root.pem ist NICHT das bekannte Stammzertifikat (SHA-256 {}).".format(tsa, ", ".join(prints)))
        else:
            c.note("{}: eigene Zeitstempelstelle, Stammzertifikat SHA-256 {} - bitte unabhängig bestätigen.".format(tsa, ", ".join(prints)))

    # 8. timestamps: signature with OpenSSL, genTime from the token itself
    c.section("8. Zeitstempel kryptografisch prüfen (OpenSSL)")
    exe = None
    if not args.ohne_openssl:
        exe = args.openssl or os.environ.get("OPENSSL") or shutil.which("openssl")
        if exe and not os.path.isfile(exe):
            c.warn("OpenSSL nicht gefunden: " + exe)
            exe = None

    def verify_args(x):
        folder = c.path("tsa-certs/" + x["tsa"])
        cmd = ["ts", "-verify", "-data", x["data"], "-in", x["tsr"], "-CAfile", os.path.join(folder, "root.pem")]
        if os.path.isfile(os.path.join(folder, "chain.pem")):
            cmd += ["-untrusted", os.path.join(folder, "chain.pem")]
        at = unix_time(x["gen_time"]) if x["gen_time"] else None
        if at is not None:
            cmd += ["-attime", str(at)]
        return cmd

    # The values the signature covers (genTime, hash of the data) are read from the token itself;
    # the genTime written in the log must be the one in the token.
    for x in checks:
        x["verified"] = None
        try:
            with open(x["tsr"], "rb") as fh:
                x["tst"] = tst_info(fh.read())
        except (OSError, ValueError, IndexError) as exc:
            x["tst"] = None
            if not x["unlogged"]:
                c.fail("{}: Zeitstempel nicht lesbar ({}).".format(x["label"], exc))
            continue
        logged = parse_utc(x["gen_time"]) if x["gen_time"] else None
        if logged is not None and logged != x["tst"]["gen_time"]:
            c.fail("{}: genTime im Zeitstempel ({}) weicht vom Protokoll ({}) ab.".format(
                x["label"], fmt_utc(x["tst"]["gen_time"]), x["gen_time"]))

    to_verify = [x for x in checks if x["tst"] is not None or x["unlogged"]]
    if exe is None and not to_verify:
        c.info("Keine Zeitstempel im Paket.")
    elif exe is None:
        c.not_checked("%d Zeitstempel: Signaturen nicht kryptografisch geprüft - OpenSSL nicht gefunden (--openssl PFAD) "
                      "oder pruefen.ps1 verwenden (prüft ohne Installation mit .NET)." % len(to_verify))
        for x in to_verify[:3]:
            cmd = [os.path.relpath(a, c.root).replace(os.sep, "/") if os.path.isabs(a) else a for a in verify_args(x)]
            c.info("openssl " + " ".join(cmd))
    else:
        c.info("OpenSSL: " + exe)
        good = 0
        for x in to_verify:
            r = subprocess.run([exe] + verify_args(x), capture_output=True, text=True, errors="replace")
            verified = r.returncode == 0 and "Verification: OK" in r.stdout
            x["verified"] = verified
            if x["unlogged"]:
                if verified:
                    c.fail("{}: gültig zeitgestempeltes Siegel ohne Protokolleintrag - das Protokoll wurde gekürzt.".format(x["label"]))
                continue
            if verified:
                good += 1
            else:
                lines = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip()]
                c.fail("{}: Zeitstempel ungültig - {}".format(x["label"], " / ".join(lines[-2:])))
        logged = [x for x in to_verify if not x["unlogged"]]
        if logged and good == len(logged):
            c.ok("%d Zeitstempel mit OpenSSL geprüft: Verification: OK (Signatur, Zertifikatskette bis zum "
                 "Stammzertifikat, Hash der Daten); genTime wie im Protokoll." % good)

    # 9. time proof: the PC-clock times against the genTimes (only tokens that are not invalid)
    c.section("9. Zeitnachweis (Zeitpunkt der Speicherung durch Zeitstempel belegt?)")
    grace_s = args.frist_tage * 86400
    reference = parse_utc(str((info or {}).get("created_at_utc"))) or datetime.now(timezone.utc)
    if exe is None:
        c.info("Vorbehalt: Signaturen der Zeitstempel nicht geprüft (siehe 8.); genTime ungeprüft aus den Zeitstempeln gelesen.")
    c.info("Frist %g Tage; Bezugszeit für noch nicht versiegelte Einträge: Erstellung des Pakets (%s)."
           % (args.frist_tage, fmt_utc(reference)))
    grace_note(c, info, args.frist_tage)
    witnesses, belege_times = [], {k: (v["archived"], []) for k, v in belege_time.items()}
    for x in checks:
        if x["unlogged"] or x["tst"] is None or x["verified"] is False:
            continue
        gen = x["tst"]["gen_time"]
        if x["kind"] in ("seal", "reseal") and x["ref"]:
            witnesses.append((x["ref"], gen, x["label"]))
        elif x["kind"] == "beleg":
            beleg = belege_time.get(x["ref"]) or {}
            if beleg.get("manifest_ok"):
                belege_times[x["ref"]][1].append(gen)
                if beleg.get("head"):
                    witnesses.append((beleg["head"], gen, "Zeitstempel " + x["label"]))
    summary = time_proof(c, entries if chain_ok else [], witnesses, belege_times, grace_s, reference)

    c.out("")
    c.out("ZEITNACHWEIS: " + summary)
    if c.errors:
        c.out("ERGEBNIS: NICHT BESTANDEN - %d Fehler:" % len(c.errors))
        for e in c.errors:
            c.out("  - " + e)
        return 1
    totals = "%d Beleg(e), Protokoll mit %d Einträgen, %d Siegel, %d Re-Siegel geprüft" % (
        ok_belege, count, len(seals), len(reseals))
    if c.unchecked:
        c.out("ERGEBNIS: NICHT VOLLSTÄNDIG GEPRÜFT – Signaturen der Zeitstempel nicht geprüft (keine Fehler gefunden; "
              "%s; %d Warnung(en), %d Hinweis(e))." % (totals, len(c.warnings), len(c.notes)))
        for w in c.warnings:
            c.out("  - WARNUNG: " + w)
        return 2
    if c.warnings:
        c.out("ERGEBNIS: BESTANDEN MIT WARNUNGEN - keine Fehler, aber %d Warnung(en) (%s; %d Hinweis(e)):"
              % (len(c.warnings), totals, len(c.notes)))
        for w in c.warnings:
            c.out("  - WARNUNG: " + w)
        return EXIT_WARNINGS
    c.out("ERGEBNIS: BESTANDEN - %s; 0 Warnung(en), %d Hinweis(e)." % (totals, len(c.notes)))
    return 0


def run(argv=None):
    """``main`` with exit code 3 if the script itself fails (never a misleading BESTANDEN)."""
    try:
        return main(argv)
    except Exception as exc:  # noqa: BLE001 - any crash must end with a clear verdict
        print("FEHLER   Unerwarteter Fehler im Prüfskript: %s: %s" % (type(exc).__name__, exc), flush=True)
        print("ERGEBNIS: NICHT BESTANDEN - die Prüfung konnte nicht abgeschlossen werden.", flush=True)
        return 3


if __name__ == "__main__":
    sys.exit(run())
