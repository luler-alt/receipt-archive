"""Exception hierarchy of Belegarchiv.

Every exception derived from ``BelegarchivError`` carries a German message that
is meant to be shown to the user unchanged (the CLI prints it and exits with a
non-zero code). Programming errors (wrong types, unknown event names) use the
normal built-in exceptions instead and are not caught by the CLI.
"""

from __future__ import annotations


class BelegarchivError(Exception):
    """Base class; ``str(exc)`` is a German, user-facing message."""


class ValidationError(BelegarchivError):
    """User input (fields, IDs, options) is invalid."""


class UnsupportedFileError(ValidationError):
    """The file type is not accepted or its content does not match its extension."""


class DuplicateError(BelegarchivError):
    """A file with the same SHA-256 is already archived."""

    def __init__(self, existing_id: str) -> None:
        self.existing_id = existing_id
        super().__init__(
            f"Dieser Beleg ist bereits archiviert als {existing_id} "
            "(identischer SHA-256-Hash). Es wurde nichts hinzugefügt."
        )


class NotFoundError(BelegarchivError):
    """A Beleg ID does not exist in the archive."""


class ArchiveStateError(BelegarchivError):
    """The archive root is missing, not initialised, or already initialised."""


class ArchiveLockedError(BelegarchivError):
    """Another process holds the archive write lock."""


class LogCorruptError(BelegarchivError):
    """The audit log cannot be read or its last entry is invalid; writing is refused."""


class IntegrityError(BelegarchivError):
    """Stored data does not match the hashes recorded in the audit log."""


class IngestError(BelegarchivError):
    """Archiving a file failed (details in the message)."""


class TimestampError(BelegarchivError):
    """Obtaining or verifying a trusted timestamp failed (Phase 2)."""


class TsaUnreachableError(TimestampError):
    """Network problem talking to a TSA or OTS calendar (timeout, DNS, HTTP error, offline mode)."""


class TokenInvalidError(TimestampError):
    """A timestamp token/response failed validation (signature, chain, imprint, nonce, ...)."""


class TextExtractionError(BelegarchivError):
    """Text could not be extracted from a file (PDF text layer or OCR, Phase 3)."""


class OcrUnavailableError(TextExtractionError):
    """The Windows OCR engine or a suitable OCR language is not available on this PC."""


class BackupError(BelegarchivError):
    """Off-site backup (kDrive REST API, Phase 5) failed for one file or request."""

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None) -> None:
        super().__init__(message)
        self.status = status  # HTTP status code if the server answered
        self.code = code  # kDrive API error code (e.g. "file_already_exists_error"), if any


class BackupUnreachableError(BackupError):
    """The kDrive API cannot be reached (offline, DNS, timeout, HTTP 429/5xx after all retries)."""


class BackupAuthError(BackupError):
    """The kDrive API refused the API token (HTTP 401) - wrong, revoked or expired."""


class CredentialError(BelegarchivError):
    """Reading or writing the Windows Credential Manager failed."""
