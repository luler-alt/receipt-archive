"""First start: create a new archive or open an existing one; also shown if the archive is missing.

The proposal is ``config.DEFAULT_ARCHIVE_ROOT``,
``%USERPROFILE%\\Documents\\Belegarchiv`` (or ``BELEGARCHIV_ROOT``). "Neues Archiv anlegen" calls ``app.init_archive``
(only allowed in an empty or new folder - the library refuses anything else
with a German message); "Bestehendes Archiv öffnen" checks that the folder
contains an archive. The chosen folder is returned to the launcher, which
stores it in the per-user settings.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from .. import app
from .icons import app_icon
from .settings import archive_exists, default_root_proposal
from .widgets import Banner, error_label, error_text, hint_label, set_error


class FirstRunDialog(QDialog):
    """Returns the chosen archive root in ``self.root`` after ``exec()`` == Accepted."""

    def __init__(self, parent: QWidget | None = None, *, message: str | None = None,
                 proposal: Path | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.root: Path | None = None
        self.setWindowTitle("Belegarchiv – Archiv wählen")
        self.setWindowIcon(app_icon())
        self.setMinimumWidth(640)
        layout = QVBoxLayout(self)
        title = QLabel("Willkommen beim Belegarchiv")
        title.setObjectName("Heading")
        layout.addWidget(title)
        layout.addWidget(hint_label(
            "Das Archiv ist ein Ordner, in dem alle Belege unveränderlich, mit Protokoll und Zeitstempeln "
            "abgelegt werden. Bitte einmalig wählen, ob ein neues Archiv angelegt oder ein bestehendes "
            "geöffnet werden soll. Die Wahl wird gespeichert."
        ))  # fmt: skip
        if message:
            banner = Banner("warn")
            banner.show_message("warn", message)
            layout.addWidget(banner)

        self.new_radio = QRadioButton("Neues Archiv anlegen")
        self.open_radio = QRadioButton("Bestehendes Archiv öffnen")
        group = QButtonGroup(self)
        group.addButton(self.new_radio)
        group.addButton(self.open_radio)
        layout.addSpacing(6)
        layout.addWidget(self.new_radio)
        layout.addWidget(hint_label("    Der Ordner muss leer sein oder wird neu erstellt."))
        layout.addWidget(self.open_radio)
        layout.addWidget(hint_label("    Ein Ordner, der bereits ein Belegarchiv enthält (z.B. nach einer Neuinstallation)."))

        row = QHBoxLayout()
        row.addWidget(QLabel("Ordner:"))
        proposal = proposal or default_root_proposal()
        self.path_edit = QLineEdit(str(proposal))
        row.addWidget(self.path_edit, 1)
        browse = QPushButton("Durchsuchen…")
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        layout.addLayout(row)
        self.error = error_label()
        layout.addWidget(self.error)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText("Weiter")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Beenden")
        buttons.accepted.connect(self.submit)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        # Pre-select what fits the proposed folder.
        (self.open_radio if archive_exists(proposal) else self.new_radio).setChecked(True)
        self.new_radio.toggled.connect(lambda _checked: set_error(self.error, None))

    def _browse(self) -> None:
        start = self.path_edit.text().strip()
        while start and not Path(start).exists() and Path(start).parent != Path(start):
            start = str(Path(start).parent)
        folder = QFileDialog.getExistingDirectory(self, "Archiv-Ordner wählen", start)
        if folder:
            self.path_edit.setText(str(Path(folder)))

    def submit(self) -> None:
        text = self.path_edit.text().strip()
        if not text:
            set_error(self.error, "Bitte einen Ordner angeben.")
            return
        path = Path(text).expanduser()
        if not path.is_absolute():
            set_error(self.error, "Bitte einen vollständigen Pfad angeben (z.B. C:\\Buchhaltung\\Belegarchiv).")
            return
        if self.open_radio.isChecked():
            if not archive_exists(path):
                set_error(self.error, f"Im Ordner {path} wurde kein Belegarchiv gefunden.")
                return
        else:
            if archive_exists(path):
                set_error(self.error, f"Im Ordner {path} gibt es bereits ein Belegarchiv. "
                                      "Bitte «Bestehendes Archiv öffnen» wählen.")  # fmt: skip
                return
            try:
                app.init_archive(path)
            except Exception as exc:  # German message from the library (e.g. folder not empty)
                set_error(self.error, error_text(exc))
                return
        self.root = path.resolve()
        self.accept()
