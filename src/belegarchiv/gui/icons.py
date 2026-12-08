"""Icons: the application icon (asset) and small status dots drawn at run time.

Status dots (green / yellow / red / orange / grey) are painted with
QPainter, so no image files are needed and they stay sharp on high-DPI
screens (drawn at the device pixel ratio). Paths of bundled files
(``assets/``, the user manual in ``docs/``) work both from the source tree
and inside a PyInstaller build (``sys._MEIPASS``).
"""

from __future__ import annotations

import sys
from functools import cache
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

ASSETS_DIR = Path(__file__).resolve().with_name("assets")
APP_ICON_FILE = ASSETS_DIR / "belegarchiv.ico"

COLORS = {
    "green": "#2e9d4f",
    "yellow": "#e3a800",
    "red": "#d64545",
    "orange": "#e07b24",
    "grey": "#a0a7b0",
    "blue": "#2563a6",
}


def docs_dir() -> Path | None:
    """Folder with the user manual: ``<bundle>/docs`` when frozen, ``<product>/docs`` from source."""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "docs")
    candidates.append(Path(__file__).resolve().parents[3] / "docs")
    for candidate in candidates:
        if (candidate / "Benutzerhandbuch.md").is_file():
            return candidate
    return None


@cache
def app_icon() -> QIcon:
    return QIcon(str(APP_ICON_FILE)) if APP_ICON_FILE.is_file() else QIcon()


@cache
def status_icon(color: str, size: int = 14) -> QIcon:
    """A filled circle in one of ``COLORS`` (unknown -> grey)."""
    icon = QIcon()
    for ratio in (1.0, 1.5, 2.0):
        pixmap = QPixmap(int(size * ratio), int(size * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(COLORS.get(color, COLORS["grey"]))
        painter.setPen(fill.darker(125))
        painter.setBrush(fill)
        radius = size / 2 - 1.5
        painter.drawEllipse(QPointF(size / 2, size / 2), radius, radius)
        painter.end()
        icon.addPixmap(pixmap)
    return icon
