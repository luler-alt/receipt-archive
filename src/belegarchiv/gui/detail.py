"""Detail view of one Beleg: preview, current values, change history, timestamps, text, actions.

Data is loaded in a worker (``load_detail``): the current view
(``Archive.get`` - checks the manifest hash against the log), an offline
re-verification of the stored RFC 3161 tokens
(``timestamps.verify_beleg_timestamps``), the OpenTimestamps proof
(``ots.inspect``), the text-recognition state and text, the paper-scan
confirmation, the kDrive backup state of each file and the paper-disposal
status with its reasons (tab "Backup & Papier"), and (Phase 6) the end of the
retention period ("Aufbewahrungspflicht bis", Art. 958f OR).

Actions (all through the library, all logged): "Original öffnen"
(``Archive.open_file_path`` logs ``beleg_opened``, then the file opens in
the Windows default program), "Korrigieren…", "Buchungsreferenz…", "Scan
bestätigen…" (paper Belege archived without the confirmation), "Nummer
kopieren", "Neue Version erfassen" (ingest with ``supersedes``). There is
deliberately no delete function (retention 10 years, GeBüV/OR).

The in-app preview only renders the file for display and is not logged as an
access; opening the original in another program is.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import backup, fulltext, ots, timestamps
from ..manifest import PAPER_SOURCES, field_label
from ..retention import RetentionSettings, retention_until
from ..views import BelegView
from .formatting import (
    BACKUP_COLORS,
    BACKUP_LABELS,
    DISPOSAL_COLORS,
    OCR_COLORS,
    OCR_LABELS,
    STAMP_COLORS,
    STAMP_LABELS,
    format_field,
    format_ts_local,
    size_text,
)
from .icons import app_icon, status_icon
from .preview import PreviewWidget
from .session import ArchiveSession
from .widgets import Banner, copy_to_clipboard, error_text, hint_label, show_error
from .workers import TaskRunner

DISPLAY_FIELDS = (
    "belegdatum", "lieferant", "betrag", "mwst_betrag", "mwst_satz", "kategorie", "notiz", "buchungsreferenz", "source",
)  # fmt: skip


@dataclass
class DetailData:
    view: BelegView
    stored_path: Path
    stamps: timestamps.BelegTimestampReport
    ots_info: ots.OtsInfo
    ots_state: ots.OtsState
    ocr: fulltext.OcrState
    text: str | None
    paper_confirmation: dict[str, Any] | None
    backup_settings: backup.BackupSettings | None = None
    backup_state: backup.BelegBackupState | None = None
    disposal: backup.DisposalStatus | None = None
    retention_until: str | None = None  # ISO date: end of the retention period (Art. 958f OR)
    retention_label: str = "31.12."  # end of the business year


def load_detail(session: ArchiveSession, beleg_id: str) -> DetailData:
    """Worker: everything the detail view shows (read-only, offline)."""
    archive = session.open()
    view = archive.get(beleg_id)
    entries = list(archive.log_entries())
    return DetailData(
        view=view,
        stored_path=view.stored_file(archive.archive_dir),
        stamps=timestamps.verify_beleg_timestamps(archive, beleg_id, entries),
        ots_info=ots.inspect(archive, beleg_id),
        ots_state=ots.states_from_entries(entries)[beleg_id],
        ocr=fulltext.beleg_state(archive, beleg_id),
        text=fulltext.stored_text(archive, beleg_id),
        paper_confirmation=archive.paper_scan_confirmation(beleg_id),
        backup_settings=backup.BackupSettings.from_archive(archive),
        backup_state=backup.backup_log(archive).belege.get(beleg_id),
        disposal=backup.disposal_status(archive, beleg_id),
        **_retention(archive, view),
    )


def _retention(archive, view: BelegView) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    try:
        settings = RetentionSettings.from_archive(archive)
    except Exception:  # an invalid config.json value must not hide the Beleg
        settings = RetentionSettings()
    belegdatum = view.value("belegdatum")
    until = retention_until(belegdatum, settings).isoformat() if belegdatum else None
    return {"retention_until": until, "retention_label": settings.label}


def open_original(session: ArchiveSession, beleg_id: str) -> Path:
    """Worker: logs ``beleg_opened`` and returns the path of the original."""
    return session.open().open_file_path(beleg_id)


class DetailDialog(QDialog):
    changed = Signal(str)  # Beleg ID whose data changed (main window refreshes)

    def __init__(
        self,
        session: ArchiveSession,
        runner: TaskRunner,
        beleg_id: str,
        parent: QWidget | None = None,
        *,
        on_new_version: Callable[[str, dict[str, Any]], None] | None = None,
        on_show_beleg: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.session, self.runner, self.beleg_id = session, runner, beleg_id
        self.on_new_version = on_new_version
        self.on_show_beleg = on_show_beleg
        self.data: DetailData | None = None
        self.setWindowTitle(f"Beleg {beleg_id}")
        self.setWindowIcon(app_icon())
        self.resize(1180, 780)
        self.setSizeGripEnabled(True)

        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.title = QLabel(f"Beleg {beleg_id}")
        self.title.setObjectName("Heading")
        top.addWidget(self.title)
        top.addStretch(1)
        self.loading = QLabel("Wird geladen …")
        top.addWidget(self.loading)
        layout.addLayout(top)
        self.banner = Banner("info")
        self.banner.hide()
        self.banner.label.linkActivated.connect(lambda link: self.on_show_beleg and self.on_show_beleg(link))
        layout.addWidget(self.banner)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.preview = PreviewWidget(runner)
        splitter.addWidget(self.preview)
        self.tabs = QTabWidget()
        self.fields_tab = QWidget()
        self.fields_form = QFormLayout(self.fields_tab)
        self.tabs.addTab(self.fields_tab, "Angaben")
        self.history_table = QTableWidget(0, 5)
        self.history_table.setHorizontalHeaderLabels(["Zeit", "Art", "Feld", "Bisher → Neu", "Grund"])
        self._setup_table(self.history_table)
        self.tabs.addTab(self.history_table, "Änderungen")
        stamp_tab = QWidget()
        stamp_layout = QVBoxLayout(stamp_tab)
        self.stamp_summary = QLabel()
        self.stamp_summary.setWordWrap(True)
        stamp_layout.addWidget(self.stamp_summary)
        self.stamp_table = QTableWidget(0, 4)
        self.stamp_table.setHorizontalHeaderLabels(["Zeitstempelstelle", "Zeit (genTime)", "Seriennummer", "Prüfung"])
        self._setup_table(self.stamp_table)
        stamp_layout.addWidget(self.stamp_table, 1)
        self.ots_label = QLabel()
        self.ots_label.setWordWrap(True)
        stamp_layout.addWidget(self.ots_label)
        stamp_layout.addWidget(hint_label(
            "Die Zeitstempel beweisen, dass Original und Angaben seit diesem Zeitpunkt unverändert sind. "
            "Unabhängige Prüfung mit OpenSSL: siehe Prüfanleitung."
        ))  # fmt: skip
        self.tabs.addTab(stamp_tab, "Zeitstempel")
        text_tab = QWidget()
        text_layout = QVBoxLayout(text_tab)
        self.ocr_label = QLabel()
        self.ocr_label.setWordWrap(True)
        text_layout.addWidget(self.ocr_label)
        self.text_view = QPlainTextEdit()
        self.text_view.setReadOnly(True)
        text_layout.addWidget(self.text_view, 1)
        copy_text = QPushButton("Text kopieren")
        copy_text.clicked.connect(lambda: copy_to_clipboard(self.text_view.toPlainText()))
        text_layout.addWidget(copy_text, 0, Qt.AlignmentFlag.AlignRight)
        self.tabs.addTab(text_tab, "Erkannter Text")
        backup_tab = QWidget()
        backup_layout = QVBoxLayout(backup_tab)
        self.disposal_label = QLabel()
        self.disposal_label.setObjectName("DisposalDetail")
        self.disposal_label.setWordWrap(True)
        self.disposal_label.setTextFormat(Qt.TextFormat.RichText)
        backup_layout.addWidget(self.disposal_label)
        self.backup_summary = QLabel()
        self.backup_summary.setWordWrap(True)
        backup_layout.addWidget(self.backup_summary)
        self.backup_table = QTableWidget(0, 3)
        self.backup_table.setHorizontalHeaderLabels(["Datei", "Backup", "Bestätigt am"])
        self._setup_table(self.backup_table)
        backup_layout.addWidget(self.backup_table, 1)
        backup_layout.addWidget(hint_label(
            "Gesichert = auf das kDrive hochgeladen und durch erneutes Herunterladen geprüft (SHA-256 identisch). "
            "Auf dem kDrive wird nie etwas gelöscht, und Belege (Original, Manifest, Zeitstempel) werden nie "
            "überschrieben."
        ))  # fmt: skip
        self.tabs.addTab(backup_tab, "Backup && Papier")
        splitter.addWidget(self.tabs)
        splitter.setSizes([560, 600])
        layout.addWidget(splitter, 1)

        buttons = QHBoxLayout()
        self.open_button = QPushButton("Original öffnen")
        self.open_button.setToolTip("Öffnet die archivierte Originaldatei im Standardprogramm (wird protokolliert)")
        self.open_button.clicked.connect(self.open_original)
        self.correct_button = QPushButton("Korrigieren…")
        self.correct_button.clicked.connect(self.correct)
        self.ref_button = QPushButton("Buchungsreferenz…")
        self.ref_button.clicked.connect(self.set_reference)
        self.confirm_button = QPushButton("Scan bestätigen…")
        self.confirm_button.setToolTip("Bestätigen, dass Scan/Foto vollständig und gut lesbar ist")
        self.confirm_button.clicked.connect(self.confirm_scan)
        self.copy_button = QPushButton("Nummer kopieren")
        self.copy_button.clicked.connect(lambda: copy_to_clipboard(self.beleg_id))
        self.version_button = QPushButton("Neue Version erfassen…")
        self.version_button.setToolTip("Eine korrigierte Fassung archivieren, die diesen Beleg ersetzt "
                                       "(dieser bleibt archiviert)")  # fmt: skip
        self.version_button.clicked.connect(self.new_version)
        close = QPushButton("Schliessen")
        close.clicked.connect(self.accept)
        for button in (self.open_button, self.correct_button, self.ref_button, self.confirm_button,
                       self.copy_button, self.version_button):  # fmt: skip
            buttons.addWidget(button)
            button.setEnabled(False)
        self.copy_button.setEnabled(True)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.reload()

    @staticmethod
    def _setup_table(table: QTableWidget) -> None:
        table.verticalHeader().hide()
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setWordWrap(True)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)

    # ------------------------------------------------------------ loading

    def reload(self) -> None:
        self.loading.show()
        beleg_id = self.beleg_id
        # owner=self: a dialog closed before its data arrived simply drops the result.
        self.runner.submit(lambda: load_detail(self.session, beleg_id), self._loaded, self._failed, name="detail",
                           owner=self)  # fmt: skip

    def _failed(self, exc: BaseException) -> None:
        self.loading.hide()
        self.banner.show_message("error", error_text(exc))

    def _loaded(self, data: DetailData) -> None:
        first = self.data is None
        self.data = data
        self.loading.hide()
        view = data.view
        if first:
            self.preview.set_file(data.stored_path)
        self._fill_fields(data)
        self._fill_history(view)
        self._fill_stamps(data)
        self._fill_text(data)
        self._fill_backup(data)
        banners = []
        if view.superseded_by:
            banners.append(f'Dieser Beleg wurde durch <a href="{view.superseded_by}">{view.superseded_by}</a> ersetzt '
                           "(neue Version). Er bleibt archiviert.")  # fmt: skip
        if view.manifest.get("supersedes"):
            old = view.manifest["supersedes"]
            banners.append(f'Dieser Beleg ersetzt <a href="{old}">{old}</a>.')
        if banners:
            self.banner.show_message("info", " ".join(banners))
        else:
            self.banner.hide()
        paper = view.source in PAPER_SOURCES
        for button in (self.open_button, self.correct_button, self.ref_button, self.version_button):
            button.setEnabled(True)
        self.version_button.setEnabled(not view.superseded_by)
        self.confirm_button.setVisible(paper and data.paper_confirmation is None)
        self.confirm_button.setEnabled(True)

    def _fill_fields(self, data: DetailData) -> None:
        while self.fields_form.rowCount():
            self.fields_form.removeRow(0)
        view = data.view
        corrected = view.corrected_fields()
        currency = view.value("waehrung")
        for name in DISPLAY_FIELDS:
            text = format_field(name, view.value(name), currency if name in ("betrag", "mwst_betrag") else None)
            label = QLabel(text or "–")
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setWordWrap(True)
            if name in corrected:
                note = "nachgetragen" if name == "buchungsreferenz" else "geändert"
                label.setText(f"{text or '–'}   <span style='color:#b36b00'>({note}, siehe Änderungen)</span>")
                original = view.manifest["fields"].get(name) if name != "source" else view.manifest["source"]
                label.setToolTip(f"Ursprünglich erfasst: {format_field(name, original) or '(leer)'}")
            self.fields_form.addRow(field_label(name) + ":", label)
        m = view.manifest
        if view.source in PAPER_SOURCES:
            conf = data.paper_confirmation
            self.fields_form.addRow(
                "Scan vollständig:",
                QLabel(f"bestätigt am {format_ts_local(conf['ts_utc'])}" if conf else "nicht bestätigt"),
            )
        if data.retention_until:
            retention = QLabel(f"{format_field('belegdatum', data.retention_until)}   "
                               f"<span style='color:#5f6b7a'>(10 Jahre ab Ende des Geschäftsjahres, "
                               f"Art. 958f OR)</span>")  # fmt: skip
            retention.setObjectName("RetentionLabel")
            retention.setToolTip("Bis zu diesem Tag muss der Beleg mindestens aufbewahrt werden (Ende des "
                                 f"Geschäftsjahres am {data.retention_label} plus 10 Jahre). Das Programm löscht "
                                 "nie etwas; der Beleg bleibt auch danach archiviert.")  # fmt: skip
            self.fields_form.addRow("Aufbewahrungspflicht bis:", retention)
        self.fields_form.addRow(QLabel(""))
        for label_text, value in (
            ("Archiviert am", format_ts_local(m["archived_at_utc"], seconds=True)),
            ("Originaldateiname", m["original_filename"]),
            ("Dateityp / Grösse", f"{m['media_type']} / {size_text(m['size_bytes'])}"),
            ("SHA-256", m["sha256"]),
            ("Gespeichert als", str(data.stored_path)),
        ):
            value_label = QLabel(value)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value_label.setWordWrap(True)
            self.fields_form.addRow(label_text + ":", value_label)

    def _fill_history(self, view: BelegView) -> None:
        self.history_table.setRowCount(0)
        currency = view.value("waehrung")
        for h in view.history:
            row = self.history_table.rowCount()
            self.history_table.insertRow(row)
            kind = "Korrektur" if h["event"] == "metadata_corrected" else "Buchungsreferenz"
            change = f"{format_field(h['field'], h['old'], currency) or '–'} → {format_field(h['field'], h['new'], currency)}"
            for column, text in enumerate(
                (format_ts_local(h["ts_utc"]), kind, field_label(h["field"]), change, h.get("reason") or "")
            ):
                self.history_table.setItem(row, column, QTableWidgetItem(text))
        self.tabs.setTabText(1, f"Änderungen ({len(view.history)})")

    def _fill_stamps(self, data: DetailData) -> None:
        report = data.stamps
        status = report.status
        self.stamp_summary.setText(
            f"Status: <b>{STAMP_LABELS[status.level]}</b> – {status.count} von {status.required} "
            "nötigen Zeitstempeln."
            + ("" if status.level == timestamps.LEVEL_COMPLETE else
               " Fehlende Zeitstempel werden beim nächsten Programmstart mit Internetverbindung nachgeholt.")
        )  # fmt: skip
        self.tabs.setTabIcon(2, status_icon(STAMP_COLORS[status.level]))
        self.stamp_table.setRowCount(0)
        for check in report.checks:
            info = status.tokens.get(check.tsa, {})
            row = self.stamp_table.rowCount()
            self.stamp_table.insertRow(row)
            verdict = QTableWidgetItem("gültig" if check.ok else f"UNGÜLTIG: {check.message}")
            verdict.setIcon(status_icon("green" if check.ok else "red"))
            for column, item in enumerate((
                QTableWidgetItem(check.tsa),
                QTableWidgetItem(format_ts_local(info.get("gen_time"), seconds=True)),
                QTableWidgetItem(str(info.get("serial", ""))),
                verdict,
            )):  # fmt: skip
                self.stamp_table.setItem(row, column, item)
        problems = "".join(f"<br><b>Fehler:</b> {p}" for p in report.problems)
        ots_ok = "" if data.ots_info.ok else f" <b>Fehler:</b> {data.ots_info.message}"
        self.ots_label.setText(f"OpenTimestamps (Bitcoin): {data.ots_state.summary()}.{ots_ok}{problems}")

    def _fill_text(self, data: DetailData) -> None:
        level = data.ocr.level
        self.tabs.setTabIcon(3, status_icon(OCR_COLORS.get(level, "grey")))
        summary = OCR_LABELS.get(level, level)
        if data.ocr.completed:
            c = data.ocr.completed
            summary += f" ({c['chars']} Zeichen, {format_ts_local(c['ts_utc'])})"
        self.ocr_label.setText(
            f"Texterkennung: {summary}. Der Text dient nur der Suche; massgebend ist das Original."
        )
        self.text_view.setPlainText((data.text or "").replace("\f", "\n\n--- neue Seite ---\n\n"))

    def _fill_backup(self, data: DetailData) -> None:
        disposal = data.disposal
        if disposal is None or disposal.level == backup.DISPOSAL_DIGITAL:
            self.disposal_label.setText("Digitales Original – es gibt keinen Papierbeleg.")
        elif disposal.allowed:
            self.disposal_label.setText(
                "<b style='color:#2e7d32'>✓ Das Papieroriginal darf entsorgt werden.</b><br>Scan bestätigt, "
                "Zeitstempel vollständig, Original, Manifest und Zeitstempel auf dem kDrive gesichert und geprüft."
            )
        else:
            items = "".join(f"<li>{reason}</li>" for reason in disposal.reasons)
            self.disposal_label.setText(f"<b style='color:#b36b00'>⏳ Papieroriginal noch aufbewahren.</b> Es fehlt:<ul>{items}</ul>")
        if disposal is not None and disposal.level != backup.DISPOSAL_DIGITAL:
            self.tabs.setTabIcon(4, status_icon(DISPOSAL_COLORS[disposal.level]))
        settings, state = data.backup_settings, data.backup_state
        self.backup_table.setRowCount(0)
        if settings is None or not settings.configured or state is None:
            self.backup_summary.setText("Backup auf kDrive: nicht eingerichtet (Archiv → Backup (kDrive)…).")
            return
        self.backup_summary.setText(f"Backup auf <b>{settings.location}</b>: {BACKUP_LABELS[state.level]}.")
        for sha, label in state.required().items():
            info = state.confirmed.get(sha)
            row = self.backup_table.rowCount()
            self.backup_table.insertRow(row)
            conflict = next((p for p in state.conflicts if info is None and _is_file(p, label, state.id)), None)
            if info is not None:
                verdict, color = f"gesichert ({info.get('action')})", BACKUP_COLORS[backup.LEVEL_DONE]
            elif conflict:
                verdict, color = "Konflikt: weicht auf dem kDrive ab", BACKUP_COLORS[backup.LEVEL_CONFLICT]
            else:
                verdict, color = "ausstehend", BACKUP_COLORS[backup.LEVEL_PENDING]
            status_item = QTableWidgetItem(verdict)
            status_item.setIcon(status_icon(color))
            for column, item in enumerate((QTableWidgetItem(label), status_item,
                                           QTableWidgetItem(format_ts_local(info["ts_utc"]) if info else ""))):  # fmt: skip
                self.backup_table.setItem(row, column, item)

    # ------------------------------------------------------------ actions

    def open_original(self) -> None:
        self.open_button.setEnabled(False)
        beleg_id = self.beleg_id

        def done(path: Path) -> None:
            self.open_button.setEnabled(True)
            try:
                os.startfile(str(path))  # Windows default program for the file type
            except OSError as exc:
                show_error(self, "Original öffnen", exc)

        def failed(exc: BaseException) -> None:
            self.open_button.setEnabled(True)
            show_error(self, "Original öffnen", exc)

        self.runner.submit(lambda: open_original(self.session, beleg_id), done, failed, name="open", owner=self)

    def correct(self, field_name: str = "belegdatum") -> None:
        from .dialogs import CorrectionDialog

        if self.data is None:
            return
        dialog = CorrectionDialog(self.session, self.runner, self.data.view, self,
                                  field_name if isinstance(field_name, str) else "belegdatum")  # fmt: skip
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.changed.emit(self.beleg_id)
            self.reload()

    def set_reference(self) -> None:
        from .dialogs import BuchungsrefDialog

        if self.data is None:
            return
        dialog = BuchungsrefDialog(self.session, self.runner, self.data.view, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.changed.emit(self.beleg_id)
            self.reload()

    def confirm_scan(self) -> None:
        box = QMessageBox(
            QMessageBox.Icon.Question,
            "Scan bestätigen",
            f"Ist der Scan bzw. das Foto von Beleg {self.beleg_id} vollständig und gut lesbar "
            "(alle Seiten, Betrag, Datum und Lieferant erkennbar)?\n\nDie Bestätigung wird protokolliert.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            self,
        )
        box.button(QMessageBox.StandardButton.Yes).setText("Ja, bestätigen")
        box.button(QMessageBox.StandardButton.No).setText("Abbrechen")
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        beleg_id = self.beleg_id
        self.runner.submit(
            lambda: self.session.open().confirm_paper_scan(beleg_id),
            lambda _entry: (self.changed.emit(beleg_id), self.reload()),
            lambda exc: show_error(self, "Scan bestätigen", exc),
            name="confirm",
            owner=self,
        )

    def new_version(self) -> None:
        if self.data is None or self.on_new_version is None:
            return
        view = self.data.view
        values: dict[str, Any] = {name: view.value(name) for name in (*DISPLAY_FIELDS, "waehrung")}
        self.on_new_version(self.beleg_id, values)


def _is_file(path: str, label: str, beleg_id: str) -> bool:
    """Does a backup path belong to the required file with this label (to show open conflicts)?"""
    name = path.rsplit("/", 1)[-1]
    if label == "Manifest":
        return name == "manifest.json"
    if label.startswith("Zeitstempel "):
        return name == f"manifest.json.{label.split(' ', 1)[1]}.tsr"
    if label.startswith("OpenTimestamps"):
        return name == "manifest.json.ots"
    return name.startswith(f"{beleg_id}.")  # the original
