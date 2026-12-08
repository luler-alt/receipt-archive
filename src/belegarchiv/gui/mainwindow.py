"""Main window: drop zone, search and filters, table of Belege, status bar, menus.

* **Drop zone** ("Beleg hierher ziehen – PDF oder Foto") + "Datei wählen…"
  (Ctrl+O). Files can also be dropped anywhere on the window, handed over by
  a second start (desktop shortcut, "Senden an"), or passed on the command
  line. All of them go into one "Beleg erfassen" queue (``AddDialog``).
* **Search** (Ctrl+F): full-text search over fields and recognised text
  (``Archive.search``), live while typing (short delay), plus filters
  Jahr/Monat (Belegdatum), Kategorie and Papier (entsorgbar / aufbewahren).
* **Table**: Nummer, Belegdatum, Lieferant, Betrag, Kategorie,
  Buchungsref., Zeitstempel (green/yellow/red), Texterkennung status,
  Backup (gesichert / ausstehend / Konflikt) and Papier ("✓ entsorgbar",
  "⏳ aufbewahren", "—" for digital originals; reasons in the tooltip).
  Double-click or Enter opens the detail view. Without a search the newest
  Beleg is on top; with a search the best hits are on top.
* **Status bar**: archive path, "Letzte Prüfung" (Phase 6; red when the last
  full check found errors), backup state (link to set it up when it is not
  configured), last maintenance result, busy indicator.
* **Maintenance**: ``app.run_maintenance`` runs in the background at start
  and every few hours (pending timestamps, OTS, OCR, daily seal, kDrive
  backup). Offline is normal: the status bar says what is pending; no error
  dialogs.
* **Closing** (1.1): after the background work has finished, entries newer
  than the last seal are sealed (one TSA token, short timeouts, small
  "Protokoll wird versiegelt …" window), so their time of storage is proven
  at once and not only at the next start.
* **Menus**: Archiv prüfen (full verification, Phase 6), Prüfpaket
  erstellen…, Protokoll, Ordner öffnen, Wartung jetzt ausführen, Backup
  (kDrive)…, Jetzt sichern, Benutzerhandbuch (F1), Über.

Reads for the table run on the UI thread with a short lock timeout
(index queries take milliseconds); everything else runs in workers.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QByteArray,
    QModelIndex,
    QSortFilterProxyModel,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QAction, QBrush, QColor, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QProgressBar,
    QProgressDialog,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .. import app, backup, config, ids, seals, timestamps
from ..errors import ArchiveLockedError
from ..index import SNIPPET_CLOSE, SNIPPET_OPEN
from ..timeutil import ZURICH
from .adddialog import AddDialog
from .backupdialog import BackupSettingsDialog
from .data import History, StatusMaps, date_range, years_of
from .detail import DetailDialog
from .dialogs import (
    HelpDialog,
    LogViewerDialog,
    NoteDialog,
    VerifyDialog,
    last_check_text,
    show_about,
)
from .exportdialog import ExportDialog
from .formatting import (
    BACKUP_COLORS,
    BACKUP_LABELS,
    DISPOSAL_COLORS,
    DISPOSAL_LABELS,
    MONTHS,
    OCR_COLORS,
    OCR_LABELS,
    STAMP_COLORS,
    STAMP_LABELS,
    format_date,
    format_money,
    format_ts_local,
)
from .icons import app_icon, status_icon
from .session import UI_LOCK_TIMEOUT, ArchiveSession
from .settings import UserSettings, save_settings
from .style import set_flag
from .widgets import error_text, show_error
from .workers import TaskRunner

FILE_FILTER = "Belege (*.pdf *.jpg *.jpeg *.png *.heic *.heif *.tif *.tiff);;Alle Dateien (*)"
SEARCH_DELAY_MS = 250
MAINTENANCE_INTERVAL_MS = 4 * 60 * 60 * 1000  # OTS proofs become final after hours; seal daily

COLUMNS = ("Nummer", "Belegdatum", "Lieferant", "Betrag", "Kategorie", "Buchungsref.", "Zeitstempel", "Text",
           "Backup", "Papier")  # fmt: skip
(COL_ID, COL_DATE, COL_SUPPLIER, COL_AMOUNT, COL_CATEGORY, COL_REF, COL_STAMP, COL_OCR, COL_BACKUP,
 COL_PAPER) = range(len(COLUMNS))  # fmt: skip
PAPER_FILTERS = (("Alle", None), ("entsorgbar", backup.DISPOSAL_ALLOWED), ("aufbewahren", backup.DISPOSAL_KEEP))
BACKUP_STATUS_COLORS = {backup.LEVEL_DONE: "#2e7d32", backup.LEVEL_PENDING: "#5f6670", backup.LEVEL_CONFLICT: "#c62828"}
CHECK_COLORS = {"green": "#2e7d32", "grey": "#5f6670", "orange": "#a15c00", "red": "#c62828"}
_logger = logging.getLogger(__name__)
SORT_ROLE = Qt.ItemDataRole.UserRole + 1
ID_ROLE = Qt.ItemDataRole.UserRole + 2


class BelegTableModel(QAbstractTableModel):
    """Rows from the search index plus status maps."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[dict[str, Any]] = []
        self.status = StatusMaps()

    def set_rows(self, rows: list[dict[str, Any]], status: StatusMaps) -> None:
        self.beginResetModel()
        self.rows, self.status = rows, status
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | None = None) -> int:
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex | None = None) -> int:
        return 0 if parent is not None and parent.isValid() else len(COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section]
        return None

    def _stamp(self, beleg_id: str) -> timestamps.StampStatus | None:
        return self.status.stamps.get(beleg_id)

    def _backup(self, beleg_id: str) -> backup.BelegBackupState | None:
        return self.status.backup.get(beleg_id) if self.status.backup_configured else None

    def disposal(self, row: dict[str, Any]) -> backup.DisposalStatus:
        return self.status.disposal(row["id"], row.get("source"))

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        column = index.column()
        beleg_id = row["id"]
        if role == ID_ROLE:
            return beleg_id
        if role == Qt.ItemDataRole.DisplayRole:
            return self._display(row, column)
        if role == SORT_ROLE:
            return self._sort_key(row, column)
        if role == Qt.ItemDataRole.DecorationRole:
            if column == COL_STAMP and (stamp := self._stamp(beleg_id)):
                return status_icon(STAMP_COLORS[stamp.level])
            if column == COL_OCR and (state := self.status.ocr.get(beleg_id)):
                return status_icon(OCR_COLORS.get(state.level, "grey"))
            if column == COL_BACKUP and (bstate := self._backup(beleg_id)):
                return status_icon(BACKUP_COLORS[bstate.level])
            if column == COL_PAPER:
                level = self.disposal(row).level
                return status_icon(DISPOSAL_COLORS[level]) if level != backup.DISPOSAL_DIGITAL else None
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(row, column)
        if role == Qt.ItemDataRole.TextAlignmentRole and column == COL_AMOUNT:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole and row.get("superseded_by"):
            return QBrush(QColor("#8a8f98"))
        return None

    def _display(self, row: dict[str, Any], column: int) -> str:
        beleg_id = row["id"]
        if column == COL_ID:
            return beleg_id + ("  (ersetzt)" if row.get("superseded_by") else "")
        if column == COL_DATE:
            return format_date(row.get("belegdatum"))
        if column == COL_SUPPLIER:
            return row.get("lieferant") or ""
        if column == COL_AMOUNT:
            return format_money(row.get("waehrung"), row.get("betrag"))
        if column == COL_CATEGORY:
            return row.get("kategorie") or ""
        if column == COL_REF:
            return row.get("buchungsreferenz") or ""
        if column == COL_STAMP:
            stamp = self._stamp(beleg_id)
            return f"{stamp.count}/{stamp.required}" if stamp else ""
        if column == COL_OCR:
            state = self.status.ocr.get(beleg_id)
            return OCR_LABELS.get(state.level, "") if state else ""
        if column == COL_BACKUP:
            if not self.status.backup_configured:
                return "–"
            bstate = self._backup(beleg_id)
            return BACKUP_LABELS[bstate.level] if bstate else ""
        if column == COL_PAPER:
            return DISPOSAL_LABELS[self.disposal(row).level]
        return ""

    def _sort_key(self, row: dict[str, Any], column: int) -> Any:
        if column == COL_ID:
            year, month, number = ids.sort_key(row["id"])
            return f"{year:06d}-{month:02d}-{number:08d}"  # numeric order as text
        if column == COL_AMOUNT:
            try:
                return float(Decimal(row.get("betrag") or "0"))  # sorting only, never stored
            except ArithmeticError:
                return 0.0
        if column == COL_DATE:
            return row.get("belegdatum") or ""
        if column == COL_STAMP:
            stamp = self._stamp(row["id"])
            return stamp.count if stamp else -1
        if column == COL_PAPER:
            return {backup.DISPOSAL_ALLOWED: 0, backup.DISPOSAL_KEEP: 1}.get(self.disposal(row).level, 2)
        return (self._display(row, column) or "").casefold()

    def _tooltip(self, row: dict[str, Any], column: int) -> str | None:
        beleg_id = row["id"]
        if column == COL_STAMP and (stamp := self._stamp(beleg_id)):
            names = ", ".join(sorted(stamp.tokens)) or "keine"
            text = f"Zeitstempel {STAMP_LABELS[stamp.level]}: {stamp.count} von {stamp.required} ({names})"
            if stamp.level != timestamps.LEVEL_COMPLETE:
                text += "\nWird beim nächsten Start mit Internetverbindung automatisch nachgeholt."
            return text
        if column == COL_OCR and (state := self.status.ocr.get(beleg_id)):
            return f"Texterkennung: {OCR_LABELS.get(state.level, state.level)}"
        if column == COL_BACKUP:
            bstate = self._backup(beleg_id)
            if bstate is None:
                return "Backup auf kDrive nicht eingerichtet (Archiv → Backup (kDrive)…)"
            if bstate.level == backup.LEVEL_CONFLICT:
                return "Konflikt: " + ", ".join(bstate.conflicts) + "\nDie Datei auf dem kDrive weicht ab und wird nie überschrieben."
            missing = bstate.missing()
            return "Auf dem kDrive gesichert und geprüft" if not missing else "Noch nicht gesichert: " + ", ".join(missing)
        if column == COL_PAPER:
            disposal = self.disposal(row)
            if disposal.level == backup.DISPOSAL_DIGITAL:
                return "Digitales Original – es gibt keinen Papierbeleg"
            if disposal.allowed:
                return "Das Papieroriginal darf entsorgt werden."
            return "Papier noch aufbewahren:\n– " + "\n– ".join(disposal.reasons)
        snippet = row.get("snippet")
        if snippet:
            return "Treffer: …" + snippet.replace(SNIPPET_OPEN, "»").replace(SNIPPET_CLOSE, "«") + "…"
        if row.get("superseded_by"):
            return f"Ersetzt durch {row['superseded_by']}"
        return None

    def row_id(self, row: int) -> str:
        return self.rows[row]["id"]


class DropZone(QFrame):
    """The large drop target at the top of the main window."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setMinimumHeight(110)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(24, 12, 24, 12)
        texts = QVBoxLayout()
        title = QLabel("Beleg hierher ziehen – PDF oder Foto")
        title.setObjectName("DropTitle")
        sub = QLabel("Mehrere Dateien auf einmal sind möglich. Erlaubt: PDF, JPEG, PNG, HEIC, TIFF.")
        sub.setObjectName("DropSub")
        texts.addStretch(1)
        texts.addWidget(title)
        texts.addWidget(sub)
        texts.addStretch(1)
        layout.addLayout(texts, 1)
        self.button = QPushButton("Datei wählen…")
        self.button.setMinimumHeight(36)
        self.button.setMinimumWidth(160)
        self.button.setToolTip("Belegdatei auswählen (Ctrl+O)")
        self.button.clicked.connect(self.clicked.emit)
        layout.addWidget(self.button)

    def set_drag_active(self, active: bool) -> None:
        set_flag(self, "dragActive", "true" if active else "false")


def _local_files(mime) -> list[Path]:  # type: ignore[no-untyped-def]
    if not mime.hasUrls():
        return []
    return [Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile() and Path(url.toLocalFile()).is_file()]


class MainWindow(QMainWindow):
    def __init__(self, session: ArchiveSession, user_settings: UserSettings | None = None,
                 runner: TaskRunner | None = None, *, save_user_settings: bool = True) -> None:  # fmt: skip
        super().__init__()
        self.session = session
        self.user_settings = user_settings or UserSettings()
        self.save_user_settings = save_user_settings
        self.runner = runner or TaskRunner(parent=self)
        self.reader = session.open(lock_timeout=UI_LOCK_TIMEOUT)  # UI-thread reads only
        self.add_dialog: AddDialog | None = None
        self.history = History()
        self.last_maintenance: app.MaintenanceReport | None = None
        self.maintenance_text = ""
        self._status_cache: tuple[Any, StatusMaps] | None = None
        self._quit_when_idle = False
        # 1.1: seal on close (``_finish_close``)
        self._waiting_for_idle = False
        self._close_seal_started = False
        self.close_progress: QProgressDialog | None = None
        self.close_seal_result: Any = None
        self.backup_status: backup.BackupStatus | None = None
        self.last_backup: backup.BackupReport | None = None
        self.backup_dialog: BackupSettingsDialog | None = None
        self.verify_dialog: VerifyDialog | None = None
        self.export_dialog: ExportDialog | None = None
        self._check_cache: tuple[Any, tuple[str, str]] | None = None

        self.setWindowTitle(f"Belegarchiv – {session.root}")
        self.setWindowIcon(app_icon())
        self.setAcceptDrops(True)
        self.resize(1200, 760)
        self._build()
        self._build_actions()
        if self.user_settings.window_geometry:
            try:
                self.restoreGeometry(QByteArray.fromHex(self.user_settings.window_geometry.encode()))
            except (ValueError, TypeError):
                pass
        self.runner.busy_changed.connect(self._busy_changed)
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(SEARCH_DELAY_MS)
        self.search_timer.timeout.connect(self.refresh)
        self.maintenance_timer = QTimer(self)
        self.maintenance_timer.setInterval(MAINTENANCE_INTERVAL_MS)
        self.maintenance_timer.timeout.connect(self.start_maintenance)
        self.refresh()
        # Started right away (not via a timer): the runner then counts it as
        # busy, so closing the window waits for it like for any other task.
        self.refresh_backup_status()

    # ------------------------------------------------------------ building

    def _build(self) -> None:
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(14, 12, 14, 6)
        layout.setSpacing(10)
        self.drop_zone = DropZone()
        self.drop_zone.clicked.connect(self.choose_files)
        layout.addWidget(self.drop_zone)

        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Suchen: Lieferant, Betrag, Nummer, Text auf dem Beleg …  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self.search_timer.start())
        self.search.returnPressed.connect(self.refresh)
        bar.addWidget(self.search, 3)
        bar.addWidget(QLabel("Jahr:"))
        self.year_combo = QComboBox()
        self.year_combo.addItem("Alle", None)
        self.year_combo.currentIndexChanged.connect(self._year_changed)
        bar.addWidget(self.year_combo)
        bar.addWidget(QLabel("Monat:"))
        self.month_combo = QComboBox()
        self.month_combo.addItem("Alle", None)
        for number, name in enumerate(MONTHS, start=1):
            self.month_combo.addItem(name, number)
        self.month_combo.setEnabled(False)
        self.month_combo.currentIndexChanged.connect(lambda _i: self.refresh())
        bar.addWidget(self.month_combo)
        bar.addWidget(QLabel("Kategorie:"))
        self.category_combo = QComboBox()
        self.category_combo.addItem("Alle", None)
        self.category_combo.setMinimumWidth(140)
        self.category_combo.currentIndexChanged.connect(lambda _i: self.refresh())
        bar.addWidget(self.category_combo)
        bar.addWidget(QLabel("Papier:"))
        self.paper_combo = QComboBox()
        for text, value in PAPER_FILTERS:
            self.paper_combo.addItem(text, value)
        self.paper_combo.setToolTip("Nur Papierbelege, deren Original entsorgt werden darf (oder die noch aufzubewahren sind)")
        self.paper_combo.currentIndexChanged.connect(lambda _i: self.refresh())
        bar.addWidget(self.paper_combo)
        layout.addLayout(bar)

        self.model = BelegTableModel()
        self.proxy = QSortFilterProxyModel()
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(SORT_ROLE)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(COL_SUPPLIER, QHeaderView.ResizeMode.Stretch)
        for column, width in ((COL_ID, 130), (COL_DATE, 100), (COL_AMOUNT, 120), (COL_CATEGORY, 130),
                              (COL_REF, 100), (COL_STAMP, 95), (COL_OCR, 100), (COL_BACKUP, 105),
                              (COL_PAPER, 120)):  # fmt: skip
            self.table.setColumnWidth(column, width)
        self.table.doubleClicked.connect(self._open_index)
        self.table.activated.connect(self._open_index)  # Enter on a row
        layout.addWidget(self.table, 1)
        self.count_label = QLabel()
        self.count_label.setProperty("role", "hint")
        layout.addWidget(self.count_label)
        self.setCentralWidget(central)

        status = self.statusBar()
        self.path_label = QLabel(f"Archiv: {self.session.root}")
        status.addWidget(self.path_label)
        self.busy_bar = QProgressBar()
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setFixedWidth(90)
        self.busy_bar.setFixedHeight(14)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.hide()
        self.check_label = QLabel("")
        self.check_label.setTextFormat(Qt.TextFormat.RichText)
        self.check_label.setToolTip("Vollständige Prüfung des Archivs (GeBüV Art. 10); automatisch alle 30 Tage, "
                                    "von Hand mit «Archiv prüfen»")  # fmt: skip
        status.addPermanentWidget(self.check_label)
        self.backup_label = QLabel("")
        self.backup_label.setTextFormat(Qt.TextFormat.RichText)
        self.backup_label.linkActivated.connect(lambda _link: self.show_backup_settings())
        status.addPermanentWidget(self.backup_label)
        self.maintenance_label = QLabel("")
        status.addPermanentWidget(self.maintenance_label)
        status.addPermanentWidget(self.busy_bar)

    def _build_actions(self) -> None:
        menu = self.menuBar()
        file_menu = menu.addMenu("&Datei")
        self.act_add = QAction("Beleg &erfassen…", self, shortcut=QKeySequence("Ctrl+O"))
        self.act_add.triggered.connect(self.choose_files)
        file_menu.addAction(self.act_add)
        self.act_folder = QAction("Archiv-&Ordner öffnen", self)
        self.act_folder.triggered.connect(self.open_folder)
        file_menu.addAction(self.act_folder)
        file_menu.addSeparator()
        act_quit = QAction("&Beenden", self, shortcut=QKeySequence("Ctrl+Q"))
        act_quit.triggered.connect(self.close)
        file_menu.addAction(act_quit)

        archive_menu = menu.addMenu("&Archiv")
        self.act_verify = QAction("Archiv &prüfen", self)
        self.act_verify.triggered.connect(self.verify)
        archive_menu.addAction(self.act_verify)
        self.act_export = QAction("Prüf&paket erstellen…", self)
        self.act_export.setToolTip("Belege eines Geschäftsjahres mit Protokoll, Zeitstempeln und Prüfskript für "
                                   "Steuerprüfung oder Treuhänder exportieren")  # fmt: skip
        self.act_export.triggered.connect(self.show_export)
        archive_menu.addAction(self.act_export)
        self.act_log = QAction("P&rotokoll anzeigen", self)
        self.act_log.triggered.connect(self.show_log)
        archive_menu.addAction(self.act_log)
        self.act_note = QAction("&Notiz ins Protokoll…", self)
        self.act_note.setToolTip("Störfall, Massnahme oder Kontrolle von Hand im Protokoll festhalten")
        self.act_note.triggered.connect(self.show_note)
        archive_menu.addAction(self.act_note)
        self.act_maintenance = QAction("&Wartung jetzt ausführen", self)
        self.act_maintenance.setToolTip("Fehlende Zeitstempel und Texterkennung nachholen, Protokoll versiegeln")
        self.act_maintenance.triggered.connect(self.start_maintenance)
        archive_menu.addAction(self.act_maintenance)
        archive_menu.addSeparator()
        self.act_backup_settings = QAction("&Backup (kDrive)…", self)
        self.act_backup_settings.setToolTip("Backup auf Infomaniak kDrive einrichten und Verbindung testen")
        self.act_backup_settings.triggered.connect(self.show_backup_settings)
        archive_menu.addAction(self.act_backup_settings)
        self.act_backup_now = QAction("Jetzt &sichern", self)
        self.act_backup_now.setToolTip("Alles noch nicht Gesicherte jetzt auf das kDrive hochladen")
        self.act_backup_now.triggered.connect(self.start_backup)
        archive_menu.addAction(self.act_backup_now)

        help_menu = menu.addMenu("&Hilfe")
        act_help = QAction("&Benutzerhandbuch", self, shortcut=QKeySequence("F1"))
        act_help.triggered.connect(self.show_help)
        help_menu.addAction(act_help)
        act_about = QAction("Ü&ber Belegarchiv", self)
        act_about.triggered.connect(lambda: show_about(self, self.session.root))
        help_menu.addAction(act_about)

        act_find = QAction("Suchen", self, shortcut=QKeySequence("Ctrl+F"))
        act_find.triggered.connect(lambda: (self.search.setFocus(), self.search.selectAll()))
        self.addAction(act_find)

        toolbar = self.addToolBar("Werkzeuge")
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        for action in (self.act_add, self.act_verify, self.act_log, self.act_folder, self.act_backup_now):
            toolbar.addAction(action)
        toolbar.addSeparator()
        toolbar.addAction(act_help)

    # -------------------------------------------------------------- table

    def _status_maps(self) -> StatusMaps:
        head = self.reader.log_head()
        if self._status_cache is None or self._status_cache[0] != head:
            self._status_cache = (head, StatusMaps.from_archive(self.reader))
        return self._status_cache[1]

    def current_filters(self) -> dict[str, Any]:
        year = self.year_combo.currentData()
        month = self.month_combo.currentData() if year else None
        date_from, date_to = date_range(year, month)
        return {"date_from": date_from, "date_to": date_to, "kategorie": self.category_combo.currentData()}

    def _paper_filter(self, rows: list[dict[str, Any]], status: StatusMaps) -> list[dict[str, Any]]:
        wanted = self.paper_combo.currentData()
        if wanted is None:
            return rows
        return [r for r in rows if status.disposal(r["id"], r.get("source")).level == wanted]

    def refresh(self) -> None:
        """Reload the table (UI thread, milliseconds); keeps the selection."""
        query = self.search.text().strip()
        filters = self.current_filters()
        selected = self.selected_id()
        try:
            all_rows = self.reader.list()
            rows = self.reader.search(query, **filters) if (query or any(filters.values())) else list(reversed(all_rows))
            status = self._status_maps()
            rows = self._paper_filter(rows, status)
        except ArchiveLockedError:
            # The index is being rebuilt by another task right now; try again shortly.
            self.count_label.setText("Archiv ist gerade beschäftigt – Liste wird gleich aktualisiert …")
            QTimer.singleShot(1000, self, self.refresh)
            return
        except Exception as exc:
            self.count_label.setText(f"Liste konnte nicht geladen werden: {error_text(exc)}")
            return
        self.history = History.from_rows(all_rows)
        self._update_filter_choices(all_rows)
        self._update_check_label()
        self.model.set_rows(rows, status)
        if query or any(filters.values()) or self.paper_combo.currentData():
            self.count_label.setText(f"{len(rows)} Treffer von {len(all_rows)} Belegen")
        else:
            self.count_label.setText(f"{len(all_rows)} Beleg(e) im Archiv")
        if selected:
            self.select_id(selected)

    def _update_check_label(self) -> None:
        """"Letzte Prüfung: …" from the log (re-read only when the log head changed)."""
        try:
            head = self.reader.log_head()
            if self._check_cache is None or self._check_cache[0] != head:
                self._check_cache = (head, last_check_text(list(self.reader.log_entries())))
        except Exception:  # the status line must never break the table refresh
            return
        text, color = self._check_cache[1]
        weight = "font-weight:bold;" if color == "red" else ""
        hint = {"red": " – bitte «Archiv prüfen»", "orange": " – Warnungen unter «Archiv prüfen» ansehen"}.get(color, "")
        self.check_label.setText(f'<span style="color:{CHECK_COLORS.get(color, "#5f6670")};{weight}">{text}{hint}</span>')

    def _update_filter_choices(self, rows: list[dict[str, Any]]) -> None:
        for combo, values in ((self.year_combo, years_of(rows)), (self.category_combo, sorted(self.history.kategorien, key=str.casefold))):
            current = combo.currentData()
            wanted = [None, *values]
            existing = [combo.itemData(i) for i in range(combo.count())]
            if existing == wanted:
                continue
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("Alle", None)
            for value in values:
                combo.addItem(str(value), value)
            combo.setCurrentIndex(max(0, combo.findData(current)) if current is not None else 0)
            combo.blockSignals(False)

    def _year_changed(self) -> None:
        self.month_combo.setEnabled(self.year_combo.currentData() is not None)
        self.refresh()

    def selected_id(self) -> str | None:
        indexes = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return indexes[0].data(ID_ROLE) if indexes else None

    def select_id(self, beleg_id: str) -> None:
        for row in range(self.proxy.rowCount()):
            index = self.proxy.index(row, 0)
            if index.data(ID_ROLE) == beleg_id:
                self.table.selectRow(row)
                self.table.scrollTo(index)
                return

    def visible_ids(self) -> list[str]:
        return [self.proxy.index(r, 0).data(ID_ROLE) for r in range(self.proxy.rowCount())]

    def _open_index(self, index: QModelIndex) -> None:
        beleg_id = index.data(ID_ROLE)
        if beleg_id:
            self.open_detail(beleg_id)

    # ------------------------------------------------------------- adding

    def choose_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Beleg wählen", "", FILE_FILTER)
        if files:
            self.add_files([Path(f) for f in files])

    def add_files(self, paths: list[Path], *, supersedes: str | None = None,
                  base_values: dict[str, Any] | None = None) -> AddDialog | None:  # fmt: skip
        """Queue files for "Beleg erfassen" (opens the dialog or extends the open one)."""
        files = [Path(p) for p in paths if Path(p).is_file()]
        missing = [Path(p) for p in paths if not Path(p).is_file()]
        if missing:
            self.statusBar().showMessage("Nicht gefunden: " + ", ".join(p.name for p in missing), 8000)
        if not files:
            return None
        if self.add_dialog is not None and self.add_dialog.isVisible() and supersedes is None:
            self.add_dialog.add_files(files)
            self.add_dialog.raise_()
            self.add_dialog.activateWindow()
            return self.add_dialog
        dialog = AddDialog(self.session, self.runner, lambda: self.history, self,
                           supersedes=supersedes, base_values=base_values)  # fmt: skip
        dialog.setWindowModality(Qt.WindowModality.NonModal)
        dialog.archived.connect(self._archived)
        dialog.show_beleg.connect(self.open_detail)
        dialog.finished.connect(lambda _r, d=dialog: self._add_dialog_closed(d))
        if supersedes is None:
            self.add_dialog = dialog
        dialog.show()
        dialog.add_files(files)
        return dialog

    def _add_dialog_closed(self, dialog: AddDialog) -> None:
        if self.add_dialog is dialog:
            self.add_dialog = None
        dialog.deleteLater()

    def _archived(self, beleg_id: str) -> None:
        self.refresh()
        self.select_id(beleg_id)
        self.refresh_backup_status()

    def handle_external_files(self, files: list[str]) -> None:
        """Files from a second start (shortcut drop / "Senden an"); empty list = bring to front."""
        self.show()
        self.setWindowState((self.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
        self.raise_()
        self.activateWindow()
        if files:
            self.add_files([Path(f) for f in files])

    def dragEnterEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if _local_files(event.mimeData()):
            event.acceptProposedAction()
            self.drop_zone.set_drag_active(True)

    def dragLeaveEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        self.drop_zone.set_drag_active(False)

    def dropEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        self.drop_zone.set_drag_active(False)
        files = _local_files(event.mimeData())
        if files:
            event.acceptProposedAction()
            self.add_files(files)

    # ------------------------------------------------------------- detail

    def open_detail(self, beleg_id: str) -> DetailDialog:
        dialog = DetailDialog(self.session, self.runner, beleg_id, self,
                              on_new_version=self.new_version, on_show_beleg=self.open_detail)  # fmt: skip
        dialog.changed.connect(lambda _id: self.refresh())
        dialog.finished.connect(lambda _r: dialog.deleteLater())
        dialog.show()
        return dialog

    def new_version(self, beleg_id: str, base_values: dict[str, Any]) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, f"Neue Version für {beleg_id} wählen", "", FILE_FILTER)
        if files:
            self.add_files([Path(files[0])], supersedes=beleg_id, base_values=base_values)

    # -------------------------------------------------------- maintenance

    def start_maintenance(self) -> None:
        """Run ``app.run_maintenance`` in the background (no-op if it is already running)."""
        if self.runner.is_running("maintenance"):
            return
        session = self.session
        self.act_maintenance.setEnabled(False)
        self.maintenance_label.setText("Hintergrund-Wartung läuft …")

        def work(progress):  # type: ignore[no-untyped-def]
            archive = session.open()
            report = app.run_maintenance(archive, network=session.network, progress=progress)
            required = timestamps.TimestampSettings.from_archive(archive).required_tokens
            return report, required

        self.runner.submit(work, self._maintenance_done, self._maintenance_failed,
                           on_progress=self._maintenance_progress, name="maintenance")  # fmt: skip
        if not self.maintenance_timer.isActive():
            self.maintenance_timer.start()

    def _maintenance_progress(self, text: str) -> None:
        self.maintenance_label.setText(f"Hintergrund-Wartung: {text} …")

    def _maintenance_done(self, result: tuple[app.MaintenanceReport, int]) -> None:
        report, required = result
        self.last_maintenance = report
        self.act_maintenance.setEnabled(True)
        self.maintenance_text = maintenance_summary(report, required, config.network_disabled())
        self.maintenance_label.setText(self.maintenance_text)
        self.refresh()
        self._background_work_done()
        self._quit_if_idle()

    def _maintenance_failed(self, exc: BaseException) -> None:
        self.act_maintenance.setEnabled(True)
        now = datetime.now(ZURICH).strftime("%H:%M")
        self.maintenance_text = f"Wartung {now}: nicht abgeschlossen ({error_text(exc)[:120]}) – wird später wiederholt."
        self.maintenance_label.setText(self.maintenance_text)
        self._quit_if_idle()

    # -------------------------------------------------------------- backup

    def show_backup_settings(self) -> BackupSettingsDialog:
        dialog = BackupSettingsDialog(self.session, self.runner, self)
        dialog.accepted.connect(lambda: self._backup_configured(dialog.start_backup_requested))
        dialog.finished.connect(lambda _r: dialog.deleteLater())
        dialog.open()
        self.backup_dialog = dialog
        return dialog

    def _backup_configured(self, start_backup: bool) -> None:
        self._status_cache = None
        self.refresh()
        if start_backup:  # "Speichern und jetzt sichern"
            self.start_backup()
        else:
            self.refresh_backup_status()

    def start_backup(self) -> None:
        """"Jetzt sichern": ``app.run_backup`` in the background (no-op while a backup runs)."""
        if self.runner.is_running("backup"):
            return
        session = self.session
        self.act_backup_now.setEnabled(False)
        self.backup_label.setText("Backup läuft …")

        def work(progress):  # type: ignore[no-untyped-def]
            report = app.run_backup(session.open(), network=session.network, progress=progress, wait_s=30)
            return report, backup.backup_status(session.open())

        self.runner.submit(work, self._backup_done, self._backup_failed,
                           on_progress=lambda text: self.backup_label.setText(f"{text} …"), name="backup")  # fmt: skip

    def _backup_done(self, result: tuple[backup.BackupReport, backup.BackupStatus]) -> None:
        report, status = result
        self.act_backup_now.setEnabled(True)
        self.last_backup = report
        self._show_backup_status(status)
        if report.not_configured:
            self.statusBar().showMessage("Backup ist noch nicht eingerichtet: Archiv → Backup (kDrive)…", 8000)
        elif not report.ok:
            self.statusBar().showMessage(report.problem_text() or report.summary(), 15000)
        else:
            self.statusBar().showMessage(report.summary(), 8000)
        self.refresh()
        self._background_work_done()
        self._quit_if_idle()

    def _backup_failed(self, exc: BaseException) -> None:
        self.act_backup_now.setEnabled(True)
        self.backup_label.setText(f"Backup: nicht abgeschlossen ({error_text(exc)[:80]})")
        self._quit_if_idle()

    def refresh_backup_status(self) -> None:
        """Local backup state (no network) for the status bar, computed in a worker."""
        if self.runner.is_running("backup-status") or self.runner.is_running("backup"):
            return
        session = self.session
        self.runner.submit(lambda: backup.backup_status(session.open()), self._show_backup_status,
                           lambda _exc: None, name="backup-status")  # fmt: skip

    def _show_backup_status(self, status: backup.BackupStatus) -> None:
        self.backup_status = status
        if not status.configured:
            # One friendly hint (no error, nothing logged): backup not set up yet.
            self.backup_label.setText('Backup: nicht eingerichtet – <a href="setup">einrichten…</a>')
            self.backup_label.setToolTip("Zusätzliche Kopie des Archivs auf Infomaniak kDrive")
            return
        color = BACKUP_STATUS_COLORS.get(status.level, "#5f6670")
        self.backup_label.setText(f'<span style="color:{color}">{status.summary()}</span>')
        tip = [f"Ziel: {status.settings.location}"]
        if status.last_success:
            tip.append(f"Letzte Sicherung: {format_ts_local(status.last_success)}")
        if status.failure:
            tip.append(f"Letzter Fehler: {status.failure['error']}")
        tip.extend(f"Konflikt: {path}" for path in status.conflicts)
        self.backup_label.setToolTip("\n".join(tip))

    def _background_work_done(self) -> None:
        """After maintenance/backup: the result view of "Beleg erfassen" may show new states."""
        if self.add_dialog is not None:
            self.add_dialog.refresh_status()
        self.refresh_backup_status()

    # ------------------------------------------------------- other actions

    def verify(self) -> VerifyDialog:
        """"Archiv prüfen": the full verification dialog (one at a time)."""
        if self.verify_dialog is not None and self.verify_dialog.isVisible():
            self.verify_dialog.raise_()
            self.verify_dialog.activateWindow()
            return self.verify_dialog
        settings = backup.BackupSettings.from_archive(self.reader)
        dialog = VerifyDialog(self.session, self.runner, self,
                              remote_available=settings.configured and not config.network_disabled(),
                              last_check=self.check_label.text())  # fmt: skip
        dialog.checked.connect(lambda _result: (self.refresh(), self.refresh_backup_status()))
        dialog.finished.connect(lambda _r, d=dialog: self._dialog_closed(d))
        dialog.show()
        self.verify_dialog = dialog
        return dialog

    def show_export(self) -> ExportDialog:
        """"Prüfpaket erstellen…"."""
        if self.export_dialog is not None and self.export_dialog.isVisible():
            self.export_dialog.raise_()
            return self.export_dialog
        from ..retention import RetentionSettings

        try:
            retention = RetentionSettings.from_archive(self.reader)
        except Exception:
            retention = RetentionSettings()
        try:
            rows = self.reader.list()
        except Exception:
            rows = []
        dialog = ExportDialog(self.session, self.runner, self, rows=rows, retention=retention)
        dialog.created.connect(lambda _result: (self.refresh(), self.refresh_backup_status()))
        dialog.finished.connect(lambda _r, d=dialog: self._dialog_closed(d))
        dialog.show()
        self.export_dialog = dialog
        return dialog

    def _dialog_closed(self, dialog: QDialog) -> None:
        if self.verify_dialog is dialog:
            self.verify_dialog = None
        if self.export_dialog is dialog:
            self.export_dialog = None
        dialog.deleteLater()

    def show_log(self) -> LogViewerDialog:
        dialog = LogViewerDialog(self.session, self.runner, self, beleg_id=self.selected_id() or "")
        dialog.finished.connect(lambda _r: dialog.deleteLater())
        dialog.show()
        return dialog

    def show_note(self) -> NoteDialog:
        """"Notiz ins Protokoll…" (pre-filled with the selected Beleg); a saved note refreshes the status."""
        dialog = NoteDialog(self.session, self.runner, self, beleg_id=self.selected_id() or "")
        dialog.accepted.connect(lambda: self.statusBar().showMessage(
            f"Notiz ins Protokoll eingetragen (Eintrag {dialog.entry['seq']})." if dialog.entry else "", 8000))  # fmt: skip
        dialog.finished.connect(lambda _r: dialog.deleteLater())
        dialog.show()
        return dialog

    def open_folder(self) -> None:
        try:
            os.startfile(str(self.session.root))
        except OSError as exc:
            show_error(self, "Ordner öffnen", exc)

    def show_help(self) -> None:
        dialog = HelpDialog(self)
        dialog.finished.connect(lambda _r: dialog.deleteLater())
        dialog.show()

    # ----------------------------------------------------------- lifecycle

    def _busy_changed(self, busy: bool) -> None:
        self.busy_bar.setVisible(busy)

    def _quit_if_idle(self) -> None:
        if self._quit_when_idle and not self.runner.busy:
            self._finish_close()

    def _close_seal_wanted(self) -> bool:
        """1.1: online and log entries newer than the last seal (then they are sealed before quitting)."""
        if config.network_disabled() or not config.section(self.reader.settings(), "seals").get("on_exit", True):
            return False
        try:
            return bool(seals.unsealed_entries(list(self.reader.log_entries())))
        except Exception:  # unreadable log: let the worker decide (it never raises)
            return True

    def _finish_close(self) -> None:
        """The window is closed (hidden): wait for background work, seal the log (1.1), then quit.

        The seal on close proves the time of today's entries right away instead
        of at the next start (possibly weeks later; the full check warns about
        entries without a timely witness). It is best effort and quick (one
        TSA token, short timeouts, ``app.seal_on_exit``); a small progress
        window says what is happening. A failure only means the seal follows
        at the next start.
        """
        if self.runner.busy:
            if not self._waiting_for_idle:
                self._waiting_for_idle = True
                self.runner.idle.connect(self._finish_close)
            return
        if not self._close_seal_started and self._close_seal_wanted():
            self._close_seal_started = True
            self._start_close_seal()
            self._finish_close()  # the seal task is running now: continue when the runner is idle
            return
        if self.close_progress is not None:
            self.close_progress.close()
        QApplication.quit()

    def _start_close_seal(self) -> None:
        self.close_progress = QProgressDialog("Protokoll wird versiegelt …", "", 0, 0, self)
        self.close_progress.setWindowTitle("Belegarchiv wird beendet")
        self.close_progress.setCancelButton(None)  # type: ignore[arg-type]  # short (timeouts); nothing to cancel
        self.close_progress.setMinimumDuration(0)
        self.close_progress.setWindowModality(Qt.WindowModality.NonModal)
        self.close_progress.show()
        session = self.session

        def work():  # type: ignore[no-untyped-def]
            return app.seal_on_exit(session.open(), network=session.network)

        def done(result) -> None:  # type: ignore[no-untyped-def]
            self.close_seal_result = result
            if result is not None and not result.ok:
                _logger.info("Protokoll-Siegel beim Beenden nicht möglich: %s", "; ".join(result.errors))

        self.runner.submit(work, done, lambda exc: _logger.warning("Siegel beim Beenden: %s", exc), name="close-seal")

    def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if self.save_user_settings:
            self.user_settings.window_geometry = bytes(self.saveGeometry().toHex().data()).decode()
            try:
                save_settings(self.user_settings)
            except OSError:
                pass
        if self.add_dialog is not None and self.add_dialog.busy:
            event.ignore()
            self.add_dialog.raise_()
            return
        for child in self.findChildren(QDialog):
            child.close()
        if self._close_seal_started and not self.runner.busy:
            event.accept()  # closed again after the seal on close (or by the test harness)
            return
        if self.runner.busy or self._close_seal_wanted():
            # Background work (e.g. a timestamp request) finishes invisibly,
            # then the log is sealed (1.1); the process ends as soon as both
            # are done. A new start meanwhile just shows this window again
            # (single instance).
            event.ignore()
            self.hide()
            self._quit_when_idle = True
            self._finish_close()
            return
        event.accept()


def maintenance_summary(report: app.MaintenanceReport, required: int, offline: bool) -> str:
    """One German status line about a maintenance run (offline is normal, not an error)."""
    now = datetime.now(ZURICH).strftime("%H:%M")
    parts = []
    ts = report.timestamps
    incomplete = len(ts.still_incomplete(required))
    if ts.checked == 0:
        parts.append("Zeitstempel vollständig")
    elif incomplete == 0:
        parts.append(f"Zeitstempel für {ts.checked} Beleg(e) nachgeholt")
    else:
        reason = "Offline-Modus" if offline else "keine Verbindung"
        parts.append(f"{incomplete} Beleg(e) mit ausstehendem Zeitstempel ({reason}, wird später nachgeholt)")
    if report.ots.upgraded:
        parts.append(f"{len(report.ots.upgraded)} in Bitcoin verankert")
    ocr = report.ocr
    if ocr.done:
        parts.append(f"Text für {len(ocr.done)} Beleg(e) erkannt")
    if ocr.failed:
        parts.append(f"Texterkennung für {len(ocr.failed)} Beleg(e) nicht möglich")
    if report.seal is not None:
        parts.append("Protokoll versiegelt" if report.seal.ok else "Protokoll-Siegel ausstehend")
    b = report.backup
    if b.stopped:
        parts.append("Backup nicht möglich (wird später wiederholt)")
    elif b.transferred or b.conflicts or b.failed:
        parts.append(b.summary())
    if ts.errors:
        parts.append(f"{len(ts.errors)} Problem(e) – bitte «Archiv prüfen»")
    if report.reseal is not None:
        parts.append("Re-Siegel erstellt" if report.reseal.ok else "Re-Siegel ausstehend")
    if report.reseal_error:
        parts.append("Re-Siegel nicht möglich – bitte «Archiv prüfen»")
    if report.verification is not None:
        parts.append(report.verification.summary())
    if report.verification_error:
        parts.append(f"Archivprüfung nicht möglich ({report.verification_error[:80]})")
    return f"Wartung {now}: " + " · ".join(parts)
