"""Bounded catalog lookups for source pickers. No originals or model calls."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re

from osii.domain.catalog_db import catalog_path, connect_catalog, ensure_catalog
from osii.domain.file_visibility import excluded_source
from osii.domain.storage.atomic import atomic_write_text
from osii.domain.scopes.membership import source_namespace

SAVED = "(sha256 IS NOT NULL OR extractor_name IS NOT NULL)"
VISIBLE = "NOT is_system(source_relpath)"
DOCUMENT = f"{SAVED} AND {VISIBLE}"


def catalog(root):
    # Integrity verification belongs to catalog initialization, never to each keystroke.
    if not catalog_path(root).exists():
        ensure_catalog(root)
    db = connect_catalog(root)
    db.create_function("is_system", 1, excluded_source, deterministic=True)
    db.create_function("fold", 1, lambda s: (s or "").casefold(), deterministic=True)
    return closing(db)


def resolve_folder(root, path):
    """Resolve the recorded path from Browse, including folders without a manifest."""
    path = path.strip("/")
    if not path or any(part in {"", ".", ".."} for part in path.split("/")):
        raise ValueError("Choose a folder.")
    namespace, _, relative = path.partition("/")
    candidates = [path]
    if relative and namespace in {"source", "uploaded_data", "my_data", source_namespace(root)}:
        candidates.insert(0, relative)
    with catalog(root) as db:
        for candidate in candidates:
            row = db.execute("SELECT folder_id FROM folders WHERE path=?", (candidate,)).fetchone()
            if row:
                return {"folder_id": row["folder_id"]}
        # A virtual folder in Files can exist solely as a prefix of saved paths.
        prefix = path + "/"
        rows = db.execute(f"SELECT file_id FROM documents WHERE source_relpath LIKE ? "
                          f"AND substr(source_relpath,1,?)=? AND {DOCUMENT}",
                          (prefix + "%", len(prefix), prefix))
        ids = [row[0] for row in rows]
    if not ids:
        raise ValueError("This folder has no saved documents in the current library.")
    return save_selection(root, ids)


def _prefixes(root, path):
    if not path:
        return [""]
    return [path + "/", *(p + "/" + path + "/" for p in
                         {"source", "my_data", "uploaded_data", source_namespace(root)} if p)]


def folder_clause(root, path, *, direct=False):
    clauses, args = [], []
    for prefix in _prefixes(root, path):
        # Keep punctuation, case and folder boundaries significant. LIKE is
        # only an index hint, the substr comparison decides membership.
        test = "source_relpath LIKE ? AND substr(source_relpath,1,?)=?"
        args.extend([prefix + "%", len(prefix), prefix])
        if direct:
            test += " AND instr(substr(source_relpath,?),'/')=0"
            args.append(len(prefix) + 1)
        clauses.append("(" + test + ")")
    return "(" + " OR ".join(clauses) + ")", args


def _row(db, kind, record):
    if kind == "object":
        return dict(kind=kind, id=record["file_id"], label=record["filename"],
                    path=record["source_relpath"], status=record["status"])
    if kind == "folder":
        path = record["path"]
        return dict(kind=kind, id=record["folder_id"], label=Path(path).name or "Top folder", path=path)
    count = db.execute("SELECT count(*) FROM collection_documents WHERE collection_id=?", (record["id"],)).fetchone()[0]
    return dict(kind=kind, id=record["id"], label=record["name"], description=record["description"], count=count)


def lookup(root, *, kinds, query="", offset=0, limit=12, parent=None, identities=None):
    """Page each requested type separately so a mass of file hits cannot hide a folder."""
    queries = {
        "object": ("documents", "file_id", "source_relpath", SAVED),
        "folder": ("folders", "folder_id", "path", "path<>''"),
        "collection": ("collections", "id", "name", "1"),
    }
    results = []
    more = False
    with catalog(root) as db:
        if parent:
            row = db.execute("SELECT path FROM folders WHERE folder_id=?", (parent,)).fetchone()
            if not row:
                raise ValueError("The selected folder is no longer available.")
            path = row["path"]
        for kind in dict.fromkeys(kinds):
            table, field, label, where = queries[kind]
            args = []
            if identities is not None:
                where += f" AND {field} IN (SELECT value FROM json_each(?))"
                args.append(json.dumps([i["id"] for i in identities if i["kind"] == kind]))
            if parent is not None:
                if kind == "folder":
                    if parent:
                        where += " AND parent_path=?"
                        args.append(path)
                    else:
                        where += """ AND (parent_path IN ('', '.') OR parent_path IS NULL OR NOT EXISTS
                                    (SELECT 1 FROM folders p WHERE p.path=folders.parent_path))"""
                elif kind == "object" and parent:
                    clause, params = folder_clause(root, path, direct=True)
                    where += " AND " + clause
                    args.extend(params)
                else:
                    continue
            search = "name || ' ' || coalesce(description,'')" if kind == "collection" else label
            for term in query.casefold().split():
                where += f" AND instr(fold({search}),?)>0"
                args.append(term)
            # Check visibility only on matches, after the cheaper substring filter.
            if kind == "object":
                where += " AND " + VISIBLE
            order = f"{label} COLLATE NOCASE, {field}"
            rows = db.execute(f"SELECT * FROM {table} WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                              [*args, limit + 1, offset]).fetchall()
            more |= len(rows) > limit
            results.extend(_row(db, kind, record) for record in rows[:limit])
    return {"items": results, "more": more}


def lookup_postgres(library, *, kinds, query="", offset=0, limit=12, parent=None, identities=None):
    """Use the selected database and its own folder IDs and collection visibility."""
    results = []
    more = False
    terms = query.casefold().split()
    folders = library.folders() if "folder" in kinds or parent else []
    path = next((row["path"] for row in folders if row["folder_id"] == parent), None)
    if parent and not path:
        raise ValueError("The selected folder is no longer available.")
    for kind in dict.fromkeys(kinds):
        ids = None if identities is None else {i["id"] for i in identities if i["kind"] == kind}
        if kind == "object":
            if parent == "":
                continue
            where = ["active"]
            args = {"limit": limit + 1, "offset": offset}
            if path:
                args["prefix"] = path + "/"
                where.append("source_relpath = :prefix || filename")
            if ids is not None:
                where.append("file_id IN (SELECT jsonb_array_elements_text(CAST(:ids AS jsonb)))")
                args["ids"] = json.dumps(sorted(ids))
            for i, term in enumerate(terms):
                where.append(f"strpos(lower(source_relpath), :term{i})>0")
                args[f"term{i}"] = term
            rows = library.query("""SELECT file_id,filename,source_relpath,NULL AS status
                FROM documents WHERE """ + " AND ".join(where) + """
                ORDER BY lower(source_relpath),file_id LIMIT :limit OFFSET :offset""", **args)
            page = [_row(None, kind, row) for row in rows]
        else:
            if kind == "folder":
                entries = [_row(None, kind, row) for row in folders if row["path"] and
                           (parent is None or row["path"].rpartition("/")[0] == (path or ""))]
            elif parent is None:
                entries = [dict(kind=kind, id=r.collection_id, label=r.name, description=r.description,
                                count=len(r.member_ids)) for r in library.backend.collections.list()]
            else:
                continue
            matches = [row for row in entries if (ids is None or row["id"] in ids)
                       and all(term in (row.get("path") or (row["label"] + " " + (row["description"] or ""))).casefold()
                               for term in terms)]
            matches.sort(key=lambda row: ((row.get("path") or row["label"]).casefold(), row["id"]))
            page = matches[offset:offset + limit + 1]
        more |= len(page) > limit
        results.extend(page[:limit])
    return {"items": results, "more": more}


def _selection_path(root, key):
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("Invalid file selection.")
    return root / "state" / "qa-selections" / (key + ".json")


def _validate_files(root, ids):
    if not ids:
        raise ValueError("Choose at least one file.")
    with catalog(root) as db:
        count = db.execute(f"SELECT count(*) FROM documents WHERE file_id IN "
                           f"(SELECT value FROM json_each(?)) AND {DOCUMENT}", (json.dumps(ids),)).fetchone()[0]
    if count != len(ids):
        raise ValueError("A selected file is no longer available in this library. Choose sources again.")


def save_selection(root, file_ids):
    """Immutable ID list shared by links, history and queued studies. Never a collection."""
    ids = sorted(set(file_ids))
    _validate_files(root, ids)
    content = json.dumps(ids, separators=(",", ":"))
    key = sha256(content.encode()).hexdigest()
    path = _selection_path(root, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, content)
    return {"selection": key, "count": len(ids)}


def selection_ids(root, key):
    try:
        content = _selection_path(root, key).read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError("This file selection is unavailable in the current library.") from exc
    if sha256(content.encode()).hexdigest() != key:
        raise ValueError("This file selection changed. Choose the files again.")
    ids = json.loads(content)
    _validate_files(root, ids)
    return ids
