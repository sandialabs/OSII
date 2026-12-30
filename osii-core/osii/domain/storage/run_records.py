"""SQLite run receipts. Callers own the transaction and queue lease.

Ordinals are positions in the frozen input, never paths or content IDs. A
duplicate file, a failed source check and repeated log lines all have identity.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from functools import lru_cache

from . import run_grid

_VERSION = 2
# Keep big, rarely changed snapshots off the frequently updated header page.
_FIELDS = {"selection", "scan_selection", "indexing_file_ids", "indexing_progress", "diagnostics"}
_TABLES = (
    """CREATE TABLE run_items (
        run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        ordinal INTEGER NOT NULL, status TEXT, data_json TEXT NOT NULL,
        PRIMARY KEY (run_id, ordinal)) WITHOUT ROWID""",
    "CREATE INDEX run_item_status ON run_items(run_id, status, ordinal)",
    """CREATE TABLE run_logs (
        run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        ordinal INTEGER NOT NULL, message TEXT NOT NULL,
        PRIMARY KEY (run_id, ordinal)) WITHOUT ROWID""",
    """CREATE TABLE run_fields (
        run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        name TEXT NOT NULL, data_json TEXT NOT NULL,
        PRIMARY KEY (run_id, name)) WITHOUT ROWID""",
    """CREATE TABLE run_diagnostics (
        id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        digest BLOB NOT NULL, data_json TEXT NOT NULL, UNIQUE (run_id, digest))""",
    """CREATE TABLE run_embeddings (
        run_id TEXT NOT NULL REFERENCES intake_embeddings(run_id) ON DELETE CASCADE,
        file_id TEXT NOT NULL, completed_order INTEGER, revision_json TEXT, failure_json TEXT,
        PRIMARY KEY (run_id, file_id)) WITHOUT ROWID""",
    "ALTER TABLE queue_jobs ADD COLUMN claim_generation TEXT",
    "ALTER TABLE queue_jobs RENAME COLUMN payload_json TO options_json",
    """CREATE TABLE queue_inputs (
        job_id TEXT PRIMARY KEY REFERENCES queue_jobs(id) ON DELETE CASCADE,
        payload_json TEXT NOT NULL)""",
    "CREATE INDEX run_updated ON runs(updated_at DESC)",
)


class LiveRun(dict):
    """A legacy-shaped snapshot with a private cursor for append-only logs."""
    saved_logs = 0


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Serialize first startup in the API and worker. DDL and data commit together."""
    if conn.execute("PRAGMA user_version").fetchone()[0] == _VERSION:
        return
    conn.execute("BEGIN IMMEDIATE")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == _VERSION:
        return
    if version == 1:
        run_grid.install(conn)
        conn.execute(f"PRAGMA user_version={_VERSION}")
        return
    if version != 0:
        raise RuntimeError(f"Unsupported jobs.sqlite3 schema version {version}")
    for statement in _TABLES:
        conn.execute(statement)
    run_grid.install(conn, backfill=False)
    # A large path list in the same row makes even a heartbeat traverse
    # overflow pages. Keep only options needed by activity and controls here.
    conn.execute("INSERT INTO queue_inputs SELECT id,options_json FROM queue_jobs")
    conn.execute("""UPDATE queue_jobs SET options_json=json_object(
        'job_kind',json_extract(options_json,'$.job_kind'),
        'method_kind',json_extract(options_json,'$.method_kind'),
        'build_embeddings',json_extract(options_json,'$.build_embeddings'))""")
    # Updating the indexed updated_at column while walking it could revisit a
    # row. Read only the keys up front, then decode one legacy run at a time.
    for (key,) in conn.execute("SELECT id FROM runs").fetchall():
        data, updated = conn.execute("SELECT data_json, updated_at FROM runs WHERE id=?", (key,)).fetchone()
        run = json.loads(data)
        if run.get("id") != key:
            raise ValueError(f"Inconsistent legacy run ID {key}")
        write(conn, run, updated)
    for (key,) in conn.execute("SELECT run_id FROM intake_embeddings").fetchall():
        data = conn.execute("SELECT progress_json FROM intake_embeddings WHERE run_id=?", (key,)).fetchone()[0]
        write_embeddings(conn, key, json.loads(data))
    for event in ("INSERT", "UPDATE OF data_json"):
        conn.execute(f"""CREATE TRIGGER guard_runs_{event.split()[0]} BEFORE {event} ON runs
            WHEN json_type(NEW.data_json, '$.items') IS NOT NULL
              OR json_type(NEW.data_json, '$.logs') IS NOT NULL
            BEGIN SELECT RAISE(ABORT, 'Old run writer: restart OSII API and worker'); END""")
    conn.execute(f"PRAGMA user_version={_VERSION}")


def _json(value):
    return json.dumps(value, separators=(",", ":"))


def enqueue(conn, job_id, run_id, payload, now):
    options = {k: payload[k] for k in ("job_kind", "method_kind", "build_embeddings") if k in payload}
    created = conn.execute("""INSERT INTO queue_jobs(id, run_id, options_json, status, created_at)
        VALUES (?, ?, ?, 'queued', ?) ON CONFLICT(id) DO NOTHING""", (job_id, run_id, _json(options), now))
    if created.rowcount:
        conn.execute("INSERT INTO queue_inputs VALUES (?,?)", (job_id, _json(payload)))


def write_embeddings(conn, key, receipt, changed=None):
    """Keep the active mini-batch and counters together. Store results by file ID."""
    summary = receipt.copy()
    revisions = summary.pop("revisions", {})
    failures = summary.pop("failures", {})
    completed = summary.pop("completed", ())
    # Preserve the shape of pre-revision and partial receipts on a round trip.
    for name, empty in (("completed", []), ("revisions", {}), ("failures", {})):
        if name in receipt:
            summary[name] = empty
    conn.execute("""INSERT INTO intake_embeddings VALUES (?, ?)
        ON CONFLICT(run_id) DO UPDATE SET progress_json=excluded.progress_json""", (key, _json(summary)))
    if changed is None:
        # Legacy order is retained until the first new batch. New workers
        # always publish completed IDs in sorted order.
        ordered = list(completed) == sorted(completed)
        order = {file_id: 0 if ordered else i for i, file_id in enumerate(completed)}
        changed = revisions.keys() | failures.keys() | order.keys()
        conn.execute("DELETE FROM run_embeddings WHERE run_id=?", (key,))
    else:
        order = {file_id: 0 for file_id in changed if file_id in completed}
    conn.executemany("""INSERT INTO run_embeddings VALUES (?,?,?,?,?)
        ON CONFLICT(run_id,file_id) DO UPDATE SET completed_order=excluded.completed_order,
        revision_json=excluded.revision_json, failure_json=excluded.failure_json""", (
        (key, file_id, order.get(file_id), _json(revisions[file_id]) if file_id in revisions else None,
         _json(failures[file_id]) if file_id in failures else None) for file_id in changed))


def read_embeddings(conn, key):
    row = conn.execute("SELECT progress_json FROM intake_embeddings WHERE run_id=?", (key,)).fetchone()
    if not row:
        return None
    receipt = json.loads(row[0])
    rows = conn.execute("""SELECT file_id,completed_order,revision_json,failure_json FROM run_embeddings
                           WHERE run_id=? ORDER BY completed_order,file_id""", (key,))
    for file_id, position, revision, error in rows:
        if position is not None:
            receipt["completed"].append(file_id)
        if revision is not None:
            receipt["revisions"][file_id] = json.loads(revision)
        if error is not None:
            receipt["failures"][file_id] = json.loads(error)
    return receipt


def _encoder(conn, key):
    # A run owns its dictionary so deletion never strands diagnostic material.
    # Share environments and traces even when the error or timestamp changes.
    @lru_cache(maxsize=64)
    def intern(data):
        digest = hashlib.sha256(data.encode()).digest()
        conn.execute("INSERT OR IGNORE INTO run_diagnostics(run_id,digest,data_json) VALUES (?,?,?)",
                     (key, digest, data))
        return conn.execute("SELECT id FROM run_diagnostics WHERE run_id=? AND digest=?",
                            (key, digest)).fetchone()[0]

    def encode(record):
        if not isinstance(record, dict):
            return {"value": record}
        body = record.copy()
        refs = {}
        for name in ("python", "traceback"):
            if name in body:
                refs[name] = intern(json.dumps(body.pop(name), sort_keys=True))
        if "recorded_at" in body:
            refs["recorded_at"] = body.pop("recorded_at")
        refs["body"] = intern(json.dumps(body, sort_keys=True))
        return refs
    return encode


def _decoder(conn, key, *, brief=False):
    @lru_cache(maxsize=64)
    def data(ref):
        return conn.execute("SELECT data_json FROM run_diagnostics WHERE run_id=? AND id=?",
                            (key, ref)).fetchone()[0]

    def decode(refs):
        if "value" in refs:
            return refs["value"]
        body = json.loads(data(refs["body"]))
        if not brief:
            for name in ("python", "traceback"):
                if name in refs:
                    body[name] = json.loads(data(refs[name]))
        if "recorded_at" in refs:
            body["recorded_at"] = refs["recorded_at"]
        return body
    return decode


def _mapped(item, transform):
    if isinstance(item.get("diagnostics"), list):
        return {**item, "diagnostics": [transform(d) for d in item["diagnostics"]]}
    return item


def _item_row(key, index, item, encode):
    return key, index, item.get("status"), _json(_mapped(item, encode))


_UPSERT_ITEM = """INSERT INTO run_items VALUES (?, ?, ?, ?)
    ON CONFLICT(run_id, ordinal) DO UPDATE SET status=excluded.status, data_json=excluded.data_json
    WHERE run_items.data_json <> excluded.data_json"""


def insert_items(conn, key, items):
    """Stream a new frozen selection without constructing a full run in memory."""
    from itertools import islice
    encode = _encoder(conn, key)
    sequence = enumerate(items)
    while page := list(islice(sequence, 500)):
        conn.executemany(_UPSERT_ITEM, (_item_row(key, i, item, encode) for i, item in page))
        run_grid.replace(conn, key, page)


def pending_page(conn, key, start):
    """Release the SQLite read transaction before processing any input."""
    rows = conn.execute("""SELECT ordinal,data_json FROM run_items
        WHERE run_id=? AND ordinal>=?
          AND (status IS NULL OR status NOT IN ('done','partial','error','metadata_only'))
        ORDER BY ordinal LIMIT 128""", (key, start))
    decode = _decoder(conn, key)
    return [(i, _mapped(json.loads(data), decode)) for i, data in rows]


def checkpoint(conn, key, index, item):
    values = _item_row(key, index, item, _encoder(conn, key))
    if not conn.execute("UPDATE run_items SET status=?, data_json=? WHERE run_id=? AND ordinal=?",
                        (values[2], values[3], key, index)).rowcount:
        raise ValueError("Checkpoint item is outside this run")
    run_grid.replace(conn, key, [(index, item)])


def patch_header(conn, key, now, /, **updates):
    # Read only the small header under the caller's write lock. Never replace
    # a concurrently requested pause with the worker's in-memory snapshot.
    header = read_header(conn, key)
    if header is None:
        raise KeyError("run not found")
    header.update(updates)
    conn.execute("UPDATE runs SET data_json=?, updated_at=? WHERE id=?", (_json(header), now, key))


def read_header(conn, key):
    row = conn.execute("SELECT data_json FROM runs WHERE id=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def log_count(conn, key):
    return conn.execute("SELECT coalesce(max(ordinal)+1,0) FROM run_logs WHERE run_id=?", (key,)).fetchone()[0]


def append(conn, key, messages):
    start = log_count(conn, key)
    conn.executemany("INSERT INTO run_logs VALUES (?,?,?)",
                     ((key, i, message) for i, message in enumerate(messages, start)))


def log_page(conn, key, limit=None, before=None):
    total = log_count(conn, key)
    end = min(total, before) if limit is not None and before is not None else total
    start = max(0, end - limit) if limit is not None else 0
    rows = conn.execute("""SELECT message FROM run_logs
        WHERE run_id=? AND ordinal>=? AND ordinal<? ORDER BY ordinal""", (key, start, end))
    page = {"run_id": key, "logs": [row[0] for row in rows]}
    if limit is not None:
        page.update(start=start, end=end, total=total)
    return page


def write_field(conn, key, name, value):
    conn.execute("""INSERT INTO run_fields VALUES (?,?,?)
        ON CONFLICT(run_id,name) DO UPDATE SET data_json=excluded.data_json
        WHERE run_fields.data_json <> excluded.data_json""", (key, name, _json(value)))


def write(conn, run, updated):
    """Publish a full legacy snapshot. Workers use checkpoint/append between files."""
    key = run["id"]
    header = {k: v for k, v in run.items() if k not in _FIELDS and k not in {"items", "logs"}}
    conn.execute("""INSERT INTO runs(id, data_json, updated_at) VALUES (?,?,?)
        ON CONFLICT(id) DO UPDATE SET data_json=excluded.data_json, updated_at=excluded.updated_at""",
        (key, _json(header), updated))
    encode = _encoder(conn, key)
    for name in _FIELDS:
        if name not in run:
            conn.execute("DELETE FROM run_fields WHERE run_id=? AND name=?", (key, name))
            continue
        value = run[name]
        if name == "diagnostics" and isinstance(value, list):
            value = [encode(d) for d in value]
        write_field(conn, key, name, value)
    if "items" in run:
        before = conn.total_changes
        conn.executemany(_UPSERT_ITEM, (_item_row(key, i, item, encode) for i, item in enumerate(run["items"])))
        if conn.total_changes != before:
            run_grid.replace(conn, key, enumerate(run["items"]))
        conn.execute("DELETE FROM run_items WHERE run_id=? AND ordinal>=?", (key, len(run["items"])))
    logs = run.get("logs", [])
    saved = run.saved_logs if isinstance(run, LiveRun) else log_count(conn, key)
    if len(logs) > saved:
        append(conn, key, logs[saved:])
        if isinstance(run, LiveRun):
            run.saved_logs = len(logs)


def read_item(conn, key, ordinal, *, brief=False):
    row = conn.execute("SELECT data_json FROM run_items WHERE run_id=? AND ordinal=?", (key, ordinal)).fetchone()
    return _mapped(json.loads(row[0]), _decoder(conn, key, brief=brief))


def hydrate(conn, header, *, view="full"):
    key = header["id"]
    run = LiveRun(header)
    decode = _decoder(conn, key, brief=view in {"queue", "inspection"})
    for name, data in conn.execute("SELECT name,data_json FROM run_fields WHERE run_id=?", (key,)):
        if view in {"queue", "inspection"} and name in {"diagnostics", "scan_selection"}:
            continue
        value = json.loads(data)
        if name == "diagnostics" and isinstance(value, list):
            value = [decode(d) for d in value]
        run[name] = value
    rows = conn.execute("SELECT data_json FROM run_items WHERE run_id=? ORDER BY ordinal", (key,))
    run["items"] = [_mapped(json.loads(row[0]), decode) for row in rows]
    if view != "queue":
        page = log_page(conn, key, 1 if view == "inspection" else None)
        run["logs"] = page["logs"]
        run.saved_logs = len(run["logs"])
        if view == "inspection":
            run["_log_count"] = page["total"]
    return run


def read(conn, key, *, view="full"):
    header = read_header(conn, key)
    return hydrate(conn, header, view=view) if header is not None else None
