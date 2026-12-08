"""``--selftest``: checks that a (packaged) build works end to end, without touching any real archive.

Steps (each reported with OK/FEHLER and its duration):

1. imports of all runtime libraries (cryptography, asn1crypto, opentimestamps,
   pypdfium2, Pillow, pillow-heif, tzdata/Europe/Zurich, winrt OCR), pinned
   TSA roots loadable;
2. Windows OCR languages available;
3. a temporary archive is created (offline mode, so no network request);
4. the main window is built offscreen, rendered (``grab``) and the add dialog
   opened;
5. a test receipt (given file, else a synthetic one drawn with Pillow) is
   recognised with ``fulltext.prepare_file`` -> suggestions; a PDF made from
   it checks pdfium rendering + OCR of a scanned page, a HEIC file made
   from it checks pillow-heif;
6. the receipt is archived (``Archive.ingest``, offline), the log chain and
   manifests are verified, the timestamp status is "ausstehend";
7. Phase 5 backup: the Windows Credential Manager is written, read and
   cleaned up with a dummy entry (``Belegarchiv-Selbsttest:<random>``), and
   the temporary archive is backed up with the real kDrive API client
   (``kdrive_api``, stdlib urllib) to a tiny in-memory imitation of the
   kDrive REST API on 127.0.0.1 started by the self-test: private space
   found by visibility, nested target folder ``Firma/Belegarchiv Back-up``
   created, uploads confirmed by download, a grown log uploaded as a new
   version, idempotent second run, only whitelisted requests - no internet,
   no kDrive, no token;
8. Phase 6: full verification of the temporary archive (every check incl.
   readability, Prüfbericht written and logged), a Prüfpaket (ZIP) of the
   current year exported to a temp folder, extracted, and its ``pruefen.ps1``
   run with Windows PowerShell 5.1 (``powershell.exe -NoProfile
   -ExecutionPolicy Bypass -File``): it must report "ERGEBNIS: BESTANDEN"
   (exit code 0) or, 1.1.1, "ERGEBNIS: BESTANDEN MIT WARNUNGEN" (exit code
   4); a copy with one flipped byte in the original must fail (exit code 1);
9. the temporary archive is deleted.

Exit code 0 = everything OK. The report goes to stdout (if there is one) and
to ``--report FILE``.
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import __version__, config


class _Report:
    def __init__(self, report_file: Path | None) -> None:
        self.lines: list[str] = []
        self.ok = True
        self.report_file = report_file

    def line(self, text: str) -> None:
        self.lines.append(text)
        if sys.stdout is not None:
            try:
                print(text, flush=True)
            except (OSError, ValueError):
                pass

    def step(self, title: str, fn: Callable[[], Any]) -> Any:
        started = time.perf_counter()
        try:
            detail = fn()
        except BaseException as exc:  # report and continue with the next step
            self.ok = False
            self.line(f"FEHLER {title}: {type(exc).__name__}: {exc} ({time.perf_counter() - started:.2f} s)")
            return None
        self.line(f"OK     {title}{': ' + str(detail) if detail not in (None, '') else ''} "
                  f"({time.perf_counter() - started:.2f} s)")  # fmt: skip
        return detail

    def write(self) -> None:
        if self.report_file is not None:
            self.report_file.parent.mkdir(parents=True, exist_ok=True)
            self.report_file.write_text("\n".join(self.lines) + "\n", encoding="utf-8")


def _remove_tree(path: Path) -> None:
    def on_error(func, target, _exc):  # type: ignore[no-untyped-def]
        os.chmod(target, stat.S_IWRITE)  # archived files are read-only by design
        func(target)

    shutil.rmtree(path, onexc=on_error)


def _synthetic_receipt(folder: Path) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1000, 620), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("arial.ttf", 34)
    except OSError:
        font = ImageFont.load_default(34)
    lines = ["Muster Velo AG", "Bahnhofstrasse 12, 8001 Zürich", "Datum: 03.12.2026", "Total CHF 1'099.95",
             "inkl. MWST 8.1% 82.42"]  # fmt: skip
    for number, text in enumerate(lines):
        draw.text((40, 30 + number * 88), text, fill="black", font=font)
    path = folder / "selbsttest_beleg.png"
    image.save(path)
    return path


def _imports() -> str:
    from zoneinfo import ZoneInfo

    import asn1crypto  # noqa: F401 - the import itself is the check (frozen build)
    import cryptography
    import opentimestamps  # noqa: F401 - the import itself is the check (frozen build)
    import PIL
    import pillow_heif
    import pypdfium2

    from .. import tsa_roots

    pillow_heif.register_heif_opener()
    ZoneInfo("Europe/Zurich")
    roots = sum(len(tsa_roots.pinned_roots(k) or []) for k in ("digicert", "sectigo", "freetsa"))
    if roots < 3:
        raise RuntimeError("fest hinterlegte TSA-Stammzertifikate fehlen")
    return (f"cryptography {cryptography.__version__}, Pillow {PIL.__version__}, pypdfium2 {pypdfium2.version.PYPDFIUM_INFO}, "
            f"{roots} TSA-Stammzertifikate")  # fmt: skip


def run_selftest(test_file: Path | None = None, report_file: Path | None = None) -> int:
    report = _Report(report_file)
    report.line(f"Belegarchiv {__version__} – Selbsttest ({'paketiert' if getattr(sys, 'frozen', False) else 'Quellcode'}, "
                f"Python {sys.version.split()[0]})")  # fmt: skip
    started = time.perf_counter()
    previous_offline = os.environ.get(config.ENV_OFFLINE)
    os.environ[config.ENV_OFFLINE] = "1"  # never contact a TSA from the self-test
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    temp = Path(tempfile.mkdtemp(prefix="belegarchiv-selbsttest-"))
    try:
        _run_steps(report, temp, test_file)
    finally:
        if previous_offline is None:
            os.environ.pop(config.ENV_OFFLINE, None)
        else:
            os.environ[config.ENV_OFFLINE] = previous_offline
        report.step("Temporäres Archiv gelöscht", lambda: _remove_tree(temp))
    report.line(f"{'SELBSTTEST OK' if report.ok else 'SELBSTTEST FEHLGESCHLAGEN'} ({time.perf_counter() - started:.1f} s)")
    report.write()
    return 0 if report.ok else 1


def _run_steps(report: _Report, temp: Path, test_file: Path | None) -> None:
    from .. import app, fulltext, ocr, textextract, timestamps
    from ..manifest import REQUIRED_FIELDS

    report.step("Bibliotheken", _imports)
    report.step("Windows-Texterkennung", lambda: ", ".join(ocr.available_languages()) or _raise("keine OCR-Sprache installiert"))
    root = temp / "archiv"
    archive = report.step("Temporäres Archiv angelegt", lambda: app.init_archive(root) and str(root))
    if archive is None:
        return

    def gui() -> str:
        from .adddialog import AddDialog
        from .launcher import create_application
        from .mainwindow import MainWindow
        from .session import ArchiveSession

        qapp = create_application()
        window = MainWindow(ArchiveSession(root), save_user_settings=False)
        window.resize(1100, 700)
        image = window.grab()
        dialog = AddDialog(window.session, window.runner, lambda: window.history, window)
        dialog.grab()
        window.runner.wait_for_done(30_000)  # background status task of the window
        qapp.processEvents()
        dialog.deleteLater()
        window.deleteLater()
        qapp.processEvents()
        if image.isNull():
            raise RuntimeError("Hauptfenster konnte nicht gezeichnet werden")
        return f"Qt {qapp.platformName()}, Hauptfenster {image.width()}x{image.height()}"

    report.step("Oberfläche (offscreen)", gui)
    sample = test_file if test_file else _synthetic_receipt(temp)
    opened = app.open_archive(root)
    holder: list[fulltext.PreparedFile] = []

    def recognise() -> str:
        holder.append(fulltext.prepare_file(sample, opened))
        result = holder[0].result
        if not holder[0].suggestions.get("betrag"):
            raise RuntimeError(f"kein Betrag vorgeschlagen ({result.chars} Zeichen erkannt)")
        return f"{result.chars} Zeichen; Vorschläge: {holder[0].suggestions.values()}"

    report.step(f"Texterkennung + Vorschläge ({sample.name})", recognise)
    prepared = holder[0] if holder else None

    def pdf_check() -> str:
        from PIL import Image

        pdf = temp / "selbsttest_scan.pdf"
        with Image.open(sample) as img:
            img.convert("RGB").save(pdf, "PDF", resolution=150)
        image, pages = textextract.render_preview(pdf, 0, 1200)
        result = textextract.extract_text(pdf)
        if not result.text.strip():
            raise RuntimeError("kein Text im gescannten PDF erkannt")
        return f"{pages} Seite, Vorschau {image.width}x{image.height}, {result.chars} Zeichen ({result.engine})"

    report.step("PDF-Darstellung + Texterkennung (pdfium)", pdf_check)

    def heic_check() -> str:
        import pillow_heif
        from PIL import Image

        heic = temp / "selbsttest.heic"
        with Image.open(sample) as img:
            small = img.convert("RGB")
            small.thumbnail((800, 800))
            pillow_heif.from_pillow(small).save(heic, quality=80)
        image, _pages = textextract.render_preview(heic, 0, 400)
        return f"HEIC geschrieben und gelesen ({image.width}x{image.height})"

    report.step("HEIC (iPhone-Fotos)", heic_check)

    def ingest() -> str:
        values = prepared.suggestions.values() if prepared is not None else {}
        fields = {
            "belegdatum": values.get("belegdatum") or "2026-12-03",
            "lieferant": values.get("lieferant") or "Selbsttest",
            "betrag": values.get("betrag") or "1.00",
            "waehrung": values.get("waehrung") or "CHF",
            "kategorie": "Selbsttest",
        }
        assert all(fields[name] for name in REQUIRED_FIELDS)
        result = opened.ingest(sample, fields, "foto_papier", paper_scan_confirmed=True)
        verify = opened.verify_log()
        if not verify.ok:
            raise RuntimeError(f"Prüfung fehlgeschlagen: {verify.chain.reason} {verify.problems}")
        status = timestamps.beleg_status(opened, result.id)
        state = fulltext.beleg_state(opened, result.id)
        return f"{result.id}, Protokoll geprüft, Zeitstempel {status.level} (offline), Text {state.level}"

    report.step("Archivierung (offline) + Prüfung", ingest)
    report.step("Windows-Anmeldeinformationsverwaltung (Test-Eintrag)", _credential_round_trip)
    report.step("Backup über die kDrive-API (lokaler Testserver)", lambda: _backup_check(root))
    report.step("Vollständige Archivprüfung + Prüfbericht", lambda: _verification_check(root))
    report.step("Prüfpaket + pruefen.ps1 (Windows PowerShell 5.1)", lambda: _export_check(root, temp))


def _verification_check(root: Path) -> str:
    from .. import app, verification

    result = verification.verify_archive(app.open_archive(root))
    if not result.ok or result.report_txt is None or result.log_entry_seq is None:
        problems = "; ".join(f.text() for f in result.by_severity(verification.SEV_ERROR))
        raise RuntimeError(f"Prüfung meldet Fehler: {problems or result.log_error}")
    return (f"{result.summary()}; {result.stats.get('dateien_gehasht', 0)} Dateien gehasht, Bericht "
            f"{result.report_txt.name}")  # fmt: skip


def _export_check(root: Path, temp: Path) -> str:
    import subprocess
    import zipfile
    from datetime import date

    from .. import app, export

    archive = app.open_archive(root)
    result = export.create_pruefpaket(archive, temp / "export", export.date_range(date(2000, 1, 1), date(2100, 12, 31)))
    folder = temp / "pruefpaket"
    with zipfile.ZipFile(result.path) as zf:
        zf.extractall(folder)
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    command = [str(powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
               str(folder / "pruefen.ps1"), "-OhneOpenSsl"]  # fmt: skip
    run = subprocess.run(command, capture_output=True, timeout=300, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    output = run.stdout.decode("utf-8", "replace")
    # 1.1.1: exit code 4 = "BESTANDEN MIT WARNUNGEN" (no Fehler), 0 = clean pass.
    expected = "ERGEBNIS: BESTANDEN MIT WARNUNGEN" if run.returncode == 4 else "ERGEBNIS: BESTANDEN"
    if run.returncode not in (0, 4) or expected not in output:
        raise RuntimeError(f"pruefen.ps1 Exit-Code {run.returncode}: {output[-600:]} {run.stderr.decode('mbcs', 'replace')[-300:]}")
    original = next(p for p in (folder / "archiv").rglob("*") if p.is_file() and p.suffix in (".png", ".jpg", ".jpeg", ".pdf", ".heic"))
    data = bytearray(original.read_bytes())
    data[len(data) // 2] ^= 0x01
    original.write_bytes(bytes(data))
    tampered = subprocess.run(command, capture_output=True, timeout=300, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if tampered.returncode != 1 or "Original wurde verändert" not in tampered.stdout.decode("utf-8", "replace"):
        raise RuntimeError("pruefen.ps1 hat ein verändertes Original nicht erkannt")
    # 1.1: -OhneOpenSsl = the timestamps are verified with .NET (no installation needed)
    verdict = "BESTANDEN MIT WARNUNGEN" if run.returncode == 4 else "BESTANDEN"
    return (f"{result.count} Beleg(e), {result.files} Dateien, ZIP {result.sha256[:12]}…; pruefen.ps1 (Zeitstempel "
            f"mit .NET): {verdict}, verändertes Original erkannt")  # fmt: skip


def _raise(message: str) -> str:
    raise RuntimeError(message)


def _credential_round_trip() -> str:
    import uuid

    from ..credentials import WindowsCredentialStore

    store = WindowsCredentialStore()
    target = f"Belegarchiv-Selbsttest:{uuid.uuid4().hex}"
    secret = f"Test-{uuid.uuid4().hex}-äöü"
    try:
        store.write(target, "selbsttest@example.invalid", secret)
        stored = store.read(target)
        if stored is None or stored.password != secret:
            raise RuntimeError("gespeichertes Passwort nicht wieder lesbar")
    finally:
        store.delete(target)  # never leave the dummy entry behind
    if store.read(target) is not None:
        raise RuntimeError("Test-Eintrag konnte nicht entfernt werden")
    return "geschrieben, gelesen, entfernt"


def _backup_check(root: Path) -> str:
    from .. import app, backup
    from ..credentials import MemoryCredentialStore
    from ..kdrive_api import KDriveClient, KDriveFolder

    server = _MiniKDrive()
    previous = os.environ.get(config.ENV_OFFLINE)
    os.environ[config.ENV_OFFLINE] = ""  # only for 127.0.0.1; the TSAs are not contacted here
    try:
        archive = app.open_archive(root)
        store = MemoryCredentialStore()
        backup.configure(archive, drive_id=server.drive_id, token=server.token, folder="Firma/Belegarchiv Back-up",
                         store=store)  # fmt: skip

        def factory(settings: backup.BackupSettings, token: str) -> KDriveFolder:
            client = KDriveClient(settings.drive_id, token, base_url=server.url, timeout=10, retries=0,
                                  requests_per_minute=0)  # fmt: skip
            return KDriveFolder(client, settings.space, settings.folder)

        report = backup.run_backup(archive, client_factory=factory, store=store)
        if not report.ok or report.stopped:
            raise RuntimeError(report.problem_text() or report.summary())
        for outcome in report.outcomes:
            if server.content(f"Firma/Belegarchiv Back-up/{outcome.file.path}") is None:
                raise RuntimeError(f"{outcome.file.path} fehlt auf dem Testserver")
        again = backup.run_backup(archive, client_factory=factory, store=store)
        if not again.up_to_date:
            raise RuntimeError("zweiter Durchgang hat erneut übertragen")
        # Real news (a Buchungsreferenz) makes the log grow: it goes up as a new version of the same file.
        beleg_id = next(iter(backup.backup_log(archive).belege))
        archive.set_buchungsreferenz(beleg_id, "SELBSTTEST-1")
        grown = backup.run_backup(archive, client_factory=factory, store=store)
        if [o.action for o in grown.outcomes] != [backup.ACTION_EXTENDED] or server.versions == 0:
            raise RuntimeError(f"Protokoll nicht als neue Version ergänzt: {grown.summary()}")
        if server.forbidden:
            raise RuntimeError(f"nicht erlaubte Anfragen gesendet: {server.forbidden}")
        return (f"{len(report.transferred)} Datei(en) hochgeladen und geprüft, zweiter Durchgang ohne Übertragung, "
                "Protokoll als neue Version ergänzt")  # fmt: skip
    finally:
        server.stop()
        if previous is None:
            os.environ.pop(config.ENV_OFFLINE, None)
        else:
            os.environ[config.ENV_OFFLINE] = previous


class _MiniKDrive:
    """Minimal in-memory imitation of the kDrive REST API on 127.0.0.1 (self-test only).

    Root id 1 with the private space (id 5, ``is_private_space``); listing,
    folder creation, upload (``conflict=error`` -> 409, ``conflict=version``
    -> new version), download; Bearer token. Every other request is refused
    with 405 and recorded in ``forbidden``.
    """

    def __init__(self) -> None:
        import json
        import re
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from urllib.parse import parse_qs, urlsplit

        self.drive_id, self.token = "1000001", "selbsttest-token-0000000000000000"
        # id -> [name, parent_id, is_dir, data, visibility]
        self.items: dict[int, list[Any]] = {1: ["", None, True, b"", "is_root"], 5: ["Private", 1, True, b"", "is_private_space"]}
        self.next_id = 100
        self.versions = 0
        self.forbidden: list[str] = []
        owner = self
        prefix = f"/(\\d)/drive/{self.drive_id}/"

        def item_json(number: int) -> dict[str, Any]:
            name, parent, is_dir, data, visibility = owner.items[number]
            return {"id": number, "name": name, "parent_id": parent, "type": "dir" if is_dir else "file",
                    "size": None if is_dir else len(data), "visibility": visibility, "status": "ok"}  # fmt: skip

        def child(parent: int, name: str) -> int | None:
            return next((k for k, v in owner.items.items() if v[1] == parent and v[0] == name), None)

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                pass

            def _reply(self, status: int, body: bytes = b"", kind: str = "application/json") -> None:
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _ok(self, data: Any, **extra: Any) -> None:
                self._reply(200, json.dumps({"result": "success", "data": data, **extra}).encode())

            def _error(self, status: int, code: str) -> None:
                self._reply(status, json.dumps({"result": "error", "error": {"code": code}}).encode())

            def _handle(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                parts = urlsplit(self.path)
                query = {k: v[0] for k, v in parse_qs(parts.query).items()}
                path = parts.path
                routes = (("GET", r"files/(\d+)"), ("GET", r"files/(\d+)/files"), ("POST", r"files/(\d+)/directory"),
                          ("POST", r"upload()"), ("GET", r"files/(\d+)/download"))  # fmt: skip
                match = None
                for method, route in routes:
                    m = re.fullmatch(prefix + route, path)
                    if m and method == self.command:
                        match = (route, m)
                if match is None:
                    owner.forbidden.append(f"{self.command} {path}")
                    return self._error(405, "method_not_allowed")
                if self.headers.get("Authorization") != f"Bearer {owner.token}":
                    return self._error(401, "not_authorized")
                route, m = match
                if route == "upload()":
                    folder, name = int(query["directory_id"]), query["file_name"]
                    if folder == 1 or folder not in owner.items or int(query["total_size"]) != len(body):
                        return self._error(400, "upload_error")
                    existing = child(folder, name)
                    if existing is not None:
                        if query.get("conflict") != "version":
                            return self._error(409, "file_already_exists_error")
                        owner.items[existing][3] = body
                        owner.versions += 1
                        return self._ok(item_json(existing))
                    owner.items[owner.next_id] = [name, folder, False, body, ""]
                    owner.next_id += 1
                    return self._ok(item_json(owner.next_id - 1))
                number = int(m.group(2))
                if number not in owner.items:
                    return self._error(404, "object_not_found")
                if route.endswith("download"):
                    return self._reply(200, owner.items[number][3], "application/octet-stream")
                if route.endswith("directory"):
                    name = json.loads(body.decode("utf-8"))["name"]
                    if number == 1 or child(number, name) is not None:
                        return self._error(400, "permission_denied")
                    owner.items[owner.next_id] = [name, number, True, b"", ""]
                    owner.next_id += 1
                    return self._ok(item_json(owner.next_id - 1))
                if route.endswith("/files"):
                    children = [item_json(k) for k, v in owner.items.items() if v[1] == number]
                    return self._ok(children, cursor=None, has_more=False)
                return self._ok(item_json(number))

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def content(self, path: str) -> bytes | None:
        """Content of the file at ``a/b/c`` in the private space (None if missing)."""
        current = 5
        for name in path.split("/"):
            current = next((k for k, v in self.items.items() if v[1] == current and v[0] == name), -1)
            if current < 0:
                return None
        return None if self.items[current][2] else self.items[current][3]

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
