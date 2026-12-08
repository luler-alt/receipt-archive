"""The per-Beleg ``manifest.json``: schema, input validation, writing and reading.

A manifest describes exactly one archived original: identity (ID, hashes, size,
media type), provenance (source, original file name, archiving time, app
version, log head at ingest) and the accounting fields entered by the user.

Manifest and original are immutable once written (GeBüV Art. 3 integrity; the
original document must stay unaltered). Later changes never touch them; they
are recorded as log events (``metadata_corrected``, ``annotation_set``) and
overlaid to form the "current view" (see ``views.py``). The manifest is stored
in canonical JSON so its SHA-256 (recorded in the log, and timestamped in
Phase 2) can always be re-derived from its content.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from . import __version__
from .auditlog import LogHead
from .errors import ValidationError
from .hashing import canonical_json
from .timeutil import format_local, format_utc

SCHEMA = "belegarchiv.manifest/1"
MANIFEST_FILENAME = "manifest.json"

SOURCES = ("digital_original", "scan_papier", "foto_papier")
# Sources whose original is a piece of paper (the file is a reproduction).
PAPER_SOURCES = ("scan_papier", "foto_papier")

FIELD_NAMES = (
    "belegdatum",
    "lieferant",
    "betrag",
    "waehrung",
    "mwst_betrag",
    "mwst_satz",
    "kategorie",
    "notiz",
    "buchungsreferenz",
)
REQUIRED_FIELDS = ("belegdatum", "lieferant", "betrag")
DEFAULT_CURRENCY = "CHF"

# Fields that ``correct_metadata`` may change. The Buchungsreferenz has its own
# event type (annotation_set) because setting it later is normal bookkeeping,
# not a correction of an error. "source" is correctable because a wrongly
# chosen source would otherwise be permanent.
CORRECTABLE_FIELDS = tuple(f for f in FIELD_NAMES if f != "buchungsreferenz") + ("source",)

_LABELS = {
    "belegdatum": "Belegdatum",
    "lieferant": "Lieferant",
    "betrag": "Betrag",
    "waehrung": "Währung",
    "mwst_betrag": "MWST-Betrag",
    "mwst_satz": "MWST-Satz",
    "kategorie": "Kategorie",
    "notiz": "Notiz",
    "buchungsreferenz": "Buchungsreferenz",
    "source": "Quelle",
}

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CH_DATE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_CENT = Decimal("0.01")


def _text(value: Any) -> str | None:
    """Strip strings; empty becomes None (= field not set)."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def parse_date(value: Any) -> str:
    """Accept ``YYYY-MM-DD`` or Swiss ``TT.MM.JJJJ``; return ISO ``YYYY-MM-DD``."""
    text = _text(value) or ""
    try:
        if _ISO_DATE_RE.match(text):
            return date.fromisoformat(text).isoformat()
        if m := _CH_DATE_RE.match(text):
            return date(int(m[3]), int(m[2]), int(m[1])).isoformat()
    except ValueError:
        pass
    raise ValidationError(f"Ungültiges Belegdatum '{value}' (erwartet JJJJ-MM-TT oder TT.MM.JJJJ).")


def _parse_decimal(value: Any, label: str) -> Decimal:
    # Floats are refused outright: binary floating point cannot represent most
    # amounts exactly, and accounting records must be exact.
    if isinstance(value, float):
        raise ValidationError(f"{label}: Gleitkommazahlen sind nicht erlaubt, bitte als Text angeben.")
    text = (_text(value) or "").replace("'", "").replace("’", "")  # Swiss thousands separator
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise ValidationError(f"{label}: '{value}' ist keine gültige Zahl.") from None
    if not number.is_finite():
        raise ValidationError(f"{label}: '{value}' ist keine gültige Zahl.")
    return number


def parse_amount(value: Any, label: str = "Betrag") -> str:
    """Decimal string with exactly 2 decimals, e.g. ``"389.90"``; more decimals are an error."""
    number = _parse_decimal(value, label)
    try:
        rounded = number.quantize(_CENT)
    except InvalidOperation:
        raise ValidationError(f"{label}: '{value}' ist zu gross.") from None
    if rounded != number:
        # Silently rounding would change the recorded amount; the user must decide.
        raise ValidationError(f"{label}: '{value}' hat mehr als 2 Nachkommastellen.")
    if rounded == 0:
        rounded = Decimal("0.00")  # avoid "-0.00"
    return format(rounded, "f")


def parse_rate(value: Any, label: str = "MWST-Satz") -> str:
    """VAT rate in percent as a normalised decimal string, e.g. ``"8.1"``."""
    number = _parse_decimal(value, label)
    if number < 0 or number > 100:
        raise ValidationError(f"{label}: '{value}' muss zwischen 0 und 100 liegen.")
    if number != number.quantize(_CENT):
        raise ValidationError(f"{label}: '{value}' hat mehr als 2 Nachkommastellen.")
    text = format(number.normalize(), "f")
    return "0" if text in ("-0", "0") else text


def parse_currency(value: Any) -> str:
    text = (_text(value) or DEFAULT_CURRENCY).upper()
    if not _CURRENCY_RE.match(text):
        raise ValidationError(f"Ungültige Währung '{value}' (erwartet ISO-Code wie CHF, EUR).")
    return text


def validate_source(value: Any) -> str:
    text = _text(value)
    if text not in SOURCES:
        raise ValidationError(f"Ungültige Quelle '{value}' (erlaubt: {', '.join(SOURCES)}).")
    return text


def validate_field(name: str, value: Any) -> str | None:
    """Validate and normalise a single field (also used for corrections)."""
    if name == "source":
        return validate_source(value)
    if name not in FIELD_NAMES:
        raise ValidationError(f"Unbekanntes Feld '{name}' (erlaubt: {', '.join(FIELD_NAMES)}).")
    if name in REQUIRED_FIELDS and _text(value) is None:
        raise ValidationError(f"{_LABELS[name]} ist ein Pflichtfeld.")
    if name == "belegdatum":
        return parse_date(value)
    if name == "betrag":
        return parse_amount(value, "Betrag")
    if name == "waehrung":
        return parse_currency(value)
    if _text(value) is None:
        return None
    if name == "mwst_betrag":
        return parse_amount(value, "MWST-Betrag")
    if name == "mwst_satz":
        return parse_rate(value)
    return _text(value)


def validate_fields(raw: Mapping[str, Any]) -> dict[str, str | None]:
    """Validate user input and return all fields normalised (missing optional = None)."""
    unknown = set(raw) - set(FIELD_NAMES)
    if unknown:
        raise ValidationError(f"Unbekannte Felder: {', '.join(sorted(unknown))}.")
    return {name: validate_field(name, raw.get(name)) for name in FIELD_NAMES}


def field_label(name: str) -> str:
    """German label of a field for user output."""
    return _LABELS.get(name, name)


def build_manifest(
    *,
    beleg_id: str,
    archived_at: datetime,
    original_filename: str,
    stored_filename: str,
    size_bytes: int,
    media_type: str,
    sha256: str,
    sha512: str,
    source: str,
    fields: Mapping[str, str | None],
    supersedes: str | None,
    log_head: LogHead,
) -> dict[str, Any]:
    """Assemble the manifest dict (schema ``belegarchiv.manifest/1``)."""
    return {
        "schema": SCHEMA,
        "id": beleg_id,
        "archived_at_utc": format_utc(archived_at),
        "archived_at_local": format_local(archived_at),
        "app_version": __version__,
        "original_filename": original_filename,
        "stored_filename": stored_filename,
        "size_bytes": size_bytes,
        "media_type": media_type,
        "sha256": sha256,
        "sha512": sha512,
        "source": source,
        "fields": dict(fields),
        "supersedes": supersedes,
        # Binds the manifest to the log state at ingest time: rewriting log
        # history before this point would contradict the manifest (and, from
        # Phase 2 on, its trusted timestamp).
        "log_head_at_ingest": {"seq": log_head.seq, "entry_hash": log_head.entry_hash},
    }


def write_manifest(path: Path, manifest: Mapping[str, Any]) -> bytes:
    """Write the manifest in canonical JSON with exclusive create + fsync; return the bytes."""
    data = canonical_json(manifest)
    # "xb": never overwrite an existing manifest (immutability).
    with open(path, "xb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    return data


def parse_manifest(data: bytes) -> dict[str, Any]:
    """Parse manifest bytes and check the schema marker."""
    manifest = json.loads(data.decode("utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise ValueError(f"unexpected manifest schema: {manifest.get('schema') if isinstance(manifest, dict) else None}")
    return manifest
