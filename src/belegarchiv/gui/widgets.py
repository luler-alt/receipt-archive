"""Small reusable widgets and helpers: date field, banners, hint/error labels, error messages.

``DateField`` is a line edit for ``TT.MM.JJJJ`` with a calendar button. A
``QDateEdit`` was not used because it cannot be empty: an empty Belegdatum
must stay visibly empty (and be reported as missing) instead of silently
defaulting to today. Validation is ``manifest.parse_date`` (accepts
``TT.MM.JJJJ`` and ISO).

``error_text`` turns any exception from a background task into a German
message; ``ArchiveLockedError`` gets an explanation of what to do.
"""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCalendarWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QToolButton,
    QWidget,
    QWidgetAction,
)

from ..errors import ArchiveLockedError, BelegarchivError, ValidationError
from ..manifest import parse_date
from .formatting import format_date
from .style import set_flag

LOCKED_MESSAGE = (
    "Das Belegarchiv ist im Moment durch einen anderen Vorgang gesperrt – zum Beispiel durch die "
    "Kommandozeile oder ein zweites Belegarchiv-Programm auf einem anderen Benutzerkonto.\n\n"
    "Es wurde nichts verändert. Bitte einen Moment warten und es dann erneut versuchen."
)


def error_text(exc: BaseException) -> str:
    """German, user-facing text for an exception."""
    if isinstance(exc, ArchiveLockedError):
        return LOCKED_MESSAGE
    if isinstance(exc, BelegarchivError):
        return str(exc)
    if isinstance(exc, OSError):
        return f"Datei- oder Systemfehler: {exc}"
    return f"Unerwarteter Fehler ({type(exc).__name__}): {exc}"


def show_error(parent: QWidget | None, title: str, exc: BaseException) -> None:
    """Modal error message (only for user-triggered actions, never during background work)."""
    box = QMessageBox(QMessageBox.Icon.Warning, title, error_text(exc), QMessageBox.StandardButton.Ok, parent)
    box.button(QMessageBox.StandardButton.Ok).setText("OK")
    details = getattr(exc, "gui_traceback", None)
    if details and not isinstance(exc, BelegarchivError):
        box.setDetailedText(details)
    box.exec()


def copy_to_clipboard(text: str) -> None:
    QApplication.clipboard().setText(text)


def hint_label(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "hint")
    label.setWordWrap(True)
    return label


def error_label() -> QLabel:
    label = QLabel()
    label.setProperty("role", "error")
    label.setWordWrap(True)
    label.hide()
    return label


def set_error(label: QLabel, text: str | None) -> None:
    """Show or hide an inline error label."""
    label.setText(text or "")
    label.setVisible(bool(text))


class Banner(QFrame):
    """A coloured message box inside a dialog (kinds: info, ok, warn, error)."""

    def __init__(self, kind: str = "info", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Banner")
        self.setProperty("kind", kind)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.label.setOpenExternalLinks(False)
        layout.addWidget(self.label, 1)
        self.buttons = QHBoxLayout()
        layout.addLayout(self.buttons)

    def show_message(self, kind: str, text: str) -> None:
        set_flag(self, "kind", kind)
        self.label.setText(text)
        self.show()


class DateField(QWidget):
    """Belegdatum input: ``TT.MM.JJJJ`` text plus a calendar popup."""

    edited = Signal()  # the user typed or picked a date

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.line = QLineEdit()
        self.line.setPlaceholderText("TT.MM.JJJJ")
        self.line.setMaxLength(10)
        self.line.textEdited.connect(lambda _text: self.edited.emit())
        layout.addWidget(self.line, 1)
        self.button = QToolButton()
        self.button.setText("Kalender")
        self.button.setToolTip("Kalender öffnen")
        self.button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(True)
        self.calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.calendar.clicked.connect(self._picked)
        menu = QMenu(self.button)
        action = QWidgetAction(menu)
        action.setDefaultWidget(self.calendar)
        menu.addAction(action)
        menu.aboutToShow.connect(self._sync_calendar)
        self.button.setMenu(menu)
        layout.addWidget(self.button)
        self.setFocusProxy(self.line)

    def _sync_calendar(self) -> None:
        iso = self.iso_value(strict=False)
        day = date.fromisoformat(iso) if iso else date.today()
        self.calendar.setSelectedDate(QDate(day.year, day.month, day.day))

    def _picked(self, qdate: QDate) -> None:
        self.line.setText(f"{qdate.day():02d}.{qdate.month():02d}.{qdate.year():04d}")
        self.button.menu().hide()
        self.edited.emit()

    def text(self) -> str:
        return self.line.text().strip()

    def set_iso(self, iso: str | None) -> None:
        self.line.setText(format_date(iso) if iso else "")

    def iso_value(self, *, strict: bool = True) -> str | None:
        """ISO date or None if empty; invalid input raises ``ValidationError`` (or returns None if not strict)."""
        if not self.text():
            return None
        try:
            return parse_date(self.text())
        except ValidationError:
            if strict:
                raise
            return None
