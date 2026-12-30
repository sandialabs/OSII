"""Resolve selected snapshot rows locally. Only the worker touches the source."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import stat

from osii.domain.storage.filesystem import filesystem_path
from osii.domain.file_visibility import EXCLUDED_MESSAGE, excluded_source, managed_roots
from .directory_scan import checked_path
from .scan_inventory import inventory_path


def recent_scans(root: Path):
    path = root / "state" / "jobs.sqlite3"
    if not path.exists():
        return []
    # Only enumerate local snapshot IDs. Avoid parsing the queue payloads of
    # every intake on each Home refresh, especially on large libraries.
    ids = [p.stem for p in (path.parent / "scans").glob("*.sqlite3")]
    if not ids:
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""
            SELECT id, updated_at, json_extract(data_json,'$.status') AS status,
                   json_extract(data_json,'$.created_at') AS created_at,
                   json_extract(data_json,'$.scan.files') AS files
            FROM runs WHERE id IN (SELECT value FROM json_each(?))
            AND json_extract(data_json,'$.workflow')='scan'
            ORDER BY created_at DESC LIMIT 20
        """, (json.dumps(ids),))
        return [dict(row) for row in rows]


def freeze(root: Path, source: Path, run: dict, entries: list) -> list[dict]:
    if not run or run.get("workflow") != "scan" or Path(run["scan"]["source"]) != source:
        raise ValueError("Choose a scan from this library folder.")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 500:
        raise ValueError("Choose between 1 and 500 scanned files.")
    path = inventory_path(root, run["id"])
    if not path.exists():
        raise ValueError("This scan is unavailable.")
    members = []
    managed = managed_roots(root)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        identity = db.execute("SELECT device,inode FROM source").fetchone()
        if not identity:
            raise ValueError("Wait for the scan to find files.")
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict) or type(entry.get("id")) is not int or not 0 < entry["id"] < 2**63:
                raise ValueError("Invalid scan entry.")
            row = db.execute("""
                SELECT f.id,d.path AS folder,f.name,f.bytes,f.modified_ms FROM files f
                JOIN folders d ON d.id=f.folder WHERE f.id=?
            """, (entry["id"],)).fetchone()
            if not row or any(entry.get(k) != row[k] for k in row.keys()):
                raise ValueError("The scan changed. Refresh and review the selection.")
            if row["id"] in seen:
                raise ValueError("Select each file only once.")
            seen.add(row["id"])
            relative = Path(row["folder"]) / row["name"]
            if relative.anchor or ".." in relative.parts or relative.name != row["name"]:
                raise ValueError("Invalid path in scan.")
            if excluded_source(source / relative, managed):
                raise ValueError(EXCLUDED_MESSAGE)
            members.append({**dict(identity), **dict(row), "path": relative.as_posix()})
    return members


def verify_source(source: Path, member: dict):
    root = filesystem_path(source)
    info = root.stat()
    if (str(info.st_dev), str(info.st_ino)) != (member["device"], member["inode"]):
        raise ValueError("Library folder identity changed. Restore the original folder or scan again.")
    path = checked_path(root, member["path"])
    info = path.stat(follow_symlinks=False)
    if (not stat.S_ISREG(info.st_mode) or info.st_size != member["bytes"]
            or info.st_mtime_ns // 1_000_000 != member["modified_ms"]):
        raise ValueError("This file changed since the scan. Scan again before processing it.")
