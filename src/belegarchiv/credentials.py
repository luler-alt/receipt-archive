"""Secret storage for the kDrive API token: the Windows Credential Manager.

The Infomaniak API token (scope ``drive``, created in the Infomaniak
Manager) gives full access to the kDrive. It must never be written to
``config.json``, the audit log, the GUI settings file or any other file of
the archive: ``config.json`` is uploaded to the backup and the log is
evidence that is kept for 10 years. It is therefore stored in the
Windows Credential Manager ("Anmeldeinformationsverwaltung" → "Windows-
Anmeldeinformationen" → "Generische Anmeldeinformationen"), which encrypts
it with the user's logon credentials (DPAPI) and makes it readable only for
this Windows user.

Implementation: ``CredWriteW`` / ``CredReadW`` / ``CredDeleteW`` from
``advapi32.dll`` via ``ctypes`` (standard library, works unchanged in the
PyInstaller build; no ``keyring``/``pywin32`` dependency). Entry layout:

* type ``CRED_TYPE_GENERIC``, persistence ``CRED_PERSIST_LOCAL_MACHINE``
  (kept across logons on this PC, not roamed to other PCs);
* target name ``Belegarchiv:kDrive-API:<kDrive-ID>`` (one entry per drive;
  the drive id is not secret, it also lives in ``config.json``), user name
  field ``API-Token``;
* the token as UTF-16-LE blob (the convention of the Windows UI and of
  ``keyring``'s Windows backend).

Version 0.5.0 stored a WebDAV app password under
``Belegarchiv:kDrive:<user>@<host>``; ``legacy_webdav_target`` names that
entry so the backup set-up can remove it (WebDAV is no longer used).

``MemoryCredentialStore`` is a stand-in for tests (no persistence).
"""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from typing import Protocol

from .errors import CredentialError

TARGET_PREFIX = "Belegarchiv:kDrive-API:"
LEGACY_WEBDAV_PREFIX = "Belegarchiv:kDrive:"
TOKEN_USERNAME = "API-Token"
_CRED_TYPE_GENERIC = 1
_CRED_PERSIST_LOCAL_MACHINE = 2
_ERROR_NOT_FOUND = 1168
_MAX_BLOB = 5 * 512  # CRED_MAX_CREDENTIAL_BLOB_SIZE


def target_name(drive_id: str) -> str:
    """Credential Manager target of the API token for one kDrive."""
    return f"{TARGET_PREFIX}{drive_id}"


def legacy_webdav_target(username: str, host: str) -> str:
    """Target of the WebDAV app password stored by version 0.5.0 (only used to remove it)."""
    return f"{LEGACY_WEBDAV_PREFIX}{username}@{host}"


@dataclass(frozen=True)
class StoredCredential:
    username: str
    password: str


class CredentialStore(Protocol):
    """What the backup needs from a secret store."""

    def read(self, target: str) -> StoredCredential | None: ...

    def write(self, target: str, username: str, password: str) -> None: ...

    def delete(self, target: str) -> bool: ...


class MemoryCredentialStore:
    """In-memory store (tests, and the self-test's fake server)."""

    def __init__(self) -> None:
        self.items: dict[str, StoredCredential] = {}

    def read(self, target: str) -> StoredCredential | None:
        return self.items.get(target)

    def write(self, target: str, username: str, password: str) -> None:
        self.items[target] = StoredCredential(username, password)

    def delete(self, target: str) -> bool:
        return self.items.pop(target, None) is not None


if sys.platform == "win32":
    from ctypes import wintypes

    class _FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    class _CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", _FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    _PCREDENTIALW = ctypes.POINTER(_CREDENTIALW)


class WindowsCredentialStore:
    """The Windows Credential Manager of the current user (``advapi32`` via ctypes)."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise CredentialError("Die Windows-Anmeldeinformationsverwaltung ist nur unter Windows verfügbar.")
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        self._write = advapi.CredWriteW
        self._write.argtypes = [_PCREDENTIALW, wintypes.DWORD]
        self._write.restype = wintypes.BOOL
        self._read = advapi.CredReadW
        self._read.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_PCREDENTIALW)]
        self._read.restype = wintypes.BOOL
        self._delete = advapi.CredDeleteW
        self._delete.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        self._delete.restype = wintypes.BOOL
        self._free = advapi.CredFree
        self._free.argtypes = [ctypes.c_void_p]
        self._free.restype = None

    @staticmethod
    def _error(action: str) -> CredentialError:
        code = ctypes.get_last_error()
        return CredentialError(
            f"Windows-Anmeldeinformationsverwaltung: {action} fehlgeschlagen ({ctypes.FormatError(code).strip()}, Code {code})."
        )

    def write(self, target: str, username: str, password: str) -> None:
        blob = password.encode("utf-16-le")
        if not password:
            raise CredentialError("Das Geheimnis (API-Token) darf nicht leer sein.")
        if len(blob) > _MAX_BLOB:
            raise CredentialError("Das API-Token ist zu lang für die Windows-Anmeldeinformationsverwaltung.")
        buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = _CREDENTIALW()
        cred.Type = _CRED_TYPE_GENERIC
        cred.TargetName = target
        cred.Comment = "Belegarchiv: API-Token für das Backup auf Infomaniak kDrive"
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
        cred.Persist = _CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = username
        try:
            if not self._write(ctypes.byref(cred), 0):
                raise self._error("Speichern")
        finally:
            ctypes.memset(buffer, 0, len(blob))  # do not leave the secret in our buffer

    def read(self, target: str) -> StoredCredential | None:
        pointer = _PCREDENTIALW()
        if not self._read(target, _CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
            if ctypes.get_last_error() == _ERROR_NOT_FOUND:
                return None
            raise self._error("Lesen")
        try:
            cred = pointer.contents
            raw = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize) if cred.CredentialBlobSize else b""
            return StoredCredential(cred.UserName or "", raw.decode("utf-16-le", errors="strict"))
        finally:
            self._free(pointer)

    def delete(self, target: str) -> bool:
        if self._delete(target, _CRED_TYPE_GENERIC, 0):
            return True
        if ctypes.get_last_error() == _ERROR_NOT_FOUND:
            return False
        raise self._error("Löschen")


def default_store() -> CredentialStore:
    """The real secret store of this platform (Windows Credential Manager)."""
    return WindowsCredentialStore()
