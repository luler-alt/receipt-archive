"""Entry points of the desktop application and of the packaged executables.

* ``main_gui`` - ``belegarchiv-gui`` / ``python -m belegarchiv.gui`` /
  ``Belegarchiv.exe``::

      Belegarchiv.exe [--root ORDNER] [--offline] [DATEI ...]
      Belegarchiv.exe --selftest [TESTDATEI] [--report BERICHT.txt]

  Start-up: resolve the archive (``--root`` > ``BELEGARCHIV_ROOT`` >
  settings file > first-start dialog), hand files to an already running
  instance (single instance, see ``single_instance.py``), warn if the archive
  is locked by another process, show the main window, put the given files
  into the "Beleg erfassen" queue, start the background maintenance.
* ``main_console`` - ``belegarchiv-cli.exe`` in the packaged build: the normal
  command line (``cli.main``), plus ``--selftest`` with console output.

Unexpected exceptions on the UI thread are written to
``%APPDATA%\\Belegarchiv\\belegarchiv-gui.log`` and shown in a message box
(a windowed program has no console).
"""

from __future__ import annotations

import argparse
import datetime
import os
import sys
import traceback
from collections.abc import Callable, Sequence
from pathlib import Path

from .. import __version__, config

APP_USER_MODEL_ID = "Belegarchiv.Belegarchiv"


def _ensure_streams() -> None:
    # A windowed (PyInstaller --windowed) program has no stdout/stderr; argparse
    # and logging would crash when writing to None.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="Belegarchiv", description=f"Belegarchiv {__version__} (grafische Oberfläche)")
    parser.add_argument("--root", help="Archiv-Ordner (sonst gespeicherte Einstellung).")
    parser.add_argument("--offline", action="store_true", help="Keine Netzwerkzugriffe (Zeitstempel später).")
    parser.add_argument("--selftest", nargs="?", const="", metavar="TESTDATEI",
                        help="Selbsttest des Programms (Oberfläche, Texterkennung, Archivierung in ein Temp-Archiv).")  # fmt: skip
    parser.add_argument("--report", help="Selbsttest: Bericht zusätzlich in diese Datei schreiben.")
    parser.add_argument("files", nargs="*", help="Belegdateien, die erfasst werden sollen.")
    return parser.parse_args(list(argv))


def create_application():  # type: ignore[no-untyped-def]
    """The ``QApplication`` with name, icon, German Qt texts and style."""
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
    from PySide6.QtWidgets import QApplication

    from .icons import app_icon
    from .style import apply_style

    if sys.platform == "win32":
        try:  # own taskbar entry/icon instead of python.exe's
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except (AttributeError, OSError):
            pass
    qapp = QApplication.instance() or QApplication([sys.argv[0] if sys.argv else "belegarchiv"])
    qapp.setApplicationName("Belegarchiv")
    qapp.setOrganizationName("Belegarchiv")
    qapp.setApplicationVersion(__version__)
    qapp.setWindowIcon(app_icon())
    QLocale.setDefault(QLocale(QLocale.Language.German, QLocale.Country.Switzerland))
    translator = QTranslator(qapp)
    if translator.load("qtbase_de", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        qapp.installTranslator(translator)  # German texts in Qt's own dialogs/menus
    apply_style(qapp)
    return qapp


def install_excepthook() -> None:
    from .settings import settings_dir

    def hook(exc_type, exc, tb) -> None:  # type: ignore[no-untyped-def]
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            folder = settings_dir()
            folder.mkdir(parents=True, exist_ok=True)
            with open(folder / "belegarchiv-gui.log", "a", encoding="utf-8") as fh:
                fh.write(f"--- {datetime.datetime.now().isoformat(timespec='seconds')} v{__version__}\n{text}\n")
        except OSError:
            pass
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox

            if QApplication.instance() is not None:
                box = QMessageBox(QMessageBox.Icon.Critical, "Belegarchiv – unerwarteter Fehler",
                                  f"Es ist ein unerwarteter Fehler aufgetreten:\n\n{exc}\n\n"
                                  "Das Archiv selbst ist dadurch nicht beschädigt (alle Schritte sind "
                                  "protokolliert). Details stehen in %APPDATA%\\Belegarchiv\\belegarchiv-gui.log.")  # fmt: skip
                box.setDetailedText(text)
                box.exec()
        except Exception:
            pass

    sys.excepthook = hook


def lock_is_free(root: Path) -> bool:
    """True if no other process holds the archive write lock right now."""
    from ..errors import ArchiveLockedError
    from ..lock import LOCK_FILENAME, ArchiveLock

    lock = ArchiveLock(root / LOCK_FILENAME, timeout=0)
    try:
        lock.acquire()
    except ArchiveLockedError:
        return False
    except OSError:
        return True  # e.g. read-only folder: the real operations report it
    lock.release()
    return True


def ask_when_locked(parent, root: Path) -> str:  # type: ignore[no-untyped-def]
    """Message box: returns ``retry``, ``continue`` or ``quit``."""
    from PySide6.QtWidgets import QMessageBox

    from .widgets import LOCKED_MESSAGE

    box = QMessageBox(QMessageBox.Icon.Warning, "Belegarchiv ist gesperrt",
                      f"{LOCKED_MESSAGE}\n\nArchiv: {root}", QMessageBox.StandardButton.NoButton, parent)  # fmt: skip
    retry = box.addButton("Erneut versuchen", QMessageBox.ButtonRole.AcceptRole)
    go_on = box.addButton("Trotzdem öffnen", QMessageBox.ButtonRole.ApplyRole)
    box.addButton("Beenden", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(retry)
    box.exec()
    clicked = box.clickedButton()
    return "retry" if clicked is retry else "continue" if clicked is go_on else "quit"


def check_lock_at_start(root: Path, parent=None, ask: Callable[..., str] = ask_when_locked) -> bool:  # type: ignore[no-untyped-def]
    """Warn while another process holds the lock; False = the user chose to quit."""
    while not lock_is_free(root):
        choice = ask(parent, root)
        if choice == "continue":
            return True
        if choice == "quit":
            return False
    return True


def choose_root(cli_root: str | None, settings):  # type: ignore[no-untyped-def]
    """Archive root to open (first-start dialog if needed); None if the user cancelled."""
    from PySide6.QtWidgets import QDialog

    from .firstrun import FirstRunDialog
    from .settings import archive_exists, configured_root, save_settings

    root, origin = configured_root(cli_root, settings)
    if root is not None and archive_exists(root):
        return root
    message = None
    if root is not None:
        message = (f"Unter {root} wurde kein Belegarchiv gefunden (Ordner verschoben, Laufwerk nicht "
                   "verbunden?). Bitte ein neues Archiv anlegen oder das bestehende öffnen.")  # fmt: skip
    dialog = FirstRunDialog(message=message, proposal=root)
    if dialog.exec() != QDialog.DialogCode.Accepted or dialog.root is None:
        return None
    if origin not in ("cli", "env"):
        settings.archive_root = str(dialog.root)
        save_settings(settings)
    return dialog.root


def main_gui(argv: Sequence[str] | None = None) -> int:
    """GUI entry point; returns the process exit code."""
    _ensure_streams()
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.offline:
        os.environ[config.ENV_OFFLINE] = "1"
    if args.selftest is not None:
        from .selftest import run_selftest

        return run_selftest(Path(args.selftest) if args.selftest else None, Path(args.report) if args.report else None)

    from PySide6.QtCore import QTimer

    from .mainwindow import MainWindow
    from .session import ArchiveSession
    from .settings import load_settings
    from .single_instance import InstanceServer, send_to_running, server_name

    qapp = create_application()
    install_excepthook()
    settings = load_settings()
    root = choose_root(args.root, settings)
    if root is None:
        return 0
    name = server_name(root)
    if send_to_running(name, args.files):
        return 0  # the running window took the files (or was brought to the front)
    server = InstanceServer(name, qapp)
    server.start()
    if not check_lock_at_start(root):
        return 0
    window = MainWindow(ArchiveSession(root), settings)
    server.files_received.connect(window.handle_external_files)
    window.show()
    if args.files:
        files = [Path(f) for f in args.files]
        QTimer.singleShot(0, lambda: window.add_files(files))
    QTimer.singleShot(800, window.start_maintenance)
    return qapp.exec()


def main_console(argv: Sequence[str] | None = None) -> int:
    """``belegarchiv-cli.exe``: the command line, plus ``--selftest`` with console output."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "--selftest":
        args = parse_args(argv)
        from .selftest import run_selftest

        return run_selftest(Path(args.selftest) if args.selftest else None, Path(args.report) if args.report else None)
    from ..cli import main

    return main(argv)
