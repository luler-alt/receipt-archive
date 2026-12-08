"""Page preview of a receipt file (PDF, JPEG, PNG, HEIC, TIFF) with page navigation and zoom.

Pages are rendered in a worker thread by ``textextract.render_preview``
(pdfium for PDFs under the shared pdfium lock, Pillow with EXIF orientation
for photos) and converted to a ``QImage`` there; only the cheap scaling to
the visible size happens on the UI thread. Default zoom is "fit to window";
``+``/``-`` zoom in steps, "Ganze Seite" returns to fit. The preview only
reads the file (never writes); results of an older request (e.g. the user
already switched page) are ignored, and so are results that arrive after
the widget was deleted (``owner=self``: closing a detail dialog while its
page is still rendering must not raise in the Qt event loop).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import textextract
from .widgets import error_text
from .workers import TaskRunner

RENDER_LONG_SIDE = 2200  # pixels; enough for a sharp full-screen view
ZOOM_STEPS = (0.25, 0.33, 0.5, 0.67, 0.8, 1.0, 1.25, 1.5, 2.0, 3.0)


def pil_to_qimage(image) -> QImage:  # type: ignore[no-untyped-def]
    """Pillow RGB image -> independent ``QImage`` (safe to create in a worker thread)."""
    rgb = image.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimage = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    return qimage.copy()  # detach from the Python bytes buffer


def render_page(path: Path, page: int) -> tuple[QImage, int]:
    """Worker function: one page as ``QImage`` plus the page count."""
    image, count = textextract.render_preview(path, page, RENDER_LONG_SIDE)
    return pil_to_qimage(image), count


class PreviewWidget(QWidget):
    """Shows one page at a time; navigation buttons appear for multi-page files."""

    def __init__(self, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.runner = runner
        self.path: Path | None = None
        self.page = 0
        self.page_count = 0
        self.zoom: float | None = None  # None = fit to the visible area
        self._image: QImage | None = None
        self._request = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.prev_button = QPushButton("◀ Seite")
        self.prev_button.setToolTip("Vorherige Seite (Bild auf)")
        self.prev_button.clicked.connect(lambda: self.show_page(self.page - 1))
        self.page_label = QLabel("")
        self.next_button = QPushButton("Seite ▶")
        self.next_button.setToolTip("Nächste Seite (Bild ab)")
        self.next_button.clicked.connect(lambda: self.show_page(self.page + 1))
        self.zoom_out_button = QPushButton("−")
        self.zoom_out_button.setToolTip("Verkleinern")
        self.zoom_out_button.setFixedWidth(32)
        self.zoom_out_button.clicked.connect(lambda: self._step_zoom(-1))
        self.fit_button = QPushButton("Ganze Seite")
        self.fit_button.setToolTip("Seite in das Fenster einpassen")
        self.fit_button.clicked.connect(self.fit)
        self.zoom_in_button = QPushButton("+")
        self.zoom_in_button.setToolTip("Vergrössern")
        self.zoom_in_button.setFixedWidth(32)
        self.zoom_in_button.clicked.connect(lambda: self._step_zoom(1))
        for button in (self.prev_button, self.next_button, self.zoom_out_button, self.fit_button, self.zoom_in_button):
            button.setAutoDefault(False)  # Enter in a dialog must never trigger a preview button
        for widget in (self.prev_button, self.page_label, self.next_button):
            bar.addWidget(widget)
        bar.addStretch(1)
        for widget in (self.zoom_out_button, self.fit_button, self.zoom_in_button):
            bar.addWidget(widget)
        layout.addLayout(bar)

        self.canvas = QLabel("Keine Datei")
        self.canvas.setObjectName("PreviewCanvas")
        self.canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.canvas)
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setMinimumSize(320, 360)
        layout.addWidget(self.scroll, 1)
        self._update_controls()

    # ----------------------------------------------------------------- API

    def set_file(self, path: Path | None) -> None:
        """Show page 1 of ``path`` (None clears the preview)."""
        self.path = Path(path) if path else None
        self.page = 0
        self.page_count = 0
        self.zoom = None
        self._image = None
        if self.path is None:
            self._request += 1
            self.canvas.setPixmap(QPixmap())
            self.canvas.setText("Keine Datei")
            self._update_controls()
            return
        self.show_page(0)

    def show_page(self, page: int) -> None:
        if self.path is None:
            return
        if self.page_count and not 0 <= page < self.page_count:
            return
        self.page = page
        self._request += 1
        request = self._request
        path = self.path
        self.canvas.setPixmap(QPixmap())
        self.canvas.setText("Vorschau wird geladen …")
        self.runner.submit(
            lambda: render_page(path, page),
            lambda result: self._loaded(request, result),
            lambda exc: self._failed(request, exc),
            name="preview",
            owner=self,
        )

    def fit(self) -> None:
        self.zoom = None
        self._apply()

    @property
    def has_image(self) -> bool:
        return self._image is not None and not self._image.isNull()

    # ------------------------------------------------------------ internals

    def _loaded(self, request: int, result: tuple[QImage, int]) -> None:
        if request != self._request:
            return  # an older request; the user moved on
        self._image, self.page_count = result
        self._apply()
        self._update_controls()

    def _failed(self, request: int, exc: BaseException) -> None:
        if request != self._request:
            return
        self._image = None
        self.canvas.setPixmap(QPixmap())
        self.canvas.setText(f"Keine Vorschau möglich:\n{error_text(exc)}")
        self.canvas.setWordWrap(True)
        self._update_controls()

    def _step_zoom(self, direction: int) -> None:
        if not self.has_image:
            return
        current = self.zoom if self.zoom is not None else self._fit_factor()
        if direction > 0:
            bigger = [z for z in ZOOM_STEPS if z > current + 0.01]
            self.zoom = bigger[0] if bigger else ZOOM_STEPS[-1]
        else:
            smaller = [z for z in ZOOM_STEPS if z < current - 0.01]
            self.zoom = smaller[-1] if smaller else ZOOM_STEPS[0]
        self._apply()

    def _fit_factor(self) -> float:
        assert self._image is not None
        area = self.scroll.viewport().size()
        return max(0.05, min((area.width() - 8) / self._image.width(), (area.height() - 8) / self._image.height()))

    def _apply(self) -> None:
        if not self.has_image:
            return
        assert self._image is not None
        factor = self._fit_factor() if self.zoom is None else self.zoom
        ratio = self.devicePixelRatioF()
        width = max(1, int(self._image.width() * factor * ratio))
        height = max(1, int(self._image.height() * factor * ratio))
        pixmap = QPixmap.fromImage(
            self._image.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)  # fmt: skip
        )
        pixmap.setDevicePixelRatio(ratio)
        self.canvas.setText("")
        self.canvas.setPixmap(pixmap)
        self.scroll.setWidgetResizable(self.zoom is None)
        if self.zoom is not None:
            self.canvas.resize(int(width / ratio), int(height / ratio))

    def _update_controls(self) -> None:
        multi = self.page_count > 1
        for widget in (self.prev_button, self.page_label, self.next_button):
            widget.setVisible(multi)
        self.page_label.setText(f"{self.page + 1} / {self.page_count}" if multi else "")
        self.prev_button.setEnabled(multi and self.page > 0)
        self.next_button.setEnabled(multi and self.page < self.page_count - 1)
        for widget in (self.zoom_out_button, self.fit_button, self.zoom_in_button):
            widget.setEnabled(self.has_image)

    def resizeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        super().resizeEvent(event)
        if self.zoom is None:
            self._apply()

    def keyPressEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if event.key() == Qt.Key.Key_PageDown:
            self.show_page(self.page + 1)
        elif event.key() == Qt.Key.Key_PageUp:
            self.show_page(self.page - 1)
        else:
            super().keyPressEvent(event)
