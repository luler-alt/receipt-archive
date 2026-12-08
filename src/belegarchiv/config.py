"""Archive location and per-archive settings.

Resolves where the archive lives (explicit parameter > environment variable
``BELEGARCHIV_ROOT`` > folder saved by the desktop application in
``%APPDATA%\\Belegarchiv\\settings.json`` > built-in default) and reads/writes
``config.json`` in the archive root. ``config.json`` holds mutable settings
(TSA URLs, OpenTimestamps calendars, ...); it is deliberately NOT part of the immutable, hash-protected
data, so editing it never affects GeBüV integrity evidence. Trust anchors for
the default TSAs are pinned in code (``tsa_roots.py``), not in this file, so an
edited config cannot make a forged timestamp look valid.

``DEFAULT_SETTINGS`` is written into a new archive's ``config.json`` and is
also the fallback for every key missing from an existing one (archives created
by v0.1.0 have an empty ``settings`` object).
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

from .fsutil import atomic_replace

# Built-in default, only a proposal for a PC on which no archive was chosen
# yet: the folder "Belegarchiv" in the user's Documents (exists on every
# Windows PC, writable without admin rights, no fixed user or company name in
# the code). The archive chosen at the first start is saved in the per-user
# settings file and takes precedence (``saved_archive_root``), so an existing
# installation keeps its folder. Tests must never resolve to this path
# (enforced by a guard in the dev test suite).
DEFAULT_ARCHIVE_ROOT = Path.home() / "Documents" / "Belegarchiv"
ENV_ROOT = "BELEGARCHIV_ROOT"
# Per-user settings of the desktop application (``gui/settings.py``):
# ``%APPDATA%\Belegarchiv\settings.json`` with the chosen archive folder.
USER_SETTINGS_DIRNAME = "Belegarchiv"
USER_SETTINGS_FILENAME = "settings.json"
# Set to "1" to forbid all network access (TSA, OpenTimestamps). Belege stay
# "pending" and are stamped later by 'stamp-pending'.
ENV_OFFLINE = "BELEGARCHIV_OFFLINE"

CONFIG_FILENAME = "config.json"
CONFIG_SCHEMA = "belegarchiv.config/1"

# Defaults for Phase 2/3 (see docs/Architektur.md §10-12 and §15 for the reasoning).
DEFAULT_SETTINGS: dict[str, Any] = {
    "timestamps": {
        # "complete" = tokens from at least this many different TSAs.
        "required_tokens": 2,
        # Network timeout per request (seconds). Short: an offline or slow TSA
        # must never hold up archiving for long.
        "timeout_s": 10,
        # |genTime - local clock| above this is logged as clock_skew_detected
        # (exposes a wrong PC clock); above the reject limit the token is refused.
        "clock_skew_warn_s": 300,
        "clock_skew_reject_s": 86400,
        # 1.1: the time of storage counts as proven only when a TSA genTime
        # (token of the Beleg, log seal or re-seal) follows the PC-clock time
        # within this many days. Longer gaps are Warnungen in the full check
        # ("Archivierungszeit nicht nachgewiesen", log stretches without a
        # timely witness): they are normal after a long offline capture, but
        # also what a later rebuild of the archive with a backdated PC clock
        # looks like (docs/Verfahrensdokumentation.md §6.6). 1.1.1: this file
        # is not evidence and its changes are not logged, so the value only
        # takes effect within 1-30 days (timestamps.effective_grace_days) and
        # any value other than 7 is itself a Warnung in the full check.
        "proof_grace_days": 7,
        # Tried in this order; "fallback" TSAs are only used while fewer than
        # required_tokens tokens exist. min_interval_s is the minimum spacing
        # between two requests to the same TSA (Sectigo asks for >= 15 s).
        "tsas": [
            {"key": "digicert", "url": "http://timestamp.digicert.com", "role": "primary", "min_interval_s": 0},
            {"key": "sectigo", "url": "https://timestamp.sectigo.com", "role": "primary", "min_interval_s": 15},
            {"key": "freetsa", "url": "https://freetsa.org/tsr", "role": "fallback", "min_interval_s": 0},
        ],
    },
    "ots": {
        "enabled": True,
        "timeout_s": 10,
        # Public OpenTimestamps aggregators (the defaults of the official client).
        "calendars": [
            "https://a.pool.opentimestamps.org",
            "https://b.pool.opentimestamps.org",
            "https://a.pool.eternitywall.com",
            "https://ots.btc.catallaxy.com",
        ],
    },
    "seals": {
        "enabled": True,
        # After a failed seal attempt, seal_if_due waits this long before
        # trying again (avoids log noise while offline).
        "retry_after_failure_s": 3600,
        # 1.1: when the GUI closes (and after a CLI command that wrote to the
        # log) the newest entries are sealed right away instead of at the next
        # start, possibly weeks later: their time of storage is then proven
        # by a TSA genTime within minutes. Best effort with a short timeout
        # per TSA and one token (seals.seal_on_exit).
        "on_exit": True,
        "on_exit_timeout_s": 5,
    },
    # Phase 3: text recognition (docs/Architektur.md §15). The text is derived
    # data for search and form suggestions, never evidence.
    "ocr": {
        "enabled": True,
        # Windows OCR languages in order of preference; the first one that is
        # installed in Windows is used (one language per run).
        "languages": ["de-DE", "fr-FR", "it-IT", "en-US", "en-GB"],
        # Long side in pixels of the OCR passes per image (several resolutions
        # recognise more, see §15.3); capped at the engine's maximum.
        "scales": [1800, 2400, 3000],
        # PDF pages with fewer non-blank characters in their text layer are
        # rendered at pdf_dpi and OCRed (scanned PDFs).
        "pdf_dpi": 300,
        "pdf_min_chars": 20,
        # Pre-ingest results (GUI pre-fill) not used for this long are deleted.
        "cache_max_age_days": 30,
    },
    # Phase 5: off-site backup to Infomaniak kDrive via its REST API
    # (docs/Architektur.md §17). Only non-secret values live here; the API
    # token is stored in the Windows Credential Manager (credentials.py),
    # never in this file.
    "backup": {
        # Empty drive_id = backup not set up (normal; nothing is logged).
        # The kDrive ID is the number after /drive/ in the kDrive web address.
        "drive_id": "",
        # Space holding the target folder: "private" (the user's own space,
        # default) or "team" ("Gemeinsame Dokumente", if the plan has a team space).
        "space": "private",
        # Target folder path inside the space ("/"-separated, created if missing),
        # e.g. "Firma/Belegarchiv-Backup". It receives the mirror of the archive.
        "folder": "Belegarchiv-Backup",
        # Per request; uploads of large scans need more than the TSA timeout.
        "timeout_s": 60,
        # Retries with exponential backoff (1 s, 2 s, 4 s ...) for network errors
        # and HTTP 5xx; HTTP 429 waits as long as the server's Retry-After says.
        "retries": 3,
        # Infomaniak allows 60 API requests per minute; stay below it.
        "requests_per_minute": 55,
        # Upload a new Beleg right after archiving (else only at app start /
        # "Jetzt sichern").
        "after_ingest": True,
    },
    # Phase 6: regular full verification of the archive (GeBüV Art. 10:
    # integrity and readability are checked regularly; docs/Architektur.md §18).
    "verification": {
        # The maintenance (app start, every 4 h) runs a full local check when
        # the last one is older than this many days.
        "local_interval_days": 30,
        # ... and additionally compares with the kDrive copy (downloads every
        # file, slow) when the last remote comparison is older than this.
        "remote_interval_days": 365,
        "enabled": True,
    },
    # Phase 6: yearly re-seal (long-term validity, RFC 4998 idea; §20).
    "reseal": {
        "enabled": True,
        # Re-seal also when a TSA certificate (pinned root, intermediate or
        # signer seen in the tokens) expires within this many days.
        "expiry_window_days": 730,
        # After a failed attempt (no TSA answered) wait this long.
        "retry_after_failure_s": 86400,
    },
    # Phase 6: retention (Art. 958f OR: 10 years from the end of the business
    # year). End of the business year as "MM-DD" (calendar year = "12-31").
    "retention": {
        "business_year_end": "12-31",
        "years": 10,
    },
}


def user_settings_dir() -> Path:
    """``%APPDATA%\\Belegarchiv`` (roaming profile of the current user)."""
    base = os.environ.get("APPDATA", "").strip()
    return (Path(base) if base else Path.home() / "AppData" / "Roaming") / USER_SETTINGS_DIRNAME


def saved_archive_root() -> Path | None:
    """The archive folder saved by the desktop application, or None (no/unreadable settings file).

    Read-only: a damaged file is left alone here (the GUI handles it). This
    makes the command line open the same archive as the GUI without
    ``--root``.
    """
    try:
        raw = json.loads((user_settings_dir() / USER_SETTINGS_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    root = raw.get("archive_root") if isinstance(raw, dict) else None
    return Path(root.strip()) if isinstance(root, str) and root.strip() else None


def resolve_root(explicit: str | os.PathLike[str] | None = None) -> Path:
    """Return the absolute archive root: explicit value, env var, saved GUI setting, then default."""
    if explicit is not None and str(explicit).strip():
        candidate = Path(explicit)
    elif os.environ.get(ENV_ROOT, "").strip():
        candidate = Path(os.environ[ENV_ROOT].strip())
    else:
        candidate = saved_archive_root() or DEFAULT_ARCHIVE_ROOT
    # resolve() normalises '..' and drive letters so path comparisons are reliable.
    return candidate.expanduser().resolve()


def network_disabled() -> bool:
    """True if the environment forbids network access (offline mode)."""
    return os.environ.get(ENV_OFFLINE, "").strip() in ("1", "true", "yes", "ja")


def new_config(archive_uuid: str, created_at_utc: str) -> dict[str, Any]:
    """Initial settings written by ``Archive.init``."""
    return {
        "schema": CONFIG_SCHEMA,
        "archive_uuid": archive_uuid,
        "created_at_utc": created_at_utc,
        "settings": copy.deepcopy(DEFAULT_SETTINGS),
    }


def section(settings: dict[str, Any], name: str) -> dict[str, Any]:
    """One settings section with defaults filled in for missing keys (shallow merge)."""
    merged = copy.deepcopy(DEFAULT_SETTINGS.get(name, {}))
    user = settings.get(name)
    if isinstance(user, dict):
        merged.update(user)
    return merged


def write_config(root: Path, config: dict[str, Any]) -> None:
    """Write ``config.json`` (pretty-printed: it is meant to be human-editable)."""
    text = json.dumps(config, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    # Atomic: a crash never leaves a half-written config (it is also uploaded by the backup).
    atomic_replace(root / CONFIG_FILENAME, text.encode("utf-8"))


def load_config(root: Path) -> dict[str, Any]:
    """Read ``config.json`` from the archive root."""
    with open(root / CONFIG_FILENAME, encoding="utf-8") as fh:
        return json.load(fh)


def update_section(root: Path, name: str, values: dict[str, Any]) -> None:
    """Merge ``values`` into one settings section of ``config.json`` (caller holds the archive lock)."""
    cfg = load_config(root)
    settings = cfg.setdefault("settings", {})
    current = settings.get(name) if isinstance(settings.get(name), dict) else {}
    settings[name] = {**current, **values}
    write_config(root, cfg)
