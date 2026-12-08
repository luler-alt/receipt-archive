"""One running GUI per user and archive: later starts hand their files to the running window.

Typical case: the program is open, and the user drops a PDF on the desktop
shortcut or uses "Senden an > Belegarchiv". Windows starts a second process
with the file paths as arguments. That process connects to the first one via
a ``QLocalServer`` (a named pipe on Windows), sends
``{"files": [...]}`` as one JSON line, waits for ``ok`` and exits; the
running window adds the files to its "Beleg erfassen" queue and comes to
the front. Without files the running window is just brought to the front.

The server name is derived from the Windows user name and the archive root,
so different users (or test archives) never talk to each other. If nothing
answers, the new process becomes the primary instance.
"""

from __future__ import annotations

import getpass
import hashlib
import json
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

CONNECT_TIMEOUT_MS = 1500
REPLY_TIMEOUT_MS = 5000


def server_name(root: Path) -> str:
    try:
        user = getpass.getuser()
    except Exception:  # no user name available: still unique per archive
        user = "?"
    digest = hashlib.sha256(f"{user}|{str(root).casefold()}".encode()).hexdigest()[:24]
    return f"belegarchiv-{digest}"


def send_to_running(name: str, files: list[str], timeout_ms: int = CONNECT_TIMEOUT_MS) -> bool:
    """True if a running instance accepted the files (or the activation request)."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(timeout_ms):
        return False
    message = json.dumps({"files": [str(Path(f).resolve()) for f in files]}).encode("utf-8") + b"\n"
    socket.write(message)
    socket.flush()
    # flush() may already have written everything; waitForBytesWritten() then
    # returns False although nothing is wrong, so only wait for pending bytes.
    if socket.bytesToWrite() and not socket.waitForBytesWritten(timeout_ms):
        socket.abort()
        return False
    reply = b""
    while b"\n" not in reply and socket.waitForReadyRead(REPLY_TIMEOUT_MS):
        reply += bytes(socket.readAll().data())
    socket.disconnectFromServer()
    return reply.strip() == b"ok"


class InstanceServer(QObject):
    """Listens for later starts; emits ``files_received`` (possibly empty = just activate)."""

    files_received = Signal(list)

    def __init__(self, name: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.name = name
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._new_connection)
        self._buffers: dict[QLocalSocket, bytes] = {}

    def start(self) -> bool:
        if self.server.listen(self.name):
            return True
        # A stale endpoint (only possible on Unix-like systems) - remove and retry.
        QLocalServer.removeServer(self.name)
        return self.server.listen(self.name)

    def close(self) -> None:
        self.server.close()

    def _new_connection(self) -> None:
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            self._buffers[socket] = b""
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(lambda s=socket: self._forget(s))
            if socket.bytesAvailable():  # data may have arrived together with the connection
                self._read(socket)

    def _forget(self, socket: QLocalSocket) -> None:
        self._buffers.pop(socket, None)
        socket.deleteLater()

    def _read(self, socket: QLocalSocket) -> None:
        self._buffers[socket] = self._buffers.get(socket, b"") + bytes(socket.readAll().data())
        if b"\n" not in self._buffers[socket]:
            return
        line = self._buffers[socket].split(b"\n", 1)[0]
        try:
            files = [str(f) for f in json.loads(line.decode("utf-8")).get("files", [])]
        except (ValueError, AttributeError):
            socket.write(b"error\n")
            socket.flush()
            return
        socket.write(b"ok\n")
        socket.flush()
        self.files_received.emit(files)
