"""Canonical SQLite history for versioned products in a local library."""

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3

from .filesystem import filesystem_path, resolve_path


def database_path(root: Path) -> Path:
    return root / "state" / "history.sqlite3"


def _key(root: Path, path: Path) -> str:
    return resolve_path(path).relative_to(resolve_path(root)).as_posix()


@contextmanager
def _connection(root: Path, *, write=False):
    path = filesystem_path(database_path(root))
    if not write and not path.is_file():
        yield None
        return
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=30)
    else:
        conn = sqlite3.connect(database_path(root).absolute().as_uri() + "?mode=ro",
                               uri=True, timeout=30)
    try:
        if write:
            conn.execute("PRAGMA secure_delete = ON")
        with conn:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version == 0 and write:
                conn.execute("""
                    CREATE TABLE product_history (
                        path TEXT PRIMARY KEY NOT NULL,
                        directory TEXT NOT NULL,
                        active INTEGER NOT NULL,
                        manifest TEXT NOT NULL
                    )
                """)
                conn.execute("CREATE INDEX product_history_directory ON product_history(directory)")
                conn.execute("PRAGMA user_version = 1")
                version = 1
            if version not in {0, 1}:
                raise ValueError("This library uses an unsupported product history database version.")
            yield conn if version else None
    finally:
        conn.close()


def load_manifest(root: Path, path: Path) -> dict | None:
    with _connection(root) as conn:
        if conn is None:
            return None
        row = conn.execute(
            "SELECT manifest FROM product_history WHERE path = ?", (_key(root, path),)
        ).fetchone()
        return json.loads(row[0]) if row else None


def save_manifest(root: Path, path: Path, manifest: dict) -> None:
    save_manifests(root, {path: manifest})


def save_manifests(root: Path, manifests: dict[Path, dict]) -> None:
    if not manifests:
        return
    rows = []
    for path, manifest in manifests.items():
        key = _key(root, path)
        rows.append((key, Path(key).parent.as_posix(), bool(manifest["current"]),
                     json.dumps(manifest, ensure_ascii=False)))
    with _connection(root, write=True) as conn:
        conn.executemany("""
            INSERT INTO product_history(path, directory, active, manifest) VALUES (?, ?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET active = excluded.active, manifest = excluded.manifest
        """, rows)


def directory_entries(root: Path, directory: Path, *, recursive=False) -> dict[Path, bool]:
    """Include deleted rows so retained legacy manifests cannot resurrect them."""
    with _connection(root) as conn:
        if conn is None:
            return {}
        key = _key(root, directory)
        if not recursive:
            rows = conn.execute(
                "SELECT path, active FROM product_history WHERE directory = ?", (key,)
            )
        elif key == ".":
            rows = conn.execute("SELECT path, active FROM product_history")
        else:
            rows = conn.execute(
                "SELECT path, active FROM product_history WHERE path >= ? AND path < ?",
                (key + "/", key + "0"),
            )
        return {root / name: bool(active) for name, active in rows}


def export_manifests(root: Path, directory: Path | None = None) -> dict[Path, dict]:
    with _connection(root) as conn:
        if conn is None:
            return {}
        key = _key(root, directory) if directory is not None else "."
        if key == ".":
            rows = conn.execute("SELECT path, manifest FROM product_history")
        else:
            rows = conn.execute(
                "SELECT path, manifest FROM product_history WHERE path >= ? AND path < ?",
                (key + "/", key + "0"),
            )
        return {root / name: json.loads(manifest) for name, manifest in rows}


def purge_histories(root: Path, paths: list[Path]) -> None:
    if not filesystem_path(database_path(root)).is_file():
        return
    keys = [_key(root, path) for path in paths]
    with _connection(root, write=True) as conn:
        conn.executemany("DELETE FROM product_history WHERE path = ? OR (path >= ? AND path < ?)",
                         [(key, key + "/", key + "0") for key in keys])
