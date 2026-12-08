"""How the GUI opens the archive: one ``Archive`` object per thread.

``Archive`` keeps a re-entrant lock *counter* per object, which is not
thread-safe: two threads sharing one object could both believe they hold the
write lock. The GUI therefore never shares an ``Archive`` between threads.
Every background task opens its own object through ``ArchiveSession.open()``
(cheap: no I/O besides path checks). Each object has its own handle on
``archive.lock``; Windows byte-range locks exclude other handles of the same
process too, so a background maintenance run and an ingest started from the
UI serialise their writes exactly like two separate processes would
(tested in ``test_gui_threads.py``).

The UI thread uses its own object (``open(lock_timeout=…)`` with a short
timeout) for quick reads (table, search).

``network`` and ``clock`` are injectable for tests (fake TSAs, fixed time).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .. import app
from ..archive import Archive

# Writes from worker threads wait this long for the lock (a concurrent
# maintenance run holds it only for short moments; a CLI run may take longer).
WORKER_LOCK_TIMEOUT = 15.0
# The UI thread must never wait long.
UI_LOCK_TIMEOUT = 1.0


@dataclass
class ArchiveSession:
    """Everything needed to open the archive again in any thread."""

    root: Path
    network: app.Network | None = None
    clock: Callable[[], datetime] | None = None
    lock_timeout: float = WORKER_LOCK_TIMEOUT

    def open(self, *, lock_timeout: float | None = None) -> Archive:
        """A new ``Archive`` object (with timestamps/OTS/OCR/seals attached) for the calling thread."""
        kwargs: dict = {"lock_timeout": self.lock_timeout if lock_timeout is None else lock_timeout}
        if self.clock is not None:
            kwargs["clock"] = self.clock
        return app.open_archive(self.root, network=self.network, **kwargs)
