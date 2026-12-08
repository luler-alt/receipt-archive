"""Time helpers: UTC timestamps for evidence, Europe/Zurich for humans and IDs.

All timestamps stored in the log and in manifests are UTC with millisecond
precision and a trailing ``Z`` (unambiguous, no DST). Beleg IDs and the
human-readable ``archived_at_local`` use Europe/Zurich because the business
operates there. The clock is injectable (a ``Clock`` is any zero-argument
callable returning an aware datetime) so tests can simulate month boundaries.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

# Requires the 'tzdata' package on Windows (no system tz database).
ZURICH = ZoneInfo("Europe/Zurich")

Clock = Callable[[], datetime]


def system_clock() -> datetime:
    """The real clock: current time as an aware UTC datetime."""
    return datetime.now(UTC)


def _require_aware(dt: datetime) -> None:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("naive datetime not allowed; clocks must return aware datetimes")


def _truncate_ms(dt: datetime) -> datetime:
    return dt.replace(microsecond=(dt.microsecond // 1000) * 1000)


def format_utc(dt: datetime) -> str:
    """ISO-8601 UTC with milliseconds, e.g. ``2026-12-06T16:30:00.123Z``."""
    _require_aware(dt)
    utc = _truncate_ms(dt.astimezone(UTC))
    return utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}Z"


def to_zurich(dt: datetime) -> datetime:
    """Convert an aware datetime to Europe/Zurich."""
    _require_aware(dt)
    return dt.astimezone(ZURICH)


def format_local(dt: datetime) -> str:
    """ISO-8601 Europe/Zurich with milliseconds and offset, e.g. ``...T17:30:00.123+01:00``."""
    return _truncate_ms(to_zurich(dt)).isoformat(timespec="milliseconds")
