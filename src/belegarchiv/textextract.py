"""Text extraction from a receipt file: PDF text layer or OCR, plus a result cache.

Works on any file - an archived original or a file that is not archived yet
(the GUI recognises a dropped file first to pre-fill the form, then ingests
it). Nothing here touches the archive; ``fulltext.py`` does the archive part.

* **PDF** (``pypdfium2``, BSD/Apache licensed; PyMuPDF is avoided because of
  its AGPL licence): page by page, the embedded text layer is used. A page
  with (almost) no text (fewer than ``pdf_min_chars`` non-blank characters,
  e.g. a scanned page) is rendered at ``pdf_dpi`` (300) and OCRed. A rendered
  page that is practically white is recorded as empty without calling OCR.
* **Images** (JPEG, PNG, TIFF incl. multi-page, HEIC/HEIF via
  ``pillow-heif``): loaded with Pillow, the EXIF orientation applied, then
  OCRed (``ocr.py``). Every TIFF page is a page; of JPEG/PNG/HEIC only the
  main image is used (phone JPEGs carry a gain/depth map as second "frame").

The result (``TextResult``) holds the per-page text, the method per page
(``textlayer`` / ``ocr`` / ``leer``), engine, OCR language and duration. The
full text joins the pages with a form feed (``\\f``).

``render_preview`` renders one page of the same files for display (GUI
preview). All pdfium calls hold ``PDFIUM_LOCK`` because PDFium is not
thread-safe and the GUI renders previews while recognition runs elsewhere.

Cache: ``TextCache`` stores results as JSON keyed by the SHA-256 of the
original file plus a fingerprint of the extraction settings, so the text the
GUI recognised before archiving is reused at ingest (no double OCR), and a
changed setting (other languages/resolutions) is never served from an old
result.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import config, filetypes, ocr
from .errors import TextExtractionError
from .fsutil import atomic_replace
from .hashing import sha256_file

if TYPE_CHECKING:
    from PIL.Image import Image

# Bump when the extraction logic changes in a way that changes its output;
# part of the cache key.
PIPELINE_VERSION = "1"

METHOD_TEXTLAYER = "textlayer"
METHOD_OCR = "ocr"
METHOD_EMPTY = "leer"
ENGINE_TEXTLAYER = "pdfium-textlayer"

# A rendered page counts as blank if less than this share of pixels is dark.
_BLANK_DARK_SHARE = 0.0005
# Upper bound for the long side of a rendered PDF page. A PDF made from a
# photo at 72 dpi has a page of e.g. 4284 x 5712 pt; rendering that at 300 dpi
# would need ~400 MB. OCR never uses more than its largest pass anyway.
MAX_RENDER_LONG_SIDE = 5000

# PDFium is not thread-safe: no two threads may call into it at the same time,
# not even for different documents. The GUI renders previews while text
# recognition (pre-ingest, post-ingest, maintenance) runs in other threads, so
# every pdfium call in this package holds this lock. OCR of a rendered page
# runs outside the lock (the page image is a copy).
PDFIUM_LOCK = threading.RLock()


@dataclass(frozen=True)
class ExtractSettings:
    """``settings.ocr`` of ``config.json`` with defaults (see ``config.DEFAULT_SETTINGS``)."""

    ocr: ocr.OcrSettings = field(default_factory=ocr.OcrSettings)
    pdf_dpi: int = 300
    pdf_min_chars: int = 20

    @classmethod
    def from_settings(cls, settings: dict[str, Any] | None) -> ExtractSettings:
        raw = config.section(settings or {}, "ocr")
        return cls(
            ocr=ocr.OcrSettings.from_dict(raw),
            pdf_dpi=int(raw.get("pdf_dpi", 300)),
            pdf_min_chars=int(raw.get("pdf_min_chars", 20)),
        )

    def fingerprint(self) -> str:
        return f"v{PIPELINE_VERSION};{self.ocr.fingerprint()};dpi={self.pdf_dpi};min={self.pdf_min_chars}"


@dataclass
class PageText:
    """Text of one page (PDF page or image frame), numbered from 1."""

    number: int
    text: str
    method: str  # METHOD_*

    @property
    def chars(self) -> int:
        return len(self.text)


@dataclass
class TextResult:
    """Everything extracted from one file."""

    sha256: str
    pages: list[PageText]
    engine: str  # e.g. "windows.media.ocr", "pdfium-textlayer", or both joined with "+"
    language: str | None  # OCR language actually used (None if no OCR ran)
    duration_s: float
    fingerprint: str
    created_at_utc: str = ""

    @property
    def text(self) -> str:
        """Full text; pages separated by a form feed."""
        return "\f".join(p.text for p in self.pages)

    @property
    def chars(self) -> int:
        return len(self.text)

    @property
    def methods(self) -> list[str]:
        return [p.method for p in self.pages]

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["schema"] = "belegarchiv.text/1"
        return data

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> TextResult:
        return cls(
            sha256=data["sha256"],
            pages=[PageText(int(p["number"]), str(p["text"]), str(p["method"])) for p in data["pages"]],
            engine=str(data["engine"]),
            language=data.get("language"),
            duration_s=float(data.get("duration_s", 0)),
            fingerprint=str(data["fingerprint"]),
            created_at_utc=str(data.get("created_at_utc", "")),
        )


def _clean(text: str) -> str:
    """Normalise line endings and trailing blanks of a text layer."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n").split("\n")
    return "\n".join(line.rstrip() for line in lines).strip("\n")


def _is_blank(image: Image) -> bool:
    gray = image.convert("L")
    hist = gray.histogram()
    dark = sum(hist[:128])
    return dark < _BLANK_DARK_SHARE * gray.width * gray.height


class _LazyEngine:
    """Creates the Windows OCR engine only when the first page actually needs OCR."""

    def __init__(self, settings: ocr.OcrSettings) -> None:
        self.settings = settings
        self.engine: tuple[Any, str] | None = None

    def recognize(self, image: Image) -> str:
        if self.engine is None:
            self.engine = ocr.create_engine(self.settings.languages)
        return ocr.recognize(image, self.settings, engine=self.engine).text

    @property
    def language(self) -> str | None:
        return self.engine[1] if self.engine else None


def _pdf_pages(path: Path, settings: ExtractSettings, engine: _LazyEngine) -> list[PageText]:
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:  # pragma: no cover - dependency of the package
        raise TextExtractionError(f"PDF-Text kann nicht gelesen werden: pypdfium2 fehlt ({exc}).") from exc
    with PDFIUM_LOCK:
        try:
            pdf = pdfium.PdfDocument(str(path))
        except Exception as exc:
            raise TextExtractionError(f"PDF kann nicht geöffnet werden: {exc}") from exc
        page_count = len(pdf)
    pages: list[PageText] = []
    try:
        for index in range(page_count):
            with PDFIUM_LOCK:
                page = pdf[index]
                try:
                    textpage = page.get_textpage()
                    try:
                        layer = _clean(textpage.get_text_bounded())
                    finally:
                        textpage.close()
                    image = None
                    if sum(1 for ch in layer if not ch.isspace()) < settings.pdf_min_chars:
                        # (Almost) no text layer: a scanned page. Render it (as a
                        # copy, so OCR below can run without holding the lock).
                        width_pt, height_pt = page.get_size()
                        scale = min(settings.pdf_dpi / 72, MAX_RENDER_LONG_SIDE / max(width_pt, height_pt, 1))
                        bitmap = page.render(scale=scale, grayscale=True)
                        try:
                            image = bitmap.to_pil().copy()
                        finally:
                            bitmap.close()
                finally:
                    page.close()
            if image is None:
                pages.append(PageText(index + 1, layer, METHOD_TEXTLAYER))
            elif _is_blank(image):
                pages.append(PageText(index + 1, layer, METHOD_EMPTY))
            else:
                pages.append(PageText(index + 1, engine.recognize(image), METHOD_OCR))
    finally:
        with PDFIUM_LOCK:
            pdf.close()
    return pages


def _image_frames(path: Path, family: str) -> Iterator[Image]:
    from PIL import Image as PILImage
    from PIL import ImageOps, ImageSequence

    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:  # HEIC then fails with a clear message below
        pass
    try:
        with PILImage.open(path) as img:
            # Only TIFF frames are pages (multi-page scans). Further "frames"
            # of phone JPEGs (MPO: gain map, depth map) and HEIC files
            # (thumbnails, auxiliary images) are not part of the document.
            frames = ImageSequence.Iterator(img) if family == "tiff" else [img]
            for frame in frames:
                # Photos from phones are often stored sideways with an EXIF
                # orientation flag; OCR needs the upright image.
                upright = ImageOps.exif_transpose(frame)
                upright.load()
                yield upright
    except (OSError, PILImage.DecompressionBombError, ValueError) as exc:
        raise TextExtractionError(f"Bild '{path.name}' kann nicht gelesen werden: {exc}") from exc


def _image_pages(path: Path, family: str, engine: _LazyEngine) -> list[PageText]:
    frames = _image_frames(path, family)
    return [PageText(n, engine.recognize(frame), METHOD_OCR) for n, frame in enumerate(frames, start=1)]


def render_preview(path: str | os.PathLike[str], page: int = 0, max_side: int = 2000) -> tuple[Image, int]:
    """Page ``page`` (0-based) of a receipt file as an upright RGB image for display, plus the page count.

    PDFs are rendered with pdfium (holding ``PDFIUM_LOCK``) so that the long
    side is about ``max_side`` pixels; images get their EXIF orientation
    applied and are scaled down to ``max_side``. TIFF pages are pages, of
    other images only the main image is used (same rules as for OCR).
    Raises ``UnsupportedFileError`` / ``TextExtractionError`` (German).
    """
    src = Path(path)
    file_type = filetypes.detect(src)
    if file_type.family == "pdf":
        import pypdfium2 as pdfium

        with PDFIUM_LOCK:
            try:
                pdf = pdfium.PdfDocument(str(src))
            except Exception as exc:
                raise TextExtractionError(f"PDF kann nicht geöffnet werden: {exc}") from exc
            try:
                count = len(pdf)
                if count == 0:
                    raise TextExtractionError(f"PDF '{src.name}' enthält keine Seiten.")
                pdf_page = pdf[max(0, min(page, count - 1))]
                try:
                    width_pt, height_pt = pdf_page.get_size()
                    bitmap = pdf_page.render(scale=max_side / max(width_pt, height_pt, 1))
                    try:
                        image = bitmap.to_pil().convert("RGB")
                    finally:
                        bitmap.close()
                finally:
                    pdf_page.close()
            finally:
                pdf.close()
        return image, count
    frames = list(_image_frames(src, file_type.family))
    if not frames:
        raise TextExtractionError(f"Bild '{src.name}' enthält keine Seite.")
    image = frames[max(0, min(page, len(frames) - 1))].convert("RGB")
    image.thumbnail((max_side, max_side))
    return image, len(frames)


def extract_text(
    path: str | os.PathLike[str],
    settings: ExtractSettings | None = None,
    *,
    sha256: str | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> TextResult:
    """Extract the text of a receipt file (``TextExtractionError`` / ``OcrUnavailableError`` on failure)."""
    src = Path(path)
    settings = settings or ExtractSettings()
    file_type = filetypes.detect(src)  # same format whitelist as archiving
    digest = sha256 or sha256_file(src)
    started = time.perf_counter()
    engine = _LazyEngine(settings.ocr)
    if file_type.family == "pdf":
        pages = _pdf_pages(src, settings, engine)
    else:
        pages = _image_pages(src, file_type.family, engine)
    methods = {p.method for p in pages}
    engines = ([ENGINE_TEXTLAYER] if METHOD_TEXTLAYER in methods else []) + (
        [ocr.ENGINE_NAME] if METHOD_OCR in methods else []
    )
    return TextResult(
        sha256=digest,
        pages=pages,
        engine="+".join(engines) or (ENGINE_TEXTLAYER if file_type.family == "pdf" else ocr.ENGINE_NAME),
        language=engine.language,
        duration_s=round(time.perf_counter() - started, 3),
        fingerprint=settings.fingerprint(),
        created_at_utc=now().strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


class TextCache:
    """JSON files ``<folder>/<sha256>.json``; derived data, safe to delete at any time."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def _path(self, sha256: str) -> Path:
        if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
            raise ValueError("invalid sha256")
        return self.folder / f"{sha256}.json"

    def get(self, sha256: str, fingerprint: str) -> TextResult | None:
        """Cached result for this file and these settings, or None."""
        path = self._path(sha256)
        try:
            result = TextResult.from_json(json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError):
            path.unlink(missing_ok=True)  # unreadable cache entry: just forget it
            return None
        if result.sha256 != sha256 or result.fingerprint != fingerprint:
            return None
        return result

    def put(self, result: TextResult) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        data = json.dumps(result.to_json(), ensure_ascii=False, indent=1).encode("utf-8")
        atomic_replace(self._path(result.sha256), data)

    def discard(self, sha256: str) -> None:
        self._path(sha256).unlink(missing_ok=True)

    def prune(self, max_age: timedelta, now: datetime | None = None) -> int:
        """Delete entries older than ``max_age`` (files dropped but never archived); returns the count."""
        if not self.folder.is_dir():
            return 0
        limit = (now or datetime.now(UTC)).timestamp() - max_age.total_seconds()
        removed = 0
        for path in self.folder.glob("*.json"):
            try:
                if path.stat().st_mtime < limit:
                    path.unlink()
                    removed += 1
            except OSError:
                pass
        return removed
