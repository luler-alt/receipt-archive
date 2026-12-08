"""Exclusive inter-process write lock on ``archive.lock`` in the archive root.

Gapless IDs and a linear hash chain (GeBüV Art. 8) are only guaranteed if at
most one process writes at a time: two writers could read the same log head and
fork the chain or allocate the same ID. Every write operation therefore holds
this lock. On Windows it uses ``msvcrt.locking`` (a byte-range lock that the OS
releases automatically when the process dies, so a crash never leaves a stale
lock behind); ``fcntl.flock`` is the fallback on other platforms.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from types import TracebackType

from .errors import ArchiveLockedError

try:  # Windows
    import msvcrt

    def _try_lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)  # msvcrt locks relative to the file position
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

except ImportError:  # pragma: no cover - non-Windows fallback
    import fcntl

    def _try_lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


LOCK_FILENAME = "archive.lock"
_RETRY_INTERVAL_S = 0.1


class ArchiveLock:
    """Context manager holding the exclusive archive write lock.

    ``timeout`` is how long to wait for another process to finish (seconds);
    0 means fail immediately. The lock file itself is never deleted: deleting
    it while another process waits on it would let two writers in.
    """

    def __init__(self, path: Path, timeout: float = 3.0) -> None:
        self.path = path
        self.timeout = timeout
        self._fd: int | None = None

    def acquire(self) -> None:
        if self._fd is not None:
            raise RuntimeError("ArchiveLock is not re-entrant")
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                _try_lock(fd)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    os.close(fd)
                    raise ArchiveLockedError(
                        "Das Belegarchiv ist gerade durch einen anderen Vorgang gesperrt "
                        f"({self.path}). Bitte warten und erneut versuchen."
                    ) from None
                time.sleep(_RETRY_INTERVAL_S)
        self._fd = fd

    def release(self) -> None:
        if self._fd is None:
            return
        try:
            _unlock(self._fd)
        finally:
            os.close(self._fd)
            self._fd = None

    @property
    def held(self) -> bool:
        return self._fd is not None

    def __enter__(self) -> ArchiveLock:
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()
