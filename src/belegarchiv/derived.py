"""Layout and reading of *derived data* (``abgeleitet/``): text recognised from Belege.

Derived data is computed from the archived originals (OCR, PDF text layer).
It is **not** part of the legal evidence (GeBüV): it is never written into a
Beleg's folder below ``archiv/``, never into a manifest, and it can be deleted
and regenerated at any time (``ocr-pending``). It only serves search and the
form suggestions. What *was* recognised, by which engine and with which text
hash, is nevertheless recorded in the audit log (``ocr_completed``), so a text
file that was edited afterwards is recognised as such.

Layout below the archive root::

    abgeleitet/ocr/YYYY/MM/<ID>.txt    recognised text, UTF-8, pages separated by \\f
    abgeleitet/ocr/YYYY/MM/<ID>.json   details: engine, language, pages, duration
    abgeleitet/ocr-cache/<sha256>.json results for files not archived yet (GUI pre-fill)

``YYYY/MM`` mirror the Beleg folder (ID year/month). This module is low-level
(no ``Archive`` import) because the core index rebuild reads the text files.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from . import ids
from .hashing import sha256_bytes

DERIVED_DIRNAME = "abgeleitet"
TEXT_DIRNAME = "ocr"
CACHE_DIRNAME = "ocr-cache"
TEXT_SUFFIX = ".txt"
META_SUFFIX = ".json"


def derived_dir(root: Path) -> Path:
    return root / DERIVED_DIRNAME


def text_dir(root: Path) -> Path:
    return derived_dir(root) / TEXT_DIRNAME


def cache_dir(root: Path) -> Path:
    return derived_dir(root) / CACHE_DIRNAME


def text_path(root: Path, beleg_id: str) -> Path:
    """``abgeleitet/ocr/YYYY/MM/<ID>.txt``."""
    year, month, _ = ids.parse_id(beleg_id)
    return text_dir(root) / f"{year:04d}" / f"{month:02d}" / f"{beleg_id}{TEXT_SUFFIX}"


def meta_path(root: Path, beleg_id: str) -> Path:
    return text_path(root, beleg_id).with_suffix(META_SUFFIX)


def encode_text(text: str) -> bytes:
    """The exact bytes stored for a text (hashed for ``text_sha256``)."""
    return text.encode("utf-8")


def logged_text_hashes(entries: Iterable[dict[str, Any]]) -> dict[str, str]:
    """ID -> ``text_sha256`` of the newest ``ocr_completed`` entry (the valid text)."""
    hashes: dict[str, str] = {}
    for entry in entries:
        if entry["event"] == "ocr_completed":
            hashes[entry["data"]["id"]] = entry["data"]["text_sha256"]
    return hashes


def read_text(root: Path, beleg_id: str, expected_sha256: str | None) -> str | None:
    """The stored text if it exists and matches the logged hash, else None."""
    if expected_sha256 is None:
        return None
    try:
        data = text_path(root, beleg_id).read_bytes()
    except OSError:
        return None
    if sha256_bytes(data) != expected_sha256:
        return None
    return data.decode("utf-8")
