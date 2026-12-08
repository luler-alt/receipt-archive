"""The "current view" of Belege: immutable manifest + later log events.

Because manifests and originals are never modified (GeBüV Art. 3), the values a
user sees today are computed: start from the manifest's fields and apply every
``metadata_corrected`` and ``annotation_set`` event for that ID in log order.
Supersession (a corrected replacement document) is derived from the
``supersedes`` value recorded in ``beleg_archived`` events. The same function
feeds ``Archive.get`` and the SQLite index rebuild, so both always agree.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import ids
from .manifest import FIELD_NAMES, MANIFEST_FILENAME

# (beleg_id, expected manifest sha256) -> parsed manifest
ManifestLoader = Callable[[str, str], dict[str, Any]]

CHANGE_EVENTS = frozenset({"metadata_corrected", "annotation_set"})


@dataclass
class BelegView:
    """A Beleg as it currently stands. ``manifest`` is the untouched stored manifest."""

    id: str
    manifest: dict[str, Any]
    fields: dict[str, str | None]
    source: str
    archived_seq: int
    superseded_by: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)

    def value(self, name: str) -> str | None:
        """Current value of a field (or of ``source``)."""
        return self.source if name == "source" else self.fields.get(name)

    def corrected_fields(self) -> set[str]:
        return {h["field"] for h in self.history}

    def stored_file(self, archive_dir: Path) -> Path:
        return ids.beleg_dir(archive_dir, self.id) / self.manifest["stored_filename"]

    def manifest_file(self, archive_dir: Path) -> Path:
        return ids.beleg_dir(archive_dir, self.id) / MANIFEST_FILENAME

    def to_row(self, root: Path, archive_dir: Path) -> dict[str, Any]:
        """Flat record for the SQLite index (all current-view fields + path + hash).

        ``path`` is relative to the archive root so the index survives moving the archive.
        """
        year, month, number = ids.parse_id(self.id)
        m = self.manifest
        return {
            "id": self.id,
            "year": year,
            "month": month,
            "number": number,
            **{name: self.fields.get(name) for name in FIELD_NAMES},
            "source": self.source,
            "original_filename": m["original_filename"],
            "stored_filename": m["stored_filename"],
            "media_type": m["media_type"],
            "size_bytes": m["size_bytes"],
            "sha256": m["sha256"],
            "path": self.stored_file(archive_dir).relative_to(root).as_posix(),
            "archived_at_utc": m["archived_at_utc"],
            "archived_at_local": m["archived_at_local"],
            "supersedes": m["supersedes"],
            "superseded_by": self.superseded_by,
        }


def apply_change(view: BelegView, entry: dict[str, Any]) -> None:
    """Overlay one metadata_corrected / annotation_set entry onto a view."""
    data = entry["data"]
    name = data["field"]
    if name == "source":
        view.source = data["new"]
    else:
        view.fields[name] = data["new"]
    view.history.append(
        {
            "seq": entry["seq"],
            "ts_utc": entry["ts_utc"],
            "event": entry["event"],
            "field": name,
            "old": data.get("old"),
            "new": data["new"],
            "reason": data.get("reason"),
        }
    )


def build_views(
    entries: Iterable[dict[str, Any]],
    load_manifest: ManifestLoader,
    only_id: str | None = None,
) -> dict[str, BelegView]:
    """Replay the log and return current views (all, or just ``only_id``)."""
    views: dict[str, BelegView] = {}
    for entry in entries:
        event, data = entry["event"], entry["data"]
        if event == "beleg_archived":
            beleg_id = data["id"]
            replaced = data.get("supersedes")
            if replaced and replaced in views:
                views[replaced].superseded_by = beleg_id
            if only_id is None or beleg_id == only_id:
                manifest = load_manifest(beleg_id, data["manifest_sha256"])
                views[beleg_id] = BelegView(
                    id=beleg_id,
                    manifest=manifest,
                    fields=dict(manifest["fields"]),
                    source=manifest["source"],
                    archived_seq=entry["seq"],
                )
        elif event in CHANGE_EVENTS and data["id"] in views:
            apply_change(views[data["id"]], entry)
    return views
