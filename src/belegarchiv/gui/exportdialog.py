"""Dialog "Prüfpaket erstellen…": audit export for the tax audit or the Treuhänder (``export.py``).

The user chooses a business year (or a date range, by Belegdatum or by
archiving date), a target folder outside the archive (e.g. a USB stick), ZIP
or folder, and whether a fresh check runs first (recommended: the new
Prüfbericht is then part of the package). The export runs in a worker with
a progress line and can be cancelled; at the end "Ordner öffnen" shows the
result. The export is logged (``export_created``, without the private path).
"""

from __future__ import annotations

import os
import threading
from datetime import date
from pathlib import Path
from typing import Any

from PySide6.QtCore import QStandardPaths, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from .. import export
from ..errors import BelegarchivError
from ..retention import RetentionSettings
from .icons import app_icon
from .session import ArchiveSession
from .widgets import (
    DateField,
    error_label,
    error_text,
    hint_label,
    set_error,
    show_error,
)
from .workers import TaskRunner


class ExportDialog(QDialog):
    """Choose the range and the target, create the Prüfpaket in a worker."""

    created = Signal(object)  # export.ExportResult

    def __init__(self, session: ArchiveSession, runner: TaskRunner, parent: QWidget | None = None, *,
                 rows: list[dict[str, Any]] | None = None, retention: RetentionSettings | None = None,
                 target_dir: str | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.session, self.runner = session, runner
        self.rows = rows or []
        self.retention = retention or RetentionSettings()
        self.result: export.ExportResult | None = None
        self.cancel_event: threading.Event | None = None
        self.setWindowTitle("Prüfpaket erstellen")
        self.setWindowIcon(app_icon())
        self.setMinimumWidth(640)
        layout = QVBoxLayout(self)
        layout.addWidget(hint_label(
            "Ein Prüfpaket enthält die gewählten Belege mit Manifesten und Zeitstempeln, das vollständige "
            "Protokoll mit Siegeln, die Zertifikate, den neuesten Prüfbericht, eine Liste für Excel (INHALT.csv), "
            "die Prüfanleitung und das Prüfskript pruefen.ps1. Steuerprüfung oder Treuhänder können damit alles "
            "auf einem normalen Windows-PC prüfen – ohne dieses Programm. Das Archiv wird nicht verändert; der "
            "Export wird protokolliert."
        ))  # fmt: skip
        form = QFormLayout()
        self.year_radio = QRadioButton("Geschäftsjahr")
        self.range_radio = QRadioButton("Zeitraum")
        group = QButtonGroup(self)
        group.addButton(self.year_radio)
        group.addButton(self.range_radio)
        self.year_radio.setChecked(True)
        years = sorted({int(r["belegdatum"][:4]) for r in self.rows if r.get("belegdatum")} | {date.today().year},
                       reverse=True)  # fmt: skip
        self.year_combo = QComboBox()
        for year in years:
            self.year_combo.addItem(str(year), year)
        year_row = QHBoxLayout()
        year_row.addWidget(self.year_radio)
        year_row.addWidget(self.year_combo)
        self.year_hint = QLabel()
        self.year_hint.setProperty("role", "hint")
        year_row.addWidget(self.year_hint)
        year_row.addStretch(1)
        form.addRow(year_row)
        range_row = QHBoxLayout()
        range_row.addWidget(self.range_radio)
        self.date_from = DateField()
        self.date_to = DateField()
        today = date.today()
        self.date_from.set_iso(f"{today.year}-01-01")
        self.date_to.set_iso(today.isoformat())
        range_row.addWidget(QLabel("von"))
        range_row.addWidget(self.date_from)
        range_row.addWidget(QLabel("bis"))
        range_row.addWidget(self.date_to)
        range_row.addStretch(1)
        form.addRow(range_row)
        self.archived_check = QCheckBox("nach Archivierungsdatum statt nach Belegdatum auswählen")
        form.addRow(self.archived_check)
        self.count_label = QLabel()
        form.addRow("Belege:", self.count_label)
        target_row = QHBoxLayout()
        default_target = target_dir or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        self.target = QLineEdit(default_target)
        target_row.addWidget(self.target, 1)
        choose = QPushButton("Wählen…")
        choose.setAutoDefault(False)
        choose.clicked.connect(self.choose_target)
        target_row.addWidget(choose)
        form.addRow("Zielordner:", target_row)
        self.zip_check = QCheckBox("als eine ZIP-Datei (empfohlen; mit Prüfsumme .sha256)")
        self.zip_check.setChecked(True)
        form.addRow(self.zip_check)
        self.verify_check = QCheckBox("vorher Archiv prüfen (empfohlen: der neue Prüfbericht kommt ins Paket)")
        self.verify_check.setChecked(True)
        form.addRow(self.verify_check)
        layout.addLayout(form)
        self.error = error_label()
        layout.addWidget(self.error)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setTextVisible(False)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.folder_button = QPushButton("Ordner öffnen")
        self.folder_button.setAutoDefault(False)
        self.folder_button.setEnabled(False)
        self.folder_button.clicked.connect(self.open_folder)
        buttons.addWidget(self.folder_button)
        buttons.addStretch(1)
        self.create_button = QPushButton("Prüfpaket erstellen")
        self.create_button.setDefault(True)
        self.create_button.clicked.connect(self.start)
        self.cancel_button = QPushButton("Abbrechen")
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.clicked.connect(self.cancel_or_close)
        buttons.addWidget(self.create_button)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)
        for signal in (self.year_radio.toggled, self.year_combo.currentIndexChanged, self.archived_check.toggled):
            signal.connect(lambda *_: self.update_count())
        for field in (self.date_from, self.date_to):
            field.line.textChanged.connect(lambda *_: self.update_count())
            field.edited.connect(lambda: self.range_radio.setChecked(True))  # typing a date selects "Zeitraum"
        self.update_count()

    # ------------------------------------------------------------ selection

    def selection(self) -> export.Selection:
        basis = export.BASIS_ARCHIVED if self.archived_check.isChecked() else export.BASIS_BELEGDATUM
        if self.year_radio.isChecked():
            return export.business_year(int(self.year_combo.currentData()), self.retention, basis)
        return export.date_range(self.date_from.text(), self.date_to.text(), basis)

    def update_count(self) -> None:
        try:
            selection = self.selection()
        except BelegarchivError as exc:
            self.count_label.setText(f"(Zeitraum ungültig: {error_text(exc)})")
            return
        self.year_hint.setText(f"{selection.date_from:%d.%m.%Y} – {selection.date_to:%d.%m.%Y}"
                               if self.year_radio.isChecked() else "")  # fmt: skip
        count = 0
        for row in self.rows:
            value = row.get("archived_at_local", "")[:10] if selection.basis == export.BASIS_ARCHIVED else row.get("belegdatum")
            if value and selection.date_from.isoformat() <= value <= selection.date_to.isoformat():
                count += 1
        self.count_label.setText(f"{count} Beleg(e) im gewählten Bereich")

    def choose_target(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Zielordner für das Prüfpaket", self.target.text())
        if folder:
            self.target.setText(folder)

    # ---------------------------------------------------------------- run

    @property
    def running(self) -> bool:
        return self.cancel_event is not None

    def start(self) -> None:
        if self.running:
            return
        set_error(self.error, None)
        try:
            selection = self.selection()
        except BelegarchivError as exc:
            set_error(self.error, error_text(exc))
            return
        target = self.target.text().strip()
        if not target:
            set_error(self.error, "Bitte einen Zielordner wählen.")
            return
        session, as_zip, verify_first = self.session, self.zip_check.isChecked(), self.verify_check.isChecked()
        self.cancel_event = event = threading.Event()
        self.create_button.setEnabled(False)
        self.folder_button.setEnabled(False)
        self.cancel_button.setText("Abbrechen")
        self.progress.setRange(0, 0)
        self.progress.show()
        self.status.setText("Prüfpaket wird erstellt …")

        def work(progress):  # type: ignore[no-untyped-def]
            return export.create_pruefpaket(session.open(), Path(target), selection, as_zip=as_zip,
                                            verify_first=verify_first, network=session.network, progress=progress,
                                            cancel=event)  # fmt: skip

        self.runner.submit(work, self._done, self._failed, on_progress=lambda text: self.status.setText(str(text)),
                           name="export", owner=self)  # fmt: skip

    def cancel_or_close(self) -> None:
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.status.setText("Wird abgebrochen …")
        else:
            self.reject()

    def _finish(self) -> None:
        self.cancel_event = None
        self.progress.hide()
        self.create_button.setEnabled(True)
        self.cancel_button.setText("Schliessen")

    def _failed(self, exc: BaseException) -> None:
        self._finish()
        self.status.setText("")
        set_error(self.error, error_text(exc))

    def _done(self, result: export.ExportResult) -> None:
        self._finish()
        self.result = result
        lines = [f"Prüfpaket erstellt: {result.path}",
                 f"{result.count} Beleg(e), {result.files} Dateien."]  # fmt: skip
        if result.sha256 and result.kind == export.KIND_ZIP:
            lines.append(f"SHA-256 der ZIP-Datei: {result.sha256} (auch in {result.sidecar.name if result.sidecar else ''})")
        if result.verification is not None:
            lines.append(result.verification.summary() + ".")
        lines.append("Prüfen ohne Installation: entpacken, dann pruefen.ps1 ausführen (siehe LIESMICH.txt).")
        # 1.1: the scripts are inside the package; their hashes go to the auditor separately.
        lines += export.script_hash_lines(result.script_hashes)
        self.status.setText("\n".join(lines))
        self.folder_button.setEnabled(True)
        self.created.emit(result)

    def open_folder(self) -> None:
        if self.result is None:
            return
        try:
            os.startfile(str(self.result.path.parent))
        except OSError as exc:
            show_error(self, "Ordner öffnen", exc)

    def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if self.cancel_event is not None:
            self.cancel_event.set()
        super().closeEvent(event)
