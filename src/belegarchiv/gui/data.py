"""Data for the main window and the forms (pure functions over library results, no Qt).

* ``StatusMaps``: timestamp, text-recognition and backup state of every Beleg
  and the paper-disposal status, derived from one pass over the log
  (``timestamps.statuses_from_entries``, ``fulltext.states_from_entries``,
  ``backup.BackupLog``) - cached by the main window per log head.
* ``History``: previously used Lieferanten and Kategorien (most frequent
  first) and the last Kategorie per Lieferant, for the editable combo boxes
  and their autocompletion.
* ``date_range``: Jahr/Monat filter -> Belegdatum range for ``Archive.search``.
"""

from __future__ import annotations

import calendar
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from .. import backup, fulltext, timestamps
from ..archive import Archive, paper_scan_confirmations


@dataclass
class StatusMaps:
    """Per-Beleg states from the log (no file checks: fast enough for every refresh)."""

    stamps: dict[str, timestamps.StampStatus] = field(default_factory=dict)
    ocr: dict[str, fulltext.OcrState] = field(default_factory=dict)
    paper_confirmed: set[str] = field(default_factory=set)
    backup: dict[str, backup.BelegBackupState] = field(default_factory=dict)
    backup_configured: bool = False

    @classmethod
    def from_archive(cls, archive: Archive) -> StatusMaps:
        entries = list(archive.log_entries())
        required = timestamps.TimestampSettings.from_archive(archive).required_tokens
        return cls(
            stamps=timestamps.statuses_from_entries(entries, required),
            ocr=fulltext.states_from_entries(entries),
            paper_confirmed=set(paper_scan_confirmations(entries)),
            backup=backup.BackupLog.from_entries(entries).belege,
            backup_configured=backup.BackupSettings.from_archive(archive).configured,
        )

    def disposal(self, beleg_id: str, source: str | None) -> backup.DisposalStatus:
        """Paper-disposal status of a Beleg (``source`` = current source from the index row)."""
        return backup.disposal_from_state(
            beleg_id, source, paper_confirmed=beleg_id in self.paper_confirmed, stamp=self.stamps.get(beleg_id),
            backup=self.backup.get(beleg_id), configured=self.backup_configured,
        )  # fmt: skip


@dataclass
class History:
    """Values the user entered before (current view of all Belege)."""

    lieferanten: list[str] = field(default_factory=list)
    kategorien: list[str] = field(default_factory=list)
    kategorie_by_lieferant: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_rows(cls, rows: list[dict[str, Any]]) -> History:
        suppliers: Counter[str] = Counter()
        categories: Counter[str] = Counter()
        latest: dict[str, str] = {}
        for row in rows:  # rows are in archiving order: later rows overwrite
            if row.get("lieferant"):
                suppliers[row["lieferant"]] += 1
                if row.get("kategorie"):
                    latest[row["lieferant"].casefold()] = row["kategorie"]
            if row.get("kategorie"):
                categories[row["kategorie"]] += 1
        return cls(
            lieferanten=[name for name, _ in suppliers.most_common()],
            kategorien=[name for name, _ in categories.most_common()],
            kategorie_by_lieferant=latest,
        )

    def kategorie_for(self, lieferant: str) -> str | None:
        """Kategorie last used for this Lieferant (case-insensitive)."""
        return self.kategorie_by_lieferant.get((lieferant or "").strip().casefold())


def date_range(year: int | None, month: int | None) -> tuple[str | None, str | None]:
    """ISO Belegdatum range for a Jahr (and optional Monat) filter."""
    if year is None:
        return None, None
    if month is None:
        return f"{year:04d}-01-01", f"{year:04d}-12-31"
    last = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{last:02d}"


def years_of(rows: list[dict[str, Any]]) -> list[int]:
    """Years of the Belegdaten, newest first."""
    years = {int(r["belegdatum"][:4]) for r in rows if r.get("belegdatum")}
    return sorted(years, reverse=True)
