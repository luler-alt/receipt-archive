"""Accepted file types, detected by magic bytes (not just by extension).

Only formats suitable for long-term archiving of receipts are accepted (PDF,
JPEG, PNG, HEIC/HEIF, TIFF; GeBüV Art. 9 requires information carriers/formats
that keep the records readable). The extension must match the actual content:
a PNG named ``.jpg`` is rejected so that ``media_type`` in the manifest is
always truthful.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .errors import UnsupportedFileError

# extension -> format family
EXTENSIONS: dict[str, str] = {
    ".pdf": "pdf",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".png": "png",
    ".heic": "heif",
    ".heif": "heif",
    ".tif": "tiff",
    ".tiff": "tiff",
}

_LABELS = {"pdf": "PDF", "jpeg": "JPEG", "png": "PNG", "heif": "HEIC/HEIF", "tiff": "TIFF"}
_HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"hevm", b"hevs"}
_HEIF_BRANDS = {b"mif1", b"msf1", b"heif"}
_SNIFF_BYTES = 32


@dataclass(frozen=True)
class FileType:
    """Detected type: lower-case extension as given, family and IANA media type."""

    extension: str
    family: str
    media_type: str


def sniff(head: bytes) -> tuple[str, str] | None:
    """Return (family, media_type) from the first bytes, or None if unknown."""
    if head.startswith(b"%PDF-"):
        return "pdf", "application/pdf"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg", "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if head.startswith(b"II*\x00") or head.startswith(b"MM\x00*"):
        return "tiff", "image/tiff"
    # ISO base media file: size(4) 'ftyp' major_brand(4)
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in _HEIC_BRANDS:
            return "heif", "image/heic"
        if brand in _HEIF_BRANDS:
            return "heif", "image/heif"
    return None


def detect(path: Path) -> FileType:
    """Validate extension and content; raise ``UnsupportedFileError`` (German) otherwise."""
    ext = path.suffix.lower()
    if ext not in EXTENSIONS:
        raise UnsupportedFileError(
            f"Dateityp '{ext or '(ohne Endung)'}' wird nicht unterstützt. "
            "Erlaubt sind PDF, JPEG, PNG, HEIC/HEIF und TIFF."
        )
    with open(path, "rb") as fh:
        head = fh.read(_SNIFF_BYTES)
    if not head:
        raise UnsupportedFileError(f"Die Datei '{path.name}' ist leer.")
    sniffed = sniff(head)
    expected = EXTENSIONS[ext]
    if sniffed is None:
        raise UnsupportedFileError(
            f"Der Inhalt von '{path.name}' ist kein gültiges {_LABELS[expected]} "
            "(Dateisignatur nicht erkannt)."
        )
    family, media_type = sniffed
    if family != expected:
        raise UnsupportedFileError(
            f"Die Endung von '{path.name}' passt nicht zum Inhalt "
            f"(Endung: {_LABELS[expected]}, Inhalt: {_LABELS[family]}). Bitte Datei korrekt benennen."
        )
    return FileType(ext, family, media_type)


def default_source(path: Path) -> str:
    """Default ``source`` of a file: a PDF is usually a digital original, an image a photo of paper.

    Used by the CLI (``add`` without ``--quelle``) and as the pre-selection in
    the GUI; the user can always choose another source.
    """
    return "digital_original" if Path(path).suffix.lower() == ".pdf" else "foto_papier"
