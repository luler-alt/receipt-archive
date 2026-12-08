"""Per-user GUI settings: ``%APPDATA%\\Belegarchiv\\settings.json``.

Holds only user preferences of the desktop application (which archive to
open, window geometry). It is not part of the archive and contains no
evidence; deleting it only brings back the first-start dialog.

Which archive the GUI opens (first match wins):

1. ``--root`` on the command line,
2. the environment variable ``BELEGARCHIV_ROOT`` (used by the tests),
3. ``archive_root`` in this file,
4. otherwise the first-start dialog proposes ``config.DEFAULT_ARCHIVE_ROOT``
   (``%USERPROFILE%\\Documents\\Belegarchiv``).

The command line reads ``archive_root`` from this file, too
(``config.saved_archive_root``), so without ``--root`` it opens the same
archive as the GUI.

The file is written atomically (temp file + ``os.replace``). A damaged file
is renamed to ``settings.json.defekt`` and the defaults are used.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import config

SETTINGS_SCHEMA = "belegarchiv.gui-settings/1"
SETTINGS_FILENAME = config.USER_SETTINGS_FILENAME
APP_DIRNAME = config.USER_SETTINGS_DIRNAME


def settings_dir() -> Path:
    """``%APPDATA%\\Belegarchiv`` (roaming profile of the current user)."""
    return config.user_settings_dir()


def settings_path() -> Path:
    return settings_dir() / SETTINGS_FILENAME


@dataclass
class UserSettings:
    """Preferences of the desktop application."""

    archive_root: str | None = None
    window_geometry: str | None = None  # hex of QMainWindow.saveGeometry()
    extra: dict[str, Any] = field(default_factory=dict)  # unknown keys are kept

    def to_json(self) -> dict[str, Any]:
        return {
            **self.extra,
            "schema": SETTINGS_SCHEMA,
            "archive_root": self.archive_root,
            "window_geometry": self.window_geometry,
        }


def load_settings(path: Path | None = None) -> UserSettings:
    """Read the settings; missing or damaged file -> defaults (damaged file is kept as ``.defekt``)."""
    path = path or settings_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("not an object")
    except FileNotFoundError:
        return UserSettings()
    except (OSError, ValueError):
        try:
            os.replace(path, path.with_name(path.name + ".defekt"))
        except OSError:
            pass
        return UserSettings()
    known = {"schema", "archive_root", "window_geometry"}
    root = raw.get("archive_root")
    geometry = raw.get("window_geometry")
    return UserSettings(
        archive_root=root if isinstance(root, str) and root.strip() else None,
        window_geometry=geometry if isinstance(geometry, str) else None,
        extra={k: v for k, v in raw.items() if k not in known},
    )


def save_settings(settings: UserSettings, path: Path | None = None) -> None:
    """Write the settings atomically (creates ``%APPDATA%\\Belegarchiv`` if needed)."""
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(settings.to_json(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def archive_exists(path: str | os.PathLike[str]) -> bool:
    """True if ``path`` contains a Belegarchiv (``config.json`` and ``log/``)."""
    p = Path(path)
    return (p / config.CONFIG_FILENAME).is_file() and (p / "log").is_dir()


def configured_root(cli_root: str | None, settings: UserSettings) -> tuple[Path | None, str]:
    """The archive root to open and where it came from (``cli``, ``env``, ``settings`` or ``none``)."""
    if cli_root and cli_root.strip():
        return Path(cli_root).expanduser().resolve(), "cli"
    env = os.environ.get(config.ENV_ROOT, "").strip()
    if env:
        return Path(env).expanduser().resolve(), "env"
    if settings.archive_root:
        return Path(settings.archive_root).expanduser().resolve(), "settings"
    return None, "none"


def default_root_proposal() -> Path:
    """Folder proposed in the first-start dialog."""
    env = os.environ.get(config.ENV_ROOT, "").strip()
    return Path(env) if env else config.DEFAULT_ARCHIVE_ROOT
