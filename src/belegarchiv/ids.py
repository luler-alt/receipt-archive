"""Beleg IDs of the form ``YYYY-MM-NNN`` and their allocation rules.

* Year/month = archiving time in Europe/Zurich (the business's local calendar).
* The counter restarts every month and has at least 3 digits; it simply grows to
  4+ digits if a month ever exceeds 999 Belege.
* The next number is derived from the authoritative audit log, never from the
  SQLite index (which is only a cache). Every number that was ever handed out
  appears in the log either as ``beleg_archived`` or ``ingest_failed``, so the
  sequence is gapless or every gap is explained (GeBüV Art. 3/8: completeness
  and traceability of the records).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .errors import ValidationError

ID_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])-(\d{3,})$")

# Events whose data["id"] consumes a number (see module docstring).
ALLOCATING_EVENTS = frozenset({"beleg_archived", "ingest_failed"})


def format_id(year: int, month: int, number: int) -> str:
    """``format_id(2026, 12, 1) == "2026-12-001"``."""
    if number < 1:
        raise ValueError("Beleg number must be >= 1")
    return f"{year:04d}-{month:02d}-{number:03d}"


def parse_id(beleg_id: str) -> tuple[int, int, int]:
    """Split an ID into (year, month, number); rejects non-canonical spellings."""
    match = ID_RE.match(beleg_id or "")
    if not match:
        raise ValidationError(f"Ungültige Beleg-Nummer '{beleg_id}' (erwartet JJJJ-MM-NNN, z.B. 2026-12-001).")
    year, month, number = int(match[1]), int(match[2]), int(match[3])
    # '2026-12-0001' must not be an alias of '2026-12-001'.
    if number < 1 or format_id(year, month, number) != beleg_id:
        raise ValidationError(f"Ungültige Beleg-Nummer '{beleg_id}' (erwartet JJJJ-MM-NNN, z.B. 2026-12-001).")
    return year, month, number


def sort_key(beleg_id: str) -> tuple[int, int, int]:
    """Numeric sort key (plain string sorting breaks once numbers reach 4 digits)."""
    return parse_id(beleg_id)


def allocated_ids(entries: Iterable[dict[str, Any]]) -> set[str]:
    """All IDs the log says were ever handed out."""
    return {e["data"]["id"] for e in entries if e["event"] in ALLOCATING_EVENTS and e["data"].get("id")}


def next_id(used: Iterable[str], year: int, month: int) -> str:
    """Smallest number above the highest used one in that month (1 if none)."""
    highest = 0
    for beleg_id in used:
        y, m, n = parse_id(beleg_id)
        if (y, m) == (year, month):
            highest = max(highest, n)
    return format_id(year, month, highest + 1)


def beleg_dir(archive_dir: Path, beleg_id: str) -> Path:
    """Directory of a Beleg: ``archiv/YYYY/MM/<ID>``."""
    year, month, _ = parse_id(beleg_id)
    return archive_dir / f"{year:04d}" / f"{month:02d}" / beleg_id
