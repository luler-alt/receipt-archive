"""Look & feel: application font, colours and the style sheet for the custom parts.

The native Windows style is kept (it follows the user's Windows settings and
scales with the display); only our own elements are styled: the drop zone,
suggested values (light yellow), inline error texts (red), banners, the
large Beleg number in the result view. High-DPI scaling is Qt 6's default
(per-monitor, fractional factors passed through).
"""

from __future__ import annotations

import sys

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QWidget

COLOR_SUGGESTED_BG = "#fff6d5"
COLOR_ERROR = "#b3261e"
COLOR_OK = "#1e7a3c"
COLOR_HINT = "#5f6b7a"
COLOR_ACCENT = "#2563a6"

STYLE_SHEET = f"""
QFrame#DropZone {{
    border: 2px dashed #8fb3d9;
    border-radius: 10px;
    background: #f3f8fd;
}}
QFrame#DropZone[dragActive="true"] {{
    border: 2px solid {COLOR_ACCENT};
    background: #e1eefa;
}}
QLabel#DropTitle {{ font-size: 13pt; color: #24466b; }}
QLabel#DropSub {{ color: {COLOR_HINT}; }}
QLineEdit[suggested="true"], QComboBox[suggested="true"] {{ background: {COLOR_SUGGESTED_BG}; }}
QLabel[role="hint"] {{ color: {COLOR_HINT}; font-size: 8.5pt; }}
QLabel[role="error"] {{ color: {COLOR_ERROR}; font-size: 8.5pt; }}
QFrame#Banner {{ border-radius: 6px; padding: 6px; }}
QFrame#Banner[kind="warn"] {{ background: #fff1d6; border: 1px solid #e3b25b; }}
QFrame#Banner[kind="error"] {{ background: #fde7e6; border: 1px solid #e29a95; }}
QFrame#Banner[kind="info"] {{ background: #e8f1fb; border: 1px solid #9cc0e6; }}
QFrame#Banner[kind="ok"] {{ background: #e6f4ea; border: 1px solid #8cc79f; }}
QLabel#BigId {{ font-size: 40pt; font-weight: bold; color: #17324f; }}
QLabel#Heading {{ font-size: 13pt; font-weight: bold; }}
QLabel#SubHeading {{ font-size: 10.5pt; font-weight: bold; }}
QLabel#PaperHint {{ background: #fff1d6; border: 1px solid #e3b25b; border-radius: 6px; padding: 8px;
                    font-size: 11pt; font-weight: bold; }}
QLabel#PreviewCanvas {{ background: #6b7280; }}
"""


def apply_style(app: QApplication) -> None:
    """Set font and style sheet on the application."""
    if sys.platform == "win32":
        font = QFont("Segoe UI", 10)
        app.setFont(font)
    app.setStyleSheet(STYLE_SHEET)


def set_flag(widget: QWidget, name: str, value: object) -> None:
    """Set a dynamic property used by the style sheet and re-apply the style."""
    widget.setProperty(name, value)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()
