"""Local library registry. Only the selected library's document folder is used."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
from contextlib import closing
from threading import RLock
import uuid

from osii.configuration import config_directory
from osii.domain.file_visibility import EXCLUDED_MESSAGE, excluded_source
from osii.domain.storage.atomic import atomic_write_text
from osii.domain.storage.browse_libraries import normalize_library_path
from osii.domain.storage.filesystem import filesystem_path, resolve_path

DEFAULT_ID = "default"
LOCK = RLock()


def registry_path(base: Path) -> Path:
    return base / "state" / "libraries.json"


def read_registry(base: Path) -> dict:
    # The desktop supervisor holds the lock on this specific profile. Never
    # follow a source checkout's nested library selection outside that lock.
    if os.getenv("OSII_STANDALONE") == "1":
        name = os.getenv("OSII_DESKTOP_LIBRARY_NAME") or "My library"
        return {"active": DEFAULT_ID, "items": {DEFAULT_ID: {"name": name}}}
    try:
        saved = json.loads(registry_path(base).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"active": DEFAULT_ID, "items": {DEFAULT_ID: {"name": "My library"}}}
    if saved["active"] not in saved["items"] or DEFAULT_ID not in saved["items"]:
        raise ValueError("Invalid library selection. Check the local library registry.")
    return saved


def save_registry(base: Path, registry: dict) -> None:
    atomic_write_text(registry_path(base), json.dumps(registry, ensure_ascii=False, indent=2))


def library_root(base: Path, identifier: str) -> Path:
    if identifier == DEFAULT_ID:
        return base
    if not re.fullmatch("[0-9a-f]{16}", identifier):
        raise ValueError("Invalid library ID.")
    return base.parent / "libraries" / identifier / ".osii"


def active_root(base: Path) -> Path:
    return library_root(base, read_registry(base)["active"])


def file_count(root: Path) -> int | None:
    from osii.domain.catalog_db import catalog_path

    try:
        uri = catalog_path(root).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.2)) as db:
            return db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    except sqlite3.Error:
        return None


def save_library(base: Path, source: Path, name: str, folder: str | None = None,
                 identifier: str | None = None, *, emoji: str | None = None, color: str | None = None) -> str:
    name = name.strip()
    if not name or len(name) > 120:
        raise ValueError("Enter a library name of up to 120 characters.")
    path = None
    if folder is not None:
        path = resolve_path(normalize_library_path(folder.strip()))
        if excluded_source(path):
            raise ValueError(EXCLUDED_MESSAGE)
        if not filesystem_path(path).is_dir():
            raise ValueError("Choose an accessible document folder.")
        for managed in (base, base.parent / "libraries", config_directory()):
            if path.is_relative_to(managed) or managed.is_relative_to(path):
                raise ValueError("Choose a document folder separate from OSII data and settings.")

    with LOCK:
        registry = read_registry(base)
        items = registry["items"]
        if identifier is not None and identifier not in items:
            raise KeyError(identifier)
        for key, item in items.items():
            if key == identifier:
                continue
            if item["name"].casefold() == name.casefold():
                raise ValueError("A library already uses this name.")
            if path is not None and Path(item.get("source", source)) == path:
                raise ValueError(f'This folder belongs to {item["name"]}. Open that library instead.')
        if identifier is None:
            identifier = uuid.uuid4().hex[:16]
            root = library_root(base, identifier)
            prepare_library(root)
            items[identifier] = {"source": str(path)}
        items[identifier]["name"] = name
        if emoji is not None:
            items[identifier]["emoji"] = emoji
        if color is not None:
            items[identifier]["color"] = color
        save_registry(base, registry)
        return identifier


def prepare_library(root: Path) -> None:
    from osii.domain.catalog_db import ensure_catalog
    from osii.domain.scopes.collections import backfill_collection_colors
    from osii.domain.processing.jobs import configure_job_store, using_job_store
    from osii.domain.storage.store import ensure_osii_store_layout

    ensure_osii_store_layout(root)
    (root.parent / "uploads").mkdir(parents=True, exist_ok=True)
    with using_job_store(root):
        configure_job_store(root)
    ensure_catalog(root)
    backfill_collection_colors(root)
