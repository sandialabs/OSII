"""Compact search/sort keys for the local queue. Receipts remain authoritative.

Only low-cardinality step facts are shared. The API derives stage and retry
semantics from a representative file with the normal queue functions.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache

SCHEMA = (
    """CREATE TABLE run_patterns(
        pattern INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        facts TEXT NOT NULL, UNIQUE(run_id,facts))""",
    """CREATE TABLE run_grid(
        run_id TEXT NOT NULL, ordinal INTEGER NOT NULL, pattern INTEGER NOT NULL,
        name TEXT NOT NULL, location TEXT, display TEXT, file_id TEXT,
        finished TEXT, started TEXT, original TEXT, identity BLOB,
        PRIMARY KEY(run_id,ordinal),
        FOREIGN KEY(run_id,ordinal) REFERENCES run_items(run_id,ordinal) ON DELETE CASCADE
    ) WITHOUT ROWID""",
    "CREATE INDEX grid_identity ON run_grid(identity)",
    """CREATE INDEX grid_source ON run_fields(run_id,json_extract(data_json,'$.source_tree'))
       WHERE name='selection'""",
    "CREATE INDEX grid_pattern ON run_grid(run_id,pattern,ordinal)",
)


def _facts(item):
    # Omit notes, text, identifiers, errors and diagnostics from the dictionary.
    return json.dumps([
        item.get("status"), item.get("steps"), item.get("extractor"), item.get("synthesizer"),
        item.get("enricher"), item.get("embedder"),
        *(bool(item.get(k)) for k in ("path", "file_id", "error", "extract_error", "synthesis_error",
                                      "enrichment_error", "extraction_variant_id", "synthesis", "enrichment",
                                      "text_ready")),
    ], sort_keys=True, separators=(",", ":"))


def writer(conn, key):
    @lru_cache(maxsize=256)
    def pattern(facts):
        conn.execute("INSERT OR IGNORE INTO run_patterns(run_id,facts) VALUES (?,?)", (key, facts))
        return conn.execute("SELECT pattern FROM run_patterns WHERE run_id=? AND facts=?", (key, facts)).fetchone()[0]

    def row(index, item):
        path = item.get("path")
        rel = item.get("source_relpath")
        location = rel or path
        display = item.get("display")
        label = location or display or "File"
        name = label.replace("\\", "/").rsplit("/", 1)[-1]
        # Keep one copy when display == basename and location == original.
        identity = hashlib.blake2b(json.dumps([item.get("file_id") or path or location or f"{key}:{index}", path]).encode(), digest_size=16).digest()
        return (key, index, pattern(_facts(item)), name, location, display if display != name else None,
                item.get("file_id"), item.get("finished_at"), item.get("started_at"), path if rel else None, identity)
    return row


_INSERT = """INSERT INTO run_grid VALUES (?,?,?,?,?,?,?,?,?,?,?)
    ON CONFLICT(run_id,ordinal) DO UPDATE SET pattern=excluded.pattern,
    name=excluded.name,location=excluded.location,display=excluded.display,file_id=excluded.file_id,
    finished=excluded.finished,started=excluded.started,original=excluded.original,identity=excluded.identity
    WHERE (pattern,name,location,display,file_id,finished,started,original)
    IS NOT (excluded.pattern,excluded.name,excluded.location,excluded.display,excluded.file_id,
            excluded.finished,excluded.started,excluded.original)"""


def replace(conn, key, items):
    encode = writer(conn, key)
    conn.executemany(_INSERT, (encode(i, item) for i, item in items))


def install(conn, *, backfill=True):
    for statement in SCHEMA:
        conn.execute(statement)
    if not backfill:
        return
    for (key,) in conn.execute("SELECT id FROM runs"):
        rows = conn.execute("SELECT ordinal,data_json FROM run_items WHERE run_id=?", (key,))
        replace(conn, key, ((i, json.loads(data)) for i, data in rows))
