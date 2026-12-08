"""Smaller dialogs: correction, Buchungsreferenz, note, "Archiv prüfen", log viewer, help/about.

All writes go through the library (``Archive.correct_metadata``,
``Archive.set_buchungsreferenz``, ``Archive.add_note``,
``verification.verify_archive``…) in a worker
thread; errors are shown inline in the dialog (German texts of the
library's ``ValidationError``), so the user can fix the input without
starting over. Nothing here can delete or overwrite archived data.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QSortFilterProxyModel,
    Qt,
    QUrl,
    Signal,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTableView,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import __version__, verification
from ..manifest import CORRECTABLE_FIELDS, SOURCES, field_label
from ..views import BelegView
from .formatting import (
    EVENT_LABELS,
    SOURCE_LABELS,
    entry_beleg_id,
    event_details,
    format_field,
    format_ts_local,
    input_value,
)
from .icons import app_icon, docs_dir, status_icon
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


def _ok_cancel(ok_text: str) -> QDialogButtonBox:
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    box.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
    box.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
    return box


# ------------------------------------------------------------- correction


class CorrectionDialog(QDialog):
    """Correct one field of a Beleg: field, new value, mandatory reason -> ``metadata_corrected``."""

    def __init__(self, session: ArchiveSession, runner: TaskRunner, view: BelegView,
                 parent: QWidget | None = None, field_name: str = "belegdatum") -> None:  # fmt: skip
        super().__init__(parent)
        self.session, self.runner, self.view = session, runner, view
        self.entry: dict[str, Any] | None = None
        self.setWindowTitle(f"Beleg {view.id} korrigieren")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.addWidget(
            hint_label(
                "Die Korrektur wird mit Begründung im Protokoll festgehalten. Das Original und seine "
                "ursprünglichen Angaben bleiben unverändert erhalten."
            )
        )
        form = QFormLayout()
        self.field_combo = QComboBox()
        for name in CORRECTABLE_FIELDS:
            self.field_combo.addItem(field_label(name), name)
        form.addRow("Feld", self.field_combo)
        self.current_label = QLabel()
        form.addRow("Bisheriger Wert", self.current_label)
        self.value_stack = QStackedWidget()
        self.value_line = QLineEdit()
        self.value_date = DateField()
        self.value_source = QComboBox()
        for key in SOURCES:
            self.value_source.addItem(SOURCE_LABELS[key], key)
        for widget in (self.value_line, self.value_date, self.value_source):
            self.value_stack.addWidget(widget)
        form.addRow("Neuer Wert", self.value_stack)
        self.value_error = error_label()
        form.addRow("", self.value_error)
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("Pflicht, z.B. Tippfehler beim Erfassen")
        form.addRow("Begründung *", self.reason)
        self.reason_error = error_label()
        form.addRow("", self.reason_error)
        layout.addLayout(form)
        self.general_error = error_label()
        layout.addWidget(self.general_error)
        self.buttons = _ok_cancel("Korrektur speichern")
        self.buttons.accepted.connect(self.submit)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.field_combo.currentIndexChanged.connect(self._field_changed)
        self.field_combo.setCurrentIndex(max(0, self.field_combo.findData(field_name)))
        self._field_changed()

    def selected_field(self) -> str:
        return self.field_combo.currentData()

    def _field_changed(self) -> None:
        name = self.selected_field()
        current = self.view.value(name)
        self.current_label.setText(format_field(name, current, self.view.value("waehrung")) or "(leer)")
        if name == "source":
            self.value_stack.setCurrentWidget(self.value_source)
            self.value_source.setCurrentIndex(max(0, self.value_source.findData(current)))
        elif name == "belegdatum":
            self.value_stack.setCurrentWidget(self.value_date)
            self.value_date.set_iso(current)
        else:
            self.value_stack.setCurrentWidget(self.value_line)
            self.value_line.setText(input_value(name, current))
        set_error(self.value_error, None)

    def new_value(self) -> str:
        widget = self.value_stack.currentWidget()
        if widget is self.value_source:
            return self.value_source.currentData()
        if widget is self.value_date:
            return self.value_date.text()
        return self.value_line.text()

    def submit(self) -> None:
        reason = self.reason.text().strip()
        set_error(self.reason_error, None if reason else "Bitte eine Begründung angeben.")
        set_error(self.value_error, None)
        set_error(self.general_error, None)
        if not reason:
            self.reason.setFocus()
            return
        name, value, beleg_id = self.selected_field(), self.new_value(), self.view.id
        self.buttons.setEnabled(False)
        self.runner.submit(
            lambda: self.session.open().correct_metadata(beleg_id, name, value, reason),
            self._done,
            self._failed,
            name="correct",
            owner=self,
        )

    def _done(self, entry: dict[str, Any]) -> None:
        self.entry = entry
        self.accept()

    def _failed(self, exc: BaseException) -> None:
        self.buttons.setEnabled(True)
        set_error(self.value_error, error_text(exc))


class BuchungsrefDialog(QDialog):
    """Set/change the Buchungsreferenz (``annotation_set``)."""

    def __init__(self, session: ArchiveSession, runner: TaskRunner, view: BelegView,
                 parent: QWidget | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.session, self.runner, self.view = session, runner, view
        self.entry: dict[str, Any] | None = None
        self.setWindowTitle(f"Buchungsreferenz für {view.id}")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.addWidget(hint_label("Zum Beispiel die Nummer des Buchungssatzes in der Buchhaltung. Wird protokolliert."))
        form = QFormLayout()
        form.addRow("Bisher", QLabel(view.value("buchungsreferenz") or "(keine)"))
        self.value = QLineEdit(view.value("buchungsreferenz") or "")
        self.value.selectAll()
        form.addRow("Buchungsreferenz", self.value)
        layout.addLayout(form)
        self.error = error_label()
        layout.addWidget(self.error)
        self.buttons = _ok_cancel("Speichern")
        self.buttons.accepted.connect(self.submit)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def submit(self) -> None:
        value, beleg_id = self.value.text(), self.view.id
        set_error(self.error, None)
        self.buttons.setEnabled(False)
        self.runner.submit(
            lambda: self.session.open().set_buchungsreferenz(beleg_id, value),
            self._done,
            self._failed,
            name="buchungsref",
            owner=self,
        )

    def _done(self, entry: dict[str, Any]) -> None:
        self.entry = entry
        self.accept()

    def _failed(self, exc: BaseException) -> None:
        self.buttons.setEnabled(True)
        set_error(self.error, error_text(exc))


class NoteDialog(QDialog):
    """Free-text note into the log (``note_added``), e.g. for the Störfall-Protokoll."""

    def __init__(self, session: ArchiveSession, runner: TaskRunner, parent: QWidget | None = None,
                 beleg_id: str = "") -> None:  # fmt: skip
        super().__init__(parent)
        self.session, self.runner = session, runner
        self.entry: dict[str, Any] | None = None
        self.setWindowTitle("Notiz ins Protokoll")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.addWidget(hint_label(
            "Zum Beispiel ein Störfall und was unternommen wurde, eine Kontrolle von Hand oder die Übergabe "
            "eines Papieroriginals. Die Notiz wird mit Datum und Zeit im Protokoll festgehalten und kann "
            "danach nicht mehr geändert werden (eine Ergänzung ist eine weitere Notiz)."))  # fmt: skip
        form = QFormLayout()
        self.beleg = QLineEdit(beleg_id)
        self.beleg.setPlaceholderText("optional, z.B. 2026-12-004")
        form.addRow("Betrifft Beleg", self.beleg)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Text der Notiz")
        self.text.setTabChangesFocus(True)
        form.addRow("Notiz *", self.text)
        layout.addLayout(form)
        self.error = error_label()
        layout.addWidget(self.error)
        self.buttons = _ok_cancel("Ins Protokoll eintragen")
        self.buttons.accepted.connect(self.submit)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.text.setFocus()

    def submit(self) -> None:
        text, beleg_id = self.text.toPlainText(), self.beleg.text().strip() or None
        set_error(self.error, None)
        if not text.strip():
            set_error(self.error, "Bitte einen Text eingeben.")
            self.text.setFocus()
            return
        self.buttons.setEnabled(False)
        self.runner.submit(lambda: self.session.open().add_note(text, beleg_id), self._done, self._failed,
                           name="note", owner=self)  # fmt: skip

    def _done(self, entry: dict[str, Any]) -> None:
        self.entry = entry
        self.accept()

    def _failed(self, exc: BaseException) -> None:
        self.buttons.setEnabled(True)
        set_error(self.error, error_text(exc))


# ----------------------------------------------------------- verification

SEVERITY_ICONS = {
    verification.SEV_ERROR: "red",
    verification.SEV_WARN: "orange",
    verification.SEV_HINT: "blue",
    verification.SEV_OK: "green",
}
SEVERITY_GROUPS = {
    verification.SEV_ERROR: "Fehler",
    verification.SEV_WARN: "Warnungen",
    verification.SEV_HINT: "Hinweise",
    verification.SEV_OK: "In Ordnung",
}


def run_verification(session: ArchiveSession, *, remote: bool = False, progress: Any = None,
                     cancel: threading.Event | None = None) -> verification.VerificationResult:  # fmt: skip
    """Worker: the full verification (``verification.verify_archive``; writes and logs the Prüfbericht)."""
    return verification.verify_archive(session.open(), remote=remote, network=session.network, progress=progress,
                                       cancel=cancel)  # fmt: skip


def last_check_text(entries: list[dict[str, Any]]) -> tuple[str, str]:
    """("Letzte Prüfung: 08.12.2026 – in Ordnung", colour) from the log (grey/green/orange/red).

    1.1: a check without Fehler but with Warnungen (e.g. a time of storage not
    proven in time) is orange and says so; it is never shown as "in Ordnung".
    """
    entry = verification.last_verification(entries)
    if entry is None:
        return "Letzte Prüfung: noch nie", "grey"
    data = entry["data"]
    when = format_ts_local(entry["ts_utc"]).split(" ")[0]
    scope = " (inkl. kDrive)" if data.get("scope") == verification.SCOPE_REMOTE else ""
    warnings = (data.get("counts") or {}).get(verification.SEV_WARN, 0)
    if data.get("ok") and data.get("time_proof_ok") is False:
        return f"Letzte Prüfung: {when}{scope} – keine Fehler, Zeitnachweis lückenhaft ({warnings} Warnung(en))", "orange"
    if data.get("ok") and warnings:
        return f"Letzte Prüfung: {when}{scope} – keine Fehler, {warnings} Warnung(en)", "orange"
    if data.get("ok"):
        return f"Letzte Prüfung: {when}{scope} – in Ordnung", "green"
    errors = (data.get("counts") or {}).get(verification.SEV_ERROR, 0)
    return f"Letzte Prüfung: {when}{scope} – {errors} FEHLER gefunden", "red"


class VerifyDialog(QDialog):
    """"Archiv prüfen": the full verification in a worker with progress bar, cancel and the results by severity."""

    checked = Signal(object)  # VerificationResult (also when it found errors; not when cancelled)

    def __init__(self, session: ArchiveSession, runner: TaskRunner, parent: QWidget | None = None, *,
                 remote_available: bool = False, last_check: str = "") -> None:  # fmt: skip
        super().__init__(parent)
        self.session, self.runner = session, runner
        self.result: verification.VerificationResult | None = None
        self.cancel_event: threading.Event | None = None
        self.setWindowTitle("Archiv prüfen")
        self.setWindowIcon(app_icon())
        self.resize(920, 640)
        layout = QVBoxLayout(self)
        layout.addWidget(hint_label(
            "Prüft das ganze Archiv: jedes Original wird neu gehasht (SHA-256 und SHA-512) und mit Manifest und "
            "Protokoll verglichen, alle Zeitstempel werden offline nachgeprüft, dazu Protokoll-Hashkette, Siegel, "
            "Re-Siegel, Lesbarkeit der Dateien, Schreibschutz und Backup-Stand. Das Ergebnis wird als Prüfbericht "
            "gespeichert und protokolliert (GeBüV Art. 10). Das Programm prüft zudem alle 30 Tage automatisch."
        ))  # fmt: skip
        self.last_label = QLabel(last_check)
        self.last_label.setProperty("role", "hint")
        layout.addWidget(self.last_label)
        self.remote_check = QCheckBox("inkl. kDrive-Vergleich (lädt jede Datei vom kDrive herunter – dauert länger)")
        self.remote_check.setEnabled(remote_available)
        self.remote_check.setToolTip("Vergleicht zusätzlich jede Datei mit der Kopie auf dem kDrive (SHA-256)."
                                     if remote_available else "Backup auf kDrive ist nicht eingerichtet oder offline.")  # fmt: skip
        layout.addWidget(self.remote_check)
        bar = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        bar.addWidget(self.progress, 1)
        self.start_button = QPushButton("Prüfung starten")
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self.start)
        bar.addWidget(self.start_button)
        self.cancel_button = QPushButton("Abbrechen")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel)
        bar.addWidget(self.cancel_button)
        layout.addLayout(bar)
        self.status = QLabel("Bereit.")
        layout.addWidget(self.status)
        self.verdict = QLabel("")
        self.verdict.setObjectName("Heading")
        self.verdict.setWordWrap(True)
        layout.addWidget(self.verdict)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Ergebnis", "Bereich", "Beleg", "Meldung"])
        self.tree.setRootIsDecorated(True)
        self.tree.setWordWrap(True)
        self.tree.setAlternatingRowColors(True)
        header = self.tree.header()
        for column in range(3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        layout.addWidget(self.tree, 1)
        buttons = QHBoxLayout()
        self.report_button = QPushButton("Bericht öffnen")
        self.report_button.setEnabled(False)
        self.report_button.setToolTip("Den gespeicherten Prüfbericht (Textdatei) im Standardprogramm öffnen")
        self.report_button.clicked.connect(self.open_report)
        self.folder_button = QPushButton("Ordner der Prüfberichte")
        self.folder_button.setEnabled(False)
        self.folder_button.clicked.connect(self.open_folder)
        close = QPushButton("Schliessen")
        close.setAutoDefault(False)
        close.clicked.connect(self.close)
        for button in (self.report_button, self.folder_button):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)

    @property
    def running(self) -> bool:
        return self.cancel_event is not None

    def start(self) -> None:
        if self.running:
            return
        remote = self.remote_check.isChecked() and self.remote_check.isEnabled()
        self.cancel_event = threading.Event()
        event, session = self.cancel_event, self.session
        self.result = None
        self.tree.clear()
        self.verdict.setText("")
        self.progress.setRange(0, 0)
        self.status.setText("Prüfung läuft …")
        for button in (self.start_button, self.report_button, self.folder_button):
            button.setEnabled(False)
        self.remote_check.setEnabled(False)
        self.cancel_button.setEnabled(True)

        def work(progress):  # type: ignore[no-untyped-def]
            return run_verification(session, remote=remote, progress=progress, cancel=event)

        self.runner.submit(work, self._done, self._failed, on_progress=self._progress, name="verify", owner=self)

    def cancel(self) -> None:
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.cancel_button.setEnabled(False)
            self.status.setText("Wird abgebrochen …")

    def _progress(self, value: Any) -> None:
        if isinstance(value, verification.Progress) and value.total:
            self.progress.setRange(0, value.total)
            self.progress.setValue(min(value.done, value.total))
        self.status.setText(str(getattr(value, "text", value)))

    def _finish(self) -> None:
        self.cancel_event = None
        self.cancel_button.setEnabled(False)
        self.start_button.setEnabled(True)
        self.start_button.setText("Erneut prüfen")
        self.remote_check.setEnabled(self.remote_check.toolTip().startswith("Vergleicht"))

    def _failed(self, exc: BaseException) -> None:
        self._finish()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.status.setText("")
        self.verdict.setText(f"<span style='color:#b3261e'>Prüfung nicht möglich: {_esc(error_text(exc))}</span>")

    def _done(self, result: verification.VerificationResult) -> None:
        self._finish()
        self.result = result
        self.progress.setRange(0, 1)
        self.progress.setValue(1 if not result.cancelled else 0)
        if result.cancelled:
            self.status.setText("Abgebrochen.")
            self.verdict.setText("Prüfung abgebrochen – es wurde kein Prüfbericht gespeichert.")
            return
        warnings = result.counts.get(verification.SEV_WARN, 0)
        if not result.ok:
            color, text = "#b3261e", f"Prüfung NICHT bestanden – {result.counts.get(verification.SEV_ERROR, 0)} Fehler."
        elif warnings:
            # 1.1: Warnungen (e.g. missing time proof) must be visible in the headline.
            color, text = "#a15c00", f"Prüfung bestanden mit {warnings} Warnung(en) – bitte die Warnungen ansehen."
        else:
            color, text = "#1e7a3c", "Prüfung bestanden – keine Fehler gefunden."
        proof = ""
        if result.time_proof:
            proof_color = "#1e7a3c" if result.time_proof_ok else "#a15c00"
            proof = f"<br><span style='color:{proof_color};font-weight:normal'>{_esc(result.time_proof)}</span>"
        self.verdict.setText(f"<span style='color:{color}'>{text}</span>{proof}")
        self.status.setText(f"{result.summary()} · {len(result.belege)} Beleg(e) · Dauer {result.duration_ms / 1000:.1f} s"
                            + (f" · Bericht: {result.report_txt.name}" if result.report_txt else ""))  # fmt: skip
        self._fill_tree(result)
        self.report_button.setEnabled(result.report_txt is not None)
        self.folder_button.setEnabled(result.report_txt is not None)
        self.checked.emit(result)

    def _fill_tree(self, result: verification.VerificationResult) -> None:
        self.tree.clear()
        for severity in verification.SEVERITIES:
            findings = result.by_severity(severity)
            if severity == verification.SEV_OK:
                findings = findings + [
                    verification.Finding(verification.SEV_OK, "Beleg", "alle Prüfungen in Ordnung", b.id)
                    for b in result.belege if b.severity == verification.SEV_OK
                ]  # fmt: skip
            group = QTreeWidgetItem([f"{SEVERITY_GROUPS[severity]} ({len(findings)})", "", "", ""])
            group.setIcon(0, status_icon(SEVERITY_ICONS[severity]))
            group.setData(0, Qt.ItemDataRole.UserRole, severity)
            font = group.font(0)
            font.setBold(True)
            group.setFont(0, font)
            for finding in findings:
                item = QTreeWidgetItem([severity, finding.area, finding.beleg_id or "", finding.message])
                item.setToolTip(3, finding.message + (f"\n{finding.path}" if finding.path else ""))
                group.addChild(item)
            self.tree.addTopLevelItem(group)
            group.setExpanded(severity in (verification.SEV_ERROR, verification.SEV_WARN) and bool(findings))

    def group_counts(self) -> dict[str, int]:
        """Severity -> number of entries shown (for tests and screenshots)."""
        return {self.tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole): self.tree.topLevelItem(i).childCount()
                for i in range(self.tree.topLevelItemCount())}  # fmt: skip

    def open_report(self) -> None:
        if self.result is not None and self.result.report_txt is not None:
            try:
                os.startfile(str(self.result.report_txt))
            except OSError as exc:
                show_error(self, "Bericht öffnen", exc)

    def open_folder(self) -> None:
        if self.result is not None and self.result.report_txt is not None:
            try:
                os.startfile(str(self.result.report_txt.parent))
            except OSError as exc:
                show_error(self, "Ordner öffnen", exc)

    def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        self.cancel()  # a running check stops at the next step; nothing is saved
        super().closeEvent(event)


# --------------------------------------------------------------- log viewer


LOG_COLUMNS = ("Nr.", "Zeit", "Ereignis", "Beleg", "Details")


class LogModel(QAbstractTableModel):
    def __init__(self, entries: list[dict[str, Any]]) -> None:
        super().__init__()
        self.rows = [
            (e["seq"], format_ts_local(e["ts_utc"], seconds=True), EVENT_LABELS.get(e["event"], e["event"]),
             entry_beleg_id(e), event_details(e), e["event"])  # fmt: skip
            for e in reversed(entries)  # newest first
        ]

    def rowCount(self, parent: QModelIndex | None = None) -> int:
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex | None = None) -> int:
        return 0 if parent is not None and parent.isValid() else len(LOG_COLUMNS)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return str(row[index.column()])
        if role == Qt.ItemDataRole.UserRole:
            return row[5]  # event key
        return None

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return LOG_COLUMNS[section]
        return None


class LogFilter(QSortFilterProxyModel):
    def __init__(self) -> None:
        super().__init__()
        self.beleg = ""
        self.event = ""

    def set_filter(self, beleg: str, event: str) -> None:
        if hasattr(self, "beginFilterChange"):  # Qt >= 6.10 (invalidateFilter is deprecated there)
            self.beginFilterChange()
            self.beleg, self.event = beleg.strip(), event
            self.endFilterChange()
        else:
            self.beleg, self.event = beleg.strip(), event
            self.invalidateFilter()

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:
        model = self.sourceModel()
        assert isinstance(model, LogModel)
        _seq, _ts, _label, beleg, _details, event = model.rows[row]
        if self.beleg and self.beleg not in beleg:
            return False
        return not self.event or event == self.event


class LogViewerDialog(QDialog):
    """Read-only view of the audit log with a filter by Beleg number and event type."""

    def __init__(self, session: ArchiveSession, runner: TaskRunner, parent: QWidget | None = None,
                 beleg_id: str = "") -> None:  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle("Protokoll (nur lesen)")
        self.resize(1050, 640)
        layout = QVBoxLayout(self)
        layout.addWidget(hint_label(
            "Jeder Vorgang im Archiv wird hier fortlaufend und fälschungssicher (Hashkette) festgehalten. "
            "Einträge können nicht geändert oder gelöscht werden."
        ))  # fmt: skip
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Beleg-Nr.:"))
        self.beleg_filter = QLineEdit(beleg_id)
        self.beleg_filter.setPlaceholderText("z.B. 2026-12-001")
        self.beleg_filter.setClearButtonEnabled(True)
        bar.addWidget(self.beleg_filter)
        bar.addWidget(QLabel("Ereignis:"))
        self.event_filter = QComboBox()
        self.event_filter.addItem("Alle", "")
        for key, label in sorted(EVENT_LABELS.items(), key=lambda kv: kv[1]):
            self.event_filter.addItem(label, key)
        bar.addWidget(self.event_filter)
        bar.addStretch(1)
        self.count_label = QLabel("Wird geladen …")
        bar.addWidget(self.count_label)
        layout.addLayout(bar)
        self.table = QTableView()
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.proxy = LogFilter()
        self.proxy.setSourceModel(LogModel([]))
        self.table.setModel(self.proxy)
        layout.addWidget(self.table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Schliessen")
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.beleg_filter.textChanged.connect(self._apply_filter)
        self.event_filter.currentIndexChanged.connect(self._apply_filter)
        self.loaded = False
        runner.submit(lambda: list(session.open().log_entries()), self._loaded, self._failed, name="log", owner=self)

    def _loaded(self, entries: list[dict[str, Any]]) -> None:
        self.proxy.setSourceModel(LogModel(entries))
        header = self.table.horizontalHeader()
        for column in range(4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.loaded = True
        self._apply_filter()

    def _failed(self, exc: BaseException) -> None:
        self.count_label.setText(f"Fehler: {error_text(exc)}")

    def _apply_filter(self) -> None:
        self.proxy.set_filter(self.beleg_filter.text(), self.event_filter.currentData() or "")
        total = self.proxy.sourceModel().rowCount()
        self.count_label.setText(f"{self.proxy.rowCount()} von {total} Einträgen")


# ------------------------------------------------------------------- help


class HelpDialog(QDialog):
    """Shows the user manual (docs/Benutzerhandbuch.md, rendered by Qt's Markdown support)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Benutzerhandbuch")
        self.setWindowIcon(app_icon())
        self.resize(900, 760)
        layout = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        folder = docs_dir()
        if folder is not None:
            path = folder / "Benutzerhandbuch.md"
            self.browser.setSearchPaths([str(folder)])
            self.browser.setSource(QUrl.fromLocalFile(str(path)))
        else:
            self.browser.setPlainText("Das Benutzerhandbuch wurde nicht gefunden.")
        layout.addWidget(self.browser)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Schliessen")
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


def about_text(root: Path) -> str:
    folder = docs_dir()
    docs = f"<br>Dokumentation: {folder}" if folder else ""
    return (
        f"<h3>Belegarchiv {__version__}</h3>"
        "<p>Revisionssicheres Archiv für Buchhaltungsbelege nach Geschäftsbücherverordnung (GeBüV) "
        "und Art. 958f OR: unveränderliche Originale, hashverkettetes Protokoll, Zeitstempel von zwei "
        "unabhängigen Zeitstempelstellen und OpenTimestamps.</p>"
        f"<p>Archiv: {root}{docs}</p>"
        "<p>Hilfe: Menü <i>Hilfe → Benutzerhandbuch</i> (F1).</p>"
    )


def show_about(parent: QWidget, root: Path) -> None:
    box = QMessageBox(parent)
    box.setWindowTitle("Über Belegarchiv")
    box.setIconPixmap(app_icon().pixmap(64, 64))
    box.setText(about_text(root))
    box.exec()


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

