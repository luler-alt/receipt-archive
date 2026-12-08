"""Small file-system helpers for evidence files (write once, read-only, atomic replace).

Evidence files (originals, manifests, timestamp tokens, seal documents) are
written exactly once with exclusive create + fsync and then set read-only
(GeBüV Art. 3 integrity; the read-only flag guards against accidents, tamper
*evidence* comes from hashes in the log and from the timestamps). Mutable
helper files (``tsa-certs/*/chain.pem``, a pending ``.ots`` proof) are
replaced atomically so a crash never leaves a half-written file.
"""

from __future__ import annotations

import os
import stat
import uuid
from pathlib import Path


def make_read_only(path: Path) -> None:
    """Set the Windows read-only attribute (POSIX: remove write permission)."""
    os.chmod(path, stat.S_IREAD)


def make_writable(path: Path) -> None:
    """Clear the read-only attribute (only for files that are replaced by design)."""
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


def write_once(path: Path, data: bytes, *, read_only: bool = True) -> None:
    """Create ``path`` exclusively (``FileExistsError`` if present), fsync, optionally read-only."""
    with open(path, "xb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    if read_only:
        make_read_only(path)


def atomic_replace(path: Path, data: bytes, *, read_only: bool = False) -> None:
    """Write ``data`` to a temp file next to ``path`` and atomically replace ``path``."""
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if path.exists():
            make_writable(path)  # os.replace cannot overwrite a read-only file on Windows
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    if read_only:
        make_read_only(path)
