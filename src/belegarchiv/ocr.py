"""Text recognition (OCR) of raster images with the built-in Windows OCR engine.

Engine: ``Windows.Media.Ocr`` (part of Windows 10/11, no extra installation,
works offline), called through the ``winrt-*`` Python projections. The OCR
languages installed in Windows decide what can be recognised; the preferred
order comes from ``config.json`` (``settings.ocr.languages``, default
``de-DE``, then ``fr-FR``, ``it-IT``, ``en-US``, ``en-GB``) and the first
installed one is used. If the winrt packages or every language are missing,
``OcrUnavailableError`` (German message) is raised; callers then archive the
Beleg anyway and mark the text recognition as failed/pending.

Pipeline per image (measured on a real thermal-paper receipt photo, see
docs/Architektur.md §15.3 for the numbers):

1. grayscale + auto-contrast (1 % cut-off) - better than plain grayscale;
   background normalisation, sharpening and binarisation were measured and
   did not help (binarisation and sharpening clearly hurt) and are not used;
2. several passes at different resolutions (default long side 1800, 2400 and
   3000 px, capped at ``OcrEngine.max_image_dimension``). Windows OCR is very
   sensitive to the text size: each resolution recognises other lines, and
   the union of three passes found ~40 % more of the reference tokens than
   the average single pass;
3. visual lines are rebuilt from the word boxes (Windows splits a receipt row
   such as ``TOTAL CHF ... 389.90`` into separate "lines" because of the big
   gap); rows are grouped by their vertical centre after undoing the
   detected text angle;
4. the pass with the most plausible words is the primary reading; rows of the
   other passes that are not literally contained already are inserted at
   their vertical position, so alternative readings of a garbled row appear
   right next to it;
5. if hardly anything plausible was read, the image is probed at 90°, 270°
   and 180° (sideways scans, PDFs made from phone photos that ignore the EXIF
   orientation) and the clearly best rotation is recognised again.

The result is plain text, one visual row per line.
"""

from __future__ import annotations

import math
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from .errors import OcrUnavailableError, TextExtractionError

if TYPE_CHECKING:
    from PIL.Image import Image

ENGINE_NAME = "windows.media.ocr"
DEFAULT_LANGUAGES: tuple[str, ...] = ("de-DE", "fr-FR", "it-IT", "en-US", "en-GB")
DEFAULT_SCALES: tuple[int, ...] = (1800, 2400, 3000)
# Small images are enlarged for the passes, but at most by this factor
# (beyond it upscaling only invents blur).
MAX_UPSCALE = 3.0
AUTOCONTRAST_CUTOFF = 1  # percent of darkest/brightest pixels clipped
# Fewer plausible words than this: try whether the image is rotated.
MIN_GOOD_WORDS = 8

# A "plausible" word for choosing the primary pass: 3+ letters, or a number
# such as 389.90 / 05.12.2026 / 041. Garbage like "XY0{HHHK" does not count.
_GOOD_WORD = re.compile(r"^(?:[^\W\d_]{3,}|\d[\d'.,:/-]*\d|\d{2,})[.,:;!%]?$")
_NORM = re.compile(r"[\W_]+")


@dataclass(frozen=True)
class OcrSettings:
    """The OCR part of ``settings.ocr`` in ``config.json``."""

    languages: tuple[str, ...] = DEFAULT_LANGUAGES
    scales: tuple[int, ...] = DEFAULT_SCALES

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> OcrSettings:
        languages = tuple(str(x) for x in raw.get("languages") or DEFAULT_LANGUAGES)
        scales = tuple(int(x) for x in raw.get("scales") or DEFAULT_SCALES if int(x) > 0)
        return cls(languages=languages, scales=scales or DEFAULT_SCALES)

    def fingerprint(self) -> str:
        """Short description of everything that changes the OCR output (cache key part)."""
        return f"langs={','.join(self.languages)};scales={','.join(map(str, self.scales))}"


@dataclass(frozen=True)
class Word:
    """One recognised word; box in the coordinates of the original image."""

    text: str
    x: float
    y: float
    w: float
    h: float

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


@dataclass
class Row:
    """A visual text row (words sorted left to right)."""

    words: list[Word] = field(default_factory=list)
    cy: float = 0.0  # vertical centre (after de-rotation), original coordinates
    h: float = 0.0  # median word height

    @property
    def text(self) -> str:
        return " ".join(w.text for w in sorted(self.words, key=lambda w: w.x))


@dataclass
class PassResult:
    """Outcome of one OCR pass at one resolution."""

    long_side: int
    rows: list[Row]
    duration_s: float

    @property
    def score(self) -> int:
        return sum(1 for r in self.rows for w in r.words if _GOOD_WORD.match(w.text))


@dataclass
class ImageText:
    """OCR result of one image."""

    text: str
    language: str
    passes: list[PassResult]
    duration_s: float
    rotation: int = 0  # clockwise degrees applied before recognition (0 = as given)


# ----------------------------------------------------------------- engine


def _winrt() -> Any:
    """Import the winrt projections lazily (the package works without them)."""
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import DataWriter
    except ImportError as exc:
        raise OcrUnavailableError(
            "Texterkennung nicht verfügbar: die Windows-OCR-Komponenten (Python-Pakete 'winrt-…') "
            f"fehlen oder können nicht geladen werden ({exc})."
        ) from exc
    return SimpleNamespace(
        Language=Language,
        BitmapPixelFormat=BitmapPixelFormat,
        SoftwareBitmap=SoftwareBitmap,
        OcrEngine=OcrEngine,
        DataWriter=DataWriter,
    )


def available_languages() -> list[str]:
    """OCR languages installed in Windows (empty list if OCR is unavailable)."""
    try:
        w = _winrt()
        return [lang.language_tag for lang in w.OcrEngine.available_recognizer_languages]
    except Exception:
        return []


def create_engine(languages: Sequence[str]) -> tuple[Any, str]:
    """The Windows OCR engine for the first installed language of ``languages``.

    Raises ``OcrUnavailableError`` with a German explanation otherwise.
    """
    w = _winrt()
    try:
        installed = [lang.language_tag for lang in w.OcrEngine.available_recognizer_languages]
    except Exception as exc:  # e.g. Windows edition without the OCR API
        raise OcrUnavailableError(f"Texterkennung nicht verfügbar: Windows-OCR antwortet nicht ({exc}).") from exc
    for tag in languages:
        try:
            lang = w.Language(tag)
        except Exception:
            continue  # malformed tag in config.json: skip it, the message below lists the settings
        if w.OcrEngine.is_language_supported(lang):
            engine = w.OcrEngine.try_create_from_language(lang)
            if engine is not None:
                return engine, engine.recognizer_language.language_tag
    raise OcrUnavailableError(
        "Texterkennung nicht verfügbar: keine der eingestellten OCR-Sprachen "
        f"({', '.join(languages) or '-'}) ist in Windows installiert "
        f"(installiert: {', '.join(installed) or 'keine'}). Sprachpaket mit Texterkennung unter "
        "Einstellungen > Zeit und Sprache > Sprache hinzufügen."
    )


# ---------------------------------------------------------- preprocessing


def to_gray(image: Image) -> Image:
    """Grayscale (8 bit) on white background; handles RGBA, palette, 16-bit and CMYK."""
    from PIL import Image as PILImage

    if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        white = PILImage.new("RGBA", rgba.size, (255, 255, 255, 255))
        image = PILImage.alpha_composite(white, rgba)
    if image.mode in ("I;16", "I;16B", "I;16L", "I"):
        # 16/32-bit gray: scale the actual value range down to 8 bit.
        image = image.convert("I")
        lo, hi = image.getextrema()
        span = max(1, hi - lo)
        image = image.point(lambda v: (v - lo) * 255 / span).convert("L")
    return image.convert("L")


def preprocess(image: Image) -> Image:
    """Grayscale + auto-contrast: the variant that measurably helped on receipts."""
    from PIL import ImageOps

    return ImageOps.autocontrast(to_gray(image), cutoff=AUTOCONTRAST_CUTOFF)


def pass_sizes(width: int, height: int, scales: Sequence[int], max_dim: int) -> list[tuple[int, int, float]]:
    """(width, height, factor) per pass; capped at ``max_dim``, deduplicated."""
    long_side = max(width, height)
    sizes: list[tuple[int, int, float]] = []
    seen: set[tuple[int, int]] = set()
    for target in scales:
        factor = min(target, max_dim) / long_side
        factor = min(factor, MAX_UPSCALE)
        size = (max(1, round(width * factor)), max(1, round(height * factor)))
        if size not in seen:
            seen.add(size)
            sizes.append((size[0], size[1], factor))
    return sizes


# ---------------------------------------------------------- recognition


def _to_bitmap(w: Any, gray: Image) -> Any:
    writer = w.DataWriter()
    writer.write_bytes(gray.tobytes())
    return w.SoftwareBitmap.create_copy_from_buffer(
        writer.detach_buffer(), w.BitmapPixelFormat.GRAY8, gray.width, gray.height
    )


def _build_rows(words: list[Word], angle_deg: float) -> list[Row]:
    """Group words into visual rows by their (de-rotated) vertical centre."""
    if not words:
        return []
    rad = math.radians(angle_deg or 0.0)
    sin, cos = math.sin(rad), math.cos(rad)

    def centre_y(word: Word) -> float:
        # Undo the text angle reported by the engine so skewed photos still
        # produce horizontal rows.
        cx = word.x + word.w / 2
        return -cx * sin + word.cy * cos

    rows: list[Row] = []
    for word in sorted(words, key=centre_y):
        cy = centre_y(word)
        best: Row | None = None
        for row in rows[-6:]:
            if abs(cy - row.cy) <= 0.6 * min(word.h, row.h) and (best is None or abs(cy - row.cy) < abs(cy - best.cy)):
                best = row
        if best is None:
            rows.append(Row([word], cy, word.h))
        else:
            best.words.append(word)
            n = len(best.words)
            best.cy += (cy - best.cy) / n
            best.h = sorted(x.h for x in best.words)[n // 2]
    rows.sort(key=lambda r: r.cy)
    return rows


def _run_pass(w: Any, engine: Any, gray: Image, size: tuple[int, int, float]) -> PassResult:
    from PIL import Image as PILImage

    width, height, factor = size
    started = time.perf_counter()
    scaled = gray if (width, height) == gray.size else gray.resize((width, height), PILImage.Resampling.LANCZOS)
    try:
        result = engine.recognize_async(_to_bitmap(w, scaled)).get()
    except Exception as exc:
        raise TextExtractionError(f"Windows-OCR ist fehlgeschlagen: {exc}") from exc
    words = []
    for line in result.lines:
        for word in line.words:
            rect = word.bounding_rect
            words.append(
                Word(word.text, rect.x / factor, rect.y / factor, rect.width / factor, rect.height / factor)
            )
    angle = result.text_angle if result.text_angle is not None else 0.0
    return PassResult(max(width, height), _build_rows(words, angle), time.perf_counter() - started)


def _norm(text: str) -> str:
    return _NORM.sub("", text.casefold())


def merge_passes(passes: Sequence[PassResult]) -> str:
    """Primary pass + rows of the other passes that add something, by vertical position."""
    if not passes:
        return ""
    primary = max(passes, key=lambda p: p.score)  # max() keeps the first on ties
    rows = list(primary.rows)
    known_blob = "\n".join(_norm(r.text) for r in rows)
    for other in passes:
        if other is primary:
            continue
        for row in other.rows:
            key = _norm(row.text)
            # Only rows that are literally contained already are dropped. Near
            # duplicates are kept on purpose: "8000 Zürich" next to the
            # primary's "80001 zurich" is exactly the alternative reading
            # that makes the Beleg findable (measured: fuzzy de-duplication
            # threw away correct readings in favour of garbled ones).
            if len(key) < 3 or key in known_blob:
                continue
            rows.append(row)
            known_blob += "\n" + key
    rows.sort(key=lambda r: r.cy)
    return "\n".join(r.text for r in rows)


def _all_passes(w: Any, engine: Any, gray: Image, scales: Sequence[int], max_dim: int) -> list[PassResult]:
    return [_run_pass(w, engine, gray, size) for size in pass_sizes(gray.width, gray.height, scales, max_dim)]


def recognize(image: Image, settings: OcrSettings | None = None, engine: tuple[Any, str] | None = None) -> ImageText:
    """OCR one image (EXIF orientation must already be applied by the caller).

    Windows OCR only reads (roughly) upright text. If the result is poor, the
    image may be sideways or upside down (a scan or a PDF made from a phone
    photo without honouring its EXIF orientation): one probe pass per
    rotation (90°, 270°, 180°) decides, and the best rotation is recognised
    fully if it is clearly better.
    """
    from PIL import Image as PILImage

    settings = settings or OcrSettings()
    started = time.perf_counter()
    w = _winrt()
    engine_obj, language = engine or create_engine(settings.languages)
    gray = preprocess(image)
    try:
        max_dim = int(w.OcrEngine.max_image_dimension)
    except Exception:
        max_dim = 4096
    passes = _all_passes(w, engine_obj, gray, settings.scales, max_dim)
    rotation = 0
    best = max(p.score for p in passes) if passes else 0
    if best < MIN_GOOD_WORDS:
        probe_scale = [sorted(settings.scales)[len(settings.scales) // 2]]
        transposes = {
            90: PILImage.Transpose.ROTATE_270,  # PIL rotates counter-clockwise; 90° clockwise = ROTATE_270
            270: PILImage.Transpose.ROTATE_90,
            180: PILImage.Transpose.ROTATE_180,
        }
        probes = {}
        for angle, transpose in transposes.items():
            rotated = gray.transpose(transpose)
            probes[angle] = (_all_passes(w, engine_obj, rotated, probe_scale, max_dim)[0].score, rotated)
        angle, (score, rotated) = max(probes.items(), key=lambda kv: kv[1][0])
        if score >= MIN_GOOD_WORDS and score > 2 * best:
            rotation = angle
            passes = _all_passes(w, engine_obj, rotated, settings.scales, max_dim)
    return ImageText(merge_passes(passes), language, passes, time.perf_counter() - started, rotation)
