"""Dialog "Backup (kDrive)…": kDrive ID, space, target folder path, API token, connection test, save.

* **kDrive-ID** (the number after ``/drive/`` in the kDrive web address; a
  pasted web address is accepted), **Bereich** (Privat / Gemeinsame
  Dokumente), **Zielordner** (path inside the chosen space, e.g.
  ``Firma/Belegarchiv-Backup``; missing folders are created) and the
  **API-Token** (password field). Validation messages come from ``backup``
  (``normalize_drive_id``, ``normalize_folder``, ``validate_token``) and are
  shown inline.
* The token field is never pre-filled: if a token for this kDrive is stored
  in the Windows Credential Manager, the field says so and may stay empty.
* **Verbindung testen** (worker): ``backup.check_connection`` - list the
  drive root, find the space, find/create the target folder, check that it
  does not hold the backup of another archive, then upload a *new* tiny file
  ``_verbindungstest/verbindungstest-<Zeit>.txt`` (create-only), download
  and compare it. Nothing is stored by a test.
* **Speichern** / **Speichern und jetzt sichern** (worker):
  ``backup.configure`` - token into the Credential Manager, drive ID, space
  and folder into ``config.json``, ``backup_configured`` {drive_id, space,
  folder} into the log. With "jetzt sichern" the main window starts the
  backup right away (``start_backup_requested``).

All network work runs in the window's ``TaskRunner``.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import app, backup, config
from ..errors import BelegarchivError
from ..kdrive_api import SPACE_LABELS, SPACE_PRIVATE, SPACE_TEAM
from .icons import app_icon
from .session import ArchiveSession
from .widgets import Banner, error_label, error_text, hint_label, set_error
from .workers import TaskRunner

INTRO = (
    "Das Belegarchiv wird zusätzlich auf Ihr Infomaniak <b>kDrive</b> kopiert (über die kDrive-API). Es wird nur "
    "hochgeladen: auf dem kDrive wird nie etwas gelöscht, und Belege werden nie überschrieben (wachsende Dateien "
    "wie das Protokoll erhalten eine neue Version, kDrive behält die frühere). Benötigt werden "
    "die <b>kDrive-ID</b> und ein <b>API-Token</b>."
)
HELP = (
    "<b>kDrive-ID:</b> kDrive im Browser öffnen; die Zahl nach <code>/drive/</code> in der Adresse "
    "(z.B. …/drive/<b>1234567</b>/files). "
    "<b>API-Token:</b> im Infomaniak Manager unter «API-Token» "
    "(manager.infomaniak.com → Profil → API-Token) «Token erstellen», Anwendung/Bereich <b>drive</b> wählen, "
    "Gültigkeit «unbegrenzt», Token kopieren und hier einfügen (es wird nur einmal angezeigt). "
    "WebDAV wird nicht verwendet (bei kSuite Standard nicht verfügbar). "
    "Anleitung: Hilfe → Benutzerhandbuch, Kapitel «Backup auf kDrive einrichten»."
)


class BackupSettingsDialog(QDialog):
    """Set up the kDrive backup (modal)."""

    def __init__(self, session: ArchiveSession, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session, self.runner = session, runner
        self.network = session.network or app.Network()
        self.saved: backup.BackupSettings | None = None
        self.start_backup_requested = False
        self.last_test: backup.ConnectionTest | None = None
        archive = session.open()
        self.current = backup.BackupSettings.from_archive(archive)
        self.archive_uuid = config.load_config(archive.root).get("archive_uuid")
        try:
            self.has_token = bool(backup.stored_token(self.current, self.network.credentials))
        except BelegarchivError:
            self.has_token = False

        self.setWindowTitle("Backup auf kDrive einrichten")
        self.setWindowIcon(app_icon())
        self.setMinimumWidth(660)
        layout = QVBoxLayout(self)
        layout.addWidget(hint_label(INTRO))

        form = QFormLayout()
        self.drive_edit = QLineEdit(self.current.drive_id)
        self.drive_edit.setPlaceholderText("z.B. 1234567 (Zahl nach /drive/ in der kDrive-Adresse)")
        self.drive_edit.setToolTip("Die kDrive-ID ist die Zahl nach /drive/ in der Adresse von kDrive im Browser.")
        form.addRow("kDrive-ID *", self.drive_edit)
        self.drive_error = error_label()
        form.addRow("", self.drive_error)
        self.space_combo = QComboBox()
        for space in (SPACE_PRIVATE, SPACE_TEAM):
            self.space_combo.addItem(SPACE_LABELS[space], space)
        self.space_combo.setCurrentIndex(max(0, self.space_combo.findData(self.current.space)))
        self.space_combo.setToolTip("«Privat» ist Ihr persönlicher Bereich auf dem kDrive (empfohlen).")
        form.addRow("Bereich", self.space_combo)
        self.folder_edit = QLineEdit(self.current.folder)
        self.folder_edit.setPlaceholderText(f"z.B. {backup.EXAMPLE_FOLDER}")
        self.folder_edit.setToolTip("Ordner im gewählten Bereich, Unterordner mit «/» getrennt; fehlende Ordner "
                                    "werden angelegt. Beispiel: " + backup.EXAMPLE_FOLDER)  # fmt: skip
        form.addRow("Zielordner (Pfad im gewählten Bereich)", self.folder_edit)
        self.folder_error = error_label()
        form.addRow("", self.folder_error)
        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText(
            "gespeichert – leer lassen, um es zu behalten" if self.has_token else "API-Token aus dem Infomaniak Manager"
        )
        form.addRow("API-Token *", self.token_edit)
        self.token_error = error_label()
        form.addRow("", self.token_error)
        layout.addLayout(form)
        layout.addWidget(hint_label(HELP))
        layout.addWidget(hint_label(
            "Das API-Token wird in der Windows-Anmeldeinformationsverwaltung gespeichert – nie im Archiv, nie im "
            "Protokoll. Im Protokoll steht nur, wohin gesichert wird (kDrive-ID, Bereich, Ordner). "
            "«Verbindung testen» legt jedes Mal eine neue kleine Datei im Unterordner _verbindungstest an."
        ))  # fmt: skip

        self.banner = Banner("info")
        self.banner.hide()
        layout.addWidget(self.banner)

        buttons = QHBoxLayout()
        self.test_button = QPushButton("Verbindung testen")
        self.test_button.clicked.connect(self.test_connection)
        self.save_button = QPushButton("Speichern")
        self.save_button.clicked.connect(lambda: self.save(start_backup=False))
        self.backup_button = QPushButton("Speichern und jetzt sichern")
        self.backup_button.setDefault(True)
        self.backup_button.clicked.connect(lambda: self.save(start_backup=True))
        self.cancel_button = QPushButton("Abbrechen")
        self.cancel_button.clicked.connect(self.reject)
        for button in (self.test_button, self.save_button, self.cancel_button):
            button.setAutoDefault(False)
        buttons.addWidget(self.test_button)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.backup_button)
        layout.addLayout(buttons)

    # ---------------------------------------------------------------- input

    def _collect(self) -> tuple[backup.BackupSettings, str | None] | None:
        """Validated settings + entered token (None = keep the stored one); None if invalid."""
        for label in (self.drive_error, self.folder_error, self.token_error):
            set_error(label, None)
        ok = True
        drive_id = folder = ""
        try:
            drive_id = backup.normalize_drive_id(self.drive_edit.text())
        except BelegarchivError as exc:
            set_error(self.drive_error, str(exc))
            ok = False
        try:
            folder = backup.normalize_folder(self.folder_edit.text())
        except BelegarchivError as exc:
            set_error(self.folder_error, str(exc))
            ok = False
        token: str | None = None
        if self.token_edit.text().strip():
            try:
                token = backup.validate_token(self.token_edit.text())
            except BelegarchivError as exc:
                set_error(self.token_error, str(exc))
                ok = False
        settings = backup.BackupSettings(
            drive_id=drive_id, space=self.space_combo.currentData(), folder=folder, timeout_s=self.current.timeout_s,
            retries=self.current.retries, requests_per_minute=self.current.requests_per_minute,
        )  # fmt: skip
        # Empty token field: only fine if a token for this very kDrive is stored already.
        same_drive = bool(drive_id) and settings.credential_target == self.current.credential_target
        if token is None and not self.token_error.text() and not (self.has_token and same_drive):
            set_error(self.token_error, "Bitte das API-Token eingeben.")
            ok = False
        return (settings, token) if ok else None

    def _set_busy(self, busy: bool, text: str = "") -> None:
        for widget in (self.test_button, self.save_button, self.backup_button, self.drive_edit, self.space_combo,
                       self.folder_edit, self.token_edit):  # fmt: skip
            widget.setEnabled(not busy)
        if busy:
            self.banner.show_message("info", text)

    # -------------------------------------------------------------- actions

    def test_connection(self) -> None:
        collected = self._collect()
        if collected is None:
            return
        settings, token = collected
        network, uuid = self.network, self.archive_uuid
        self._set_busy(True, f"Verbindung zu kDrive {settings.drive_id} wird getestet …")

        def work() -> backup.ConnectionTest:
            secret = token or backup.stored_token(settings, network.credentials) or ""
            return backup.check_connection(settings, secret, client_factory=network.kdrive_factory, archive_uuid=uuid)

        self.runner.submit(work, self._tested, self._failed, name="backup-test")

    def _tested(self, result: backup.ConnectionTest) -> None:
        self._set_busy(False)
        self.last_test = result
        text = "<br>".join(_html(line) for line in result.text().splitlines())
        if result.ok:
            self.banner.show_message("ok", f"<b>Verbindung in Ordnung.</b><br>{text}")
        else:
            self.banner.show_message("error", f"<b>Verbindung fehlgeschlagen.</b><br>{text}")

    def _failed(self, exc: BaseException) -> None:
        self._set_busy(False)
        self.banner.show_message("error", _html(error_text(exc)))

    def save(self, *, start_backup: bool = True) -> None:
        collected = self._collect()
        if collected is None:
            return
        settings, token = collected
        session, network = self.session, self.network
        self.start_backup_requested = start_backup
        self._set_busy(True, "Wird gespeichert …")

        def work() -> backup.BackupSettings:
            return backup.configure(session.open(), drive_id=settings.drive_id, token=token, space=settings.space,
                                    folder=settings.folder, store=network.credentials)  # fmt: skip

        self.runner.submit(work, self._saved, self._failed, name="backup-save")

    def _saved(self, settings: backup.BackupSettings) -> None:
        self._set_busy(False)
        self.saved = settings
        self.accept()


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
