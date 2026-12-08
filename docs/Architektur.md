# Belegarchiv – Architecture

Living document. Current state: **release 1.1.2** (1.1.2: a change of backup target re-uploads everything; 1.1.1: follow-up review: grace
period clamped and reported, complete kDrive walk of the evidence folders,
Prüfbericht log head checked, exit code 4 for "BESTANDEN MIT WARNUNGEN";
§23.4). Release 1.1.0 (Phase 8: time proof by
TSA genTime, seal on exit, `.NET` token verification in `pruefen.ps1`,
"NICHT VOLLSTÄNDIG GEPRÜFT" verdict, published check-script hashes; §23).
Release 1.0.0 (Phase 7: Verfahrensdokumentation, acceptance/tamper test suite,
free-text notes in the log, PC-clock plausibility checks; §22). User manual (German):
[Benutzerhandbuch.md](Benutzerhandbuch.md). Independent verification for auditors:
[Pruefanleitung.md](Pruefanleitung.md). Procedure documentation (GeBüV Art. 4,
German): [Verfahrensdokumentation.md](Verfahrensdokumentation.md). Validation:
[Testprotokoll.md](Testprotokoll.md).

Legal frame: Swiss Geschäftsbücherverordnung (GeBüV, SR 221.431) and
Art. 958f OR. Relevant GeBüV articles referenced below:

| Article | Requirement (short) | How Belegarchiv addresses it |
|---|---|---|
| Art. 2/3 | Integrity: records complete, unaltered, provably unaltered | Originals stored bit-identical, SHA-256/512 in manifest, manifest hash in hash-chained log, read-only files, no in-place changes |
| Art. 4 | Documentation of organisation, responsibilities, procedures | Verfahrensdokumentation (German, for owner, Treuhänder, auditor), this document, Testprotokoll, CHANGELOG, log events with app version |
| Art. 5–7 | Orderly, systematic storage; retrievability | Fixed directory layout by ID, SQLite search index with full-text search over fields and recognised text (§15) |
| Art. 8 | Logging of access/changes on changeable media; logs kept and protected | Append-only hash-chained audit log (`log/`); daily timestamped log seals (`log/seals/`) protect it against truncation (§11) |
| Art. 9 | Changeable media: time of storage provable in a way that cannot be falsified | RFC 3161 tokens of two independent TSAs over every manifest (§10), OpenTimestamps/Bitcoin as a third, organisation-independent proof (§12); 1.1: every Beleg and every log entry must be witnessed by a TSA genTime within 7 days, otherwise a Warnung (time proof, §23) |
| Art. 6 | Records available and readable for inspection | Readability check of every original (§18), Prüfpaket for auditors that needs no installation (§19) |
| Art. 9/10 | Suitable carriers/formats, secure storage, regular checks + documented migration | Whitelisted formats (PDF/JPEG/PNG/HEIC/TIFF); upload-only off-site copy on kDrive (§17); Phase 6: full verification every 30 days (+ kDrive comparison yearly) with logged, read-only Prüfberichte (§18); yearly re-seal renews the timestamp evidence (§20) |
| Art. 958f OR | 10 years from the end of the business year | Retention date per Beleg (§21); no delete function |

## 1. Modules (`src/belegarchiv/`)

| Module | Responsibility |
|---|---|
| `__init__.py` | `__version__` (single source; recorded in every log entry and manifest) |
| `config.py` | Archive root resolution (parameter > `BELEGARCHIV_ROOT` > `archive_root` saved by the GUI in `%APPDATA%\Belegarchiv\settings.json` > default `%USERPROFILE%\Documents\Belegarchiv`), `config.json` |
| `errors.py` | Exception hierarchy; `BelegarchivError` messages are German and user-facing |
| `hashing.py` | Streaming SHA-256/SHA-512, canonical JSON |
| `timeutil.py` | Injectable clock, UTC ms timestamps, Europe/Zurich conversion |
| `lock.py` | Exclusive inter-process lock on `archive.lock` (`msvcrt.locking`) |
| `auditlog.py` | Hash-chained JSONL log: append, efficient head read, `verify_chain()` |
| `ids.py` | ID format `YYYY-MM-NNN`, parsing, allocation from the log |
| `filetypes.py` | Accepted formats, magic-byte detection |
| `manifest.py` | Manifest schema, field validation/normalisation, write/read |
| `views.py` | Current view = manifest + log overlay; index rows |
| `index.py` | Disposable SQLite search cache with staleness detection; FTS5 full-text table, safe query building, filters (§15.7) |
| `derived.py` | Layout of derived data (`abgeleitet/`), reading a stored text only if it matches the logged hash (§15.2) |
| `archive.py` | `Archive` class orchestrating all core operations; public extension API (§9) |
| `fsutil.py` | Write-once / read-only / atomic-replace helpers for evidence files |
| `tsa_roots.py` | Pinned root certificates (trust anchors) of the default TSAs |
| `tsa.py` | RFC 3161 protocol: request, HTTP transport, full response validation |
| `timestamps.py` | Stamping of manifests: settings, `Stamper`, storage, log events, status, retry, offline re-verification |
| `seals.py` | Log seals: `seal_log`, `seal_if_due`, `verify_seals` (truncation detection) |
| `ots.py` | OpenTimestamps: stamp, upgrade, inspect |
| `ocr.py` | Windows OCR (`Windows.Media.Ocr` via pywinrt): engine/language selection, preprocessing, multi-resolution passes, row reconstruction, rotation probe (§15.1) |
| `textextract.py` | File → text: PDF text layer (pypdfium2) or rendered page + OCR, images (Pillow, pillow-heif); result cache by SHA-256 (§15.1, §15.4) |
| `fulltext.py` | Text recognition for archived Belege: post-ingest step, storage, `ocr_*` log events, status, `ocr_pending`, `--neu`, pre-ingest `prepare_file` (§15.5) |
| `suggest.py` | Field suggestions (date, total, currency, VAT, supplier) from recognised text (§15.6) |
| `credentials.py` | Phase 5: kDrive API token in the Windows Credential Manager (`CredWriteW/CredReadW/CredDeleteW` via ctypes) (§17.4) |
| `kdrive_api.py` | Phase 5: upload-only kDrive REST API client (5 whitelisted requests – no delete/move/rename), TLS, rate window, retries, German errors; path layer `KDriveFolder` (§17.3) |
| `backup.py` | Phase 5: upload-only backup: settings, plan, file rules, conflicts, confirmation, `backup_*` events, status, connection test, remote comparison, paper-disposal status (§17) |
| `evidence.py` | Phase 6: inventory of all evidence files and what the log expects of each (§18.2) |
| `verification.py` | Phase 6: full verification, Prüfbericht, schedule (§18) |
| `export.py` | Phase 6: Prüfpaket (audit export) (§19); `auditkit/pruefen.ps1`, `auditkit/pruefen.py`: the stand-alone check scripts copied into each package |
| `reseal.py` | Phase 6: yearly re-seal, triggers, verification of re-seals (§20) |
| `retention.py` | Phase 6: retention period (Art. 958f OR, configurable business-year end) (§21) |
| `app.py` | Wiring: `Archive` + Phase-2/3/5/6 extensions (`open_archive`, `init_archive`, `run_maintenance`, `run_backup`) |
| `cli.py`, `__main__.py` | German CLI (`python -m belegarchiv`) |
| `gui/` | Phase 4: desktop GUI (PySide6), launcher, self-test – see §16 |

Dependency direction: `gui → app` (plus the public read/write API of `Archive`, `timestamps`, `ots`, `seals`, `fulltext`, `suggest`, `backup`, `textextract.render_preview`); `cli → app → {timestamps, seals, ots, fulltext, backup} → archive → {auditlog, ids, manifest, views, index, derived, lock, filetypes, fsutil} → {hashing, timeutil, errors, config}`;
`timestamps → tsa → tsa_roots`; `fulltext → {textextract → ocr, suggest, derived}`; `backup → {kdrive_api, credentials, timestamps, ots}`;
Phase 6: `verification → {evidence, reseal, seals, backup, timestamps, retention}`, `export → {evidence, verification}`, `reseal → {evidence, timestamps}`.
Only `archive.py` combines the core modules; lower modules do not know the
`Archive` class. The Phase-2/3 modules use `Archive` only through its public
extension API and never import `cli`/`app`. `ocr`, `textextract` and
`suggest` do not know the archive at all (usable on any file).
Third-party runtime libraries: `cryptography`, `asn1crypto`, `opentimestamps`, `tzdata`;
Phase 3: `Pillow`, `pillow-heif`, `pypdfium2`, `winrt-*` (Windows only);
Phase 4: `PySide6-Essentials` (Qt 6, LGPLv3, only the base modules).
Phase 5 adds **no** dependency: the kDrive API via `urllib.request` + `ssl` +
`json`, the Credential Manager via `ctypes` (all standard library). Phase 6
adds none either (`zipfile`, `csv`, `hashlib`; readability via the existing
pypdfium2/Pillow).

## 2. On-disk layout

```
<root>/
  config.json                    mutable settings (not evidence)
  archive.lock                   write lock (never deleted)
  index.sqlite                   search cache (deletable, rebuildable)
  archiv/YYYY/MM/<ID>/
      <ID><ext>                  original, bit-identical, read-only
      manifest.json              canonical JSON, read-only
      manifest.json.<tsa>.tsr    RFC 3161 TimeStampResp (DER) per TSA, read-only
      manifest.json.ots          OpenTimestamps proof (writable until upgraded, then read-only)
  log/YYYY-MM.jsonl              audit log, one file per UTC month
  log/seals/<UTC-date>_seq<N>.json         seal document (canonical JSON), read-only
  log/seals/<UTC-date>_seq<N>.json.<tsa>.tsr  its timestamp tokens, read-only
  log/reseals/<UTC-date>_reseal.json       Phase 6: re-seal document (canonical JSON), read-only (§20)
  log/reseals/<…>_reseal.json.<tsa>.tsr    its timestamp tokens, read-only
  pruefberichte/YYYY/<local time>_pruefbericht.txt|.json   Phase 6: Prüfberichte, read-only (§18)
  tsa-certs/<tsa>/root.pem       trust anchor(s) of the TSA (for OpenSSL)
  tsa-certs/<tsa>/chain.pem      intermediate CA certificates seen in tokens
  tsa-certs/<tsa>/signers.pem    TSA signer certificates seen in tokens
  abgeleitet/                    DERIVED DATA, not evidence (§15.2); deletable, regenerable
  abgeleitet/ocr/YYYY/MM/<ID>.txt   recognised text, UTF-8, pages separated by \f
  abgeleitet/ocr/YYYY/MM/<ID>.json  details: engine, language, per-page method, duration
  abgeleitet/ocr-cache/<sha256>.json  text of files not archived yet (GUI pre-fill, §15.4)
  staging/                       temp copies during ingest
  staging/failed/<ID>_<rand>/    partial folders of failed ingests (for analysis)
  staging/failed/<id>_<file>.<rand>  token files found on disk without log entry (crash leftovers)
```

`YYYY/MM` in `archiv/` is the ID's year/month (Zurich archiving time), not the
document date. The extension of the stored file is the lower-cased original
extension.

## 3. Manifest (`belegarchiv.manifest/1`)

Stored as canonical JSON (see §4) so its SHA-256 can be re-derived from content.

```json
{
  "schema": "belegarchiv.manifest/1",
  "id": "2026-12-001",
  "archived_at_utc": "2026-12-06T16:44:40.057Z",
  "archived_at_local": "2026-12-06T17:44:40.057+01:00",
  "app_version": "0.1.0",
  "original_filename": "beispielbeleg.jpeg",
  "stored_filename": "2026-12-001.jpeg",
  "size_bytes": 132080,
  "media_type": "image/jpeg",
  "sha256": "…", "sha512": "…",
  "source": "foto_papier",
  "fields": {
    "belegdatum": "2026-12-05", "lieferant": "Muster Elektronik AG",
    "betrag": "389.90", "waehrung": "CHF", "mwst_betrag": "29.22", "mwst_satz": "8.1",
    "kategorie": "IT-Hardware", "notiz": null, "buchungsreferenz": null
  },
  "supersedes": null,
  "log_head_at_ingest": {"seq": 1, "entry_hash": "…"}
}
```

Field rules: `belegdatum` ISO date (input also `TT.MM.JJJJ`); `betrag`,
`mwst_betrag` decimal strings with exactly 2 decimals (input may use `,` or
Swiss `'` separators; more than 2 decimals is an error, never silently
rounded; floats are refused); `mwst_satz` normalised decimal string in
0–100; `waehrung` ISO 4217 code, default `CHF`; empty optional text → `null`.
`source` ∈ `digital_original`, `scan_papier`, `foto_papier`.
`supersedes` names an archived ID this document replaces (each ID can be
superseded at most once; the old Beleg stays archived).
`log_head_at_ingest` is the log head *before* the `beleg_archived` entry; it ties
the manifest to the log history.

## 4. Audit log and hash chain

One JSON object per line, canonical JSON: `json.dumps(sort_keys=True,
ensure_ascii=False, separators=(",", ":"))` encoded as UTF-8, floats forbidden.

```
{seq, ts_utc, event, data, app_version, prev_hash, entry_hash}
```

* `seq`: global, gapless, starts at 1.
* `ts_utc`: `YYYY-MM-DDTHH:MM:SS.mmmZ`.
* `prev_hash`: `entry_hash` of the previous entry (across month files); 64 × `0` for seq 1.
* `entry_hash`: SHA-256 of the canonical JSON of the entry without `entry_hash`.
* File = UTC month of `ts_utc`, except that a clock running backwards never
  appends to an older file than the newest existing one.
* Each append: one `write`, `flush`, `os.fsync`, under the archive lock.
* Head read: last line of the newest non-empty month file, read backwards from
  the end; its hash is re-checked. A torn last line or a modified last entry
  blocks all writes (`LogCorruptError`) – automatic repair would itself be an
  undocumented change.

Events (Phase 1):

| Event | data |
|---|---|
| `archive_initialized` | `archive_uuid`, `layout_version` |
| `beleg_archived` | `id`, `sha256`, `manifest_sha256`, `supersedes` |
| `duplicate_rejected` | `sha256`, `existing_id`, `original_filename` |
| `ingest_failed` | `id`, `reason` |
| `metadata_corrected` | `id`, `field`, `old`, `new`, `reason` |
| `annotation_set` | `id`, `field` (`buchungsreferenz`), `old`, `new` |
| `beleg_opened` | `id` |
| `index_rebuilt` | `count`, `reason` |
| `chain_verified` | `ok`, `entries_checked`, `first_broken_seq`, `reason`, `problems` |

Events (Phase 2):

| Event | data |
|---|---|
| `timestamp_obtained` | `target` (`manifest`), `id` (Beleg-ID), `tsa`, `gen_time` (ISO UTC `Z`), `serial` (decimal string), `tsr_sha256` |
| `timestamp_failed` | `target` (`manifest` or `seal`), `id` (Beleg-ID or seal file name), `tsa`, `error` (German) |
| `clock_skew_detected` | `target`, `id`, `tsa`, `gen_time`, `local_time`, `skew_s` (int, genTime − PC clock) |
| `log_sealed` | `seq`, `entry_hash` (sealed log head), `seal_file` (relative path), `tsas` [{`tsa`, `gen_time`, `serial`, `tsr_sha256`}] |
| `ots_stamped` | `target`, `id`, `calendars` (that accepted the digest), `ots_sha256` |
| `ots_upgraded` | `target`, `id`, `bitcoin_heights`, `ots_sha256` (of the new file) |
| `ots_failed` | `target`, `id`, `stage` (`stamp`/`upgrade`), `error` |

Events (Phase 3, text recognition – about derived data, see §15.5):

| Event | data |
|---|---|
| `ocr_completed` | `id`, `engine` (`windows.media.ocr`, `pdfium-textlayer` or both joined by `+`), `language` (OCR language or `null`), `chars`, `pages`, `text_sha256` (of the stored `.txt` bytes), `trigger` (`ingest`, `nachgeholt`, `neu`) |
| `ocr_failed` | `id`, `error` (German), `trigger` |

Events (Phase 4):

| Event | data |
|---|---|
| `paper_scan_confirmed` | `id` – the user confirmed that the scan/photo of a paper Beleg is complete and legible (all pages, amount, date, supplier). Written right after `beleg_archived` when `ingest(..., paper_scan_confirmed=True)`, or later by `Archive.confirm_paper_scan` (once per Beleg, paper sources only). Phase 5 uses it to decide when the paper original may be discarded. |

Events (Phase 6 – §18–§20):

| Event | data |
|---|---|
| `archive_verified` | `ok`, `counts` {Fehler, Warnung, Hinweis, OK}, `scope` (`lokal` / `lokal+kdrive`), `report_sha256` (of the .json), `report_files` [{`path`, `sha256`}] (.txt and .json), `belege`, `log_seq` (log head checked) |
| `export_created` | `range` {`basis` (`belegdatum`/`archivierungsdatum`), `from`, `to`}, `count`, `kind` (`zip`/`ordner`), `file` (name only), `zip_sha256` (ZIP, or PRUEFSUMMEN.sha256 of a folder), `target_dir_kind` (e.g. `Wechseldatenträger`; never the path) |
| `archive_resealed` | `file`, `file_sha256`, `entries`, `root_hash`, `reason`, `log_seq`, `tsas` [{`tsa`, `gen_time`, `serial`, `tsr_sha256`}] |

Events (1.0):

| Event | data |
|---|---|
| `note_added` | `text` (stripped, 1–4000 characters), `id` (Beleg-ID or `null`) – free-text note of the owner (`Archive.add_note`, CLI `notiz`, GUI "Notiz ins Protokoll…"), e.g. an incident and its handling, paper originals destroyed, a manual check; the Verfahrensdokumentation uses it as the Störfall-Protokoll in the log. A note changes nothing else; a wrong note is corrected by a further note. |

Events (Phase 5, off-site backup – §17.6; never the user name or a secret):

| Event | data |
|---|---|
| `backup_configured` | `host`, `remote_folder` (where the backup goes; no user name) |
| `backup_confirmed` | `id`, `files` [{`path` (relative, POSIX), `sha256`, `size`, `action` (`hochgeladen`, `bereits vorhanden`, `ersetzt`), `replaced_sha256` (only for `ersetzt`)}] – files of one Beleg confirmed on the server |
| `backup_files_confirmed` | `files` [same items; `action` also `ergänzt`] – log months, seals + tokens, `tsa-certs/*`, `config.json` |
| `backup_conflict` | `path`, `local_sha256`, `remote_sha256`, `id` (for Beleg files) – remote file differs and was **not** overwritten |
| `backup_failed` | `target` (`verbindung`, `zugangsdaten` or a relative path), `error` (German) |

`verify_chain()` walks all month files in name order and reports the first
broken seq with a German reason: unparsable/foreign lines, seq mismatch
(deleted, inserted, reordered lines; deleted month files), `prev_hash`
mismatch, `entry_hash` mismatch (edited content), non-canonical bytes
(whitespace edits), unknown event, torn last line.

Limit: deleting the *newest* entries/month file leaves a shorter but consistent
chain. `Archive.verify_log()` therefore also cross-checks Beleg folders and
manifests against the log (missing `beleg_archived` for an existing folder,
manifest hash, `log_head_at_ingest`), and – when opened through `app.py` – runs
the seal check (§11): every timestamped seal names a seq and entry hash that
must still be in the chain, so truncation or rewriting up to the newest seal is
detected.

## 5. IDs and gaplessness

Format `YYYY-MM-NNN`, year/month = archiving time in Europe/Zurich, counter
per month, at least 3 digits (grows to `1000` etc.; sorting uses
`ids.sort_key`, not string order). Non-canonical spellings (`2026-12-0001`)
are rejected.

Argument that numbering is gapless or every gap is explained:

1. The next number = 1 + highest number of that month among IDs in
   `beleg_archived` and `ingest_failed` log entries. The SQLite index is never
   consulted.
2. Allocation happens only while holding the exclusive lock, so no two
   processes can allocate concurrently.
3. All fallible preparation (validation, type detection, hashing, duplicate
   check, copy to `staging/`, fsync, re-hash of the copy) happens *before*
   allocation. Failures there consume no number.
4. After allocation, the steps are: create folder, atomic rename of the staged
   file, write manifest (exclusive create, fsync), set read-only, append
   `beleg_archived`. Any exception logs `ingest_failed` for that ID and moves
   the partial folder to `staging/failed/`.
5. Hard crash (power loss) between rename and log append: the folder exists
   but the log does not mention the ID. On the next allocation the candidate
   folder is found to exist; the ID is logged as `ingest_failed` ("orphan") and
   skipped. If the crash happened before the folder was created, the number was
   never visible anywhere and is simply reused.

## 6. Immutability rules

* Original and `manifest.json` are written once (`os.replace` / exclusive
  create), verified and set read-only (Windows read-only attribute). The code
  never opens them for writing again. Read-only is a guard against accidents;
  tamper *evidence* comes from the hashes in the log.
* Corrections are `metadata_corrected` events (with mandatory reason);
  correctable: all `fields` except `buchungsreferenz`, plus `source`.
* The Buchungsreferenz is set/changed via `annotation_set`.
* Current view = manifest `fields`/`source` with these events applied in log
  order (`views.build_views`). `get()`, `list()` and the index all use it.
* Replacing a document is a new Beleg with `supersedes`; nothing is deleted.
* On every read the manifest's SHA-256 is compared with the log
  (`IntegrityError` on mismatch).

## 7. Search index

`index.sqlite`, table `belege` with all current-view fields, `path`
(relative to root, POSIX separators), `sha256`, ID parts for numeric
sorting, supersession; amounts as TEXT. Table `meta` stores
`schema_version` (2 since Phase 3) and the log head (`log_seq`, `log_hash`)
the index reflects. Every logged write advances the head only if the index
was current before (and has the current schema); `list()`/`search()` rebuild
automatically when the head differs from the log head or the schema is old.
`rebuild_index()` builds into a temp file and atomically replaces the index;
it reads the stored text files and never recognises anything again. Phase 3
adds the FTS5 table `belege_fts` (§15.7).

## 8. Concurrency

`archive.lock` is locked with `msvcrt.locking` (1 byte, non-blocking with
retry until `lock_timeout`, default 3 s). The OS releases it when the process
dies. `Archive` keeps a re-entrant depth counter so composite operations can
nest. All writes (log append, ingest, index rebuild) hold the lock; pure reads
(`get`, `verify_chain`) do not.

## 9. Extension points and public API

* **Public extension API of `Archive`** (Phase 2+ modules use only these):
  `locked()` (re-entrant write lock, context manager), `append_event(event,
  data, *, reindex=())` (lock must be held; event must be in
  `auditlog.EVENTS`; `reindex` names Belege whose index rows are rebuilt
  together with the entry, e.g. after `ocr_completed`), `log_entries()`,
  `log_head()`, `now()` (injectable clock), `beleg_dir(id)`, `settings()`
  (the `settings` object of `config.json`), `logged_sha256(id)`, `lock_held`.
  Read API for the GUI: `get()`, `list()`, `search(query, date_from=,
  date_to=, kategorie=, amount_min=, amount_max=, waehrung=, limit=)`;
  Phase 4: `archived_id_for_sha256(sha256)` (duplicate check before
  ingest), `paper_scan_confirmation(id)`, `confirm_paper_scan(id)`,
  `ingest(..., paper_scan_confirmed=True)`.
* **Hooks.** `Archive(post_ingest_steps=[...])`: callables `step(archive,
  result)` run after a successful ingest, outside the lock; exceptions become
  `IngestResult.warnings`, the ingest is never undone.
  `Archive(verify_checks=[...])`: callables `check(archive, chain) -> list[str]`
  run by `verify_log` after a successful chain check; a crashing check is
  reported as a problem (a check that silently does not run must never say
  "OK").
* **Wiring.** `app.open_archive()` / `app.init_archive()` attach one combined
  post-ingest step (RFC 3161 → OTS → text recognition → seal-if-due, each
  part best effort) and the seal verify check. `app.run_maintenance()` is the
  start-up routine (stamp pending, OTS stamp/upgrade, `ocr_pending`, seal if
  due). The network layer
  (`app.Network`: TSA transport, sleep, OTS calendar factory) is injectable.
  Plain `Archive.open()` (used by Phase-1 tests) has no network behaviour.
* **Phase 3 – OCR / full text.** Done, see §15.
* **GUI (Phase 4).** Done, see §16. Original plan: open archives through `app.py`; call
  `app.run_maintenance()` at every start (in a background thread: it can take
  15 s per Sectigo request, see §10.4, plus ~1 s OCR per Beleg without text);
  `open_file_path()` logs `beleg_opened`. Drop of a file: call
  `fulltext.prepare_file(path, archive)` (in a worker thread, ~1 s per photo)
  → `PreparedFile.suggestions` pre-fill the form (value, confidence, source
  line, alternatives); the following `ingest` reuses the cached text. Windows
  OCR works from worker threads (tested) and inside a PyInstaller build
  (§15.8). Search box → `archive.search()`; `snippet` marks hits with `[ ]`.
* **kDrive backup (Phase 5).** Done, see §17. (Original plan, kept: copy
  the root except `index.sqlite`, `archive.lock`, `staging/`, `abgeleitet/`;
  log, manifests, tokens, seals and `tsa-certs/` make a backup verifiable on
  its own; the off-site copy of `log/seals/` protects against deleting seals
  together with the log tail, §11.)
* **Phase 6 – done.** Full verification (§18), Prüfpaket (§19), yearly
  re-seal (§20), retention (§21). New public read API: `Archive.views()`
  (current views of all Belege straight from manifests + log, no index).
  `verify_log` / CLI `verify-log` stay as the quick chain check; the full
  check is `verification.verify_archive`.

## 10. RFC 3161 timestamps (Phase 2)

### 10.1 What is stamped

The SHA-256 of the exact bytes of `manifest.json`. The manifest contains the
original's SHA-256 and SHA-512, size, media type, all fields entered at
archiving time, `archived_at_*` and the log head before the ingest. One token
therefore proves original + metadata + log position at the TSA's `genTime`
(GeBüV Art. 9). Corrections made later (`metadata_corrected`) are log events;
they are covered by the log seals (§11), not by the Beleg's own tokens.

### 10.2 Request and validation (`tsa.py`)

Request: `TimeStampReq` v1, imprint SHA-256, random 64-bit nonce, `certReq =
true` (the TSA embeds its certificate chain, so the token verifies offline),
HTTP POST `application/timestamp-query`, no redirects, timeout from
`config.json` (default 10 s), response size limit 1 MiB, generic User-Agent
`Belegarchiv/<version>` (no user data).

A response is accepted only if **all** checks pass:

1. PKIStatus `granted` and a token present (a rejection is logged with the TSA's status text);
2. CMS SignedData with eContentType id-ct-TSTInfo;
3. message imprint = hash of our data (SHA-256/384/512 accepted on re-verification);
4. nonce = request nonce (fresh responses; stored tokens are re-verified without it);
5. exactly one SignerInfo; signed attributes: content-type = TSTInfo,
   message-digest = hash of the TSTInfo bytes, ESS signing-certificate(-v2)
   naming exactly the signer certificate; digest algorithm SHA-256/384/512;
6. signature over the signed attributes (RSA PKCS#1 v1.5, RSA-PSS, ECDSA);
7. signer certificate has a *critical* EKU containing id-kp-timeStamping;
8. certificate path signer → … → **pinned anchor** (§10.3): every link
   verified cryptographically (`verify_directly_issued_by`), issuers must be
   CAs (BasicConstraints, keyCertSign), every certificate valid at `genTime`;
9. `genTime` plausible against the PC clock: more than
   `clock_skew_warn_s` (300 s) apart → token kept, `clock_skew_detected`
   logged (this exposes a wrong PC clock; the TSA time is the trusted one);
   more than `clock_skew_reject_s` (24 h) apart → rejected as implausible.

Library choice: `asn1crypto` (parsing/encoding) + `cryptography` (all
cryptographic checks). `rfc3161-client` 1.0.9 was evaluated first but its
strict DER parser rejects the real DigiCert and Sectigo responses
(`InvalidSetOrdering` in `SignedData.certificates`), so it is not used.

Not checked: revocation (CRL/OCSP) of TSA certificates – `openssl ts -verify`
does not check it by default either; DigiCert/Sectigo publish revocation
information, a later phase may archive it (see §13).

### 10.3 TSAs and trust anchors

Defaults in `config.json` (`settings.timestamps.tsas`, editable):

| key | URL | role | why |
|---|---|---|---|
| `digicert` | `http://timestamp.digicert.com` | primary | Public, free, very high availability (used for Authenticode/code signing worldwide), WebTrust-audited CA, root in the Windows and Mozilla stores. HTTP is fine: the token is signed, the nonce prevents replay. |
| `sectigo` | `https://timestamp.sectigo.com` | primary | Second independent commercial CA (different company, keys and infrastructure), same properties. Asks automated clients to wait ≥ 15 s between requests → `min_interval_s: 15`. |
| `freetsa` | `https://freetsa.org/tsr` | fallback | Independent, free, but a private project without audit/SLA; only used when a primary fails, so that two tokens are still reached. |

All three were tested on 2026-12-06 (responses granted, nonce echoed,
certificates embedded, tokens verified with our code and with OpenSSL 4.1).
None of them is a *qualified* TSA under ZertES/eIDAS; GeBüV does not require
qualified timestamps, it requires that the time of storage cannot be falsified
unnoticed – two independent TSAs plus OTS satisfy that. A qualified TSA can be
added later as a custom TSA.

Trust anchors are **pinned in code** (`tsa_roots.py`), never taken from the
token, the network or `config.json`:

| key | anchor | SHA-256 fingerprint | source / cross-check |
|---|---|---|---|
| `digicert` | DigiCert Trusted Root G4 (self-signed, valid to 2038-01-15) | `552f7bdc…0ac89988` | Windows root store; tokens chain Responder 2026 1 → G4 TimeStamping RSA4096 SHA256 2025 CA1 → root |
| `sectigo` | USERTrust RSA Certification Authority (valid to 2038-01-18) | `e793c9b0…c3d4cbd2` | Windows root store; tokens chain Signer R37 → CA R41 → Root R46 (cross-signed by USERTrust, embedded) → USERTrust. The self-signed R46 is not in the Windows store. |
| `freetsa` | www.freetsa.org Root CA (self-signed, valid to 2041-03-07) | `a6379e7c…1d18aabc` | embedded in its tokens; identical to `https://freetsa.org/files/cacert.pem` (fetched over HTTPS) |

Path building prefers the pinned anchor over a cross-signed copy embedded in
the token (DigiCert embeds "Trusted Root G4" cross-signed by "Assured ID Root
CA"). Intermediates and signer certificates come from the token (and from
`tsa-certs/<key>/chain.pem` / `signers.pem` as untrusted helpers).
`tsa-certs/<key>/root.pem` is a copy of the pinned anchor for OpenSSL users;
for built-in keys the app ignores that file (editing it cannot make a forged
token valid) and `verify-timestamps` reports it if it differs from the pin. A
**custom TSA** (any other key in `config.json`) is trusted through
`tsa-certs/<key>/root.pem`, which has to be placed there deliberately by hand.

### 10.4 Flow, status and failure handling

* **After ingest** (post-ingest step): TSAs are tried in order primaries →
  fallbacks until `required_tokens` (2) different TSAs issued a token. Each
  accepted token: under the lock, `manifest.json.<key>.tsr` written with
  exclusive create + fsync + read-only, `chain.pem`/`signers.pem` updated, then
  `timestamp_obtained` logged. Each failure: `timestamp_failed`. Network
  requests run outside the lock.
* **Never blocking:** a TSA problem never fails or undoes the ingest; it
  becomes an `IngestResult` warning ("1 von 2 erhalten …"). Offline mode
  (`--offline` / `BELEGARCHIV_OFFLINE=1`) sends nothing and logs nothing.
* **Status** is derived from the log only: number of *different* TSAs with
  `timestamp_obtained` for the Beleg: 0 = `ausstehend` (rot), 1 = `teilweise`
  (gelb), ≥ 2 = `vollständig` (grün). OTS does not count.
* **Retry:** `stamp_pending()` (CLI `stamp-pending`, and `run_maintenance()`
  at every app start) processes every Beleg below 2 tokens. Before stamping,
  the manifest bytes are compared with `manifest_sha256` in the log: a modified
  manifest is **never** stamped (that would give a falsified record a trusted
  time); the problem is reported instead.
* **Circuit breaker:** within one run (one ingest, one `stamp_pending`) a TSA
  that was unreachable is not contacted again, so an offline backlog costs one
  timeout per TSA, not one per Beleg.
* **Sectigo spacing:** before a request to a TSA with `min_interval_s`, the
  time since the last request to it is taken from the process memory and from
  the log (last `timestamp_*`/`log_sealed` entry naming that TSA – works across
  processes); the stamper sleeps the remainder. Consequence: the first ingest
  of a day (which also seals the log) takes ~15 s longer.
* **Crash safety:** a token file without log entry (crash between write and
  log append) is shown by `verify-timestamps`; on the next stamping for that
  TSA it is moved to `staging/failed/` and replaced by a fresh, logged token.
  Two processes stamping the same Beleg: the second one sees the first one's
  log entry under the lock and discards its own token.

### 10.5 Offline re-verification

`verify-timestamps [ID]` re-checks every logged token against the **current**
manifest bytes and the pinned anchors (no network): file present, SHA-256 =
`tsr_sha256` from the log, full validation as in §10.2 except the nonce,
`genTime` = logged value; token files not mentioned in the log are reported;
OTS proofs are inspected (§12). A manifest changed after stamping fails every
token (message-imprint mismatch) – this is independent of the log.

## 11. Log seals

`seal_log()` writes `log/seals/<UTC-date>_seq<N>.json` (canonical JSON:
`schema`, `archive_uuid`, `seq` and `entry_hash` of the current log head,
`created_at_utc`), has it timestamped by the same TSAs (`<name>.<key>.tsr`,
read-only) and logs `log_sealed` {seq, entry_hash, seal_file, tsas}. A seal
without any token is deleted again (it would prove nothing); the failures are
logged as `timestamp_failed` with `target = seal`.

Policy (`seal_if_due`, called after every ingest, at app start and by the CLI
`seal`): seal when the log advanced since the last `log_sealed` entry **and**
the last seal is from an earlier UTC day (at most one automatic seal per day;
nothing new → no seal). `seal --force` always seals. After a failed attempt
the next automatic one waits `seals.retry_after_failure_s` (1 h) to keep the
log quiet while offline.

1.1, **seal on exit** (`seals.seal_on_exit`, via `app.seal_on_exit`): when
the GUI closes (after its background work) and after every CLI command that
advanced the log, entries newer than the last `log_sealed` are sealed at
once. Without it the last entries of a session stayed unsealed until the next
start - possibly weeks - and the time proof (§23) would flag them. To never
hold up quitting it requests **one** token (first TSA that answers, config
order), with `seals.on_exit_timeout_s` (5 s) per TSA, and skips a TSA whose
request spacing (Sectigo 15 s) would require waiting. Justification: one
valid token proves the existence of the log head at genTime as well as two;
the regular daily seal at the next start (due, because the exit seal itself
advanced the log) adds the second TSA for independence. Entries written by
sealing itself (`log_sealed`, `timestamp_failed`/`clock_skew_detected` with
`target = seal`; `seals.is_seal_bookkeeping`) never make a seal necessary
(otherwise every seal would call for the next one) and need no witness of
their own in the time proof; the same holds for the backup's receipts
(`backup_confirmed`, `backup_files_confirmed`, `backup_failed`;
`seals.needs_no_witness`) - otherwise every backup run would seal, the new
seal file would be pending for the next backup, and the backup's designed
"nothing new" state (§17.6) would never be reached. The retry rule (1 h after a failure) and
offline mode apply; failures are only logged, never raised.

Verification (`seals.verify_seals`, a `verify_checks` hook of `verify_log`):

1. every seal file on disk with at least one valid token must match the chain
   (`seq ≤ last seq` and the entry at `seq` has `entry_hash`) – otherwise
   "Protokoll wurde gekürzt" / "verändert". Seal files are found on disk, not
   via the log, so deleting the `log_sealed` entry together with the tail
   does not help an attacker *as long as the seal files stay*; deleting the
   seal files as well does (see the limits below);
2. every `log_sealed` entry must point to an existing seal file with the same
   seq/hash and unchanged token files (SHA-256 as logged, valid).

Seal files without a valid token are ignored (they prove nothing, so a forged
one cannot fail or pass the check). Remaining limits: entries appended *after*
the newest seal can be removed unnoticed by the seals (for `beleg_archived`
the Beleg-folder cross-check still catches it, unless the folder is removed
too). Worse, the newest seal files can be deleted *together with* their
`log_sealed` entries, the log rewritten from there and sealed again: the new
seals carry valid tokens with today's genTime, and if every rewritten entry
is younger than `timestamps.proof_grace_days` (7 days) the time proof (§23)
passes as well. The locally undetectable window is therefore up to the
grace period back, not just the current session - the seal on exit does not
shorten it. Detection needs evidence outside the PC: the kDrive copy (1.1.1:
`compare_remote` walks `log/`, `log/seals/`, `log/reseals/`, `archiv/` and
`pruefberichte/` completely; a seal or other evidence file only on the
kDrive, and a log month whose remote copy is not a prefix of the local one,
are Fehler, §23.4) - unless the owner also changed the copy in the own
kDrive account (the backup is not an independent witness, §17.1) - or an
earlier Prüfbericht/Prüfpaket kept outside the archive, whose log head
(seq, entry_hash) the rewritten chain no longer has.

A valid seal is also the **time witness** of the log up to its seq (§23).

## 12. OpenTimestamps (OTS)

Additional, organisation-independent proof anchored in the Bitcoin block
chain; survives the TSAs, their certificates and this application. Implemented
with the `opentimestamps` library (no external `ots` CLI, works in a packaged
.exe):

* **stamp** (post-ingest, and `stamp-pending` for Belege without proof):
  SHA-256(manifest) → append 16 random bytes → SHA-256 (privacy: the calendars
  never see the manifest hash) → submit to the public aggregators (config
  `ots.calendars`, the official client's defaults) → `manifest.json.ots` in the
  standard detached format (writable) → `ots_stamped`.
* **upgrade** (`stamp-pending`): for every pending attestation the calendar
  named in it is asked for the completed path; only calendars on the official
  whitelist (`*.calendar.opentimestamps.org`, `*.calendar.eternitywall.com`,
  `*.calendar.catallaxy.com`) are contacted, never a URL from a manipulated
  file. "Not yet in a block" (normal for some hours) is not a failure. When a
  Bitcoin attestation arrives, the file is rewritten atomically, set read-only
  and `ots_upgraded` {bitcoin_heights, ots_sha256} is logged.
* Failures: `ots_failed` (stage `stamp`/`upgrade`); never blocking, never
  required for the "vollständig" status.
* Limitation: verifying the Bitcoin attestation needs Bitcoin block headers.
  The app checks offline that the proof belongs to the current manifest and
  matches the logged hash, and lists the attestations; the final check is done
  with https://opentimestamps.org or `ots verify` (Pruefanleitung §4).

## 13. Long-term validity (10 years, Art. 958f OR)

* Tokens are validated at `genTime`, not "now": a TSA certificate expiring in
  2037/2038 does not invalidate older tokens in our verification. Plain
  `openssl ts -verify` checks validity at the current time; after expiry the
  auditor adds `-attime <genTime as Unix time>` (or `-no_check_time`), see
  Pruefanleitung.
* Algorithm or key compromise of a TSA within the retention period would
  devalue its tokens. Mitigations already in place: two independent TSAs and
  OTS. **Planned for Phase 6: yearly re-seal** – timestamp a document listing
  the hashes of all existing tokens and seals (an "archive timestamp" in the
  spirit of RFC 4998/ERS), with then-current algorithms. **Done in Phase 6,
  §20.** Not done: archiving revocation information (CRL/OCSP) of the TSA
  chains (§20.5).
* Pinned roots expire 2038–2041; before that, new anchors must be added to
  `tsa_roots.py` (old ones stay for old tokens).

## 14. Testing

Tests live outside the product folder (`Belegarchiv-dev/tests`), use pytest
`tmp_path` only, and a guard fails any test that resolves the productive
archive root. The clock is injected (`Archive(clock=...)`) to test month
boundaries deterministically.

Phase 2: offline tests must not use the network – an autouse guard blocks DNS
for non-local hosts. They use recorded real DigiCert/Sectigo/FreeTSA responses
(`tests/fixtures/real_tsa`, recorded with `tools/record_tsa_fixtures.py`) and a
local fake TSA (`tests/faketsa.py`: own CA hierarchy with `cryptography`,
responses built with `asn1crypto`, one defect per mode) plus fake OTS
calendars. Tests marked `network` hit the real services (< 15 requests per run)
and verify the stored tokens with the OpenSSL CLI; they are skipped with a
message when offline.

Phase 3: OCR tests run the real Windows OCR locally (no network; skipped if
Windows OCR is not installed). The real receipt photo is recognised once per
module; everything else uses small synthetic receipts rendered with Arial
(`helpers.make_text_image`), PDFs built by hand or with Pillow/pypdfium2, and
hand-made `TextResult`s for the search tests. OCR failures are simulated by
monkeypatching `ocr.create_engine` / `fulltext.extract_text`.
`tools/pyinstaller_ocr_probe.py` is the PyInstaller feasibility probe (§15.8).

Phase 4: GUI tests use `pytest-qt` with the Qt `offscreen` platform
(`QT_QPA_FONTDIR` = Windows fonts) and `BELEGARCHIV_OFFLINE=1`; `APPDATA` is
redirected to a temp folder by an autouse fixture, so the user's GUI settings
are never touched. The maintenance test uses the fake TSAs with an
artificially slow transport and checks that the Qt event loop keeps running.
The single-instance hand-over is tested with a real second process.
`install.ps1` is tested only with `-TargetDir/-DesktopDir/-SendToDir`
pointing into temp folders. `tools/make_screenshots.py` builds a demo archive
(fake TSAs) and saves the screenshots for review and for the manual;
`tools/make_icon.py` generated the application icon.

Phase 5: backup tests run against `tests/fakekdrive.py`, an in-memory
imitation of the kDrive REST API on 127.0.0.1 reproducing the verified
behaviour (§17.2: Bearer token, root id 1 not writable, private/team space by
`visibility`, paginated listings, 409 on an existing name, `conflict=version`
with `If-Match`/412, download, optional 302 redirect to another host name).
Every request is recorded; anything outside the five whitelisted requests
(DELETE, rename, move, copy, trash, version endpoints …) is refused *and
recorded* - every backup test asserts none was sent. Fault injection:
dropped/refused connections, errors with API codes once, 429 with
`Retry-After`, 5xx forever after N uploads, corrupted storage. The secret
store is an in-memory stand-in; one test round-trips a dummy entry through
the real Windows Credential Manager and removes it. Tests grep every file
below the temp folder and the fake's storage for the token.
`tools/kdrive_smoketest.py --testserver` runs the real-kDrive smoke test
against the same fake (dry run).
`tools/kdrive_smoketest.py` is the manual test against the real kDrive
(§17.10).

Phase 6: `test_verification.py` (every tampering/defect: byte flip,
manifest, missing original, missing/garbled token, extra file/folder,
truncated log, edited log line, deleted seal, edited report, read-only
attribute, unreadable JPEG/PNG/PDF, edited OCR text, backup pending/conflict,
kDrive comparison against `fakekdrive.py`, cancel, progress, schedule with
the fake clock), `test_reseal.py` (content, tokens, refusal, verification,
yearly and certificate-expiry triggers, backoff), `test_export.py` (contents,
CSV, sidecar, log, archive unchanged; **`pruefen.ps1` run with
`powershell.exe` (5.1) `-NoProfile -ExecutionPolicy Bypass -File` on extracted
packages**: clean passes - also with log lines holding quotes, backslashes,
control characters, emoji and a nested `entry_hash` - and each tampered
variant fails with its message; `pruefen.py` likewise), `test_cli_phase6.py`
(retention, `pruefen`, `pruefpaket`, `reseal`, `show`), `test_phase6_gui.py`
(verification dialog with progress/cancel/groups, export dialog, status bar,
detail retention, preview fix). `test_network.py::test_freetsa_fallback_works`
skips with a message when FreeTSA itself answers with a non-granted status
(December 2026: "rejection: Error during serial number generation"); our own
validation errors still fail it.

Phase 7 (1.0): `test_acceptance.py` - end-to-end acceptance and tamper
scenarios with system-level assertions (verification result and
`pruefen.ps1`/`pruefen.py` verdict on a Prüfpaket, with the checksum list
recomputed by the "attacker"): every manipulation of originals, manifests,
tokens, Beleg folders, log lines (edit/delete/insert/reorder, consistent
rewrite, truncation), seals, re-seals and reports; backdating with an
injected PC clock; remote tampering and local tampering vs. the fake kDrive;
the paper-disposal rule exhaustively and step by step; an offline day; the
restore after the loss of the PC. `PROTOKOLL` in that module describes each
scenario; `tools/make_testprotokoll.py` turns a real run (JUnit XML) into
`docs/Testprotokoll.md`. `test_notes.py` covers `note_added`.

## 15. Text recognition and full-text search (Phase 3)

### 15.1 Pipeline

`textextract.extract_text(path)` works on any accepted file (archived or
not; the format whitelist of `filetypes.py` applies):

* **PDF** – `pypdfium2` (Apache-2.0/BSD; PyMuPDF avoided because of AGPL).
  Per page the embedded text layer is used if it has at least `pdf_min_chars`
  (20) non-blank characters. Otherwise the page is rendered (grayscale,
  `pdf_dpi` 300, long side capped at 5000 px – a PDF made from a photo at
  72 dpi has a 4284 × 5712 pt page) and OCRed; a practically white page is
  recorded as `leer` without OCR. A text layer is not re-OCRed: for invoices
  it is exact, OCR would only add errors.
* **Images** – Pillow (+ `pillow-heif` for HEIC/HEIF), EXIF orientation
  applied. Every TIFF page is a page; of JPEG/PNG/HEIC only the main image
  (phone JPEGs are MPO files whose second "frame" is a gain map – OCRing it
  doubled the time and added garbage).
* **OCR** (`ocr.py`) – Windows' built-in `Windows.Media.Ocr` (Windows 10/11,
  offline, no installation; languages = installed Windows language packs,
  here de-DE and fr-FR). The first installed language of
  `settings.ocr.languages` (`de-DE, fr-FR, it-IT, en-US, en-GB`) is used; one
  language per run (the German recogniser also reads French/English
  receipts). Steps: grayscale + auto-contrast (1 % cut-off) → passes at
  long side 1800/2400/3000 px (`settings.ocr.scales`, capped at
  `OcrEngine.max_image_dimension` = 10000, small images enlarged at most
  3×) → visual rows rebuilt from the word boxes (grouped by vertical centre
  after undoing the reported text angle; Windows splits `TOTAL CHF …
  389.90` into separate "lines") → the pass with most plausible words is the
  primary reading, rows of the other passes that are not literally contained
  are inserted at their vertical position (alternative readings appear next to
  the garbled row). If fewer than 8 plausible words are read, the image is
  probed at 90°/270°/180° and the clearly best rotation is recognised again
  (sideways scans, PDFs made from phone photos ignoring EXIF).
* **Result** (`TextResult`): per-page text and method (`textlayer`, `ocr`,
  `leer`), engine, language, duration, settings fingerprint; full text =
  pages joined with `\f`. pywinrt's blocking `IAsyncOperation.get()` is used
  (works on the main thread and in worker threads; no asyncio needed).
* **OCR unavailable** (winrt packages missing, no configured language
  installed, Windows without the API): `OcrUnavailableError` with a German
  explanation (incl. where to install a language pack). PDFs with a text layer
  still work.

### 15.2 Derived data – why it is not evidence

The legal evidence (GeBüV Art. 2/3/9) is the original, bit-identical, with its
manifest, timestamps and log. Recognised text is *computed* from the original
and depends on the engine version; it is not a business record, it may be
wrong, and it can be recomputed at any time. Therefore:

* it is stored outside the evidence folders: `abgeleitet/ocr/YYYY/MM/<ID>.txt`
  (+ `.json` details), never in `archiv/…/<ID>/`, never in `manifest.json`;
  manifests and originals are never touched (tests compare all bytes below
  `archiv/` before/after every text operation);
* it is written with atomic replace (not write-once, not read-only) because
  `ocr --neu` replaces it by design;
* nevertheless every recognition is **logged** (`ocr_completed` with
  `text_sha256`), so it is traceable which text the search used, and a text
  file edited afterwards is detected (status "verändert", not indexed,
  regenerated by `ocr-pending`);
* before recognising an archived original its SHA-256 is compared with the
  log (and the manifest hash via `get()`): text is never derived from a
  modified file;
* `abgeleitet/` may be deleted completely; `ocr-pending` regenerates it.

### 15.3 Measurements on the real receipt (choice of preprocessing)

Test photo: thermal-paper receipt, 4284 × 5712 (EXIF-rotated MPO JPEG),
narrow receipt in a large photo, show-through from the back. Score = how many
of 25 reference tokens (place, total, date, UID number, VAT amount,
`TOTAL CHF` …) appear in the OCR text; Windows OCR de-DE, December 2026.

| Variant (single pass) | Score (mean over long sides 1500–3600 px) | Note |
|---|---|---|
| grayscale only | 11.1 / 25 | |
| grayscale + auto-contrast 1 % | **12.8 / 25** | kept |
| + background normalisation (divide by blurred max) | 12.8 / 25 (fast variant), ~13 (slow, 0.5–2 s extra) | no robust gain, not kept |
| + unsharp mask | 4–11 / 25 | worse |
| Otsu binarisation | 2–5 / 25 | much worse (thin thermal print breaks up) |
| level clipping against show-through | 1–9 / 25 | much worse |
| crop to the paper strip | 12–14 / 25 | no gain |

The resolution mattered more than any filter, non-monotonically (e.g.
auto-contrast: 9 at 1500 px, 16 at 1800 px, 11 at 2700 px): every resolution
reads different rows. Union of three passes (any 3 of 8 resolutions):
grayscale mean 16.0, **auto-contrast mean 17.8** (min 15, max 20). The final
pipeline (1800/2400/3000, row reconstruction, merge) finds **18 / 25**; still
missing are e.g. the bold condensed `TOTAL` and `TWINT` and the logo. Timing:
~1.0 s for the photo (decode + EXIF 0.12 s, three OCR passes incl. resizing
0.73 s); a synthetic 1000 × 620 receipt 0.2–0.4 s; a text-layer PDF a few ms.

### 15.4 Cache (pre-ingest OCR reused at ingest)

`TextCache` = `abgeleitet/ocr-cache/<sha256>.json` (whole `TextResult`). Key:
SHA-256 of the original **and** a settings fingerprint (pipeline version,
languages, resolutions, dpi, threshold) – a result is only reused for the
identical file with identical settings. `fulltext.prepare_file()` (GUI drop,
CLI `vorschlag`) fills it; the post-ingest step uses and deletes it.
Entries of files that were never archived are pruned after
`cache_max_age_days` (30) by `ocr_pending`. Cache files are written
atomically without the archive lock (not referenced by the log; the GUI must
not wait for a background maintenance run).

### 15.5 Flow, log, status, retry

* Post-ingest (after RFC 3161 and OTS, before the daily seal so the seal
  covers the OCR entry): cache or extraction → store → `ocr_completed`
  (`trigger = ingest`). Any failure → `ocr_failed` + German warning on the
  `IngestResult`; the ingest is never blocked or undone.
* Status (from the log + file check): `vorhanden` (newest `ocr_completed`
  and the file has its hash), `fehlgeschlagen` (only `ocr_failed` since),
  `ausstehend` (never tried, or the text file is missing/changed).
  `show` displays it with the first lines of text.
* `ocr_pending()` (CLI `ocr-pending`, part of `run_maintenance()` / app start
  and of `stamp-pending`): every Beleg not `vorhanden` is recognised
  (`trigger = nachgeholt`). A failure identical to the last logged one for
  that Beleg (typically "OCR not installed") is reported but not logged again,
  so an unchanged situation does not add log entries at every start.
* `ocr ID --neu` (`fulltext.rerun`): recognise again without cache, replace
  the file, `ocr_completed` with `trigger = neu` (the old hash stays in the
  log). A failing re-run logs `ocr_failed` and keeps the previous text.
* `settings.ocr.enabled = false` switches recognition off (nothing logged).
* `ocr_completed` is appended with `reindex=[id]`, so the index row gets the
  new text in the same step that advances the index head.

### 15.6 Field suggestions (`suggest.py`)

`suggest_fields(text)` → `belegdatum`, `betrag`, `waehrung`, `mwst_betrag`,
`mwst_satz`, `lieferant`, each with value (in the archive's input format),
confidence 0..1, source line(s), German reason and alternatives. Suggestions
only – the user confirms them; nothing is archived automatically. Rules
(transparent, no machine learning):

* amounts: `389.90`, `389,90`, `1'099.95`, `1’099.95`, `1.099,95`, `389.-`;
  dates (`05.12.2026`), UID numbers, percentages are not amounts;
* total: keyword on the line (`TOTAL`, `Total CHF`, `Gesamtbetrag`,
  `Rechnungsbetrag`, `zu zahlen`, `Montant total`, `TTC`, …) or on the line
  above; payment words (TWINT, Karte, Bar…) add, `Zwischentotal`, `Sie
  sparen`, `Rückgeld`, `Saldo`, `exkl.` subtract; repetitions and being the
  largest amount add;
* VAT: a Swiss rate r (8.1/2.6/3.8, older 7.7/2.5/3.7) is confirmed when an
  amount equal to `total × r / (100 + r)` (±0.01) occurs – robust even when
  OCR scrambles the VAT table; otherwise the `MWST/MwSt/TVA/IVA/VAT/USt` line
  is used with lower confidence (non-Swiss rates are flagged);
* date: `TT.MM.JJJJ`, `TT.MM.JJ`, ISO, `15. November 2026` / `15 novembre
  2026`; `Datum`/`Date` on the line add, `fällig`/`zahlbar bis`/`Garantie`
  subtract; implausible years and future dates are penalised;
* supplier: company name in front of a UID (`MUSTER HANDEL AG,
  CHE-123.456.789 MWST`, labels like `MWST-Nr.` stripped), known Swiss
  retailers/brands, web domain, a letterhead line with a legal form (AG, GmbH,
  Sàrl, SA, Genossenschaft…), else the first wordy line (low confidence).

Real test receipt (thermal-paper till receipt of a retail chain): date,
total, currency, VAT amount and rate are proposed correctly (date 0.75, total
0.95, currency 0.9, VAT 0.95); supplier: the legal entity printed next to the
UID (0.7, the VAT-registered issuer) – the shop's logo is not readable for
Windows OCR. The invented example receipt of the screenshots
(«Muster Elektronik AG», 05.12.2026, CHF 389.90, MWST 29.22 / 8.1 %): all six
values are proposed correctly.

### 15.7 Full-text index

FTS5 virtual table `belege_fts` in `index.sqlite` (schema version 2):
columns `id`, `datum` (ISO **and** `TT.MM.JJJJ`), `lieferant`, `betrag`
(+ currency), `kategorie`, `notiz`, `buchungsreferenz`, `ocr_text`;
tokenizer `unicode61 remove_diacritics 2` (case-insensitive; `Zurich` finds
`Zürich`, `cafe` finds `Café`); `ß` → `ss` and Swiss thousands separators
(`1'099.95` = `1099.95`) are folded on both sides. The rowid is derived from
the ID, so a row is replaced without lookup. Rows are written together with
`belege` (ingest, corrections, annotations, `ocr_completed` via `reindex`,
rebuild). The text column only contains a text whose file matches the logged
hash.

Query safety (`index.build_fts_query`): user input never reaches the FTS5
parser as syntax. Each whitespace-separated word is reduced to its token
characters and becomes a quoted prefix phrase (`389.90` → `"389 90"*`,
`Zür` → `"Zür"*`), all words must match (AND); text in double quotes is an
exact phrase. Quotes, `*`, `-`, `NEAR`, `AND/OR/NOT`, parentheses, column
filters, SQL fragments etc. cannot cause errors or change the meaning (tested
with a list of hostile inputs). Filters: Belegdatum range, Kategorie
(case-insensitive), Betrag range (compared as `Decimal`, never float),
Währung; without words only the filters apply. Hits: index row + `snippet`
(hit in `[ ]`) + `rank` (bm25).

### 15.8 PyInstaller (for Phase 4)

Checked on 2026-12-06 with PyInstaller 6.22.3 / Python 3.15.2:
`tools/pyinstaller_ocr_probe.py` built as `--onefile` (also without any
extra hooks/options) recognises the synthetic receipt and the real photo
inside the frozen exe exactly as in the venv (28 MB exe, ~4.8 s first start
incl. unpacking). The winrt projections are found by PyInstaller's import
analysis because `ocr.py` imports them in plain `from … import` statements.

### 15.9 Limitations

* Windows OCR quality on thermal receipts photographed with a phone is
  moderate (18 of 25 reference tokens on the test receipt); bold condensed
  fonts and logos are often missed. Search therefore relies on several
  readings per row; suggestions are deliberately cross-checked (VAT formula,
  repetitions).
* One OCR language per run; no handwriting; no table structure.
* The text of PDFs with a partial text layer (e.g. letterhead as image) only
  contains the text layer of that page.
* Supplier names are often the legal entity (e.g. the group behind a
  retail chain); the user decides.
* Search does not know transliterations (`Mueller` ≠ `Müller`) or
  synonyms.

## 16. Desktop GUI and Windows package (Phase 4)

### 16.1 Principles

* The GUI (`src/belegarchiv/gui/`, PySide6/Qt 6, German texts, Swiss formats
  `TT.MM.JJJJ` / `1'234.50`) is a **thin layer**: every archive operation is a
  call of the same library function the CLI uses (`app.open_archive`,
  `Archive.ingest/search/list/get/correct_metadata/set_buchungsreferenz/
  open_file_path/verify_log/confirm_paper_scan`, `fulltext.prepare_file`,
  `timestamps.verify_*`, `ots.inspect`, `seals.newest_seal`,
  `app.run_maintenance`). Validation messages come unchanged from
  `manifest.validate_field`. The GUI only formats and arranges.
* **No delete function** exists anywhere (retention 10 years). A wrong
  document is replaced by a new version (`supersedes`).
* The in-app preview renders the original for display and is **not logged**
  as an access (like the CLI `show`); opening the original in an external
  program ("Original öffnen") is logged as `beleg_opened`.

### 16.2 Modules

| Module | Responsibility |
|---|---|
| `launcher.py` | Entry points `main_gui` (`belegarchiv-gui`, `python -m belegarchiv.gui`, `Belegarchiv.exe`) and `main_console` (`belegarchiv-cli.exe`: CLI + `--selftest`); archive choice, single instance, lock check, exception hook (`%APPDATA%\Belegarchiv\belegarchiv-gui.log`) |
| `settings.py` | Per-user settings `%APPDATA%\Belegarchiv\settings.json` (§16.4) |
| `session.py` | `ArchiveSession`: opens one `Archive` per thread (§16.3) |
| `workers.py` | `TaskRunner`: functions in a `QThreadPool`, results/errors/progress delivered on the UI thread |
| `single_instance.py` | `QLocalServer`/`QLocalSocket` hand-over (§16.5) |
| `formatting.py`, `data.py` | Display formats, German labels for every log event, status maps, history of Lieferanten/Kategorien (no Qt) |
| `style.py`, `icons.py`, `widgets.py` | Style sheet for own elements (native Windows style otherwise), status dots painted at run time, date field, banners, inline errors |
| `preview.py` | Page preview (worker renders via `textextract.render_preview`, fit/zoom, pages) |
| `firstrun.py` | First start: create (`app.init_archive`) or open an archive |
| `mainwindow.py` | Drop zone, search + filters, table, status bar, menus, maintenance timer |
| `adddialog.py` | "Beleg erfassen" (§16.6) |
| `backupdialog.py` | Phase 5: "Backup (kDrive)…" settings dialog with connection test (§17.8) |
| `exportdialog.py` | Phase 6: "Prüfpaket erstellen…" (§19.4) |
| `detail.py` | Detail view and its actions |
| `dialogs.py` | Correction, Buchungsreferenz, 1.0: "Notiz ins Protokoll…" (`NoteDialog`), "Archiv prüfen" (Phase 6: full verification, §18.6), log viewer, help (renders `Benutzerhandbuch.md`), about |
| `selftest.py` | `--selftest` for packaged builds (§16.8) |
| `assets/belegarchiv.ico` | Application icon (generated once by `Belegarchiv-dev/tools/make_icon.py`) |

### 16.3 Threading model

* Everything that can take more than a moment runs in a worker of the
  window's `TaskRunner` (`QThreadPool`, max. 4 threads): ingest (timestamps
  up to ~15 s for the Sectigo spacing, plus seal), maintenance, OCR before
  ingest, duplicate check, verification, loading the log/detail data,
  preview rendering, and all writes (a write may have to wait for the lock).
  The UI thread only does index queries for the table (milliseconds).
* Worker functions never touch widgets. Each result/error/progress message
  is emitted by a small `QObject` (`_Relay`) that lives on the UI thread and
  is connected with itself as receiver; Qt therefore queues the callback into
  the UI thread's event loop (tested: callbacks run on the main thread).
* **One `Archive` object per thread.** `Archive` keeps a re-entrant lock
  depth counter per object that is not thread-safe; sharing one object would
  let a second thread believe it already holds the lock. `ArchiveSession.open()`
  creates a fresh object (cheap) in each task. Each object has its own
  handle on `archive.lock`; Windows byte-range locks exclude other handles of
  the same process, so a maintenance run and an ingest from the UI serialise
  their writes exactly like two processes (tested). Worker lock timeout
  15 s; the UI thread uses 1 s and retries the table refresh later.
* Concurrent maintenance and ingest are safe by the Phase-2/3 design (a
  token for a Beleg/TSA that another run already stored is discarded under
  the lock; see §10.4).
* **pdfium is not thread-safe.** All pdfium calls (text layer, page
  rendering for OCR, preview rendering) hold `textextract.PDFIUM_LOCK`; OCR of
  a rendered page runs outside the lock on a copy of the image.
* Stale results are ignored: a per-file token in the add dialog and a
  request counter in the preview drop callbacks of a file the user already
  left. Phase 6 fix: `TaskRunner.submit(..., owner=widget)` drops the
  callbacks of a task whose owner widget was deleted meanwhile
  (`shiboken6.isValid`); before, closing a detail dialog while its preview
  was still rendering raised "Internal C++ object already deleted" in the Qt
  event loop. Progress values may be objects (`verification.Progress`). Timers that touch widgets use a context object, so they die with the
  widget.
* Closing the main window while a task runs hides the window and ends the
  process when the runner is idle (a started ingest/timestamp request is
  finished, never cut off); a new start meanwhile shows the hidden window
  again (single instance).

### 16.4 Start-up, settings, maintenance

Archive root: `--root` > `BELEGARCHIV_ROOT` > `archive_root` in
`%APPDATA%\Belegarchiv\settings.json` > first-start dialog (proposal
`config.DEFAULT_ARCHIVE_ROOT` = `%USERPROFILE%\Documents\Belegarchiv`: in
the user's own profile, writable without admin rights, outside a
OneDrive-redirected Documents folder; only a proposal, an existing
installation keeps its saved folder). The CLI resolves the same way without
the dialog (`config.resolve_root`: `--root` > `BELEGARCHIV_ROOT` > saved
`archive_root` > default). A root that has no archive
(drive not connected, folder moved) opens the same dialog with an
explanation. The settings file (schema `belegarchiv.gui-settings/1`:
`archive_root`, `window_geometry`, unknown keys kept) is written atomically;
a damaged file is renamed `settings.json.defekt` and defaults are used. Only
a root chosen in the dialog is saved (not `--root`/environment).

The archive lock is per operation (§8), not per program. At start the GUI
probes it (`lock_is_free`); while another process holds it, a message
("…durch einen anderen Vorgang gesperrt…") offers *Erneut versuchen*,
*Trotzdem öffnen*, *Beenden*. Any write that cannot get the lock shows the
same explanation inline ("Es wurde nichts verändert").

`app.run_maintenance` runs in a worker 0.8 s after start and every 4 hours
(OTS proofs become final after some hours; the seal is daily); its new
`progress` callback is shown in the status bar, followed by a one-line
summary. Offline is reported as pending, never as an error dialog.

### 16.5 Single instance and file hand-over

Server name `belegarchiv-<sha256(user | lower(root))[:24]>` (a named pipe on
Windows; per user and archive). A start with file arguments (desktop
shortcut drop, "Senden an", command line) first connects to that server and
sends one JSON line `{"files": [absolute paths]}`; the running window adds
the files to its "Beleg erfassen" queue, comes to the front and answers
`ok`; the new process exits. Without files the running window is just
activated. If nobody answers within 1.5 s, the process becomes the primary
instance and listens itself.

### 16.6 "Beleg erfassen"

Per file: (1) worker: `filetypes.detect` + SHA-256 +
`Archive.archived_id_for_sha256` – a duplicate is shown immediately ("bereits
archiviert als …", button "Beleg anzeigen"), nothing is logged by the check;
(2) worker: `fulltext.prepare_file` (cached by SHA-256; the ingest reuses the
text) → suggestions fill only untouched fields, marked light yellow with
confidence, source line (tooltip) and clickable alternatives (confidence
≥ 0.1); (3) Lieferant: `suggest.rank_known_names` ranks names the user
entered before that fit the recognised text (≥ 60 % of their significant
words, or equal to the OCR value) above the OCR suggestion; the Kategorie
last used for that Lieferant is proposed; (4) Quelle default
`filetypes.default_source` (PDF → digital, image → photo of paper); paper
sources require the checkbox "Scan/Foto ist vollständig und gut lesbar …",
logged as `paper_scan_confirmed`; (5) inline validation with
`manifest.validate_field`, ingest in a worker, result view with the ID in
40 pt, "Nummer kopieren" (clipboard), timestamp state with an explanation
when pending/offline, and "Nummer auf dem Papierbeleg notieren" for paper.
Several files form a queue in one non-modal window ("Datei 2 von 3"); files
arriving meanwhile are appended. Enter archives (all other buttons have
`autoDefault` off).

### 16.7 Packaging and installation

* `packaging/belegarchiv.spec` (PyInstaller 6, **onedir**): one analysis of
  `packaging/belegarchiv_entry.py`, two executables in one folder sharing all
  libraries: `Belegarchiv.exe` (windowed, icon, version resource taken from `__version__`) and
  `belegarchiv-cli.exe` (console: CLI, `--selftest`); the entry script picks
  the mode from the executable name. Included explicitly: `winrt.*`
  projections, pillow-heif libraries, tzdata, the icon, the manual with its
  images (`docs/`); pypdfium2/cryptography/Qt via hooks. Excluded/pruned: QML,
  Quick, PDF, WebEngine, 3D, Multimedia, OpenGL (incl. `opengl32sw.dll`), TLS
  and network-information plugins (only a local pipe is used), all Qt
  translations except German `qtbase_de`/`qt_de`.
* `packaging/build.ps1` builds into `Belegarchiv-dev/dist` and `…/build`
  (refuses a dev folder inside the product folder), copies `install.ps1`
  next to the executables and runs the self-test of the built program.
* `packaging/install.ps1` (no admin rights): copies the build to
  `%LOCALAPPDATA%\Programs\Belegarchiv` (replacing a previous version
  completely), creates the desktop shortcut and the "Senden an" entry
  (`WScript.Shell`), idempotent; `-Uninstall` removes the program folder and
  only those shortcuts that point into it. Never touches the archive or
  `%APPDATA%\Belegarchiv`; refuses a target that looks like an archive or a
  foreign non-empty folder; refuses to run while the program is running.
  `-TargetDir/-DesktopDir/-SendToDir` overrides exist for tests.

### 16.8 Self-test

`Belegarchiv.exe --selftest [DATEI] [--report BERICHT]` /
`belegarchiv-cli.exe --selftest [DATEI]`: imports of all runtime libraries and
the pinned TSA roots, Windows OCR languages, a temporary archive (offline),
main window and add dialog built and rendered offscreen, text recognition +
suggestions of the given receipt (else a synthetic one), a scanned PDF made
from it (pdfium render + OCR), an offline ingest with paper confirmation and
`verify_log`; Phase 5: a dummy Credential Manager entry written, read and
deleted, and a backup of the temporary archive with the real kDrive API
client to a tiny in-memory imitation of the API on 127.0.0.1 (private space,
nested target folder, upload + confirmation, second run uploads nothing, a
grown log as new version, no other request); Phase 6: full verification
of the temporary archive (Prüfbericht written and logged), a Prüfpaket
exported, extracted and checked with `pruefen.ps1` under Windows PowerShell
5.1 (must pass; a copy with one flipped byte in an original must fail);
deletion of the temporary archive. Exit code 0 = OK. The
windowed exe has no console; its report goes to `--report`.

### 16.9 Limitations

* The preview of very large TIFF scans decodes all pages to find the page
  count (fine for receipts; slow for scans with dozens of pages).
* Suggestions and the Lieferant ranking are heuristics; the yellow marking
  and the mandatory review are the safeguard.
* The GUI does not edit `config.json` (TSAs, OCR languages); that stays a
  file for experts.
* No Start-menu entry is created (desktop shortcut and "Senden an" only).
* High-DPI: Qt 6 per-monitor scaling; tested at 100 % and offscreen only.

## 17. Off-site backup on Infomaniak kDrive (Phase 5)

### 17.1 Goal and principle: upload only

GeBüV Art. 9/10 require storage on suitable carriers that protect the
records against loss; one PC disk is not enough. Phase 5 keeps a second,
physically separate copy of every piece of evidence on the user's
Infomaniak kDrive (Swiss data centres). The remote copy has the archive's
own layout (§2) below a **target folder** - a path inside the private space
(default) or the team space, e.g. `Firma/Belegarchiv-Backup`, default
`Belegarchiv-Backup` - and is verifiable on its own with OpenSSL
(Pruefanleitung §6).

**Transport: the kDrive REST API (since 0.6.0).** Version 0.5.0 used
WebDAV. The user's plan (kSuite Standard) refuses WebDAV with HTTP 403;
Infomaniak documents WebDAV only for certain offers (FAQ 2409 "Connect to
kDrive via WebDAV", FAQ 2419 for Windows). The REST API works on that plan
with a personal API token (verified 2026-12-07, §17.2). WebDAV was removed
completely (`webdav.py`, its settings and tests; git history keeps them):
one transport is easier to keep correct.

**Upload only, never delete or overwrite evidence.** The remote copy is a
second copy that must survive a compromised PC: an attacker (or a bug) must
not be able to use the backup program to destroy it. It is **not an
independent witness** against the owner, though: it lives in the owner's own
kDrive account, where files can be deleted, replaced or restored from the
version history in the web interface without this program. Independent
witnesses are only the TSA tokens (genTime), OpenTimestamps and Prüfpakete
handed to third parties (Verfahrensdokumentation §6.6). Hence:

* `kdrive_api.py` can send exactly five requests (§17.3), enforced by a
  whitelist in `KDriveClient._request` before anything goes out; there is no
  code path for delete, move, rename, copy, trash, share or the version
  endpoints, although the API offers them (tests assert on the fake server
  that nothing else is ever sent);
* new files are uploaded with `conflict=error`, so the *server* refuses an
  existing name (HTTP 409 `file_already_exists_error`) even if our own check
  were wrong;
* a differing remote file is a **conflict** (logged, reported, never
  overwritten) except for the explicitly allowed growth/upgrade cases (§17.5),
  which upload a **new version** of the file (`conflict=version` + `If-Match`);
* nothing on the server is ever deleted; the connection test therefore
  creates a **new** tiny file `_verbindungstest/verbindungstest-<Zeit>.txt`
  per test (they accumulate only when the user explicitly tests).

Note: an API token with scope `drive` can technically delete files - the
protection is that *this program* never does, plus kDrive's own trash and
version history. Whoever has the token (or the user's Infomaniak login) can
change the drive; that is outside what an application can prevent.

### 17.2 kDrive API facts (verified 2026-12-07 on the user's drive, and documented)

Verified with `Belegarchiv-dev/tools/kdrive_api_check.py` on the user's
real drive:

* Base `https://api.infomaniak.com`, header `Authorization: Bearer <token>`;
  token created in the Infomaniak Manager (API tokens,
  `https://manager.infomaniak.com/v3/ng/profile/user/token/list`, FAQ 2582)
  with scope **drive**. Tokens are unlimited by default and deactivated after
  one year without use (FAQ 2582).
* `GET /3/drive/{id}/files/1` → 200 (root). The root is **not writable**
  (`POST …/files/1/directory` → 400 `permission_denied`). Its children
  (`GET /3/drive/{id}/files/1/files`) are the spaces: `Private` (id 5,
  `visibility` `is_private_space`) and `Common documents` (id 3,
  `is_team_space`). Names are localised, so spaces are found by `visibility`.
* `POST /3/drive/{id}/files/{parent}/directory` `{"name": …}` → 200,
  `data.id` = new folder (works in the private space).
* `POST /3/drive/{id}/upload?directory_id=&file_name=&total_size=` with the
  raw bytes (`application/octet-stream`) → 200, `data` = file object with
  `id`, `size` … but **no hash**. The same name again → **409**
  `file_already_exists_error` (create-only by default).
* `GET /2/drive/{id}/files/{file_id}/download` → 200, bytes with an identical
  SHA-256. Metadata: `GET /3/drive/{id}/files/{file_id}`.

Documented in Infomaniak's OpenAPI description
(`https://developer.infomaniak.com/openapi.json`, downloaded 2026-12-08;
operation `kDriveUploadV3` and the listing/metadata/download operations):

* upload parameter `conflict` = `error` (default, "An error is returned
  without creating the file"), `rename`, `version` ("Replace the content of
  the existing file (create a new version of the file)"); header `If-Match`
  = the file's ETag ("identifier for a specific version of file"; pattern
  16-32 hex digits), answered with **412** `file_concurrent_modification_error`
  when it no longer matches; `total_size` maximum **1 000 000 000** bytes
  ("Do not use this to upload a file larger than 1GB", larger files need
  upload sessions); optional `total_chunk_hash` (not used, see §17.11);
* `etag` and `hash` (xxh3, not SHA-256) are optional file fields returned
  with `with=etag` / `with=hash`;
* listings are paginated: `limit` (default **10**, max 1000), `cursor`,
  answer fields `cursor`, `has_more`;
* the download "may respond a 302 to actually download the requested content";
* rclone's official kDrive backend (v1.76, `backend/kdrive/kdrive.go`) uses
  the same `conflict=version` upload to update files and documents that
  "overwriting a file keeps the old content as a previous version".

Rate limit: **60 requests per minute**, "cannot be increased" (FAQ 2581
"Getting started guide Infomaniak API"). The OpenAPI description documents
the answer to an exceeded limit (429 + `Retry-After` seconds) only for its AI
endpoints; the client assumes the same for kDrive and also backs off on a 429
without `Retry-After`. File versions are kept
by kDrive per plan (FAQ 2384: kSuite Standard 100 versions for 120 days;
single versions can be marked "keep forever").

Not verified live (no token during development): `conflict=version`,
`If-Match`/412, `with=etag`, the 302 download, 429. The smoke test (§17.10)
checks the first three against the real service before the user relies on
them.

### 17.3 API client (`kdrive_api.py`)

Standard library only (`urllib.request`, `ssl.create_default_context()` -
certificate and host-name verification always on, Windows trust store;
works unchanged in the PyInstaller build). Whitelisted requests:

| Method | Path | Use |
|---|---|---|
| GET | `/3/drive/{id}/files/{file_id}` | metadata; `with=etag` for the ETag before a new version |
| GET | `/3/drive/{id}/files/{dir_id}/files` | listing, `limit=1000`, all `cursor` pages |
| POST | `/3/drive/{id}/files/{dir_id}/directory` | create one folder |
| POST | `/3/drive/{id}/upload` | `conflict=error` (create only) or `conflict=version` + `If-Match` |
| GET | `/2/drive/{id}/files/{file_id}/download` | content (upload confirmation, comparison) |

Robustness: timeout per request (`settings.backup.timeout_s`, 60 s); a
client-side **sliding one-minute window** shared by all clients of the
process keeps below `requests_per_minute` (55, Infomaniak allows 60);
retries (`retries`, 3) with exponential backoff 1/2/4 s for network errors,
timeouts and HTTP 500/502/503/504; HTTP 429 waits `Retry-After` (capped at
120 s; 30 s if absent). No retry for certificate errors or 4xx. urllib's
automatic redirects are switched off (they would copy the `Authorization`
header to any host); only downloads follow a redirect (max. 3), and the
token is sent only if the target is the API origin itself; non-https
targets are refused. `http://` only for `localhost`/`127.0.0.1`/`::1`
(tests, self-test). A file above 1 000 000 000 bytes is refused before
sending ("Datei zu gross für das Hochladen über die kDrive-API"). Errors are
German, parsed from the API's `{"result":"error","error":{"code":…}}`: 401 →
"API-Token ungültig oder abgelaufen"; 403 or `permission_denied` /
`access_denied` / `forbidden_error` / … → "Keine Berechtigung (Token braucht
den Bereich 'drive' bzw. Zielordner prüfen)"; 404 on the root listing →
"kDrive-ID nicht gefunden"; 409, 412, 413, 429, `quota_exceeded_error`,
`drive_is_in_maintenance_error`, 5xx, network ("kDrive nicht erreichbar …
keine Internetverbindung?"), TLS. The token never appears in a message.

**Path layer `KDriveFolder`** (what `backup.py` uses; paths relative to
the target folder): `open()` lists the root, picks the space by
`visibility`, then resolves the target folder **segment by segment by
listing the children and matching the exact name** (both sides NFC
normalised - a folder created on a Mac with a decomposed umlaut is found),
creating missing segments; a segment that is a file is an error. Below the
target folder the same for `archiv/2026/12/<id>`. Folder ids and listings
are cached **in memory for one run** (no cache file: nothing can go stale
between runs; the cost is a few listing requests per run). If a cached id
vanished during the run (HTTP 404, e.g. `upload_destination_not_found_error`
or a listing of a deleted folder), the cache is dropped and the operation
resolved again once. Operations: `list_dir`, `ensure_dir`, `stat`,
`create` (create-only), `replace` (new version with `If-Match`), `etag`,
`read`. `read_only` (used by `backup-vergleich`) makes every creating
operation impossible - a comparison never creates the target folder.

### 17.4 Credentials (`credentials.py`)

The API token lives in the **Windows Credential Manager** (generic
credential, target `Belegarchiv:kDrive-API:<kDrive-ID>`, user field
`API-Token`, persistence "local machine" = this Windows user on this PC,
DPAPI-encrypted by Windows), accessed with `CredWriteW/CredReadW/CredDeleteW`
through `ctypes` - chosen over `keyring` because it needs no extra packages
(`keyring` pulls in `pywin32-ctypes`/`jaraco.*` and backend discovery via
entry points, a known PyInstaller pitfall). Verified in the frozen build by
the self-test (dummy entry written, read, deleted). `config.json`
(`settings.backup`) holds only `drive_id`, `space` (`private`/`team`),
`folder` and tuning values (`timeout_s`, `retries`, `requests_per_minute`,
`after_ingest`); the token is never written to `config.json`, the log, the
GUI settings or any report (tests grep all files). `backup_configured` logs
`{drive_id, space, folder}`. Setting up the backup again removes the 0.5.0
WebDAV leftovers (`url`, `username`, `remote_folder`, `conditional_put` in
`config.json`, the `Belegarchiv:kDrive:<user>@<host>` app password) and the
token of a previously configured other drive.

### 17.5 What is uploaded, with which rule

| Local file | Rule | Remote differs → |
|---|---|---|
| original, `manifest.json`, `manifest.json.<tsa>.tsr` | immutable | conflict |
| `log/seals/*.json` + `*.tsr` (only seals logged in `log_sealed`) | immutable | conflict |
| `manifest.json.ots` | OTS upgrade | new version only if the remote file's SHA-256 is an **earlier logged** version of this Beleg's proof (`ots_stamped`/`ots_upgraded`) **and** the local file has the same stamped digest and contains every attestation of the remote one plus more (`backup.ots_is_upgrade`); else conflict |
| `log/YYYY-MM.jsonl` | append-only | new version only if the remote content is a byte-prefix of the local file (log grew); a diverged or *longer* remote (local log truncated!) is a conflict |
| `tsa-certs/<tsa>/*.pem` | append-only | as for the log (`chain.pem`/`signers.pem` only ever get certificates appended, §10.3) |
| `config.json` | replaceable | new version (settings, not evidence) |

**Mutable files: new version of the same file (decision 0.6.0).** Four
kinds of files legitimately change: the current log month, the TSA
certificate files, an OTS proof (pending → Bitcoin) and `config.json`.
Considered: (a) the documented `conflict=version` upload, (b) never replacing
anything and uploading immutable snapshots instead (e.g. `log/2026-12.jsonl`
once the month is closed plus `log/laufend/2026-12_bis-seq-000123.jsonl`,
`manifest.json.ots.v2`, dated `config.json` copies). Chosen: **(a)**, because

1. it is documented in Infomaniak's official API description and used by
   rclone's official kDrive backend for exactly this purpose; kDrive keeps the
   previous content as a file version;
2. the rules make it lossless regardless of kDrive's version retention: the
   new content always *contains* the old one (byte-prefix for log and
   certificates, superset of attestations for OTS), and is uploaded only
   after the old one was downloaded and checked; both hashes are in the
   hash-chained log (`backup_confirmed` / `backup_files_confirmed` record
   `replaced_sha256`);
3. `If-Match` with the ETag read *before* the download makes it a
   compare-and-swap: if the remote file changed after our check, the server
   refuses (412) and nothing is overwritten - the next run checks again;
4. the remote copy keeps exactly the archive layout: an auditor or a restore
   needs no knowledge of snapshot names (Pruefanleitung §6), `ots verify
   manifest.json.ots` works with the standard name, and the number of remote
   files stays equal to the number of local files;
5. (b) would add several files per log month and a reassembly rule for the
   restorer - more room for mistakes than a documented server feature.

Immutable files are never uploaded with `conflict=version`. If the ETag is
not delivered (`with=etag` refused or missing), the new version is uploaded
without `If-Match` (the content check just before still applies); the smoke
test reports whether the ETag is available. If `conflict=version` should not
work on the real service, the affected file is reported as failed (never
silently skipped) and stays pending - the immutable evidence is not
affected.

Not uploaded: `index.sqlite` (cache, rebuilt from the log), `archive.lock`,
`staging/` (temporary copies, failed ingests for analysis), `abgeleitet/`
(recognised text and OCR cache: derived data, not evidence, regenerable
with `ocr-pending`, §15.2), `*.tmp` leftovers, unlogged token/seal files
(crash leftovers: not evidence until logged).

Before an evidence file is uploaded its SHA-256 is compared with the hash in
the log (original: `beleg_archived.sha256`, manifest: `manifest_sha256`,
tokens: `tsr_sha256`, OTS: newest `ots_sha256`, seal tokens: `log_sealed`):
a locally modified file is never "backed up" (reported as failure with
"Archiv prüfen").

### 17.6 Confirmation, state, log events

A file counts as backed up only after the upload **and** a download returning
identical bytes (SHA-256; the API returns no SHA-256); a file found already
on the server counts after size + downloaded SHA-256 match. Confirmations
are logged per Beleg (`backup_confirmed`) and for the other files
(`backup_files_confirmed`); a run logs what it confirmed even when it stops
halfway (partial progress counts, the next run continues). The backup state
is derived **only from the log** (`backup.BackupLog`): per Beleg the
required hashes (original, manifest, every logged token, newest OTS) minus
the confirmed hashes; per path the newest confirmation; open conflicts
(until a later confirmation of that path); the newest unresolved failure per
target. No local state file.

Run (`backup.run_backup`): plan pending files from the log (and hashes of
the small non-Beleg files); if nothing is pending the server is **not
contacted** and nothing is logged; else read the token, open the drive
(space, target folder - created if missing) and refuse to continue if its
`config.json` names another `archive_uuid`; then per Beleg (listing each
remote folder once, creating missing folders), then
seals/certificates/config, then the log months **last** (so they contain
this run's entries). A name that exists although the listing did not show
it (409 on create: another process, or a retried upload whose first answer
was lost) is compared like a listed file. Fatal problems (401, unreachable
or 429 after retries, unknown drive, missing space, target is a file,
foreign archive, quota exceeded, drive in maintenance) stop the run with one
`backup_failed` (`target` `verbindung`/`zugangsdaten`); file-level problems
(local integrity, 403/413 on one file, 412, size limit, failed
confirmation) are logged per path and the run continues. One run per
archive and process at a time (in-process lock; the post-ingest backup
waits up to 120 s for a running maintenance backup); a second process is
harmless (confirmations are re-checked under the archive lock before
logging, duplicates are skipped; the rate window is per process).

**No endless cycle, no log spam.** Every confirmation appends to the log,
which changes the newest log month file, which would make it "pending"
again forever. Rule: the newest month file is not pending when it equals the
confirmed content plus nothing but `backup_*` entries; older month files
must be complete remotely (the chain continues in the next file, so a
remote December missing its last backup entries would show a seq gap). The
next run with real news (a new Beleg, a correction, an opened original …)
uploads the newest file completely (as a new version). An unchanged failure
(same target and text as the last unresolved one) or an unchanged conflict
(same path and hashes) is reported but not logged again - same pattern as
`ocr_failed` (§15.5). A backup that was never set up logs nothing at all;
offline mode (`BELEGARCHIV_OFFLINE`) sends and logs nothing.

Requests: a new Beleg costs about 12 requests (folder listing/creation,
5 uploads, 5 confirmation downloads) plus the log; with 55 per minute the
first backup of a large archive takes a while (≈ 5 Belege per minute, in the
background); afterwards only new files are sent.

### 17.7 Triggers

* Post-ingest: the last part of the combined step (after timestamps, OTS,
  OCR, seal - so tokens, proof and seal go up with the Beleg); only the new
  Beleg plus seals/certificates/config/log. Problems become an
  `IngestResult` warning, the ingest is never affected; timestamps still
  pending → what exists is uploaded, the tokens follow in a later run.
  `settings.backup.after_ingest = false` switches this off.
* `app.run_maintenance` (GUI start, every 4 h, CLI `stamp-pending`): last
  step, everything pending.
* Manual: GUI "Jetzt sichern" (menu Archiv and toolbar), CLI `backup`.

### 17.8 GUI and CLI

GUI: menu Archiv → "Backup (kDrive)…" (`backupdialog.py`: kDrive-ID - a
pasted web address is accepted -, Bereich Privat / Gemeinsame Dokumente,
"Zielordner (Pfad im gewählten Bereich)" with the example
`Firma/Belegarchiv-Backup`, API token - password field, never shown,
empty = keep the stored one -, help text on creating the token and finding
the ID; "Verbindung testen" = `backup.check_connection` in a worker: root
listing, space, target folder found/created, foreign-archive check, a new
test file uploaded create-only, downloaded and compared, size checked;
"Speichern" / "Speichern und jetzt sichern" = `backup.configure` in a
worker, then optionally "Jetzt sichern"); status-bar label (not configured →
one friendly link "einrichten…", no error; else "Backup: aktuell / n
Beleg(e) ausstehend / n Konflikt(e)", tooltip with target, last success,
last error); table columns "Backup" and "Papier", filter "Papier" (alle /
entsorgbar / aufbewahren); detail tab "Backup & Papier" (disposal status
with reasons, every required file with its confirmation time); the "Beleg
erfassen" result view shows the backup and disposal state and refreshes
after a maintenance/backup run. All network work runs in `TaskRunner`
workers.

CLI: `backup-einrichten [--kdrive-id] [--bereich privat|gemeinsam]
[--ordner PFAD] [--ohne-test]` (asks for missing values, token via
`getpass`, connection test before saving unless `--ohne-test`), `backup`,
`backup-status` (local, no network), `backup-vergleich [--hashes] [--alle]`
(read-only, never creates anything: missing / 1.0: deleted on the kDrive
although confirmed / same size or identical / different / older state of an
append-only file / only on kDrive; exit 3 if anything differs or was deleted,
1.1.1: or if an evidence file is only on the kDrive); `show` and `add` print backup and disposal lines;
`stamp-pending` the backup summary.

**Local sync folder.** The kDrive desktop app syncs the private space to the
PC (e.g. `C:\Users\<Name>\kDrive <Konto>\`), so the target folder also
appears there. Changes made there propagate to the cloud copy. The program
never reads or writes that folder (it talks to the API only), and the
manual tells the user never to touch it (option "online only"); a change
there is found by `backup-vergleich --hashes`, or as a conflict when the
file is next compared - not by "Archiv prüfen", which checks the local
archive only.

### 17.9 "Papieroriginal darf entsorgt werden"

`backup.disposal_status(archive, id)` (log + current source only, cheap;
`disposal_from_state` is the pure rule) - allowed only if **all** hold:

1. current source is `scan_papier` or `foto_papier` (else "digital", no paper);
2. `paper_scan_confirmed` is logged;
3. timestamps complete (tokens of ≥ `required_tokens` different TSAs);
4. backup configured and confirmed (log) for the original, the manifest and
   at least `required_tokens` of the Beleg's `.tsr` files (the OTS proof is
   not required, like for the timestamp status).

Otherwise the German reasons are listed ("Scan/Foto ist noch nicht als
vollständig und lesbar bestätigt", "Zeitstempel noch nicht vollständig (1
von 2)", "Backup auf kDrive ist nicht eingerichtet", "Backup auf kDrive noch
nicht bestätigt für: Original, Manifest, Zeitstempel (0 von 2 gesichert)").
Shown in the result view, the table column, the detail tab, CLI `show`/`add`.

### 17.10 Real kDrive smoke test

`Belegarchiv-dev/tools/kdrive_smoketest.py` (dev only, never run by the test
suite): takes the token from the Credential Manager entry of the configured
drive or prompts for it (`getpass`, kept in memory only), uses a **new**
folder `Belegarchiv-Test-<Zeit>` in the private space (or `--ordner PFAD`),
runs "Verbindung testen", probes the API in `_probe/` (nested folders with
space/hyphen/umlaut, upload + download SHA-256, 409 for an existing name,
ETag available, new version with the right `If-Match` accepted and with a
wrong one refused - 412), creates a temporary archive, ingests the real
test receipt (real TSAs unless `--ohne-zeitstempel`), checks the post-ingest
backup, a second run without any request, log growth uploaded as exactly one
new version equal to the local state, `backup-vergleich --hashes`, the
disposal status and that the token is in no file. It never deletes
anything; the test folder stays on the kDrive and is removed by hand.
`--testserver` runs it against the local fake API (dry run). See
`README-dev.md`. The older `tools/kdrive_diagnose.py` (WebDAV) was removed;
`tools/kdrive_api_check.py` (the read/write check that established §17.2)
stays.

### 17.11 Limitations

* Files confirmed once are not re-downloaded by every run; a change made
  directly on the kDrive (web, or the local kDrive sync folder) is only found
  by `backup-vergleich --hashes` (recommended yearly and before an audit).
  kDrive's own version history and trash are additional protection outside
  this app.
* A failed confirmation after our own upload leaves the wrong file on the
  server; later runs report it as a conflict (never overwritten) and it has
  to be resolved by hand (kDrive version history).
* Restore is manual (download the folder from kDrive); no restore command.
* Whole files are held in memory for upload/verification; single uploads up
  to 1 000 000 000 bytes (API limit) - no chunked upload sessions (receipts
  are ≤ ~20 MB).
* `total_chunk_hash` (server-side hash check of an upload) and `client_token`
  (idempotent retries) are documented but not used: the download + SHA-256
  confirmation already covers integrity, and a lost upload answer is handled
  by the 409 path; each unverified parameter would be one more way for the
  backup to fail.
* Not verified against the real service (no token during development):
  `conflict=version`, `If-Match`/412, `with=etag` (the smoke test checks
  them), the download redirect and the exact 429 behaviour.
* The rate window is per process: the GUI and a simultaneous CLI backup could
  together exceed 60 requests per minute; the 429 handling then slows down.
* An API token can do more than this program uses (delete, share); its
  protection is the Credential Manager (this Windows user only).

## 18. Full verification and Prüfbericht (Phase 6)

### 18.1 Goal

GeBüV Art. 10 asks for regular checks of the integrity and readability of
records kept on changeable media. `verification.verify_archive` is the one
entry point (CLI `pruefen`, GUI "Archiv prüfen", maintenance). It reads
files and the log only; the archive is changed only by writing the
Prüfbericht and logging `archive_verified`. It runs without the archive
lock (hashing all originals may take minutes); only the report + log entry
are written under the lock. A Beleg archived by another process during the
check is not reported as an orphan (the folder check re-reads the log at the
end).

### 18.2 What is checked

`evidence.py` defines the evidence files and what the log expects of them
(single source for verification, re-seal and export):

| File | Expected |
|---|---|
| original | SHA-256 from `beleg_archived` |
| `manifest.json` | `manifest_sha256` from `beleg_archived` |
| `manifest.json.<tsa>.tsr` | `tsr_sha256` from `timestamp_obtained` |
| `manifest.json.ots` | newest `ots_sha256` (earlier logged versions are legitimate predecessors) |
| `log/YYYY-MM.jsonl`, `tsa-certs/*/*.pem` | append-only (hash chain / prefix) |
| seals, re-seals + tokens | `log_sealed` / `archive_resealed` |
| Prüfberichte | `report_files` of `archive_verified` |

Checks and severities (`Fehler` = evidence changed, missing or unreadable;
`Warnung` = anomaly without loss of evidence; `Hinweis` = normal transient
state; `OK`):

| Area | Check | Severity if not ok |
|---|---|---|
| Log | `verify_chain` (seq, prev_hash, entry hash, canonical bytes, events); unparsable lines | Fehler |
| Log folder | unexpected files in `log/`, `log/reseals/` | Warnung |
| PC clock (1.0) | log entries whose `ts_utc` lies more than `clock_skew_warn_s` (300 s) *before* an earlier entry (PC clock set back, e.g. a backdating attempt; one finding per contiguous phase, naming the Belege archived meanwhile); every logged `clock_skew_detected` | Warnung |
| Seals | `seals.verify_seals` (truncation/rewrite up to the newest seal, missing/changed seal files and tokens); skipped (Hinweis) if the chain is broken | Fehler |
| Seals | seal files not in the log; seal files writable | Warnung |
| Re-seals | §20.4 | Fehler / Warnung |
| Prüfberichte | logged report missing or changed; 1.1.1: a report (.json, logged or not) whose `log_head` (seq, entry_hash) is no longer in the chain (log truncated or rewritten after it) | Fehler; unlogged report file, writable report: Warnung |
| Beleg | folder missing; manifest missing/changed/inconsistent with the log entry or `log_head_at_ingest` | Fehler |
| Beleg | original missing; SHA-256 ≠ log or manifest; **SHA-512** ≠ manifest; size | Fehler |
| Beleg | every logged token re-verified offline (pinned anchors, certificates valid at genTime, imprint = current manifest bytes, genTime = log) | Fehler |
| Beleg | token file not in the log | Warnung |
| Beleg | OTS file ≠ logged hash, unparsable, not for the current manifest | Fehler; pending attestation: Hinweis; unlogged OTS file: Warnung |
| Beleg | **readability** (Art. 6): content matches the manifest's media type; PDF opens with pdfium and **every page renders** (tiny bitmap, max. 500 pages); images decode completely with Pillow (`load()`; all TIFF pages, HEIC via pillow-heif) | Fehler |
| Beleg | read-only attribute missing (original, manifest, tokens, upgraded OTS) - tamper *evidence* comes from the hashes | Warnung |
| Beleg | unexpected files in the Beleg folder | Warnung |
| Beleg | derived OCR text ≠ logged `text_sha256` (not evidence, §15.2) | Warnung; missing: Hinweis |
| Beleg | fewer than `required_tokens` tokens | Hinweis |
| Beleg (1.0) | the number's `YYYY-MM` ≠ month of `archived_at_local` (only possible by forging manifest + log; the tokens fail too) | Fehler |
| Beleg (1.0) | "Zeitangaben": earliest valid genTime more than `clock_skew_reject_s` (24 h) after `archived_at_utc` (stamped later, e.g. offline: the time of storage is proven from genTime) | Hinweis; genTime more than 300 s *before* `archived_at_utc` (PC clock ahead) or archived while the clock ran backwards: Warnung |
| Beleg (1.1) | "Zeitnachweis": earliest valid genTime more than `proof_grace_days` (7) after `archived_at_utc`, or no valid token and `archived_at_utc` older than that (§23) | Warnung "Archivierungszeit nicht nachgewiesen" |
| Log (1.1) | "Zeitnachweis": every entry witnessed by a seal, re-seal or Beleg token within `proof_grace_days`; unsealed entries older than that (§23) | Warnung per contiguous stretch (max. 10 + summary); summary line `time_proof` at the top of the report |
| Beleg | backup (log only): open conflict | Warnung; not yet confirmed: Hinweis |
| `archiv/` | folder without `beleg_archived` | Fehler; misplaced folder: Fehler; orphan folder logged as `ingest_failed`: Hinweis; unexpected files: Warnung |
| Root | unknown entries in the archive root | Hinweis |
| Certificates | `tsa-certs/<key>/root.pem` ≠ pin | Fehler; certificates expiring within 730 days: Hinweis |
| Backup | not configured; files pending; last failure | Hinweis; non-Beleg conflicts: Warnung |
| kDrive (optional) | `backup.compare_remote(hashes=True)`: remote file differs; 1.0: a file the log records as confirmed is missing on the kDrive (`auf kDrive gelöscht` - the backup never re-uploads a confirmed file by itself); 1.1.1: an evidence file (log month, seal, re-seal, Prüfbericht, original/manifest/token/OTS) only on the kDrive - the local log no longer names it | Fehler; other files only on kDrive: Warnung; not yet uploaded / older remote: Hinweis; comparison impossible (offline, no token): Warnung |
| Config (1.1.1) | `timestamps.proof_grace_days` ≠ 7 in config.json (clamped to 1-30 days) | Warnung "Zeitnachweis" |

Each file is hashed once per run (`_Files` cache, also used by the re-seal
checks). Progress (`Progress(done, total, text)`) is reported per step and
per Beleg (and per file during the kDrive comparison); `cancel` (callable or
`threading.Event`) is polled between steps. A cancelled run writes and logs
nothing.

### 18.3 Prüfbericht

`pruefberichte/YYYY/YYYY-MM-DD_HHMMSS_pruefbericht.txt` (Zurich time of the
end; `-2`, `-3` … if the name exists) and `.json`, both write-once and
read-only. The text report (German) has: verdict ("BESTANDEN", 1.1:
"BESTANDEN MIT WARNUNGEN" when there are Warnungen - naming a time proof with
gaps -, "NICHT BESTANDEN"), time span, scope, app version, archive UUID, log
head, statistics, 1.1: the line "Zeitnachweis: Protokoll lückenlos zeitlich
nachgewiesen seit …", legal basis, the meaning of the severities, all Fehler/Warnungen/Hinweise, the OK checks, and per Beleg
(Belegdatum, retention date, Lieferant) every single check. The JSON
(`belegarchiv.pruefbericht/1`) holds the same data. `archive_verified`
records the SHA-256 of both files, so they are evidence of the regular checks
themselves: they are part of every later verification, of the re-seal and of
the backup (immutable, hash from the log, §17.5). If the log cannot take the
entry (corrupt tail), the report stays and the result carries `log_error`.

### 18.4 Schedule

`verification_due` (settings `verification`: `local_interval_days` 30,
`remote_interval_days` 365, `enabled`): local check due when the last
`archive_verified` - or, if there is none, the creation of the archive - is
older than 30 days; kDrive comparison due when the backup is configured and
the last check with scope `lokal+kdrive` - or the set-up of the backup - is
older than 365 days (and the PC is online). `run_maintenance` runs it after
the OCR and the re-seal and before the seal and the backup, so the new report
is sealed and uploaded in the same run. A brand-new archive is first checked
after 30 days (decision: a check of an empty archive at its first start
proves nothing; "Archiv prüfen" works any time).

### 18.5 CLI

`pruefen [--kdrive]`: runs the check, prints all findings and the report
paths; exit 0 (no Fehler) / 3 (Fehler). `pruefen --bericht-nur-anzeigen`:
prints the newest saved report without checking (exit 3 if that report had
Fehler).

### 18.6 GUI

"Archiv prüfen" (`dialogs.VerifyDialog`): option "inkl. kDrive-Vergleich"
(only when the backup is configured and online), "Prüfung starten", a
progress bar with the current step, "Abbrechen", the verdict, a tree grouped
by severity (Fehler and Warnungen expanded), "Bericht öffnen" (`os.startfile`
on the .txt), "Ordner der Prüfberichte". The check runs in a `TaskRunner`
worker with `owner=dialog`. Status bar: "Letzte Prüfung: <Datum> – in
Ordnung / n FEHLER gefunden – bitte «Archiv prüfen»" from the newest
`archive_verified` (red and bold after errors); the maintenance summary
mentions an automatic check.

## 19. Prüfpaket – audit export (Phase 6)

### 19.1 Contents

`export.create_pruefpaket(archive, target_dir, selection, as_zip=True,
verify_first=False, …)`; ZIP with the files at the top level (Windows "Alle
extrahieren" creates the folder named after the ZIP) or a folder:

```
LIESMICH.txt, INHALT.csv, pruefen.ps1, pruefen.py, Pruefanleitung.md, Pruefanleitung.html,
PRUEFSUMMEN.sha256 ("<sha256> *<path>" for every other file), paket.json,
archiv/YYYY/MM/<ID>/ (original, manifest, logged tokens, current OTS - only the selected Belege),
log/YYYY-MM.jsonl (ALL months: the chain needs them), log/seals/, log/reseals/ (all, with tokens),
tsa-certs/, pruefberichte/YYYY/ (the newest report)
```

Relative paths are those of the archive, so every path in the log and in
the re-seals stays valid. The log months are read as a snapshot under the
lock; the log head of the snapshot is in `paket.json`. Not exported:
`config.json`, `index.sqlite`, `abgeleitet/`, `staging/`, unlogged files.
The Prüfanleitung HTML comes from a small built-in Markdown converter
(headings, lists, tables, code, emphasis, links; no dependency).

### 19.2 Selection and INHALT.csv

Business year Y = the business year ending in calendar year Y (end from
`settings.retention.business_year_end`), or a date range; by current
Belegdatum (after corrections) or by archiving date (Zurich). `INHALT.csv`:
UTF-8 with BOM, `;`, CRLF (Excel with Swiss settings opens it directly);
dates `TT.MM.JJJJ`; amounts with a decimal point and no thousands separator
(Swiss format that Excel de-CH reads as a number); text cells starting with
`= + - @` get a leading `'` (CSV injection). Columns: ID, Belegdatum,
Lieferant, Betrag, Währung, MWST-Betrag, MWST-Satz, Kategorie,
Buchungsreferenz, Notiz, Quelle, archiviert am, SHA-256, Zeitstempel-Status,
Korrekturen (`ja (n)`/`nein`), Aufbewahrungspflicht bis, Ersetzt Beleg,
Ersetzt durch, Ordner im Paket. Current values; the history is in the log.

### 19.3 Rules

The target must not be inside the archive root. The package is written as
`.<name>.<random>.part` and renamed at the end (cancel / error removes it).
A ZIP gets the sidecar `<zip>.sha256` (`<hash> *<name>`, `sha256sum` format).
`export_created` is logged after success (§4 table: file name and drive
kind, never the private path). Nothing else in the archive changes (tested
by comparing all bytes except the log and the index); with `verify_first`
a fresh Prüfbericht is created and logged first and goes into the package.

### 19.4 `pruefen.ps1` / `pruefen.py`

`auditkit/pruefen.ps1` (UTF-8 with BOM - Windows PowerShell 5.1 reads BOM-less
scripts as ANSI; no PowerShell 7 syntax; output as UTF-8 bytes when
redirected, `Write-Host` in a console) checks: PRUEFSUMMEN, the log chain,
Belege (SHA-256/512 vs manifest and log, tokens/OTS vs log, completeness vs
`paket.json`), seals vs the chain, re-seals (logged hash, list hash, listed
files present in the package, append-only prefixes, OTS upgrades),
Prüfbericht vs log, root-certificate fingerprints, and - with OpenSSL
(`-OpenSsl`, `OPENSSL`, `PATH`) - every token with `openssl ts -verify …
-attime <genTime>`; otherwise it prints the commands. 1.1: see §23 for the
`.NET` verification, the time proof (section 9) and the verdicts/exit codes
(0 "BESTANDEN" / "BESTANDEN MIT WARNUNGEN", 1 "NICHT BESTANDEN", 2 "NICHT
VOLLSTÄNDIG GEPRÜFT", 3 script failure; before 1.1: 2 = script failure).

**Canonicalisation.** The entry hash is SHA-256 of the canonical JSON without
`entry_hash`. Re-serialising JSON in PowerShell would differ (5.1 and 7 parse
differently; PS 7 turns ISO dates into `DateTime`). Instead the script works
on the stored bytes: canonical lines have sorted keys, so every line is
`{"app_version":…,"data":{…},"entry_hash":"<64 hex>","event":"…","prev_hash":"…","seq":N,"ts_utc":"…"}`.
A regex anchored at the end of the line splits off exactly the top-level
`,"entry_hash":"…"` (a nested `entry_hash` in `data`, e.g. of `log_sealed`,
is not followed by the fixed tail; quotes inside strings are escaped as `\"`
and cannot form the pattern), and the hash is computed over head + tail as
UTF-8. For every line written by the program this equals the Python value;
tested with quotes, backslashes, tab/newline/control characters, emoji and a
string containing `","entry_hash":"`. `pruefen.py` (stdlib only, Python 3.8+)
recomputes via `json.dumps(sort_keys=True, ensure_ascii=False,
separators=(",", ":"))` and additionally rejects non-canonical bytes.
Facts per event (Beleg hashes, tokens, seals, re-seals, reports) are read
with regexes on the canonical `data` objects (exact key order).

### 19.5 GUI and CLI

"Prüfpaket erstellen…" (`exportdialog.py`): Geschäftsjahr (with its date
range shown) or Zeitraum, "nach Archivierungsdatum", the number of Belege in
the range (from the table rows), target folder (default: Documents), "als
ZIP", "vorher Archiv prüfen" (default on), progress line, "Abbrechen",
"Ordner öffnen". CLI: `pruefpaket --jahr 2026 | --von D --bis D
[--nach-archivierungsdatum] --ziel ORDNER [--ordner] [--ohne-pruefung]` (the
CLI checks first by default).

## 20. Yearly re-seal (Phase 6)

### 20.1 Why

A token's strength rests on the TSA's key, certificate chain and algorithms.
Within ten years certificates expire (signers 2037, pinned roots 2038-2041)
and algorithms may weaken. RFC 4998 (Evidence Record Syntax) renews evidence
while it is still verifiable: a new timestamp over the hashes of the old
evidence (including the old tokens). Later, an old token's validity only has
to be shown at the time of the newest renewal that covers it. Belegarchiv
implements the idea in a simple, auditable form (no ASN.1 ERS).

### 20.2 Document

`log/reseals/YYYY-MM-DD_reseal.json` (UTC date; `-2` … for more on one
day), canonical JSON `belegarchiv.reseal/1`: `archive_uuid`,
`created_at_utc`, `reason`, `log_head` {seq, entry_hash}, `hash_algorithm`
`sha256`, `count`, `entries` [{path, sha256, size}] sorted by path - every
file of the evidence inventory (§18.2: originals, manifests, all `.tsr`,
`.ots`, log months, seals + tokens, previous re-seals + tokens,
`tsa-certs/*`, Prüfberichte) - and `root_hash` = SHA-256 of the UTF-8 text
with one line `<sha256> <size> <path>\n` per entry (a plain list hash,
reproducible with any tool; a Merkle tree would only matter for proofs of
single files). The files are hashed outside the lock; log months are read
last and the head is taken from exactly those bytes. **Refused** (nothing
written, `IntegrityError`) if any file is missing or differs from the log: a
modified file must never receive a trusted time. Then the document is
timestamped by the configured TSAs (`Stamper.stamp_data`, target `reseal`;
Sectigo spacing considers `archive_resealed`), set read-only and logged
(`archive_resealed`). Without any token the document is deleted again and
`timestamp_failed` (target `reseal`) is logged.

### 20.3 Triggers

`reseal_due` (settings `reseal`: `enabled`, `expiry_window_days` 730,
`retry_after_failure_s` 86400): (1) once per calendar year - the last
re-seal (or the creation of the archive) is from an earlier UTC year, so the
first maintenance run in January re-seals; (2) a TSA certificate (pinned or
custom root, intermediates in `chain.pem`, signers in `signers.pem`) whose
`notAfter` is within the window and that entered the window after the last
re-seal (once per certificate; with no re-seal yet, any such certificate);
(3) CLI `reseal --force`. After a failure the next attempt waits a day;
offline nothing happens. Maintenance step `reseal_if_due` (before the
verification).

### 20.4 Verification

For every re-seal on disk: logged `file_sha256`, canonical form, `root_hash`
of the list, tokens (logged hashes, valid with pinned anchors); a re-seal
with a valid token must name a log head that is still in the chain
("Protokoll wurde gekürzt"); every listed file must still exist with the
listed content - log months and certificate files by prefix (append-only),
an OTS proof may have been upgraded to a later logged version. Logged
re-seals that are missing: Fehler. Unlogged ones: Warnung.

### 20.5 Limits

Revocation information (CRL/OCSP) of the TSA chains is not archived. The
re-seal uses the same TSAs (two independent ones); if both should become
untrustworthy, a new TSA has to be configured before the next re-seal. The
hash algorithm is SHA-256; a future migration (Art. 10 "documented
migration") would add a re-seal with a newer hash in a new schema version.

## 21. Retention (Phase 6)

`retention.retention_until(belegdatum, settings)`: the business year
containing the Belegdatum ends on the first `business_year_end`
(`settings.retention.business_year_end`, "MM-DD" or "TT.MM.", default
`12-31`; 29 February refused) on or after it; the retention ends `years`
(10) years later (Art. 958f OR: ten years from the end of the business
year). Shown in CLI `show`, the detail view ("Aufbewahrungspflicht bis"),
the Prüfbericht and `INHALT.csv`; computed from the current (corrected)
Belegdatum. **There is no delete function**: deleting a Beleg after the
period would be a future, separately designed feature - deliberate, logged,
probably with a re-seal of the remaining archive - never automatic.

## 22. Release 1.0 (Phase 7)

* **Verfahrensdokumentation** (`docs/Verfahrensdokumentation.md`, German,
  GeBüV Art. 4): organisation, system, Belegfluss, scanning and paper
  disposal, integrity, logging, backup, controls and incident procedures,
  migration, access protection, retention, checklists and templates. Facts
  in it are cross-checked against the code; placeholders mark what the owner
  fills in.
* **Notes in the log** (`note_added`, §4): the owner documents incidents
  and manual actions in the tamper-evident log instead of a separate file.
* **PC-clock plausibility** (§18.2): the full verification reports a log
  running backwards in time (backdating attempt), every logged
  `clock_skew_detected`, Belege stamped long after archiving, and a number
  whose month does not match the archiving time. Before 1.0 a Beleg
  archived with the clock set back and stamped after the clock was fixed
  looked completely green; the evidence (log order, genTime) was there, but
  no check pointed at it.
* **Deleted remote files** (§17.8, §18.2): a file confirmed on the kDrive
  and later deleted there was reported only as "noch nicht auf dem kDrive"
  (Hinweis) although the backup never re-uploads confirmed files; it is now
  "auf kDrive gelöscht" (Fehler, exit 3 of `backup-vergleich`).
* **Validation**: acceptance/tamper suite and Testprotokoll (§14).
* `.gitattributes` fixes the line endings (scripts CRLF, Python/Markdown LF
  in the repository, binaries untouched).

## 23. Release 1.1 (Phase 8): time proof

### 23.1 The problem

An independent review rebuilt a falsified archive that passed every check
of 1.0: PC clock set back to the original archiving dates, offline mode
(`BELEGARCHIV_OFFLINE=1`), originals re-ingested into a fresh archive with
the same `archive_uuid` (one amount changed, one Beleg left out), clock back
to today, normal online start → `run_maintenance` got fresh tokens from the
public TSAs and sealed the log. Full verification: 0 errors, 0 warnings;
Prüfpaket + `pruefen.py` with OpenSSL: "BESTANDEN". Root cause:
`archived_at_utc` and every log `ts_utc` come from the PC clock; the TSA
genTime - the only time the owner cannot fake - was checked for validity
but not used as the *witness* of the claimed times (a late token was only a
Hinweis). The PoC is an acceptance test since (`test_rebuild_attack.py`).

### 23.2 Time proof (`verification._check_times`, `_check_time_proof`)

Grace period `timestamps.proof_grace_days` (default **7**; config). 1.1.1:
the effective value is clamped to 1-30 days (not a number → 7;
`timestamps.effective_grace_days`) and any configured value other than 7 is a
Warnung "Zeitnachweis" plus a "Frist:" header line in the report (§23.4).

* **Beleg:** earliest valid genTime − `archived_at_utc` > grace → Warnung
  "Archivierungszeit nicht nachgewiesen: Speicherung erst ab … belegt";
  between `clock_skew_reject_s` (1 day) and the grace period it stays the
  Hinweis of 1.0 (normal offline capture); no valid token and
  `archived_at_utc` older than the grace period (relative to the check
  time) → Warnung.
* **Log:** a *witness* proves that the log up to seq *w* existed at genTime:
  (a) a seal document with a valid token whose `seq`/`entry_hash` is in the
  chain (seal files on disk, logged or not - a valid token is a valid
  witness); (b) a re-seal whose `log_head` is in the chain
  (`reseal.log_witnesses`); (c) a Beleg token, if the manifest is the logged
  one and its `log_head_at_ingest` hash matches the chain - the manifest
  commits to that head hash, which commits to the whole prefix. The *first
  witness* of entry *n* is the earliest genTime among witnesses with
  *w* ≥ *n* (one pass: running minimum from the newest entry backwards).
  Entries whose first witness is more than the grace period after their
  `ts_utc` are grouped into contiguous stretches (Warnung each, naming the
  seq range, the claimed times, the time from which they are proven, the
  source and the Belege archived in the stretch; max. 10 + "… und n
  weitere"). Entries after the newest witness are "pending" while younger
  than the grace period relative to the check time ("now" = the archive
  clock at the start of the check, injectable via `Archive(clock=…)`) and a
  Warnung after that. The seal's own bookkeeping entries and the backup's
  receipts (`seals.needs_no_witness`, no Beleg data) are skipped.
* **Summary** (`VerificationResult.time_proof`, `time_proof_ok`,
  `time_proof_since_utc`; in the report header, the JSON, the GUI verdict
  and `archive_verified.time_proof_ok`): "Protokoll lückenlos zeitlich
  nachgewiesen seit Beginn (…)" or "… erst seit <start of the latest fully
  witnessed stretch>" or "… NICHT lückenlos nachgewiesen …" when the
  newest entries are late.
* **Headline:** `summary()` says "keine Fehler, aber Warnungen beachten" (+
  "Zeitnachweis lückenhaft") instead of "in Ordnung"; the report verdict is
  "BESTANDEN MIT WARNUNGEN …"; the GUI status line is orange.

Why sound: the attacker controls the PC clock and can obtain *new* tokens at
any time, but never a token with an earlier genTime for data that did not
exist then. A rebuilt archive therefore has its whole history witnessed only
from the rebuild on. False alarms in honest use are avoided by the seal on
exit (§11) and the daily seal; an offline capture longer than the grace
period is expected to warn (documented in the Benutzerhandbuch with what to
do: start online, write a note). Residual limit: an archive rebuilt with
honest *current* dates only looks "archived late" - detectable only against
the bookkeeping (number month) and earlier Prüfpakete/Prüfberichte held by
the Treuhänder (Verfahrensdokumentation §6.6).

### 23.3 Check scripts

* Both scripts read genTime and messageImprint from the token itself (small
  DER reader) and require genTime = the logged value; section 9 repeats the
  time proof with the witnesses available in the package (seals, re-seals,
  the package's Belege; reference time for the unsealed tail = `paket.json`
  `created_at_utc`), prints `ZEITNACHWEIS: …` right above the verdict and
  lists all Warnungen below it.
* **`.NET` verification in `pruefen.ps1`** (Windows PowerShell 5.1, no
  install), used when no OpenSSL is found or with `-OhneOpenSsl`:
  `SignedCms.Decode` of the token's ContentInfo, `CheckSignature(extraStore,
  verifySignatureOnly)`, eContent type id-ct-TSTInfo, ESS signing-certificate
  (v1/v2) hash = signer certificate, signer EKU timeStamping, then a
  **hand-built path** signer → pool (token certificates, `chain.pem`,
  `signers.pem`) → a root of `tsa-certs/<tsa>/root.pem`, verifying every
  certificate signature with `RSACertificateExtensions`/
  `ECDsaCertificateExtensions` (PKCS#1 v1.5, ECDSA with DER→P1363
  conversion), CA flag for issuers, every certificate valid at genTime, and
  finally hash(data) = messageImprint. `X509Chain` was tried first and
  rejected: it also uses the Windows certificate store, and on the
  development PC it built the DigiCert chain to "DigiCert Assured ID Root
  CA" via the cross-signed G4 certificate instead of the pinned "DigiCert
  Trusted Root G4" - the result would depend on the auditor's PC. Validated
  against the recorded real DigiCert, Sectigo (cross-signed R46 → USERTrust)
  and FreeTSA (ECDSA with SHA-512) tokens and fake-TSA tokens (ECDSA
  P-256); tampered data, a changed genTime inside the signed TSTInfo, broken
  signature bytes, a wrong root, an expired signer and a signer without EKU
  all fail (tests). A token the DER reader cannot parse (e.g. BER
  indefinite lengths) counts as "not checked", never as valid.
* **Verdicts:** errors → "NICHT BESTANDEN" (1); no signature check possible
  (no OpenSSL and no `.NET`, or `pruefen.py` without OpenSSL) → "NICHT
  VOLLSTÄNDIG GEPRÜFT – Signaturen der Zeitstempel nicht geprüft" (2);
  Warnungen → "BESTANDEN MIT WARNUNGEN" (1.1.1: exit code 4, listed
  below; 1.1.0: 0); else "BESTANDEN" (0); script failure 3. `pruefen.py` stays stdlib-only and has
  no signature check of its own (RSA/ECDSA in pure Python was not worth the
  risk); it relies on OpenSSL.
* **Integrity of the scripts:** they ship inside the package they check.
  Their SHA-256 for the release is published in `docs/Pruefanleitung.md`
  §7.5 and in the Verfahrensdokumentation Anhang F (signed on paper → an
  independent reference); `export.script_hashes()` shows them with the
  export result (GUI, CLI) to be handed over separately.
  `tests/test_rebuild_attack.py` fails if the documented values differ from
  the shipped files; `tools/script_hashes.py --update` (dev folder) rewrites
  the tables.

### 23.4 Release 1.1.1: follow-up review

* **Grace period not switchable off.** `config.json` is not evidence and its
  changes are not logged; `proof_grace_days = 3650` made the program's own
  check silent about a rebuilt archive. `TimestampSettings.proof_grace_days`
  is now the effective value (`effective_grace_days`: clamped to 1-30, not a
  number → 7), `proof_grace_configured` the raw one. `verification.
  _check_grace_setting` adds a Warnung naming both values whenever the
  configured value is not exactly 7; the report header shows "Frist:" and
  the JSON `time_proof.grace_days*`. `paket.json` carries
  `time_proof_grace` {configured, effective, default} (config.json itself is
  not in the package: it names the kDrive target); both scripts keep 7 days
  (or `-FristTage`/`--frist-tage`) and print a Hinweis on a deviation.
* **Rewritten log tail** (§11 limits). `backup.compare_remote` lists the
  evidence trees `archiv`, `log`, `pruefberichte` recursively on the kDrive
  (a few more listing requests per run) instead of only the folders that
  hold a planned local file; `remote_only_evidence(path)` classifies a
  remote-only path by name. Since the backup uploads only files named in
  the local log, such a file means the local log no longer names it →
  Fehler in the verification (`kDrive-Vergleich`, German text per kind) and
  exit 3 of `backup-vergleich` (`CompareReport.damaged()`). A log month
  whose remote copy is not a prefix of the local file was already a Fehler;
  its message now says what it means. `_check_report_head`: every
  Prüfbericht JSON in `pruefberichte/` must name a log head that is in the
  chain (a report left behind after its `archive_verified` entry was removed
  exposes the rewrite; reports logged in the kept prefix always match, so
  this does not catch a careful forger who deletes the report too).
* **Exit code 4** for "BESTANDEN MIT WARNUNGEN" in `pruefen.ps1`,
  `pruefen.py` and the CLI `pruefen` (also `--bericht-nur-anzeigen`, from the
  logged counts), so automated evaluation cannot mistake it for a clean
  pass. The self-test accepts 0 and 4.
* Tests: `tests/test_review_111.py` (scenarios in the Testprotokoll).
