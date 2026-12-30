"""Named source roots for the Browse view, stored as local preferences."""

import json
import os
from pathlib import Path
from threading import Lock
import uuid

from .atomic import atomic_write_text
from .filesystem import filesystem_path

DEFAULT_LIBRARY = "source"
_LOCK = Lock()


def _preferences(root: Path) -> Path:
    return filesystem_path(root / "state" / "browse-libraries.json")


def normalize_library_path(value: str) -> Path:
    path = Path(value).expanduser()
    if "\0" in value or not path.is_absolute():
        raise ValueError("Enter an absolute folder path.")
    return Path(os.path.normpath(path))


def _record(identifier: str, path: Path, name: str = "") -> dict:
    return {
        "id": identifier,
        "name": name or path.name or str(path),
        "path": str(path),
        "is_default": identifier == DEFAULT_LIBRARY,
    }


def _read(root: Path) -> list[dict]:
    try:
        return json.loads(_preferences(root).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []


def list_libraries(root: Path, source: Path) -> list[dict]:
    saved = [item for item in _read(root) if Path(item["path"]) != source]
    return [_record(DEFAULT_LIBRARY, source), *saved]


def add_library(root: Path, source: Path, path: Path) -> dict:
    if path == source:
        return _record(DEFAULT_LIBRARY, source)
    with _LOCK:
        records = _read(root)
        existing = next((item for item in records if Path(item["path"]) == path), None)
        if existing is not None:
            return existing
        item = _record(uuid.uuid4().hex, path)
        atomic_write_text(_preferences(root), json.dumps([*records, item], ensure_ascii=False, indent=2))
        return item


def update_library(root: Path, identifier: str, name: str | None) -> dict:
    """Rename or remove a Browse shortcut. The source and saved documents stay in place."""
    with _LOCK:
        records = _read(root)
        item = next((item for item in records if item["id"] == identifier), None)
        if item is None:
            raise KeyError(identifier)
        if name is None:
            records.remove(item)
        else:
            item["name"] = name
        atomic_write_text(_preferences(root), json.dumps(records, ensure_ascii=False, indent=2))
        return item
