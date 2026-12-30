"""Local, per-run metadata snapshots. The job record never grows with the file count."""

from contextlib import closing
from pathlib import Path
import sqlite3
import uuid
from typing import Literal

from osii.domain.file_visibility import excluded_source, system_file

InventoryOrder = Literal["found", "largest", "smallest", "newest", "oldest"]
_ORDERS = {
    "found": ("id", "ASC"), "largest": ("bytes", "DESC"), "smallest": ("bytes", "ASC"),
    "newest": ("modified_ms", "DESC"), "oldest": ("modified_ms", "ASC"),
}


def inventory_path(root: Path, run_id: str) -> Path:
    return root / "state" / "scans" / (uuid.UUID(hex=run_id).hex + ".sqlite3")


def open_inventory(root: Path, run_id: str):
    path = inventory_path(root, run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    new_snapshot = not path.exists()
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;
        CREATE TABLE IF NOT EXISTS source(device TEXT, inode TEXT);
        CREATE TABLE IF NOT EXISTS folders(
            id INTEGER PRIMARY KEY, path TEXT UNIQUE, state TEXT DEFAULT 'pending', error TEXT
        );
        CREATE INDEX IF NOT EXISTS next_folder ON folders(state, id);
        INSERT OR IGNORE INTO folders(path) VALUES ('');
        CREATE TABLE IF NOT EXISTS files(
            id INTEGER PRIMARY KEY, folder INTEGER, name TEXT, suffix TEXT, bytes INTEGER,
            modified_ms INTEGER, created_ms INTEGER, seen TEXT, UNIQUE(folder, name)
        );
        CREATE INDEX IF NOT EXISTS by_type ON files(suffix, id);
        CREATE INDEX IF NOT EXISTS by_size ON files(bytes, id);
        CREATE INDEX IF NOT EXISTS by_date ON files(modified_ms, id);
        CREATE INDEX IF NOT EXISTS by_type_size ON files(suffix, bytes, id);
        CREATE INDEX IF NOT EXISTS by_type_date ON files(suffix, modified_ms, id);
        CREATE TABLE IF NOT EXISTS types(suffix TEXT PRIMARY KEY, files INTEGER, bytes INTEGER);
        CREATE INDEX IF NOT EXISTS common_types ON types(files DESC, suffix);
        CREATE TABLE IF NOT EXISTS totals(files INTEGER, bytes INTEGER, folders INTEGER, issues INTEGER);
        INSERT INTO totals SELECT 0,0,0,0 WHERE NOT EXISTS (SELECT 1 FROM totals);
        CREATE TRIGGER IF NOT EXISTS added AFTER INSERT ON files BEGIN
            INSERT INTO types VALUES (new.suffix,1,new.bytes) ON CONFLICT(suffix)
                DO UPDATE SET files=files+1, bytes=bytes+new.bytes;
            UPDATE totals SET files=files+1, bytes=bytes+new.bytes;
        END;
        CREATE TRIGGER IF NOT EXISTS removed AFTER DELETE ON files BEGIN
            UPDATE types SET files=files-1, bytes=bytes-old.bytes WHERE suffix=old.suffix;
            UPDATE totals SET files=files-1, bytes=bytes-old.bytes;
        END;
        CREATE TRIGGER IF NOT EXISTS resized AFTER UPDATE OF bytes ON files WHEN new.bytes != old.bytes BEGIN
            UPDATE types SET bytes=bytes+new.bytes-old.bytes WHERE suffix=new.suffix;
            UPDATE totals SET bytes=bytes+new.bytes-old.bytes;
        END;
        CREATE TRIGGER IF NOT EXISTS finished AFTER UPDATE OF state ON folders BEGIN
            UPDATE totals SET folders=folders+(new.state='done')-(old.state='done'),
                              issues=issues+(new.state='error')-(old.state='error');
        END;
    """)
    if new_snapshot:
        # v2 also excludes OSII storage and exports. Resumed legacy databases may
        # still contain those files and must retain their original version.
        db.execute("PRAGMA user_version=2")
    return db


def record_batch(db, folder, rows, directories):
    # The directory reader also serves the archived inventory. Only store
    # regular files and the subset of its metadata needed by this snapshot.
    db.executemany("INSERT OR IGNORE INTO folders(path) VALUES (?)", ((p,) for p in directories))
    db.executemany("""
        INSERT INTO files(folder,name,suffix,bytes,modified_ms,created_ms,seen)
        VALUES(?,?,?,?,?,?,?) ON CONFLICT(folder,name) DO UPDATE SET
            bytes=excluded.bytes, modified_ms=excluded.modified_ms,
            created_ms=excluded.created_ms, seen=excluded.seen
    """, (
        (folder, name, suffix, size, modified // 1_000_000,
         None if birth is None else birth // 1_000_000, token)
        for (_, _, _, name, kind, suffix, size, modified, _, _, _, _, token, state, _, status, birth) in rows
        if kind == "file" and status == "present" and state == "known" and not system_file(name)
    ))


def finish_directory(db, folder, token, error):
    if not error:
        # A pause can interrupt a flat directory between batches. Prune only
        # after a complete, stable listing, never on a timeout or access error.
        db.execute("DELETE FROM files WHERE folder=? AND seen<>?", (folder, token))
    db.execute("UPDATE folders SET state=?, error=? WHERE id=?",
               ("error" if error else "done", error, folder))


def _file_rows(db, after, limit, suffix, order, query, folder, include_system):
    # A cursor is always a row ID. Seek by (sort value, id) to avoid both
    # OFFSET and skipped files when many sizes or timestamps are identical.
    column, direction = _ORDERS[order]
    conditions, params = [], []
    if not include_system and db.execute("PRAGMA user_version").fetchone()[0] < 2:
        db.create_function("is_system", 1, excluded_source, deterministic=True)
        conditions.append("NOT is_system(d.path || '/' || f.name)")
    if query.strip():
        db.create_function("casefold", 1, str.casefold, deterministic=True)
        conditions.append("instr(casefold(d.path || '/' || f.name),?)>0")
        params.append(query.strip().casefold())
    if folder is not None:
        conditions.append("d.path=?")
        params.append(folder)
    if suffix is not None:
        conditions.append("f.suffix=?")
        params.append(suffix)
    if after:
        if column == "id":
            conditions.append("f.id>?")
        else:
            operator = ">" if direction == "ASC" else "<"
            conditions.append(f"(f.{column}, f.id) {operator} (SELECT {column}, id FROM files WHERE id=?)")
        params.append(after)
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    ordering = "f.id" if column == "id" else f"f.{column} {direction}, f.id {direction}"
    return db.execute(f"""
        SELECT f.id,d.path AS folder,f.name,f.bytes,f.created_ms,f.modified_ms
        FROM files f JOIN folders d ON f.folder=d.id {where}
        ORDER BY {ordering} LIMIT ?
    """, (*params, limit + 1)).fetchall()


def inventory_page(root, run_id, *, after, limit, suffix=None, issues=False, order: InventoryOrder = "found",
                   query="", folder=None, include_system=True):
    path = inventory_path(root, run_id)
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='totals'").fetchone():
            return None
        totals = db.execute("SELECT * FROM totals").fetchone()
        if not totals:
            return None
        types = db.execute("""
            SELECT * FROM types WHERE files>0 ORDER BY files DESC, suffix LIMIT 20
        """).fetchall()
        largest_types = db.execute("""
            SELECT * FROM types WHERE files>0 ORDER BY bytes DESC, suffix LIMIT 6
        """).fetchall()
        if issues:
            rows = db.execute("""
                SELECT id,path,error FROM folders WHERE state='error' AND id>? ORDER BY id LIMIT ?
            """, (after, limit + 1)).fetchall()
        else:
            rows = _file_rows(db, after, limit, suffix, order, query, folder, include_system)
        return {**dict(totals), "types": [dict(row) for row in types],
                "largest_types": [dict(row) for row in largest_types],
                "entries": [dict(row) for row in rows[:limit]],
                "next": rows[limit - 1]["id"] if len(rows) > limit else None}
