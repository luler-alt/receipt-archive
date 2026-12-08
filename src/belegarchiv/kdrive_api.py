"""Transport of the off-site backup: a minimal, upload-only client for the Infomaniak kDrive REST API.

Why the REST API (not WebDAV): the user's plan (kSuite Standard) refuses
WebDAV with HTTP 403 (Infomaniak FAQ 2409/2419). The REST API works on that
plan with a personal **API token** (Infomaniak Manager → API-Token, scope
``drive``; FAQ 2582), sent as ``Authorization: Bearer <token>``.

Only five requests exist in this module - a whitelist enforced in
``KDriveClient._request`` before anything is sent:

=====  ==========================================  ==============================================
GET    ``/3/drive/{id}/files/{file_id}``           metadata (optionally ``with=etag``)
GET    ``/3/drive/{id}/files/{dir_id}/files``      list a folder (``limit=1000``, ``cursor`` pages)
POST   ``/3/drive/{id}/files/{dir_id}/directory``  create one folder ``{"name": ...}``
POST   ``/3/drive/{id}/upload``                    upload raw bytes (``conflict=error`` = create
                                                   only; ``conflict=version`` + ``If-Match`` =
                                                   new version of one existing file)
GET    ``/2/drive/{id}/files/{file_id}/download``  file content (for the confirmation by SHA-256)
=====  ==========================================  ==============================================

There is deliberately no delete, move, rename, copy, trash, share or
version-delete call (the official API has them; the backup must never be
able to destroy the remote copy). ``conflict=version`` is sent only for the
cases ``backup.py`` explicitly allows (a log month or certificate file that
only grew, an OpenTimestamps proof that only gained attestations,
``config.json``); kDrive keeps the previous content as a file version.

Verified on the user's real drive (2026-12-07, ``Belegarchiv-dev/tools/
kdrive_api_check.py``): root id 1 is not writable (HTTP 400
``permission_denied``); its children are the spaces (``visibility``
``is_private_space`` / ``is_team_space``, names are localised); folder
creation and upload work in the private space; a second upload of the same
name answers HTTP 409 ``file_already_exists_error``; the download is
byte-identical. Documented in Infomaniak's OpenAPI description
(``https://developer.infomaniak.com/openapi.json``, operation
``kDriveUploadV3``): ``conflict`` = ``error`` (default) / ``rename`` /
``version`` ("Replace the content of the existing file (create a new version
of the file)"), header ``If-Match`` with the file's ETag (HTTP 412
``file_concurrent_modification_error`` if it changed), ``total_size`` at most
1 000 000 000 bytes for this endpoint (larger files need upload sessions -
not implemented, receipts are far smaller); listings are paginated
(``cursor``/``has_more``, ``limit`` default 10, max 1000); downloads "may
respond a 302". Rate limit: 60 requests per minute per account (Infomaniak
FAQ 2581); answered with HTTP 429 and ``Retry-After``.

Robustness: TLS with certificate and host-name verification
(``ssl.create_default_context()``, Windows trust store); ``http://`` only
for ``localhost``/``127.0.0.1``/``::1`` (tests, self-test). A client-side
sliding window keeps below ``requests_per_minute`` (default 55) for all
clients of the process. Retries with exponential backoff for network
errors, timeouts and HTTP 429/500/502/503/504 (``Retry-After`` honoured up
to 120 s). Redirects are only followed for downloads, and the token is only
sent back to the API host itself (never to another host). All errors are
``BackupError`` subclasses with German messages; the token never appears in
a message.

``KDriveFolder`` is the path-based view used by ``backup.py``: the target
folder (a path such as ``Firma/Belegarchiv-Backup`` inside the private
or the team space) is resolved segment by segment by listing children by
exact (NFC-normalised) name, missing segments are created; folder ids and
listings are cached in memory for one run (a cached id that no longer
exists is detected by HTTP 404 and resolved again once).
"""

from __future__ import annotations

import collections
import http.client
import json
import re
import ssl
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Self
from urllib.parse import urlencode, urljoin, urlsplit

from . import __version__
from .errors import (
    BackupAuthError,
    BackupError,
    BackupUnreachableError,
    ValidationError,
)

API_BASE = "https://api.infomaniak.com"
ROOT_ID = 1  # the drive's root; only holds the spaces and is not writable
SPACE_PRIVATE = "private"
SPACE_TEAM = "team"
SPACE_VISIBILITY = {SPACE_PRIVATE: "is_private_space", SPACE_TEAM: "is_team_space"}
SPACE_LABELS = {SPACE_PRIVATE: "Privat", SPACE_TEAM: "Gemeinsame Dokumente"}

MAX_DIRECT_UPLOAD = 1_000_000_000  # OpenAPI: total_size maximum of POST /3/drive/{id}/upload
LIST_LIMIT = 1000  # OpenAPI: maximum page size of a folder listing
MAX_JSON_BYTES = 32 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 1024 * 1024 * 1024
MAX_RETRY_AFTER_S = 120.0
RATE_LIMITED_WAIT_S = 30.0  # 429 without Retry-After: half of the one-minute window
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
DEFAULT_REQUESTS_PER_MINUTE = 55  # Infomaniak allows 60 per minute; keep a margin
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_ETAG = re.compile(r"[a-fA-F0-9]{16,32}")  # OpenAPI pattern of the If-Match header
# Error codes after which continuing with the next file makes no sense.
FATAL_CODES = frozenset({"quota_exceeded_error", "drive_is_in_maintenance_error"})

# The only requests this module can send (method, path without query).
_ALLOWED = (
    ("GET", re.compile(r"/3/drive/\d+/files/\d+")),
    ("GET", re.compile(r"/3/drive/\d+/files/\d+/files")),
    ("POST", re.compile(r"/3/drive/\d+/files/\d+/directory")),
    ("POST", re.compile(r"/3/drive/\d+/upload")),
    ("GET", re.compile(r"/2/drive/\d+/files/\d+/download")),
)

Sleep = Callable[[float], None]
Clock = Callable[[], float]


@dataclass(frozen=True)
class RemoteItem:
    """One file or folder on the kDrive (from a listing, an upload answer or the metadata)."""

    id: int
    name: str
    is_dir: bool
    size: int | None
    visibility: str = ""
    etag: str | None = None

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> RemoteItem:
        is_dir = data.get("type") == "dir"
        size = data.get("size")
        return cls(
            id=int(data["id"]),
            name=nfc(str(data.get("name") or "")),
            is_dir=is_dir,
            size=None if is_dir or not isinstance(size, int) else size,
            visibility=str(data.get("visibility") or ""),
            etag=str(data["etag"]) if data.get("etag") else None,
        )


@dataclass(frozen=True)
class Response:
    status: int
    headers: Mapping[str, str]
    body: bytes


def nfc(text: str) -> str:
    """Unicode NFC (macOS/iOS clients may store decomposed umlauts; names are compared in NFC)."""
    return unicodedata.normalize("NFC", text)


def _api_error(body: bytes) -> tuple[str, str]:
    """``(code, description)`` of an API error answer ``{"result": "error", "error": {...}}``."""
    try:
        error = json.loads(body.decode("utf-8")).get("error") or {}
        return str(error.get("code") or ""), str(error.get("description") or "")[:200]
    except (ValueError, AttributeError, UnicodeDecodeError):
        return "", ""


def status_message(status: int, code: str, what: str) -> str:
    """German explanation of an unexpected answer of the kDrive API."""
    permission = code in ("permission_denied", "access_denied", "forbidden_error", "not_authorized",
                          "upload_destination_not_writable_error", "can_not_create_file_here_error")  # fmt: skip
    if status == 401:
        text = ("API-Token ungültig oder abgelaufen (HTTP 401). Bitte im Infomaniak Manager ein neues API-Token "
                "mit dem Bereich «drive» erstellen und das Backup neu einrichten")  # fmt: skip
    elif status == 403 or permission:
        text = (f"Keine Berechtigung (HTTP {status}{', ' + code if code else ''}): Token braucht den Bereich "
                "'drive' bzw. Zielordner prüfen")  # fmt: skip
    elif code == "quota_exceeded_error":
        text = "Kein Speicherplatz mehr auf dem kDrive"
    elif status == 409:
        text = f"Datei existiert auf dem kDrive bereits (HTTP 409{', ' + code if code else ''})"
    elif status == 412:
        text = ("Die Datei wurde auf dem kDrive inzwischen verändert (HTTP 412); sie wird beim nächsten "
                "Durchgang erneut geprüft")  # fmt: skip
    elif status == 413:
        text = "Datei zu gross für den kDrive-Server (HTTP 413)"
    elif status == 404:
        text = "Nicht gefunden (HTTP 404)"
    elif status == 429:
        text = "Zu viele Anfragen (HTTP 429) – Infomaniak erlaubt 60 Anfragen pro Minute; wird später erneut versucht"
    elif code == "drive_is_in_maintenance_error":
        text = "Das kDrive wird gerade gewartet (HTTP 503); wird später erneut versucht"
    elif status >= 500:
        text = f"Serverfehler (HTTP {status}) – wird später erneut versucht"
    elif 300 <= status < 400:
        text = f"Unerwartete Umleitung (HTTP {status})"
    else:
        text = f"Unerwartete Antwort (HTTP {status}{', ' + code if code else ''})"
    return f"{text} [{what}]."


class _RateWindow:
    """Sliding one-minute window shared by all clients of one API host in this process."""

    _windows: ClassVar[dict[str, _RateWindow]] = {}
    _guard: ClassVar[threading.Lock] = threading.Lock()

    def __init__(self) -> None:
        self.sent: collections.deque[float] = collections.deque()
        self.lock = threading.Lock()

    @classmethod
    def for_host(cls, key: str) -> _RateWindow:
        with cls._guard:
            return cls._windows.setdefault(key, cls())

    def wait(self, per_minute: int, sleep: Sleep, clock: Clock) -> None:
        """Block until one more request fits into the last 60 seconds."""
        if per_minute <= 0:
            return
        with self.lock:
            while True:
                now = clock()
                while self.sent and now - self.sent[0] >= 60.0:
                    self.sent.popleft()
                if len(self.sent) < per_minute:
                    self.sent.append(now)
                    return
                sleep(max(0.05, 60.0 - (now - self.sent[0])))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would follow redirects and copy the Authorization header to any host: never."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class KDriveClient:
    """The kDrive REST API for one drive and one API token. One client per run/thread."""

    def __init__(
        self,
        drive_id: str,
        token: str,
        *,
        base_url: str = API_BASE,
        timeout: float = 60.0,
        retries: int = 3,
        backoff_s: float = 1.0,
        requests_per_minute: int = DEFAULT_REQUESTS_PER_MINUTE,
        sleep: Sleep = time.sleep,
        clock: Clock = time.monotonic,
    ) -> None:
        if not str(drive_id).isdigit():
            raise ValidationError(f"Ungültige kDrive-ID: {drive_id!r}.")
        parts = urlsplit(base_url)
        self.scheme, self.host = parts.scheme.lower(), (parts.hostname or "").lower()
        if self.scheme != "https" and not (self.scheme == "http" and self.host in LOCAL_HOSTS):
            raise ValidationError("Unverschlüsselte Verbindungen (http://) sind nicht erlaubt.")
        self.base = f"{self.scheme}://{parts.netloc}"
        self.drive_id = str(drive_id)
        self._auth = f"Bearer {token}"
        self.timeout = timeout
        self.retries = max(0, int(retries))
        self.backoff_s = backoff_s
        self.requests_per_minute = int(requests_per_minute)
        self.sleep = sleep
        self.clock = clock
        self.requests = 0  # HTTP requests sent (reports, tests)
        self._window = _RateWindow.for_host(self.base)
        handlers: list[Any] = [_NoRedirect()]
        if self.scheme == "https":
            # Certificate and host-name verification, never switched off.
            handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        if self.host in LOCAL_HOSTS:
            handlers.append(urllib.request.ProxyHandler({}))  # local test server: never via a proxy
        self._opener = urllib.request.build_opener(*handlers)

    def close(self) -> None:
        """Nothing to release (one connection per request); kept for symmetry with ``with``."""

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ----------------------------------------------------------- transport

    def _send(self, method: str, url: str, body: bytes | None, headers: Mapping[str, str], limit: int) -> Response:
        """One HTTP request without retries and without following redirects."""
        self._window.wait(self.requests_per_minute, self.sleep, self.clock)
        self.requests += 1
        request = urllib.request.Request(url, data=body, method=method, headers=dict(headers))
        try:
            response = self._opener.open(request, timeout=self.timeout)
        except urllib.error.HTTPError as exc:  # any non-2xx answer (incl. 3xx, as redirects are not followed)
            response = exc
        with response:
            data = response.read(limit + 1)
            if len(data) > limit:
                raise BackupError(f"Antwort des kDrive-Servers zu gross ({method}).")
            return Response(response.status, {k.lower(): v for k, v in response.headers.items()}, data)

    def _request(
        self,
        method: str,
        path: str,
        *,
        what: str,
        query: Mapping[str, Any] | None = None,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        limit: int = MAX_JSON_BYTES,
        follow_redirect: bool = False,
    ) -> Response:
        """Send one whitelisted API request with rate limiting and retries; returns the final answer."""
        if not any(method == m and pattern.fullmatch(path) for m, pattern in _ALLOWED):
            raise AssertionError(f"kDrive-Anfrage nicht erlaubt: {method} {path}")  # programming error
        url = self.base + path + (f"?{urlencode(query)}" if query else "")
        all_headers = {"Authorization": self._auth, "User-Agent": f"Belegarchiv/{__version__}",
                       "Accept": "application/json", **(headers or {})}  # fmt: skip
        attempt = 0
        while True:
            try:
                resp = self._send(method, url, body, all_headers, limit)
                if follow_redirect and resp.status in (301, 302, 303, 307, 308):
                    resp = self._follow(url, resp, limit)
            except ssl.SSLCertVerificationError as exc:
                raise BackupError(
                    f"Sichere Verbindung zu {self.host} fehlgeschlagen: Zertifikat ungültig ({exc.verify_message}). "
                    "Es wurde nichts übertragen."
                ) from None
            except ssl.SSLError as exc:
                error, wait = f"TLS-Fehler: {exc.reason or exc}", None
            except (OSError, http.client.HTTPException) as exc:  # incl. URLError, timeouts, dropped connections
                reason = getattr(exc, "reason", None) or exc
                error, wait = f"{type(reason).__name__}: {reason}" if str(reason) else type(reason).__name__, None
            else:
                if resp.status not in RETRY_STATUS:
                    return resp
                code, _ = _api_error(resp.body)
                error = status_message(resp.status, code, what)
                wait = _retry_after(resp.headers.get("retry-after"))
                if resp.status == 429 and wait is None:
                    wait = RATE_LIMITED_WAIT_S
                if attempt >= self.retries:
                    return resp  # the caller raises with the status message
            if attempt >= self.retries:
                raise BackupUnreachableError(f"kDrive nicht erreichbar ({self.host}; keine Internetverbindung?): {error}")
            self.sleep(wait if wait is not None else self.backoff_s * (2**attempt))
            attempt += 1

    def _follow(self, url: str, resp: Response, limit: int) -> Response:
        """Follow a download redirect; the token goes only to the API host itself."""
        for _ in range(3):
            location = resp.headers.get("location")
            if not location:
                return resp
            target = urljoin(url, location)
            parts = urlsplit(target)
            host = (parts.hostname or "").lower()
            if parts.scheme != "https" and not (parts.scheme == "http" and host in LOCAL_HOSTS):
                raise BackupError("Unsichere Umleitung beim Herunterladen (nicht https) – abgebrochen.")
            same_origin = f"{parts.scheme}://{parts.netloc}" == self.base
            headers = {"User-Agent": f"Belegarchiv/{__version__}"}
            if same_origin:
                headers["Authorization"] = self._auth
            resp = self._send("GET", target, None, headers, limit)
            url = target
            if resp.status not in (301, 302, 303, 307, 308):
                return resp
        raise BackupError("Zu viele Umleitungen beim Herunterladen.")

    def _raise_for(self, resp: Response, what: str) -> None:
        code, _description = _api_error(resp.body)
        message = status_message(resp.status, code, what)
        if resp.status == 401:
            raise BackupAuthError(message, status=401, code=code)
        if resp.status in RETRY_STATUS:
            raise BackupUnreachableError(message, status=resp.status, code=code)
        raise BackupError(message, status=resp.status, code=code)

    def _json(self, resp: Response, what: str) -> Any:
        try:
            payload = json.loads(resp.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise BackupError(f"Antwort des kDrive-Servers nicht lesbar [{what}].", status=resp.status) from None
        if not isinstance(payload, dict) or payload.get("result") != "success":
            raise BackupError(f"Unerwartete Antwort des kDrive-Servers [{what}].", status=resp.status)
        return payload

    # ------------------------------------------------------------- methods

    def get_item(self, file_id: int, *, with_etag: bool = False, what: str = "") -> RemoteItem | None:
        """Metadata of one file/folder, None if it does not exist."""
        what = what or f"Metadaten {file_id}"
        resp = self._request("GET", f"/3/drive/{self.drive_id}/files/{int(file_id)}", what=what,
                             query={"with": "etag"} if with_etag else None)  # fmt: skip
        if resp.status == 404:
            return None
        if resp.status != 200:
            self._raise_for(resp, what)
        return RemoteItem.from_api(self._json(resp, what)["data"])

    def list_children(self, dir_id: int, *, what: str = "") -> list[RemoteItem]:
        """All children of a folder (every page). HTTP 404 raises ``BackupError`` with ``status=404``."""
        what = what or f"Ordner {dir_id} auflisten"
        items: list[RemoteItem] = []
        cursor: str | None = None
        for _page in range(10_000):  # far more than any archive folder needs; guards against a loop
            query: dict[str, Any] = {"limit": LIST_LIMIT}
            if cursor:
                query["cursor"] = cursor
            resp = self._request("GET", f"/3/drive/{self.drive_id}/files/{int(dir_id)}/files", what=what, query=query)
            if resp.status != 200:
                self._raise_for(resp, what)
            payload = self._json(resp, what)
            for raw in payload.get("data") or []:
                if isinstance(raw, dict) and raw.get("status") not in ("trashed", "trash_inherited"):
                    items.append(RemoteItem.from_api(raw))
            cursor = payload.get("cursor")
            if not payload.get("has_more") or not cursor:
                return items
        raise BackupError(f"Ordnerliste endet nicht [{what}].")

    def create_dir(self, parent_id: int, name: str, *, what: str = "") -> RemoteItem:
        """Create one folder; raises ``BackupError`` (e.g. 400 permission_denied, 409 exists)."""
        what = what or f"Ordner {name} anlegen"
        body = json.dumps({"name": name}, ensure_ascii=False).encode("utf-8")
        resp = self._request("POST", f"/3/drive/{self.drive_id}/files/{int(parent_id)}/directory", what=what,
                             body=body, headers={"Content-Type": "application/json"})  # fmt: skip
        if resp.status not in (200, 201):
            self._raise_for(resp, what)
        return RemoteItem.from_api(self._json(resp, what)["data"])

    def upload(self, dir_id: int, name: str, data: bytes, *, new_version: bool = False, if_match: str | None = None,
               what: str = "") -> RemoteItem:  # fmt: skip
        """Upload ``data`` as ``name`` into a folder.

        ``new_version`` False: ``conflict=error`` - the server refuses an
        existing name (HTTP 409 ``file_already_exists_error``), so nothing is
        ever overwritten. True: ``conflict=version`` - the existing file gets
        this content as a new version (kDrive keeps the old one); with
        ``if_match`` (ETag) only if it is still the version we checked
        (else HTTP 412).
        """
        what = what or f"{name} hochladen"
        if len(data) > MAX_DIRECT_UPLOAD:
            raise BackupError(
                f"Datei zu gross für das Hochladen über die kDrive-API ({len(data):,} Bytes; höchstens "
                f"{MAX_DIRECT_UPLOAD:,} Bytes je Datei) [{what}].".replace(",", "'")
            )
        query = {"directory_id": int(dir_id), "file_name": name, "total_size": len(data),
                 "conflict": "version" if new_version else "error"}  # fmt: skip
        headers = {"Content-Type": "application/octet-stream"}
        if new_version and if_match and _ETAG.fullmatch(if_match):
            headers["If-Match"] = if_match
        resp = self._request("POST", f"/3/drive/{self.drive_id}/upload", what=what, query=query, body=data,
                             headers=headers)  # fmt: skip
        if resp.status not in (200, 201):
            self._raise_for(resp, what)
        return RemoteItem.from_api(self._json(resp, what)["data"])

    def download(self, file_id: int, *, limit: int = MAX_DOWNLOAD_BYTES, what: str = "") -> bytes:
        """The content of one file."""
        what = what or f"Datei {file_id} herunterladen"
        resp = self._request("GET", f"/2/drive/{self.drive_id}/files/{int(file_id)}/download", what=what,
                             limit=limit, follow_redirect=True)  # fmt: skip
        if resp.status != 200:
            self._raise_for(resp, what)
        return resp.body


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return min(MAX_RETRY_AFTER_S, max(0.0, float(value)))
    except ValueError:
        return None  # HTTP-date form: use the normal backoff


# --------------------------------------------------------------- path layer


def split_folder(folder: str) -> list[str]:
    """Segments of a normalised target folder path (``backup.normalize_folder`` validated it)."""
    return [nfc(s) for s in folder.split("/") if s]


@dataclass
class OpenInfo:
    """What ``KDriveFolder.open`` found (for the connection test)."""

    space_name: str
    created: list[str] = field(default_factory=list)  # folder segments created now (relative paths)


class KDriveFolder:
    """Path-based access below the backup target folder - the transport ``backup.py`` uses.

    Paths are relative to the target folder, POSIX style (``archiv/2026/12/
    2026-12-001/manifest.json``; ``""`` = the target folder itself). Offers
    only: list a folder, create folders, create a file (never overwrites),
    store a new version of an existing file, read a file, read an ETag.
    """

    def __init__(self, client: KDriveClient, space: str, folder: str) -> None:
        if space not in SPACE_VISIBILITY:
            raise ValidationError(f"Unbekannter Bereich: {space!r}.")
        self.client = client
        self.space = space
        self.folder = folder
        self.segments = split_folder(folder)
        self.info: OpenInfo | None = None
        # True for read-only uses (backup-vergleich): nothing is created or uploaded.
        self.read_only = False
        self._dir_ids: dict[str, int] = {}  # rel dir -> id ("" = target folder)
        self._listings: dict[str, dict[str, RemoteItem]] = {}  # rel dir -> children by name
        self._files: dict[str, RemoteItem] = {}  # rel file -> item (from listings and uploads)

    @property
    def requests(self) -> int:
        return self.client.requests

    def close(self) -> None:
        self.client.close()

    # ---------------------------------------------------------- resolving

    def _reset(self) -> None:
        self.info = None
        self._dir_ids.clear()
        self._listings.clear()
        self._files.clear()

    def open(self) -> OpenInfo:
        """Find the space (by visibility, names are localised) and the target folder (create missing parts)."""
        if self.info is not None:
            return self.info
        try:
            spaces = self.client.list_children(ROOT_ID, what="kDrive öffnen")
        except BackupError as exc:
            if exc.status == 404:
                raise BackupError(
                    f"kDrive-ID nicht gefunden (HTTP 404): {self.client.drive_id}. Bitte die Zahl nach /drive/ in "
                    "der Adresse von kDrive im Browser prüfen.", status=404, code=exc.code,
                ) from None  # fmt: skip
            raise
        wanted = SPACE_VISIBILITY[self.space]
        space = next((s for s in spaces if s.is_dir and s.visibility == wanted), None)
        if space is None:
            raise BackupError(
                f"Der Bereich «{SPACE_LABELS[self.space]}» wurde auf diesem kDrive nicht gefunden "
                f"(vorhanden: {', '.join(s.name for s in spaces) or 'nichts'})."
            )
        info = OpenInfo(space.name)
        parent_id = space.id
        for number, segment in enumerate(self.segments):
            children = {item.name: item for item in self.client.list_children(parent_id, what=f"Ordner {space.name} auflisten")}
            item = children.get(segment)
            if item is None:
                if self.read_only:
                    raise BackupError(f"Der Zielordner {self.folder} ist auf dem kDrive nicht vorhanden.", status=404)
                item = self._create_dir(parent_id, segment, f"{space.name}/{'/'.join(self.segments[: number + 1])}")
                info.created.append("/".join(self.segments[: number + 1]))
            elif not item.is_dir:
                raise BackupError(f"«{'/'.join(self.segments[: number + 1])}» ist auf dem kDrive eine Datei, kein Ordner.")
            parent_id = item.id
        self._dir_ids[""] = parent_id
        if info.created:
            self._listings[""] = {}  # just created: known to be empty
        self.info = info
        return info

    def _create_dir(self, parent_id: int, name: str, label: str) -> RemoteItem:
        try:
            return self.client.create_dir(parent_id, name, what=f"Ordner {label} anlegen")
        except BackupError as exc:
            if exc.status not in (400, 409) or "exist" not in (exc.code or ""):
                raise
        # Created meanwhile (e.g. a retried request whose first answer was lost): use it.
        for item in self.client.list_children(parent_id, what=f"Ordner {label} suchen"):
            if item.name == name and item.is_dir:
                return item
        raise BackupError(f"Ordner {label} konnte nicht angelegt werden.")

    def _children(self, rel_dir: str) -> dict[str, RemoteItem]:
        if rel_dir not in self._listings:
            items = self.client.list_children(self._dir_ids[rel_dir], what=f"Ordner {rel_dir or self.folder} auflisten")
            self._listings[rel_dir] = {item.name: item for item in items}
            for item in items:
                if not item.is_dir:
                    self._files[_join(rel_dir, item.name)] = item
        return self._listings[rel_dir]

    def _resolve(self, rel_dir: str, *, create: bool) -> int | None:
        """Id of a folder below the target folder (created if ``create``), None if missing."""
        self.open()
        segments = [nfc(s) for s in rel_dir.split("/") if s]
        for number in range(len(segments)):
            path = "/".join(segments[: number + 1])
            if path in self._dir_ids:
                continue
            parent = "/".join(segments[:number])
            item = self._children(parent).get(segments[number])
            if item is None:
                if not create:
                    return None
                self._writable()
                item = self._create_dir(self._dir_ids[parent], segments[number], f"{self.folder}/{path}")
                self._listings[parent][item.name] = item
                self._listings[path] = {}  # new folder: empty
            elif not item.is_dir:
                raise BackupError(f"{path} ist auf dem kDrive eine Datei, kein Ordner.")
            self._dir_ids[path] = item.id
        return self._dir_ids["/".join(segments)]

    def _writable(self) -> None:
        if self.read_only:
            raise AssertionError("KDriveFolder ist schreibgeschützt (Vergleich)")  # programming error

    def _retrying_stale(self, action: Callable[[], Any]) -> Any:
        """Run ``action``; if a cached folder id vanished meanwhile (HTTP 404), resolve again once."""
        try:
            return action()
        except BackupError as exc:
            if exc.status != 404:
                raise
            self._reset()
            return action()

    # -------------------------------------------------------- operations

    def list_dir(self, rel_dir: str, *, refresh: bool = False) -> dict[str, RemoteItem] | None:
        """Children by name, or None if the folder does not exist (yet)."""

        def run() -> dict[str, RemoteItem] | None:
            folder_id = self._resolve(rel_dir, create=False)
            if folder_id is None:
                return None
            key = "/".join(nfc(s) for s in rel_dir.split("/") if s)
            if refresh:
                self._listings.pop(key, None)
            return dict(self._children(key))

        return self._retrying_stale(run)

    def ensure_dir(self, rel_dir: str) -> None:
        self._retrying_stale(lambda: self._resolve(rel_dir, create=True))

    def stat(self, rel: str) -> RemoteItem | None:
        """The current remote entry of ``rel`` (listing of its parent fetched again)."""
        parent, _, name = rel.rpartition("/")
        listing = self.list_dir(parent, refresh=True)
        return None if listing is None else listing.get(nfc(name))

    def _after_upload(self, rel: str, item: RemoteItem) -> None:
        parent, _, _name = rel.rpartition("/")
        self._files[rel] = item
        if parent in self._listings:
            self._listings[parent][item.name] = item

    def create(self, rel: str, data: bytes) -> None:
        """Upload a new file; HTTP 409 (``BackupError.status``) if the name exists - never overwrites."""
        self._writable()
        parent, _, name = rel.rpartition("/")

        def run() -> RemoteItem:
            folder_id = self._resolve(parent, create=True)
            assert folder_id is not None
            return self.client.upload(folder_id, name, data, new_version=False, what=f"{rel} hochladen")

        self._after_upload(rel, self._retrying_stale(run))

    def replace(self, rel: str, data: bytes, *, etag: str | None) -> None:
        """New version of an existing file (only for the cases backup.py allows; kDrive keeps the old one)."""
        self._writable()
        parent, _, name = rel.rpartition("/")
        folder_id = self._resolve(parent, create=False)
        if folder_id is None:
            raise BackupError(f"{rel}: Ordner auf dem kDrive verschwunden.", status=404)
        item = self.client.upload(folder_id, name, data, new_version=True, if_match=etag,
                                  what=f"{rel} als neue Version hochladen")  # fmt: skip
        self._after_upload(rel, item)

    def _item(self, rel: str) -> RemoteItem:
        item = self._files.get(rel)
        if item is None:
            item = self.stat(rel)
            if item is None or item.is_dir:
                raise BackupError(f"{rel} ist auf dem kDrive nicht vorhanden.", status=404)
        return item

    def etag(self, rel: str) -> str | None:
        """ETag of the current version (for ``If-Match``); None if the server gives none."""
        try:
            item = self.client.get_item(self._item(rel).id, with_etag=True, what=f"{rel} Metadaten")
        except BackupError as exc:
            if exc.status == 400:
                return None  # "with=etag" not accepted: replace without the extra check
            raise
        return item.etag if item is not None and item.etag and _ETAG.fullmatch(item.etag) else None

    def read(self, rel: str, *, limit: int = MAX_DOWNLOAD_BYTES) -> bytes:
        return self.client.download(self._item(rel).id, limit=limit, what=f"{rel} herunterladen")


def _join(parent: str, name: str) -> str:
    return f"{parent}/{name}" if parent else name
