"""Dialog "Beleg erfassen": preview + pre-filled form for each dropped/selected file, then the result view.

Flow per file (several files form a queue; one file after the other in the
same window, "Datei 2 von 3"):

1. **Check** (worker): file type (``filetypes.detect``) and SHA-256; the log
   is asked whether this exact file is already archived
   (``Archive.archived_id_for_sha256``). A duplicate is shown at once
   ("bereits archiviert als 2026-12-001") before the user types anything.
2. **Recognise** (worker, spinner): ``fulltext.prepare_file`` - OCR / PDF
   text, cached by SHA-256 so the ingest reuses it - and the field
   suggestions. Suggested values are filled only into fields the user has
   not touched and are marked light yellow with a hint (confidence, source
   line) and clickable alternatives. Lieferant: names the user entered
   before that fit the recognised text (``suggest.rank_known_names``) rank
   above the raw OCR suggestion; the Kategorie last used for that Lieferant
   is proposed.
3. **Archive** (worker): inline validation with ``manifest.validate_field``
   (German messages under the fields); for paper sources the checkbox
   "Scan/Foto ist vollständig und gut lesbar …" is required and recorded in
   the log (``paper_scan_confirmed``). ``Archive.ingest`` runs in a worker
   (timestamps may take up to ~30 s); the window stays responsive.
4. **Result**: the ID in very large type, "Nummer kopieren", timestamp state
   (with an explanation if pending/offline), backup state (kDrive), and for
   paper Belege the reminder to write the number on the paper plus the
   answer to "Papieroriginal darf entsorgt werden?" with the reasons if not
   yet. The states are refreshed when a maintenance/backup run finishes
   (``refresh_status``), so "⏳" turns into "✓" without reopening anything.

With ``supersedes`` the dialog archives a new version of an existing Beleg
(``ingest(..., supersedes=ID)``); the old Beleg stays archived.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import backup, config, filetypes, fulltext, suggest, timestamps
from ..errors import DuplicateError, ValidationError
from ..hashing import sha256_file
from ..manifest import FIELD_NAMES, PAPER_SOURCES, SOURCES, validate_field
from .data import History
from .formatting import BACKUP_COLORS, DISPOSAL_COLORS, OCR_COLORS, SOURCE_LABELS, STAMP_COLORS, input_value
from .icons import app_icon, status_icon
from .preview import PreviewWidget
from .session import ArchiveSession
from .style import set_flag
from .widgets import (
    Banner,
    DateField,
    copy_to_clipboard,
    error_label,
    error_text,
    hint_label,
    set_error,
)
from .workers import TaskRunner

PAPER_CHECK_TEXT = (
    "Scan/Foto ist vollständig und gut lesbar (alle Seiten, Betrag, Datum und Lieferant erkennbar)"
)
CURRENCIES = ("CHF", "EUR", "USD", "GBP")
MIN_ALTERNATIVE_CONFIDENCE = 0.1
VAT_RATES = ("8.1", "2.6", "3.8", "0")
LABELS = {
    "belegdatum": "Belegdatum *",
    "lieferant": "Lieferant *",
    "betrag": "Betrag *",
    "waehrung": "Währung",
    "mwst_betrag": "MWST-Betrag",
    "mwst_satz": "MWST-Satz (%)",
    "kategorie": "Kategorie",
    "notiz": "Notiz",
    "buchungsreferenz": "Buchungsreferenz",
}
PLACEHOLDERS = {
    "betrag": "z.B. 1'234.50",
    "mwst_betrag": "z.B. 29.22",
    "notiz": "optional",
    "buchungsreferenz": "optional, kann auch später gesetzt werden",
    "kategorie": "z.B. IT-Hardware",
    "lieferant": "Name des Geschäfts / der Firma",
}


# ------------------------------------------------------------ worker functions


def check_file(session: ArchiveSession, path: Path) -> tuple[str, str | None]:
    """Type check + SHA-256 + duplicate lookup in the log (fast, before any OCR)."""
    filetypes.detect(path)
    sha256 = sha256_file(path)
    return sha256, session.open().archived_id_for_sha256(sha256)


def prepare(session: ArchiveSession, path: Path) -> fulltext.PreparedFile:
    """Text recognition + suggestions (result cached for the ingest)."""
    return fulltext.prepare_file(path, session.open())


@dataclass
class IngestOutcome:
    """What the result view shows."""

    id: str
    source: str
    warnings: list[str]
    stamp: timestamps.StampStatus
    ocr: fulltext.OcrState
    offline: bool
    backup: backup.BelegBackupState | None = None  # None = backup not set up
    disposal: backup.DisposalStatus | None = None


def beleg_status(session: ArchiveSession, beleg_id: str, outcome: IngestOutcome) -> IngestOutcome:
    """Worker: current timestamp/OCR/backup/disposal state of an archived Beleg (for the result view)."""
    archive = session.open()
    configured = backup.BackupSettings.from_archive(archive).configured
    return IngestOutcome(
        id=beleg_id,
        source=outcome.source,
        warnings=outcome.warnings,
        stamp=timestamps.beleg_status(archive, beleg_id),
        ocr=fulltext.beleg_state(archive, beleg_id),
        offline=config.network_disabled(),
        backup=backup.beleg_backup_state(archive, beleg_id) if configured else None,
        disposal=backup.disposal_status(archive, beleg_id),
    )


def backup_explanation(outcome: IngestOutcome) -> str:
    """German text about the kDrive copy right after archiving."""
    state = outcome.backup
    if state is None:
        return "Backup auf kDrive: nicht eingerichtet (Archiv → Backup (kDrive)…)."
    if state.level == backup.LEVEL_DONE:
        return "Auf dem kDrive gesichert und geprüft (Original, Manifest, Zeitstempel)."
    if state.level == backup.LEVEL_CONFLICT:
        return "Backup-Konflikt: eine Datei auf dem kDrive weicht ab (wird nie überschrieben) – bitte prüfen."
    return ("Backup auf kDrive ausstehend (" + ", ".join(state.missing()) + ") – wird automatisch nachgeholt. "
            "Der Beleg ist sicher archiviert.")  # fmt: skip


def disposal_explanation(status: backup.DisposalStatus | None) -> str:
    if status is None or status.level == backup.DISPOSAL_DIGITAL:
        return ""
    if status.allowed:
        return "✓ Das Papieroriginal darf entsorgt werden."
    return "⏳ Papieroriginal noch aufbewahren: " + "; ".join(status.reasons) + "."


def do_ingest(
    session: ArchiveSession,
    path: Path,
    fields: dict[str, Any],
    source: str,
    supersedes: str | None,
    paper_confirmed: bool,
) -> IngestOutcome:
    archive = session.open()
    result = archive.ingest(path, fields, source, supersedes=supersedes, paper_scan_confirmed=paper_confirmed)
    configured = backup.BackupSettings.from_archive(archive).configured
    return IngestOutcome(
        id=result.id,
        source=result.source,
        warnings=list(result.warnings),
        stamp=timestamps.beleg_status(archive, result.id),
        ocr=fulltext.beleg_state(archive, result.id),
        offline=config.network_disabled(),
        backup=backup.beleg_backup_state(archive, result.id) if configured else None,
        disposal=backup.disposal_status(archive, result.id),
    )


def stamp_explanation(outcome: IngestOutcome) -> str:
    """German explanation of the timestamp state right after archiving."""
    stamp = outcome.stamp
    if stamp.level == timestamps.LEVEL_COMPLETE:
        return f"Zeitstempel vollständig ({stamp.count} von {stamp.required}: {', '.join(sorted(stamp.tokens))})."
    got = f"{stamp.count} von {stamp.required} erhalten"
    if outcome.offline:
        return (
            f"Zeitstempel ausstehend ({got}): Offline-Modus. Sie werden automatisch nachgeholt, "
            "sobald das Programm mit Internetverbindung gestartet wird. Der Beleg ist sicher archiviert."
        )
    return (
        f"Zeitstempel noch nicht vollständig ({got}) – der Zeitstempel-Dienst war nicht erreichbar "
        "(keine Internetverbindung?). Sie werden beim nächsten Programmstart automatisch nachgeholt. "
        "Der Beleg ist sicher archiviert."
    )


# ---------------------------------------------------------------- the dialog


class AddDialog(QDialog):
    """Erfassen-Dialog for a queue of files."""

    archived = Signal(str)  # Beleg ID, after a successful ingest
    show_beleg = Signal(str)  # user wants to see an existing Beleg (duplicate)

    def __init__(
        self,
        session: ArchiveSession,
        runner: TaskRunner,
        history: Callable[[], History],
        parent: QWidget | None = None,
        *,
        supersedes: str | None = None,
        base_values: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.runner = runner
        self.history_provider = history
        self.supersedes = supersedes
        self.base_values = dict(base_values or {})
        self.queue: list[Path] = []
        self.index = -1
        self.busy = False  # archiving in progress (window must not close)
        self.duplicate_of: str | None = None
        self.prepared: fulltext.PreparedFile | None = None
        self.outcome: IngestOutcome | None = None
        self.touched: set[str] = set()
        self._token = 0  # invalidates callbacks of a previous file

        self.setWindowTitle("Neue Version erfassen" if supersedes else "Beleg erfassen")
        self.setWindowIcon(app_icon())
        self.resize(1180, 780)
        self.setSizeGripEnabled(True)

        self.stack = QStackedWidget()
        outer = QVBoxLayout(self)
        outer.addWidget(self.stack)
        self.stack.addWidget(self._build_form_page())
        self.stack.addWidget(self._build_result_page())

    # ------------------------------------------------------------ building

    def _build_form_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        self.header = QLabel()
        self.header.setObjectName("Heading")
        layout.addWidget(self.header)
        self.banner = Banner("info")
        self.banner.hide()
        self.banner.label.linkActivated.connect(self._banner_link)
        layout.addWidget(self.banner)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.preview = PreviewWidget(self.runner)
        splitter.addWidget(self.preview)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(12, 0, 0, 0)
        busy_row = QHBoxLayout()
        self.busy_bar = QProgressBar()
        self.busy_bar.setRange(0, 0)  # indeterminate = spinner
        self.busy_bar.setFixedWidth(120)
        self.busy_bar.setTextVisible(False)
        self.busy_label = QLabel()
        busy_row.addWidget(self.busy_bar)
        busy_row.addWidget(self.busy_label, 1)
        right_layout.addLayout(busy_row)
        self.ocr_info = hint_label()
        right_layout.addWidget(self.ocr_info)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setVerticalSpacing(2)
        self.inputs: dict[str, QWidget] = {}
        self.hints: dict[str, QLabel] = {}
        self.errors: dict[str, QLabel] = {}
        for name in FIELD_NAMES:
            widget = self._make_input(name)
            self.inputs[name] = widget
            box = QVBoxLayout()
            box.setSpacing(1)
            box.addWidget(widget)
            hint = hint_label()
            hint.hide()
            hint.linkActivated.connect(lambda link, n=name: self._alternative_chosen(n, link))
            self.hints[name] = hint
            box.addWidget(hint)
            error = error_label()
            self.errors[name] = error
            box.addWidget(error)
            label = QLabel(LABELS[name])
            label.setBuddy(widget.line if isinstance(widget, DateField) else widget)
            form.addRow(label, box)

        self.source_combo = QComboBox()
        for key in SOURCES:
            self.source_combo.addItem(SOURCE_LABELS[key], key)
        self.source_combo.currentIndexChanged.connect(self._source_changed)
        form.addRow(QLabel("Quelle"), self.source_combo)
        right_layout.addLayout(form)

        self.paper_check = QCheckBox(PAPER_CHECK_TEXT)
        self.paper_check.setStyleSheet("QCheckBox { font-weight: bold; }")
        self.paper_check.toggled.connect(lambda _checked: set_error(self.paper_error, None))
        right_layout.addSpacing(6)
        right_layout.addWidget(self.paper_check)
        self.paper_error = error_label()
        right_layout.addWidget(self.paper_error)
        right_layout.addWidget(hint_label("* Pflichtfeld. Gelb hinterlegt = Vorschlag der Texterkennung, bitte prüfen."))
        right_layout.addStretch(1)

        buttons = QHBoxLayout()
        self.skip_button = QPushButton("Überspringen")
        self.skip_button.setToolTip("Diese Datei nicht archivieren und mit der nächsten weitermachen")
        self.skip_button.clicked.connect(self.next_file)
        self.cancel_button = QPushButton("Abbrechen")
        self.cancel_button.clicked.connect(self.reject)
        self.archive_button = QPushButton("Archivieren")
        self.archive_button.setDefault(True)
        self.archive_button.setToolTip("Beleg unveränderlich archivieren (Enter)")
        self.archive_button.setMinimumWidth(140)
        self.archive_button.clicked.connect(self.archive)
        for button in (self.skip_button, self.cancel_button):
            button.setAutoDefault(False)  # Enter = "Archivieren" wherever the focus is
        buttons.addWidget(self.skip_button)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.archive_button)
        right_layout.addLayout(buttons)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 4)
        splitter.setSizes([620, 520])
        layout.addWidget(splitter, 1)
        self._set_busy(None)
        return page

    def _make_input(self, name: str) -> QWidget:
        if name == "belegdatum":
            date_field = DateField()
            date_field.edited.connect(lambda: self._user_edited("belegdatum"))
            return date_field
        if name in ("lieferant", "kategorie", "waehrung", "mwst_satz"):
            combo = QComboBox()
            combo.setEditable(True)
            combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            combo.setMaxVisibleItems(15)
            if name == "waehrung":
                combo.addItems(CURRENCIES)
            elif name == "mwst_satz":
                combo.addItems(["", *VAT_RATES])
            completer = QCompleter(combo.model(), combo)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
            combo.setCompleter(completer)
            combo.lineEdit().textEdited.connect(lambda _t, n=name: self._user_edited(n))
            combo.activated.connect(lambda _i, n=name: self._user_edited(n))
            if name in PLACEHOLDERS:
                combo.lineEdit().setPlaceholderText(PLACEHOLDERS[name])
            return combo
        line = QLineEdit()
        line.setPlaceholderText(PLACEHOLDERS.get(name, ""))
        line.textEdited.connect(lambda _t, n=name: self._user_edited(n))
        return line

    def _build_result_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(40, 30, 40, 20)
        layout.addStretch(1)
        self.result_title = QLabel("Beleg archiviert")
        self.result_title.setObjectName("Heading")
        layout.addWidget(self.result_title, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(QLabel("Die Belegnummer lautet:"), 0, Qt.AlignmentFlag.AlignHCenter)
        self.big_id = QLabel()
        self.big_id.setObjectName("BigId")
        big_font = QFont(self.font())
        big_font.setPointSize(40)
        big_font.setBold(True)
        self.big_id.setFont(big_font)
        self.big_id.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.big_id, 0, Qt.AlignmentFlag.AlignHCenter)
        self.copy_button = QPushButton("Nummer kopieren")
        self.copy_button.setMinimumWidth(200)
        self.copy_button.clicked.connect(self._copy_id)
        self.copy_button.setAutoDefault(False)
        layout.addWidget(self.copy_button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(16)
        self.paper_hint = QLabel()
        self.paper_hint.setObjectName("PaperHint")
        self.paper_hint.setWordWrap(True)
        self.paper_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.paper_hint)
        layout.addSpacing(10)
        stamp_row = QHBoxLayout()
        self.stamp_icon = QLabel()
        self.stamp_text = QLabel()
        self.stamp_text.setWordWrap(True)
        stamp_row.addWidget(self.stamp_icon, 0, Qt.AlignmentFlag.AlignTop)
        stamp_row.addWidget(self.stamp_text, 1)
        layout.addLayout(stamp_row)
        ocr_row = QHBoxLayout()
        self.ocr_icon = QLabel()
        self.ocr_text = QLabel()
        self.ocr_text.setWordWrap(True)
        ocr_row.addWidget(self.ocr_icon, 0, Qt.AlignmentFlag.AlignTop)
        ocr_row.addWidget(self.ocr_text, 1)
        layout.addLayout(ocr_row)
        backup_row = QHBoxLayout()
        self.backup_icon = QLabel()
        self.backup_text = QLabel()
        self.backup_text.setWordWrap(True)
        backup_row.addWidget(self.backup_icon, 0, Qt.AlignmentFlag.AlignTop)
        backup_row.addWidget(self.backup_text, 1)
        layout.addLayout(backup_row)
        disposal_row = QHBoxLayout()
        self.disposal_icon = QLabel()
        self.disposal_text = QLabel()
        self.disposal_text.setObjectName("DisposalText")
        self.disposal_text.setWordWrap(True)
        disposal_row.addWidget(self.disposal_icon, 0, Qt.AlignmentFlag.AlignTop)
        disposal_row.addWidget(self.disposal_text, 1)
        layout.addLayout(disposal_row)
        self.warnings_label = hint_label()
        layout.addWidget(self.warnings_label)
        layout.addStretch(2)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.next_button = QPushButton("Nächste Datei")
        self.next_button.clicked.connect(self.next_file)
        self.close_button = QPushButton("Schliessen")
        self.close_button.clicked.connect(self.accept)
        for button in (self.next_button, self.close_button):
            button.setMinimumWidth(160)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        return page

    # ----------------------------------------------------------------- queue

    def add_files(self, paths: list[Path]) -> None:
        """Append files to the queue; starts with the first one if nothing is shown yet."""
        self.queue.extend(Path(p) for p in paths)
        if self.index < 0:
            self.next_file()
        else:
            self._update_header()
            self._update_result_buttons()

    def next_file(self) -> None:
        if self.busy:
            return
        self.index += 1
        if self.index >= len(self.queue):
            self.accept()
            return
        self.load_file(self.queue[self.index])

    @property
    def current_path(self) -> Path | None:
        return self.queue[self.index] if 0 <= self.index < len(self.queue) else None

    def _update_header(self) -> None:
        path = self.current_path
        if path is None:
            return
        count = f"   (Datei {self.index + 1} von {len(self.queue)})" if len(self.queue) > 1 else ""
        self.header.setText(f"{path.name}{count}")
        self.skip_button.setVisible(self.index < len(self.queue) - 1)

    # ------------------------------------------------------------ per file

    def load_file(self, path: Path) -> None:
        self._token += 1
        token = self._token
        self.stack.setCurrentIndex(0)
        self.duplicate_of = None
        self.prepared = None
        self.outcome = None
        self.touched.clear()
        self.banner.hide()
        self._clear_banner_buttons()
        self.ocr_info.setText("")
        for name in FIELD_NAMES:
            self._set_value(name, "", suggested=False)
            self.hints[name].hide()
            set_error(self.errors[name], None)
        set_error(self.paper_error, None)
        self.paper_check.setChecked(False)
        self._fill_history()
        for name, value in self.base_values.items():
            if name in self.inputs and value:
                self._set_value(name, input_value(name, value), suggested=False)
        if not self._value("waehrung"):
            self._set_value("waehrung", "CHF", suggested=False)
        default = self.base_values.get("source") or filetypes.default_source(path)
        self.source_combo.setCurrentIndex(max(0, self.source_combo.findData(default)))
        self._source_changed()
        self._set_form_enabled(True)
        self._update_header()
        if self.supersedes:
            self.banner.show_message(
                "info",
                f"Neue Version für Beleg <b>{self.supersedes}</b>: dieser bleibt archiviert und wird als "
                "„ersetzt“ markiert. Die Angaben des bisherigen Belegs sind vorausgefüllt.",
            )
        self.preview.set_file(path)
        self._set_busy("Datei wird geprüft …")
        self.runner.submit(
            lambda: check_file(self.session, path),
            lambda result: self._checked(token, path, result),
            lambda exc: self._check_failed(token, exc),
            name="check",
        )
        self.inputs["belegdatum"].setFocus()

    def _fill_history(self) -> None:
        history = self.history_provider()
        for name, values in (("lieferant", history.lieferanten), ("kategorie", history.kategorien)):
            combo = self.inputs[name]
            assert isinstance(combo, QComboBox)
            text = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(values)
            combo.setEditText(text)
            combo.blockSignals(False)

    def _checked(self, token: int, path: Path, result: tuple[str, str | None]) -> None:
        if token != self._token:
            return
        _sha256, duplicate = result
        if duplicate:
            self._show_duplicate(duplicate)
            return
        self._set_busy("Texterkennung läuft …")
        self.runner.submit(
            lambda: prepare(self.session, path),
            lambda prepared: self._prepared(token, prepared),
            lambda exc: self._prepare_failed(token, exc),
            name="prepare",
        )

    def _check_failed(self, token: int, exc: BaseException) -> None:
        if token != self._token:
            return
        self._set_busy(None)
        self._set_form_enabled(False)
        self.banner.show_message("error", f"Diese Datei kann nicht archiviert werden:<br>{_html(error_text(exc))}")
        self._add_banner_button("Überspringen" if self.index < len(self.queue) - 1 else "Schliessen", self.next_file)

    def _show_duplicate(self, existing: str) -> None:
        self.duplicate_of = existing
        self._set_busy(None)
        self._set_form_enabled(False)
        self.banner.show_message(
            "error",
            f"Diese Datei ist <b>bereits archiviert als {existing}</b> (identischer Inhalt). "
            "Sie wird nicht ein zweites Mal archiviert.",
        )
        self._add_banner_button("Beleg anzeigen", lambda: self.show_beleg.emit(existing))
        self._add_banner_button("Überspringen" if self.index < len(self.queue) - 1 else "Schliessen", self.next_file)

    def _prepared(self, token: int, prepared: fulltext.PreparedFile) -> None:
        if token != self._token:
            return
        self._set_busy(None)
        self.prepared = prepared
        result = prepared.result
        if result.chars:
            source = " (aus Zwischenspeicher)" if prepared.from_cache else ""
            self.ocr_info.setText(
                f"Text erkannt: {result.chars} Zeichen, {len(result.pages)} Seite(n), "
                f"{result.duration_s:.1f} s{source}. Vorschläge bitte prüfen."
            )
        else:
            self.ocr_info.setText("Kein Text erkannt – bitte die Angaben von Hand eintragen.")
        self.apply_suggestions(prepared)

    def _prepare_failed(self, token: int, exc: BaseException) -> None:
        if token != self._token:
            return
        self._set_busy(None)
        self.ocr_info.setText(
            f"Texterkennung nicht möglich: {error_text(exc)} Bitte die Angaben von Hand eintragen; "
            "archivieren ist trotzdem möglich."
        )

    # ---------------------------------------------------------- suggestions

    def apply_suggestions(self, prepared: fulltext.PreparedFile) -> None:
        """Fill suggested values into untouched fields and show hints/alternatives."""
        suggestions = prepared.suggestions
        for name in suggest.FIELDS:
            if name == "lieferant":
                self._apply_supplier(prepared)
                continue
            s = suggestions.get(name)
            if s is None:
                continue
            # Very unlikely alternatives (e.g. a date fragment read as an amount) are noise.
            alternatives = [v for v, conf in s.alternatives if v != s.value and conf >= MIN_ALTERNATIVE_CONFIDENCE]
            if name not in self.touched:
                self._set_value(name, input_value(name, s.value), suggested=True)
            self._show_hint(
                name,
                f"Vorschlag der Texterkennung (Sicherheit {round(s.confidence * 100)} %)",
                alternatives,
                tooltip=f"{s.reason}\nQuelle: {s.snippet}" if s.snippet else s.reason,
            )
        self._apply_category()

    def _apply_supplier(self, prepared: fulltext.PreparedFile) -> None:
        s = prepared.suggestions.get("lieferant")
        history = self.history_provider()
        known = suggest.rank_known_names(prepared.result.text, history.lieferanten, s.value if s else None)
        ocr_values = ([s.value] + [v for v, c in s.alternatives if c >= MIN_ALTERNATIVE_CONFIDENCE]) if s else []
        ordered: list[str] = []
        for value in [*known, *ocr_values, *history.lieferanten]:
            if value and value.casefold() not in {v.casefold() for v in ordered}:
                ordered.append(value)
        combo = self.inputs["lieferant"]
        assert isinstance(combo, QComboBox)
        text = combo.currentText()
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(ordered)
        combo.setEditText(text)
        combo.blockSignals(False)
        if not ordered:
            return
        if "lieferant" not in self.touched:
            self._set_value("lieferant", ordered[0], suggested=True)
        if known:
            message = "Früher so erfasst – passt zum erkannten Text"
            if s and s.value.casefold() != known[0].casefold():
                message += f" (Texterkennung: {s.value})"
            self._show_hint("lieferant", message, [v for v in ordered[1:4]], tooltip=s.snippet if s else "")
        elif s is not None:
            self._show_hint(
                "lieferant",
                f"Vorschlag der Texterkennung (Sicherheit {round(s.confidence * 100)} %)",
                [v for v in ordered[1:4]],
                tooltip=f"{s.reason}\nQuelle: {s.snippet}",
            )

    def _apply_category(self) -> None:
        if "kategorie" in self.touched or self._value("kategorie"):
            return
        category = self.history_provider().kategorie_for(self._value("lieferant"))
        if category:
            self._set_value("kategorie", category, suggested=True)
            self._show_hint("kategorie", "Zuletzt für diesen Lieferanten verwendet", [])

    def _show_hint(self, name: str, text: str, alternatives: list[str], tooltip: str = "") -> None:
        hint = self.hints[name]
        self._alternatives = getattr(self, "_alternatives", {})
        self._alternatives[name] = alternatives
        links = " · ".join(
            f'<a href="{i}">{_html(input_value(name, value))}</a>' for i, value in enumerate(alternatives)
        )
        hint.setText(text + (f". Andere Möglichkeiten: {links}" if links else ""))
        hint.setToolTip(tooltip)
        hint.show()

    def _alternative_chosen(self, name: str, link: str) -> None:
        try:
            value = self._alternatives[name][int(link)]
        except (AttributeError, KeyError, IndexError, ValueError):
            return
        self._set_value(name, input_value(name, value), suggested=False)
        self._user_edited(name)

    # -------------------------------------------------------------- values

    def _value(self, name: str) -> str:
        widget = self.inputs[name]
        if isinstance(widget, DateField):
            return widget.text()
        if isinstance(widget, QComboBox):
            return widget.currentText().strip()
        assert isinstance(widget, QLineEdit)
        return widget.text().strip()

    def _set_value(self, name: str, value: str, *, suggested: bool) -> None:
        widget = self.inputs[name]
        if isinstance(widget, DateField):
            widget.line.setText(value)
            set_flag(widget.line, "suggested", suggested)
        elif isinstance(widget, QComboBox):
            widget.setEditText(value)
            set_flag(widget, "suggested", suggested)
            set_flag(widget.lineEdit(), "suggested", suggested)
        else:
            assert isinstance(widget, QLineEdit)
            widget.setText(value)
            set_flag(widget, "suggested", suggested)

    def is_suggested(self, name: str) -> bool:
        widget = self.inputs[name]
        target = widget.line if isinstance(widget, DateField) else widget
        return bool(target.property("suggested"))

    def _user_edited(self, name: str) -> None:
        self.touched.add(name)
        widget = self.inputs[name]
        target = widget.line if isinstance(widget, DateField) else widget
        if target.property("suggested"):
            set_flag(target, "suggested", False)
            if isinstance(widget, QComboBox):
                set_flag(widget.lineEdit(), "suggested", False)
        set_error(self.errors[name], None)
        if name == "lieferant":
            self._apply_category()

    def _source_changed(self) -> None:
        paper = self.source_combo.currentData() in PAPER_SOURCES
        self.paper_check.setVisible(paper)
        if not paper:
            set_error(self.paper_error, None)

    def collect(self) -> tuple[dict[str, str], str, bool] | None:
        """Validate all inputs; show inline errors and return None, or (fields, source, paper_confirmed)."""
        fields: dict[str, str] = {}
        first_error: QWidget | None = None
        for name in FIELD_NAMES:
            raw = self._value(name)
            try:
                validate_field(name, raw)
            except ValidationError as exc:
                set_error(self.errors[name], str(exc))
                first_error = first_error or self.inputs[name]
                continue
            set_error(self.errors[name], None)
            fields[name] = raw
        source = self.source_combo.currentData()
        paper = source in PAPER_SOURCES
        if paper and not self.paper_check.isChecked():
            set_error(
                self.paper_error,
                "Bitte bestätigen, dass der Scan bzw. das Foto vollständig und gut lesbar ist. "
                "Andernfalls den Beleg bitte neu scannen/fotografieren.",
            )
            first_error = first_error or self.paper_check
        if first_error is not None:
            first_error.setFocus()
            return None
        return fields, source, paper

    # -------------------------------------------------------------- archive

    def archive(self) -> None:
        if self.busy or self.duplicate_of or not self.archive_button.isEnabled():
            return
        path = self.current_path
        if path is None:
            return
        collected = self.collect()
        if collected is None:
            return
        fields, source, paper = collected
        self.busy = True
        self._set_form_enabled(False)
        self._set_busy("Wird archiviert … (Zeitstempel werden eingeholt, danach Backup auf kDrive; das kann bis zu 30 Sekunden dauern)")
        token = self._token
        supersedes = self.supersedes
        self.runner.submit(
            lambda: do_ingest(self.session, path, fields, source, supersedes, paper),
            lambda outcome: self._archived(token, outcome),
            lambda exc: self._archive_failed(token, exc),
            name="ingest",
        )

    def _archived(self, token: int, outcome: IngestOutcome) -> None:
        self.busy = False
        self._set_busy(None)
        if token != self._token:
            return
        self.outcome = outcome
        self.supersedes = None  # a queue continues with normal Belege
        self.base_values = {}
        self._show_result(outcome)
        self.archived.emit(outcome.id)

    def _archive_failed(self, token: int, exc: BaseException) -> None:
        self.busy = False
        self._set_busy(None)
        if token != self._token:
            return
        if isinstance(exc, DuplicateError):
            self._show_duplicate(exc.existing_id)
            return
        self._set_form_enabled(True)
        self.banner.show_message("error", f"Nicht archiviert: {_html(error_text(exc))}")

    def _show_result(self, outcome: IngestOutcome) -> None:
        self.big_id.setText(outcome.id)
        self.copy_button.setText("Nummer kopieren")
        paper = outcome.source in PAPER_SOURCES
        self.paper_hint.setText(
            f"Bitte die Nummer {outcome.id} auf dem Papierbeleg notieren." if paper
            else f"Die Nummer {outcome.id} in der Buchhaltung beim Buchungssatz vermerken."
        )  # fmt: skip
        self.stamp_icon.setPixmap(status_icon(STAMP_COLORS[outcome.stamp.level]).pixmap(16, 16))
        self.stamp_text.setText(stamp_explanation(outcome))
        level = outcome.ocr.level
        self.ocr_icon.setPixmap(status_icon(OCR_COLORS.get(level, "grey")).pixmap(16, 16))
        if level == fulltext.LEVEL_DONE and outcome.ocr.completed:
            self.ocr_text.setText(f"Text erkannt ({outcome.ocr.completed['chars']} Zeichen) – der Beleg ist per Suche auffindbar.")
        else:
            self.ocr_text.setText("Texterkennung ausstehend – wird beim nächsten Programmstart nachgeholt.")
        self._show_backup_states(outcome)
        details = [w for w in outcome.warnings if not w.startswith(("Zeitstempel", "Backup"))]
        self.warnings_label.setText("Hinweise: " + " ".join(details) if details else "")
        self._update_result_buttons()
        self.stack.setCurrentIndex(1)
        self.copy_button.setFocus()

    def _show_backup_states(self, outcome: IngestOutcome) -> None:
        color = BACKUP_COLORS[outcome.backup.level] if outcome.backup else "grey"
        self.backup_icon.setPixmap(status_icon(color).pixmap(16, 16))
        self.backup_text.setText(backup_explanation(outcome))
        disposal = disposal_explanation(outcome.disposal)
        self.disposal_text.setText(disposal)
        self.disposal_icon.setVisible(bool(disposal))
        self.disposal_text.setVisible(bool(disposal))
        if outcome.disposal is not None and disposal:
            self.disposal_icon.setPixmap(status_icon(DISPOSAL_COLORS[outcome.disposal.level]).pixmap(16, 16))

    def refresh_status(self) -> None:
        """Re-read timestamp/backup/disposal state of the shown result (after background work finished)."""
        outcome = self.outcome
        if outcome is None or self.stack.currentIndex() != 1:
            return
        token = self._token

        def done(fresh: IngestOutcome) -> None:
            if token != self._token or self.outcome is not outcome:
                return  # the user moved on to the next file meanwhile
            self.outcome = fresh
            self.stamp_icon.setPixmap(status_icon(STAMP_COLORS[fresh.stamp.level]).pixmap(16, 16))
            self.stamp_text.setText(stamp_explanation(fresh))
            self._show_backup_states(fresh)

        self.runner.submit(lambda: beleg_status(self.session, outcome.id, outcome), done, lambda _exc: None,
                           name="result-status")  # fmt: skip

    def _update_result_buttons(self) -> None:
        remaining = len(self.queue) - self.index - 1
        self.next_button.setVisible(remaining > 0)
        self.next_button.setText(f"Nächste Datei ({self.index + 2} von {len(self.queue)})")
        default = self.next_button if remaining > 0 else self.close_button
        self.next_button.setDefault(default is self.next_button)
        self.close_button.setDefault(default is self.close_button)

    def _copy_id(self) -> None:
        if self.outcome is not None:
            copy_to_clipboard(self.outcome.id)
            self.copy_button.setText("Kopiert ✓")
            # Context object: the timer is dropped if the dialog is gone meanwhile.
            QTimer.singleShot(2500, self.copy_button, lambda: self.copy_button.setText("Nummer kopieren"))

    # -------------------------------------------------------------- helpers

    def _set_busy(self, text: str | None) -> None:
        self.busy_bar.setVisible(text is not None)
        self.busy_label.setVisible(text is not None)
        self.busy_label.setText(text or "")

    def _set_form_enabled(self, enabled: bool) -> None:
        for widget in [*self.inputs.values(), self.source_combo, self.paper_check]:
            widget.setEnabled(enabled)
        self.archive_button.setEnabled(enabled)
        self.cancel_button.setEnabled(not self.busy)
        self.skip_button.setEnabled(not self.busy)

    def _clear_banner_buttons(self) -> None:
        while self.banner.buttons.count():
            item = self.banner.buttons.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _add_banner_button(self, text: str, slot: Callable[[], None]) -> None:
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(slot)
        self.banner.buttons.addWidget(button)

    def _banner_link(self, link: str) -> None:
        self.show_beleg.emit(link)

    def reject(self) -> None:
        if self.busy:
            self.banner.show_message("warn", "Bitte warten, bis die Archivierung abgeschlossen ist.")
            return
        super().reject()

    def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if self.busy:
            event.ignore()
            self.banner.show_message("warn", "Bitte warten, bis die Archivierung abgeschlossen ist.")
            return
        super().closeEvent(event)


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")

