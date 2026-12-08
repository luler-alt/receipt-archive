"""SQLite search index ``index.sqlite`` - a disposable cache, never evidence.

The index exists only to make listing and searching fast. It can always be
regenerated from manifests + audit log + the stored text of each Beleg
(``Archive.rebuild_index``; the text files under ``abgeleitet/ocr/`` are read,
nothing is re-recognised), so it is not part of the GeBüV-relevant data and
may be deleted at any time.

Staleness detection: the ``meta`` table stores the log head (seq + hash) the
index reflects. Every write that the archive logs advances it, but only if the
index was current before (``apply``); otherwise the index stays marked stale and
is rebuilt on the next read. A crash between log append and index update can
therefore never leave silently wrong search results.

Tables (schema version 2, Phase 3):

* ``belege`` - one row per Beleg with all current-view fields;
* ``belege_fts`` - FTS5 full-text table over ID, date (ISO and ``TT.MM.JJJJ``),
  Lieferant, Betrag, Kategorie, Notiz, Buchungsreferenz and the recognised
  text. Tokenizer ``unicode61 remove_diacritics 2``: case-insensitive and
  "Zurich" finds "Zürich". The rowid is derived from the ID
  (``fts_rowid``) so a row can be replaced without a lookup.

A different ``schema_version`` makes ``read_head`` return None, which makes
the archive rebuild the index - that is the whole migration mechanism.

User search input is never passed to FTS5 as query syntax: ``build_fts_query``
reduces it to quoted tokens (prefix queries), so quotes, ``*``, ``-``,
``NEAR``, parentheses etc. cannot cause syntax errors or change the meaning.
"""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .auditlog import LogHead

INDEX_FILENAME = "index.sqlite"
SCHEMA_VERSION = "2"

COLUMNS: tuple[tuple[str, str], ...] = (
    ("id", "TEXT PRIMARY KEY"),
    ("year", "INTEGER NOT NULL"),
    ("month", "INTEGER NOT NULL"),
    ("number", "INTEGER NOT NULL"),
    ("belegdatum", "TEXT NOT NULL"),
    ("lieferant", "TEXT NOT NULL"),
    # Amounts stay TEXT (exact decimal strings); never REAL.
    ("betrag", "TEXT NOT NULL"),
    ("waehrung", "TEXT NOT NULL"),
    ("mwst_betrag", "TEXT"),
    ("mwst_satz", "TEXT"),
    ("kategorie", "TEXT"),
    ("notiz", "TEXT"),
    ("buchungsreferenz", "TEXT"),
    ("source", "TEXT NOT NULL"),
    ("original_filename", "TEXT NOT NULL"),
    ("stored_filename", "TEXT NOT NULL"),
    ("media_type", "TEXT NOT NULL"),
    ("size_bytes", "INTEGER NOT NULL"),
    ("sha256", "TEXT NOT NULL UNIQUE"),
    ("path", "TEXT NOT NULL"),
    ("archived_at_utc", "TEXT NOT NULL"),
    ("archived_at_local", "TEXT NOT NULL"),
    ("supersedes", "TEXT"),
    ("superseded_by", "TEXT"),
)
COLUMN_NAMES = tuple(name for name, _ in COLUMNS)

# Full-text columns. ``ocr_text`` comes from the row key of the same name
# (the stored text of the Beleg, "" if none).
FTS_COLUMNS = ("id", "datum", "lieferant", "betrag", "kategorie", "notiz", "buchungsreferenz", "ocr_text")
FTS_TOKENIZER = "unicode61 remove_diacritics 2"

_DDL = [
    "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE belege (" + ", ".join(f"{n} {t}" for n, t in COLUMNS) + ")",
    "CREATE INDEX belege_belegdatum ON belege (belegdatum)",
    "CREATE INDEX belege_lieferant ON belege (lieferant)",
    f"CREATE VIRTUAL TABLE belege_fts USING fts5({', '.join(FTS_COLUMNS)}, tokenize = '{FTS_TOKENIZER}')",
]
_UPSERT = (
    f"INSERT OR REPLACE INTO belege ({', '.join(COLUMN_NAMES)}) "
    f"VALUES ({', '.join('?' for _ in COLUMN_NAMES)})"
)
_FTS_DELETE = "DELETE FROM belege_fts WHERE rowid = ?"
_FTS_INSERT = (
    f"INSERT INTO belege_fts (rowid, {', '.join(FTS_COLUMNS)}) VALUES (?, {', '.join('?' for _ in FTS_COLUMNS)})"
)

# What FTS5's unicode61 tokenizer treats as a token: letters, digits (and
# private-use characters). Everything else separates tokens.
_TOKEN_RE = re.compile(r"[^\W_]+")
SNIPPET_OPEN, SNIPPET_CLOSE = "[", "]"


def fts_rowid(row: dict[str, Any]) -> int:
    """Stable FTS rowid from the ID parts (unique: counter < 10^6 per month)."""
    return (int(row["year"]) * 12 + int(row["month"])) * 1_000_000 + int(row["number"])


_THOUSANDS_RE = re.compile(r"(?<=\d)['’](?=\d{3})")


def _fold(text: str) -> str:
    """Normalisation applied to indexed text and queries alike."""
    # Swiss thousands separators: "1'099.95" and "1099.95" are the same amount.
    text = _THOUSANDS_RE.sub("", text)
    # remove_diacritics does not touch "ß"; Swiss spelling uses "ss" anyway.
    return text.replace("ß", "ss").replace("ẞ", "SS")


def _fts_values(row: dict[str, Any]) -> tuple[Any, ...]:
    iso = row.get("belegdatum") or ""
    # The date is indexed in ISO and Swiss notation, so "28.11.2026" finds it.
    swiss = f"{iso[8:10]}.{iso[5:7]}.{iso[0:4]}" if len(iso) == 10 else ""
    values = {
        "id": row["id"],
        "datum": f"{iso} {swiss}".strip(),
        "lieferant": row.get("lieferant") or "",
        "betrag": f"{row.get('betrag') or ''} {row.get('waehrung') or ''}".strip(),
        "kategorie": row.get("kategorie") or "",
        "notiz": row.get("notiz") or "",
        "buchungsreferenz": row.get("buchungsreferenz") or "",
        "ocr_text": row.get("ocr_text") or "",
    }
    return (fts_rowid(row), *(_fold(str(values[c])) for c in FTS_COLUMNS))


def build_fts_query(text: str) -> str | None:
    """Turn free user input into a safe FTS5 query (None if it contains no searchable token).

    Every whitespace-separated term becomes a quoted phrase of its tokens
    with prefix matching (``389.90`` -> ``"389 90"*``, ``Zür`` -> ``"Zür"*``);
    all terms must match (AND). A term the user put in double quotes is
    matched as an exact phrase without prefix. No user character ever
    reaches the FTS5 parser outside a quoted string, and quoted strings only
    contain token characters, so no input can cause a syntax error.
    """
    parts: list[str] = []
    # Split into "quoted phrases" and bare words.
    for quoted, bare in re.findall(r'"([^"]*)"|(\S+)', _fold(text)):
        tokens = _TOKEN_RE.findall(quoted if quoted else bare)
        if not tokens:
            continue
        phrase = '"' + " ".join(tokens) + '"'
        parts.append(phrase if quoted else phrase + "*")
    return " AND ".join(parts) if parts else None


def _decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value).replace("'", "").replace("’", "").replace(",", "."))
    except InvalidOperation:
        return None


@dataclass(frozen=True)
class SearchFilters:
    """Optional filters of a search (all inclusive; None = no restriction)."""

    date_from: str | None = None  # ISO date
    date_to: str | None = None
    kategorie: str | None = None  # case-insensitive equality
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    waehrung: str | None = None


class SearchIndex:
    """Thin wrapper around ``index.sqlite``. Connections are opened per call and
    closed again, so the file can be replaced atomically on rebuild (Windows)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _connect(self, path: Path | None = None) -> sqlite3.Connection:
        conn = sqlite3.connect(path or self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def read_head(self) -> LogHead | None:
        """Log head the index reflects; None if missing, unreadable or old schema."""
        if not self.path.is_file():
            return None
        try:
            with closing(self._connect()) as conn:
                meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        except sqlite3.Error:
            return None
        if meta.get("schema_version") != SCHEMA_VERSION or "log_seq" not in meta:
            return None
        return LogHead(int(meta["log_seq"]), meta["log_hash"])

    @staticmethod
    def _write_rows(conn: sqlite3.Connection, rows: Iterable[dict[str, Any]]) -> None:
        for row in rows:
            conn.execute(_UPSERT, [row[c] for c in COLUMN_NAMES])
            values = _fts_values(row)
            conn.execute(_FTS_DELETE, (values[0],))
            conn.execute(_FTS_INSERT, values)

    def rebuild(self, rows: Iterable[dict[str, Any]], head: LogHead) -> None:
        """Write a fresh index to a temp file and atomically swap it in."""
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.unlink(missing_ok=True)
        with closing(self._connect(tmp)) as conn:
            with conn:
                for ddl in _DDL:
                    conn.execute(ddl)
                self._write_rows(conn, rows)
                conn.executemany(
                    "INSERT INTO meta (key, value) VALUES (?, ?)",
                    [
                        ("schema_version", SCHEMA_VERSION),
                        ("log_seq", str(head.seq)),
                        ("log_hash", head.entry_hash),
                    ],
                )
        os.replace(tmp, self.path)

    def apply(self, prev_seq: int, head: LogHead, rows: Iterable[dict[str, Any]] = ()) -> bool:
        """Upsert rows and advance the head, but only if the index was at ``prev_seq``.

        Returns False (index left stale) if the index is missing, behind or of
        an older schema.
        """
        if self.read_head() is None:
            return False
        with closing(self._connect()) as conn:
            with conn:
                current = conn.execute("SELECT value FROM meta WHERE key = 'log_seq'").fetchone()
                if current is None or int(current[0]) != prev_seq:
                    return False
                self._write_rows(conn, rows)
                conn.execute("UPDATE meta SET value = ? WHERE key = 'log_seq'", (str(head.seq),))
                conn.execute("UPDATE meta SET value = ? WHERE key = 'log_hash'", (head.entry_hash,))
        return True

    def all_rows(self) -> list[dict[str, Any]]:
        """All Belege ordered by year, month, number."""
        with closing(self._connect()) as conn:
            cursor = conn.execute("SELECT * FROM belege ORDER BY year, month, number")
            return [dict(row) for row in cursor.fetchall()]

    def search(self, query: str | None, filters: SearchFilters | None = None, limit: int | None = None) -> list[dict[str, Any]]:
        """Full-text search plus filters; rows of ``belege`` with ``snippet`` and ``rank``.

        Without searchable tokens in ``query`` only the filters apply
        (ordered by ID). With a query, hits are ordered by relevance (bm25).
        """
        filters = filters or SearchFilters()
        match = build_fts_query(query or "")
        where: list[str] = []
        params: list[Any] = []
        if filters.date_from:
            where.append("b.belegdatum >= ?")
            params.append(filters.date_from)
        if filters.date_to:
            where.append("b.belegdatum <= ?")
            params.append(filters.date_to)
        if filters.kategorie:
            where.append("lower(b.kategorie) = lower(?)")
            params.append(filters.kategorie.strip())
        if filters.waehrung:
            where.append("upper(b.waehrung) = upper(?)")
            params.append(filters.waehrung.strip())
        if match is not None:
            sql = (
                "SELECT b.*, snippet(belege_fts, -1, ?, ?, '…', 12) AS snippet, bm25(belege_fts) AS rank "
                "FROM belege_fts JOIN belege b ON b.id = belege_fts.id WHERE belege_fts MATCH ?"
                + "".join(f" AND {w}" for w in where)
                + " ORDER BY rank, b.year, b.month, b.number"
            )
            params = [SNIPPET_OPEN, SNIPPET_CLOSE, match, *params]
        else:
            sql = (
                "SELECT b.*, NULL AS snippet, NULL AS rank FROM belege b"
                + (" WHERE " + " AND ".join(where) if where else "")
                + " ORDER BY b.year, b.month, b.number"
            )
        with closing(self._connect()) as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        # Amount filters in Python with Decimal: amounts are exact strings and
        # must never be compared as floats.
        if filters.amount_min is not None or filters.amount_max is not None:
            kept = []
            for row in rows:
                amount = _decimal(row["betrag"])
                if amount is None:
                    continue
                if filters.amount_min is not None and amount < filters.amount_min:
                    continue
                if filters.amount_max is not None and amount > filters.amount_max:
                    continue
                kept.append(row)
            rows = kept
        for row in rows:
            if row.get("snippet"):
                row["snippet"] = " ".join(row["snippet"].split())  # OCR line breaks -> spaces
        return rows[:limit] if limit else rows
