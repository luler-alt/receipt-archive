"""Hashing primitives and the canonical JSON serialisation.

Integrity evidence (GeBüV Art. 3 "Integrität", Art. 8 "Protokollierung") rests
on hashes, so everything that is hashed must have exactly one byte
representation. ``canonical_json`` defines it: sorted keys, UTF-8,
``ensure_ascii=False``, no insignificant whitespace, and no floats (float
formatting is not stable across implementations; amounts are decimal strings).
File digests are computed in a streaming fashion so large scans never need to
fit into memory.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CHUNK_SIZE = 1024 * 1024


@dataclass(frozen=True)
class FileDigests:
    """SHA-256 and SHA-512 (hex) plus size of a file, computed in one pass."""

    sha256: str
    sha512: str
    size: int


def digest_file(path: Path) -> FileDigests:
    """Stream a file once and return SHA-256, SHA-512 and its size."""
    h256 = hashlib.sha256()
    h512 = hashlib.sha512()
    size = 0
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK_SIZE):
            h256.update(chunk)
            h512.update(chunk)
            size += len(chunk)
    return FileDigests(h256.hexdigest(), h512.hexdigest(), size)


def sha256_file(path: Path) -> str:
    """Streaming SHA-256 (hex) of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK_SIZE):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    """SHA-256 (hex) of a byte string."""
    return hashlib.sha256(data).hexdigest()


def _reject_floats(obj: Any) -> None:
    # Floats would make hashes depend on float formatting and invite rounding
    # errors in amounts; the data model uses decimal strings instead.
    if isinstance(obj, float):
        raise TypeError("canonical_json: float values are not allowed, use decimal strings")
    if isinstance(obj, dict):
        for value in obj.values():
            _reject_floats(value)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            _reject_floats(value)


def canonical_json(obj: Any) -> bytes:
    """Serialise ``obj`` to the canonical UTF-8 JSON bytes used for all hashing."""
    _reject_floats(obj)
    text = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return text.encode("utf-8")
