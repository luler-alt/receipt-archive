"""Background tasks for the GUI: run a function in a worker thread, get the result on the UI thread.

Everything that can take longer than a moment runs here: archiving (RFC 3161
requests, up to ~15 s for the Sectigo spacing), the start-up maintenance,
text recognition before archiving, verification, loading the log, rendering
previews, and all writes (a write may have to wait for the archive lock).
The UI thread never blocks on them.

Threading rules (see also ``session.py``):

* A task function runs in a ``QThreadPool`` thread. It must open its own
  ``Archive`` (``ArchiveSession.open()``) and must not touch widgets.
* Results, errors and progress messages are delivered through a small
  ``QObject`` (``_Relay``) that lives on the UI thread; its slots are
  connected with a receiver object, so Qt queues the calls into the UI
  thread's event loop. Callbacks therefore always run on the UI thread.
* ``TaskRunner.busy`` / ``idle`` let the main window show a busy indicator
  and finish background work before the process ends.
* ``owner``: a widget whose callbacks these are. When it was deleted before
  the task finished (e.g. the user closed a detail dialog while its preview
  was still rendering), the result is dropped instead of being delivered to
  a deleted C++ object (which raised inside the Qt event loop). The work in
  the thread itself cannot be interrupted; it only reads, so dropping its
  result is safe.
* Progress values may be any object (Phase 6: ``verification.Progress`` with
  numbers for a progress bar), not only text.
"""

from __future__ import annotations

import inspect
import logging
import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from shiboken6 import isValid

_logger = logging.getLogger(__name__)

Callback = Callable[[Any], None]


class _Relay(QObject):
    """Lives on the UI thread; turns worker-thread emissions into UI-thread callbacks."""

    finished = Signal(object)
    failed = Signal(object)
    progress = Signal(object)

    def __init__(self, runner: TaskRunner, on_done: Callback | None, on_error: Callback | None,
                 on_progress: Callable[[Any], None] | None, owner: QObject | None = None) -> None:  # fmt: skip
        super().__init__()
        self._runner = runner
        self._on_done = on_done
        self._on_error = on_error
        self._on_progress = on_progress
        self._owner = owner
        # Receiver = self (a QObject of the UI thread): emissions from the
        # worker thread are queued and the slots run on the UI thread.
        self.finished.connect(self._deliver_finished)
        self.failed.connect(self._deliver_failed)
        self.progress.connect(self._deliver_progress)

    def _owner_gone(self) -> bool:
        """True if the owning widget was deleted meanwhile (its callbacks must not run any more)."""
        return self._owner is not None and not isValid(self._owner)

    @Slot(object)
    def _deliver_finished(self, result: Any) -> None:
        try:
            if self._on_done is not None and not self._owner_gone():
                self._on_done(result)
        finally:
            self._runner._done(self)

    @Slot(object)
    def _deliver_failed(self, exc: Any) -> None:
        try:
            if self._owner_gone():
                _logger.info("Ergebnis einer Hintergrundaufgabe verworfen (Fenster geschlossen): %s", exc)
            elif self._on_error is not None:
                self._on_error(exc)
            else:
                _logger.error("Hintergrundaufgabe fehlgeschlagen: %s", exc)
        finally:
            self._runner._done(self)

    @Slot(object)
    def _deliver_progress(self, value: Any) -> None:
        if self._on_progress is not None and not self._owner_gone():
            self._on_progress(value)


class _Task(QRunnable):
    def __init__(self, fn: Callable[..., Any], relay: _Relay, wants_progress: bool) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._fn = fn
        self._relay = relay
        self._wants_progress = wants_progress

    def run(self) -> None:  # worker thread
        try:
            result = self._fn(self._relay.progress.emit) if self._wants_progress else self._fn()
        except BaseException as exc:  # delivered to the UI thread, never lost
            try:
                exc.gui_traceback = traceback.format_exc()  # type: ignore[attr-defined]
            except AttributeError:
                pass
            self._relay.failed.emit(exc)
            return
        self._relay.finished.emit(result)


class TaskRunner(QObject):
    """Submits functions to a private thread pool; tracks running tasks by name."""

    busy_changed = Signal(bool)
    idle = Signal()

    def __init__(self, max_threads: int = 4, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(max_threads)
        self._running: dict[_Relay, str] = {}

    def submit(
        self,
        fn: Callable[..., Any],
        on_done: Callback | None = None,
        on_error: Callback | None = None,
        *,
        on_progress: Callable[[Any], None] | None = None,
        name: str = "",
        owner: QObject | None = None,
    ) -> None:
        """Run ``fn()`` (or ``fn(progress)`` if it takes one parameter and ``on_progress`` is given).

        ``owner``: callbacks are skipped if this object was deleted before the task ended.
        """
        wants_progress = on_progress is not None and len(inspect.signature(fn).parameters) >= 1
        relay = _Relay(self, on_done, on_error, on_progress, owner)
        was_busy = bool(self._running)
        self._running[relay] = name or getattr(fn, "__name__", "task")
        self.pool.start(_Task(fn, relay, wants_progress))
        if not was_busy:
            self.busy_changed.emit(True)

    def _done(self, relay: _Relay) -> None:
        self._running.pop(relay, None)
        relay.deleteLater()
        if not self._running:
            self.busy_changed.emit(False)
            self.idle.emit()

    def is_running(self, name: str) -> bool:
        return name in self._running.values()

    @property
    def busy(self) -> bool:
        return bool(self._running)

    def running_names(self) -> list[str]:
        return list(self._running.values())

    def wait_for_done(self, msecs: int = -1) -> bool:
        """Block until all worker threads finished (tests / shutdown). Callbacks still need the event loop."""
        return self.pool.waitForDone(msecs)
