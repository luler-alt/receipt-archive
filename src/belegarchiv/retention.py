"""Retention period of a Beleg (Art. 958f OR, GeBüV Art. 6/9).

Art. 958f Abs. 1 OR: business records and Buchungsbelege are kept for ten
years; the period starts **at the end of the business year** ("mit dem
Ablauf des Geschäftsjahres"). A Beleg dated 28.11.2026 in a company whose
business year is the calendar year must therefore be kept at least until
31.12.2036.

The end of the business year is configurable in ``config.json``
(``settings.retention.business_year_end`` as ``"MM-DD"``, default
``"12-31"``; e.g. ``"06-30"`` for a business year July-June). The business
year containing a date ends on the first business-year end on or after that
date. The retention end is that day plus ``years`` (default 10) years.

This module only *informs* (detail view, CLI ``show``, Prüfpaket CSV,
Prüfbericht). There is deliberately **no delete function**: deleting a Beleg
after the period would be a future, separately designed, logged and
deliberate feature - never an automatic one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from . import config
from .errors import ValidationError

_MMDD_RE = re.compile(r"^(\d{1,2})-(\d{1,2})$")
_DDMM_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.?$")


@dataclass(frozen=True)
class RetentionSettings:
    """End of the business year (month, day) and the number of years."""

    month: int = 12
    day: int = 31
    years: int = 10

    @property
    def label(self) -> str:
        return f"{self.day:02d}.{self.month:02d}."

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> RetentionSettings:
        month, day = parse_year_end(str(raw.get("business_year_end", "12-31")))
        years = int(raw.get("years", 10))
        if not 1 <= years <= 100:
            raise ValidationError(f"Aufbewahrungsdauer {years} Jahre in config.json ist ungültig.")
        return cls(month, day, years)

    @classmethod
    def from_archive(cls, archive: Any) -> RetentionSettings:
        return cls.from_dict(config.section(archive.settings(), "retention"))


def parse_year_end(text: str) -> tuple[int, int]:
    """``"12-31"`` (MM-DD) or ``"31.12."`` (TT.MM.) -> (month, day). 29 February is refused."""
    text = text.strip()
    match = _MMDD_RE.match(text)
    if match:
        month, day = int(match.group(1)), int(match.group(2))
    else:
        match = _DDMM_RE.match(text)
        if not match:
            raise ValidationError(f"Ende des Geschäftsjahres '{text}' in config.json ist ungültig (Format MM-TT, z.B. 12-31).")
        day, month = int(match.group(1)), int(match.group(2))
    try:
        date(2025, month, day)  # 2025 is no leap year: 29.02. is refused (no end date every year)
    except ValueError:
        raise ValidationError(f"Ende des Geschäftsjahres '{text}' in config.json ist kein gültiges Datum.") from None
    return month, day


def business_year_end(day: date, settings: RetentionSettings) -> date:
    """Last day of the business year that contains ``day``."""
    candidate = date(day.year, settings.month, settings.day)
    return candidate if candidate >= day else date(day.year + 1, settings.month, settings.day)


def retention_until(belegdatum: str | date, settings: RetentionSettings | None = None) -> date:
    """Last day of the retention period: end of the business year of the Belegdatum + ``years`` years."""
    settings = settings or RetentionSettings()
    day = date.fromisoformat(belegdatum) if isinstance(belegdatum, str) else belegdatum
    end = business_year_end(day, settings)
    return date(end.year + settings.years, end.month, end.day)


def retention_text(belegdatum: str | None, settings: RetentionSettings | None = None) -> str:
    """German line, e.g. ``Aufbewahrungspflicht bis 31.12.2036``."""
    if not belegdatum:
        return "Aufbewahrungspflicht: Belegdatum fehlt"
    until = retention_until(belegdatum, settings)
    return f"Aufbewahrungspflicht bis {until:%d.%m.%Y}"
