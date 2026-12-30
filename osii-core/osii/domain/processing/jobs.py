from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from weakref import WeakValueDictionary

from osii.domain.storage import run_grid, run_records
from osii.domain.storage.job_store import JobOwnershipLost
from osii.domain.storage.run_records import LiveRun as _LiveRun

from .pathing import display_rel


# SQLite retains the history. Avoid keeping every completed run (including
# all file receipts, diagnostics and logs) in each long-lived Python process.
RUNS: WeakValueDictionary[tuple[Path, str], _LiveRun] = WeakValueDictionary()
_MEMORY_RUNS: dict[tuple[None, str], _LiveRun] = {}
RUNS_LOCK = threading.Lock()
_STATE_DB: Path | None = None
_STORE_OVERRIDE = ContextVar('osii_job_store', default=None)
_WORKER_CLAIM = ContextVar('osii_worker_claim', default=None)


def _live_runs():
    return RUNS if _store_path() is not None else _MEMORY_RUNS


def _store_path():
    return _STORE_OVERRIDE.get() or _STATE_DB


@contextmanager
def worker_claim(job):
    """Fence stage/log writes from an old worker after recovery of its job."""
    token = _WORKER_CLAIM.set(job)
    try:
        yield
    finally:
        _WORKER_CLAIM.reset(token)


def _check_writer(conn, key):
    job = _WORKER_CLAIM.get()
    if job and job.get("claim_generation") and job["run_id"] == key:
        if not conn.execute("""SELECT 1 FROM queue_jobs WHERE id=? AND run_id=? AND claim_generation=?
                               AND status IN ('running','pause_requested','cancel_requested')""",
                            (job["id"], key, job["claim_generation"])).fetchone():
            raise JobOwnershipLost("Worker no longer owns this run")


@contextmanager
def using_job_store(root: Path):
    """Bind an explicit local store without changing the process default."""
    token = _STORE_OVERRIDE.set(root.resolve() / 'state' / 'jobs.sqlite3')
    try:
        yield
    finally:
        _STORE_OVERRIDE.reset(token)


def configure_job_store(osii_root: Path) -> Path:
    """Configure the durable operational-state store for this process."""
    global _STATE_DB
    state_dir = osii_root.resolve() / "state"
    if _STORE_OVERRIDE.get() is not None and _STORE_OVERRIDE.get() != state_dir / 'jobs.sqlite3':
        raise ValueError('Requested job store differs from the explicit store context')
    state_dir.mkdir(parents=True, exist_ok=True)
    if _STORE_OVERRIDE.get() is None:
        _STATE_DB = state_dir / "jobs.sqlite3"
    with _connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY,
                data_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS queue_jobs (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT,
                error TEXT,
                worker_id TEXT,
                heartbeat_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_queue_jobs_status_created
              ON queue_jobs(status, created_at);
            CREATE INDEX IF NOT EXISTS idx_queue_jobs_run_created
              ON queue_jobs(run_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS run_aliases (alias TEXT PRIMARY KEY, run_id TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS intake_embeddings (
                run_id TEXT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
                progress_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS workers (
                id TEXT PRIMARY KEY,
                started_at TEXT NOT NULL,
                heartbeat_at TEXT NOT NULL
            );
            """
        )
        run_records.ensure_schema(conn)
        columns = {
            str(row["name"])
            for row in conn.execute("PRAGMA table_info(queue_jobs)").fetchall()
        }
        if "worker_id" not in columns:
            conn.execute("ALTER TABLE queue_jobs ADD COLUMN worker_id TEXT")
        if "heartbeat_at" not in columns:
            conn.execute("ALTER TABLE queue_jobs ADD COLUMN heartbeat_at TEXT")
    return _store_path()


def _connection() -> sqlite3.Connection:
    if _store_path() is None:
        raise RuntimeError("Job store is not configured. Call configure_job_store first.")
    conn = sqlite3.connect(_store_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _write_run(conn: sqlite3.Connection, run: dict) -> None:
    run_records.write(conn, run, _now())


def run_header(run_id: str, *, with_scan=False) -> dict | None:
    """Worker metadata only. Do not pass this projection to save_run."""
    if _store_path() is None:
        return get_run(run_id)
    with closing(_connection()) as conn:
        conn.execute("BEGIN")
        run = run_records.read_header(conn, run_id)
        if run and with_scan:
            row = conn.execute("SELECT data_json FROM run_fields WHERE run_id=? AND name='scan_selection'",
                               (run_id,)).fetchone()
            if row:
                run["scan_selection"] = json.loads(row[0])
        return run


def pending_items(run, expected):
    if _store_path() is None:
        for i, item in enumerate(run["items"]):
            if item.get("status") not in {"done", "partial", "error", "metadata_only"}:
                yield i, item
        return
    with closing(_connection()) as conn:
        count = conn.execute("SELECT count(*) FROM run_items WHERE run_id=?", (run["id"],)).fetchone()[0]
        if count != expected:
            raise ValueError("Run file count differs from the queued selection")
        start = 0
        while start < count:
            page = run_records.pending_page(conn, run["id"], start)
            if not page:
                return
            yield from page
            start = page[-1][0] + 1


def verified_sources(run, paths):
    if _store_path() is None:
        return {path: item["file_id"] for path, item in zip(paths, run["items"])
                if item.get("file_id") and (item.get("steps") or {}).get("source") != "error"}
    with closing(_connection()) as conn:
        rows = conn.execute("""SELECT ordinal,json_extract(data_json,'$.file_id') FROM run_items
            WHERE run_id=? AND json_extract(data_json,'$.steps.source') IS NOT 'error'
            ORDER BY ordinal""", (run["id"],))
        return {paths[i]: file_id for i, file_id in rows if file_id}



def update_run_header(run: dict, **updates) -> None:
    run.update(updates)
    if _store_path() is not None:
        with closing(_connection()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            _check_writer(conn, run["id"])
            run_records.patch_header(conn, run["id"], _now(), **updates)


def save_item(run: dict, index: int, item: dict, **metadata) -> None:
    """Publish one stage and the counter together, leaving other files and controls alone."""
    if _store_path() is None:
        return
    with closing(_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        _check_writer(conn, run["id"])
        run_records.checkpoint(conn, run["id"], index, item)
        run_records.patch_header(conn, run["id"], _now(), completed=run["completed"], **metadata)


def save_index_progress(run, report, *, full_index):
    """Checkpoint changed outcomes from a standalone index worker's cumulative report."""
    key = run["id"]
    updates = {"embedding_target": report["identity"]}
    progress = {k: v for k, v in report.items() if k != "identity"}
    changed = []
    if full_index:
        finished = set(report.get("completed_file_ids", []))
        updates["completed"] = len(finished)
        for index, item in enumerate(run["items"]):
            file_id = item.get("file_id")
            error = report["failures"].get(file_id)
            status = "done" if file_id in finished else "error" if file_id in report["failures"] else "pending"
            if item.get("status") != status or item.get("error") != error:
                changed.append((index, {**item, "status": status, "error": error}))
    with closing(_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        _check_writer(conn, key)
        run_records.patch_header(conn, key, _now(), **updates)
        run_records.write_field(conn, key, "indexing_progress", progress)
        for index, item in changed:
            run_records.checkpoint(conn, key, index, item)
    for index, item in changed:
        run["items"][index] = item


def save_run(run: dict) -> None:
    if _store_path() is None:
        return
    with closing(_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        _check_writer(conn, run["id"])
        _write_run(conn, run)


def intake_embedding_receipt(run_id: str) -> dict | None:
    with closing(_connection()) as conn:
        conn.execute("BEGIN")
        return run_records.read_embeddings(conn, run_id)


def _owns_queue_claim(conn, job, *, allow_stop_requested=False):
    row = conn.execute("SELECT worker_id, started_at, status FROM queue_jobs WHERE id = ?", (job["id"],)).fetchone()
    allowed = {"running", "pause_requested", "cancel_requested"} if allow_stop_requested else {"running"}
    return bool(row and row["worker_id"] == job["worker_id"] and row["started_at"] == job["started_at"] and row["status"] in allowed)


def intake_embedding_should_stop(job: dict) -> bool:
    with closing(_connection()) as conn:
        return not _owns_queue_claim(conn, job)


def save_intake_embedding_receipt(run_id: str, receipt: dict, job: dict, *, changed=None) -> None:
    with _connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not _owns_queue_claim(conn, job, allow_stop_requested=True):
            raise RuntimeError("The embedding worker lost ownership of this run")
        run_records.write_embeddings(conn, run_id, receipt, changed)


def append_log(run_id: str, message: str) -> None:
    line = f"[{datetime.now(UTC):%H:%M:%S}] {message}"
    with RUNS_LOCK:
        run = _live_runs().get((_store_path(), run_id))
        if _store_path() is not None:
            with closing(_connection()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                _check_writer(conn, run_id)
                if not conn.execute("UPDATE runs SET updated_at=? WHERE id=?", (_now(), run_id)).rowcount:
                    return
                run_records.append(conn, run_id, [line])
        if run is not None:
            run["logs"].append(line)
            run.saved_logs += 1


def read_logs(run_id: str, limit=None, before=None):
    if _store_path() is None:
        from .run_inspection import log_page
        run = get_run(run_id)
        return log_page(run_id, run["logs"], limit, before) if run else None
    with closing(_connection()) as conn:
        conn.execute("BEGIN")
        if conn.execute("SELECT 1 FROM runs WHERE id=?", (run_id,)).fetchone():
            return run_records.log_page(conn, run_id, limit, before)
    return None


def create_run_record(
    files: list[Path],
    shared_root: Path,
    upload_root: Path,
    *,
    osii_root: Path | None = None,
    run_id: str | None = None,
    displays: dict[str, str] | None = None,
) -> dict:
    if osii_root is not None:
        configure_job_store(osii_root)

    run_id = run_id or uuid.uuid4().hex
    items = [
        {
            "path": str(p),
            "display": (displays[str(p)] if displays is not None
                        else display_rel(p, shared_root, upload_root)),
            "status": "pending",
            "artifact": None,
            "datacard": None,
            "error": None,
        }
        for p in files
    ]
    run = _LiveRun({
        "id": run_id,
        "status": "pending",
        "created_at": _now(),
        "started_at": None,
        "finished_at": None,
        "completed": 0,
        "total": len(items),
        "items": items,
        "logs": [],
        "manifest_name": None,
        "manifest_path": None,
        "error": None,
    })
    with RUNS_LOCK:
        existing = _load_run(run_id)
        if existing is not None:
            return existing
        _live_runs()[_store_path(), run_id] = run
        save_run(run)
    return run


def _load_run(run_id: str) -> dict | None:
    if _store_path() is None:
        return None
    with closing(_connection()) as conn:
        conn.execute("BEGIN")
        return run_records.read(conn, run_id)


def _latest_queue_state(run_id: str, conn=None) -> dict | None:
    if _store_path() is None:
        return None
    if conn is None:
        with closing(_connection()) as reader:
            return _latest_queue_state(run_id, reader)
    row = conn.execute("""SELECT status, finished_at, error FROM queue_jobs
        WHERE run_id=? ORDER BY created_at DESC LIMIT 1""", (run_id,)).fetchone()
    return dict(row) if row else None


def _reconcile_terminal_queue_state(run: dict, *, persist=True, conn=None) -> dict:
    """Keep the user-facing run truthful when the worker fails outside its task."""
    # Before batch publication cleared attempt errors, a recovered task could
    # report both a saved result and a stale failure. Normalize only the read
    # view of completed batch jobs. Retain the original message for debugging.
    if (run.get("workflow") == "tool" and run.get("batch_progress")
            and run.get("status") == "done" and not run.get("error")):
        for item in run.get("items") or []:
            if item.get("status") == "done" and item.get("error"):
                item.setdefault("diagnostics", []).append({
                    "phase": run.get("error_phase") or "tool",
                    "error": item["error"], "recovered": True,
                })
                item["error"] = None
                run["error_phase"] = None
    queue = _latest_queue_state(str(run["id"]), conn)
    if queue is None:
        return run

    queue_status = str(queue["status"])
    current_status = str(run.get("status") or "")
    changed = False
    if queue_status == "error" and current_status not in {"done", "error", "cancelled"}:
        detail = str(queue.get("error") or "The processing worker stopped unexpectedly.")
        run["status"] = "error"
        run["control_state"] = "error"
        run["error"] = detail
        run["error_phase"] = run.get("error_phase") or "processing worker"
        run["finished_at"] = queue.get("finished_at") or _now()
        log_line = f"Worker error: {detail}"
        if not any(log_line in line for line in run.get("logs", [])):
            timestamp = datetime.now(UTC).strftime("%H:%M:%S")
            run.setdefault("logs", []).append(f"[{timestamp}] {log_line}")
        changed = True
    elif queue_status == "cancelled" and current_status not in {"done", "error", "cancelled"}:
        run["status"] = "cancelled"
        run["control_state"] = "cancelled"
        run["finished_at"] = queue.get("finished_at") or _now()
        changed = True

    if changed and persist:
        save_run(run)
    return run


def get_run(run_id: str, *, cache: bool = True) -> dict | None:
    with RUNS_LOCK:
        # API and worker are separate host processes. The durable store is the
        # shared authority; a process-local cache can otherwise leave Activity
        # showing a run as pending after the worker has already completed it.
        run = _load_run(run_id)
        if run is not None:
            run = _reconcile_terminal_queue_state(run)
            # A dashboard read should not replace a worker's live record.
            if cache:
                _live_runs()[_store_path(), run_id] = run
            return run
        return _live_runs().get((_store_path(), run_id))


def list_runs(*, limit: int = 100) -> list[dict]:
    if _store_path() is None:
        return []
    with closing(_connection()) as conn:
        conn.execute("BEGIN")
        rows = conn.execute(
            "SELECT data_json FROM runs ORDER BY updated_at DESC LIMIT ?", (max(1, min(limit, 500)),)
        )
        runs = [run_records.hydrate(conn, json.loads(row[0])) for row in rows]
    return [_reconcile_terminal_queue_state(run) for run in runs]


def iter_queue_runs():
    """Read the full durable history without changing records or loading job inputs."""
    if _store_path() is None:
        return
    with closing(_connection()) as conn:
        for header, status in queue_headers(conn):
            yield run_records.hydrate(conn, header, view="queue"), status


def queue_headers(conn):
    rows = conn.execute(
        """
        SELECT r.data_json,
               q.status AS queue_status, q.finished_at,
               json_extract(q.options_json, '$.method_kind') AS method_kind
        FROM runs r
        LEFT JOIN queue_jobs q ON q.id = (
            SELECT id FROM queue_jobs WHERE run_id = r.id
            ORDER BY created_at DESC LIMIT 1
        )
        """
    )
    for row in rows:
        run = json.loads(row["data_json"])
        status = row["queue_status"]
        if status in {"error", "cancelled"} and run.get("status") not in {"done", "error", "cancelled"}:
            run.update(status=status, finished_at=row["finished_at"])
        if row["method_kind"]:
            run["processor_kind"] = row["method_kind"]
        yield run, status



def recent_tool_runs(tool: str, method: str, *, offset: int = 0, limit: int = 40) -> list[dict]:
    """Recent work across all scopes of the active library, without hydrating runs."""
    if _store_path() is None:
        return []
    # Filter before limiting so unrelated intake jobs cannot hide older work.
    # Older wikis predate the recorded action and have a reducer or method ID.
    condition = {
        "ask": "question IS NOT NULL",
        "wiki": """action = 'wiki.write' OR json_extract(r.data_json, '$.batch_progress.reduction') = 'wiki'
                   OR processor IN ('toolbox.readable-wiki', 'toolbox.concept-entity-wiki')""",
        "metadata": "action = 'metadata.suggest' OR processor = 'core.document-metadata'",
        "processor": "processor = :method AND question IS NULL",
        "summary": "json_extract(r.data_json, '$.operation') = 'synthesis'",
        "read": """workflow = 'intake' AND json_extract(r.data_json, '$.operations.extract')
                   AND NOT json_extract(r.data_json, '$.operations.embed')
                   AND json_extract(r.data_json, '$.operations.synthesize') IS NULL
                   AND json_extract(r.data_json, '$.operations.enrich') IS NULL""",
        "index": "label = 'Full index rebuild'",
        "ocr": """workflow = 'library' AND json_extract(r.data_json, '$.operations.extract')
                  AND json_extract(r.data_json, '$.total') = 1
                  AND json_extract(r.data_json, '$.operations.extractor_overrides') IS NOT NULL""",
    }[tool]
    with closing(_connection()) as conn:
        rows = conn.execute(f"""
            SELECT r.id, r.updated_at AS updated,
                   json_extract(r.data_json, '$.tool_id') AS processor,
                   json_extract(r.data_json, '$.tool_label') AS label,
                   json_extract(r.data_json, '$.tool_action') AS action,
                   json_extract(r.data_json, '$.workflow') AS workflow,
                   json_extract(r.data_json, '$.study_question') AS question,
                   json_extract(r.data_json, '$.scope') AS scope,
                   json_extract(r.data_json, '$.status') AS status,
                   json_extract(r.data_json, '$.total') AS total,
                   CASE WHEN :tool IN ('ocr','read') THEN (
                       SELECT json_extract(item.data_json, '$.file_id') FROM run_items item
                       WHERE item.run_id = r.id AND item.ordinal = 0
                   ) END AS file_id,
                   CASE WHEN :tool = 'processor' THEN (
                       SELECT coalesce(json_extract(item.data_json, '$.enrichment.filename'),
                                       json_extract(item.data_json, '$.enrichment.data_path'))
                       FROM run_items item WHERE item.run_id = r.id AND item.ordinal = 0
                   ) END AS product
            FROM runs r WHERE {condition}
            ORDER BY r.updated_at DESC, r.id LIMIT :limit OFFSET :offset
        """, {"tool": tool, "method": method, "limit": limit, "offset": offset}).fetchall()
    items = []
    for row in rows:
        scope = json.loads(row["scope"]) if row["scope"] else None
        if not scope and row["file_id"] and row["total"] == 1:
            scope = {"scope_type": "object", "file_id": row["file_id"]}
        items.append({
            "id": row["id"], "updated": row["updated"], "scope": scope,
            "status": row["status"], "method": row["processor"],
            "title": row["question"] or row["label"], "total": row["total"],
            "file": (row["product"].replace("\\", "/").split("/")[-1]
                     if isinstance(row["product"], str) else None),
        })
    return items


def recent_analyses(scope: dict) -> list[dict]:
    """Newest successful run for each recent question in this exact scope."""
    if _store_path() is None:
        return []
    with closing(_connection()) as conn:
        rows = conn.execute("""
            WITH results AS (
                SELECT id, updated_at, json_extract(data_json, '$.study_question') AS question
                FROM runs
                WHERE json_extract(data_json, '$.status') = 'done'
                  AND json_extract(data_json, '$.study_result.evidence.revision') IS NOT NULL
                  AND json_extract(data_json, '$.scope.scope_type') = ?
                  AND json_extract(data_json, '$.scope.collection_id') IS ?
                  AND json_extract(data_json, '$.scope.folder_id') IS ?
                  AND json_extract(data_json, '$.scope.file_id') IS ?
                  AND json_extract(data_json, '$.scope.selection') IS ?
            ), ranked AS (
                SELECT *, row_number() OVER (PARTITION BY question ORDER BY updated_at DESC, id) AS n
                FROM results
            )
            SELECT id, question FROM ranked WHERE n = 1 ORDER BY updated_at DESC LIMIT 12
        """, (scope["scope_type"], scope.get("collection_id"), scope.get("folder_id"),
              scope.get("file_id"), scope.get("selection")))
        return [dict(row) for row in rows]


def queue_activity() -> dict:
    """Read live queue state without loading historical runs or original files."""
    activity = {"running": 0, "queued": 0, "paused": 0, "runs": []}
    if _store_path() is None:
        return activity
    with closing(_connection()) as conn:
        conn.execute("BEGIN")
        counts = conn.execute("""
            SELECT status, COUNT(*) AS count FROM queue_jobs
            WHERE status IN ('queued', 'paused', 'running', 'pause_requested', 'cancel_requested')
            GROUP BY status
        """)
        for row in counts:
            status = row["status"]
            activity[status if status in {"queued", "paused"} else "running"] += row["count"]
        if not activity["running"]:
            return activity
        rows = conn.execute("""
            SELECT q.run_id, q.status,
                   COALESCE(json_extract(r.data_json, '$.processing_flow.name'),
                            json_extract(r.data_json, '$.tool_label'),
                            json_extract(r.data_json, '$.tool_id'),
                            CASE json_extract(r.data_json, '$.workflow')
                                WHEN 'intake' THEN 'Intake'
                                ELSE 'Processing run'
                            END) AS title,
                   COALESCE(json_extract(r.data_json, '$.batch_progress.completed_documents'),
                            json_extract(r.data_json, '$.completed')) AS completed,
                   COALESCE(json_extract(r.data_json, '$.batch_progress.documents'),
                            json_extract(r.data_json, '$.total')) AS total,
                   json_extract(r.data_json, '$.indexing_status') = 'running'
                       OR COALESCE(json_array_length(e.progress_json, '$.running'), 0) > 0 AS embedding,
                   (SELECT json_object('file', json_extract(item.data_json, '$.display'),
                                       'stage', COALESCE(json_extract(r.data_json, '$.study_progress.phase'),
                                                         json_extract(item.data_json, '$.current_step')))
                    FROM run_items AS item
                    WHERE item.run_id=r.id AND item.status='running' ORDER BY ordinal
                    LIMIT 1) AS current_file
            FROM queue_jobs AS q
            JOIN runs AS r ON r.id = q.run_id
            LEFT JOIN intake_embeddings AS e ON e.run_id = q.run_id
            WHERE q.status IN ('running', 'pause_requested', 'cancel_requested')
            ORDER BY q.started_at, q.id
            LIMIT 3
        """)
        for row in rows:
            run = dict(row)
            current = json.loads(run.pop("current_file") or "{}")
            activity["runs"].append({
                **run,
                "embedding": bool(run["embedding"]),
                "file": (current.get("file") or "").replace("\\", "/").rsplit("/", 1)[-1] or None,
                "stage": current.get("stage"),
            })
    return activity


def _active_scan(conn):
    return conn.execute("""
        SELECT run_id FROM queue_jobs
        WHERE status IN ('queued','running','paused','pause_requested','cancel_requested')
        AND json_extract(options_json, '$.job_kind')='metadata_scan'
    """).fetchone()


def enqueue_metadata_scan(root: Path, source: Path) -> dict:
    """A single live scan per library, with no enumeration on the API thread."""
    with _connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = _active_scan(conn)
        if existing:
            return {"run_id": existing[0], "existing": True}
        run_id = uuid.uuid4().hex
        now = _now()
        run = {
            "id": run_id, "workflow": "scan", "operation": "scan", "tool_label": "Scan metadata",
            "scope": {"scope_type": "root"}, "status": "queued", "created_at": now,
            "items": [], "logs": ["Queued a metadata scan of the library folder."],
            "scan": {"source": str(source)}, "completed": 0, "total": None,
        }
        payload = {"job_kind": "metadata_scan", "osii_store": str(root), "source": str(source)}
        _write_run(conn, run)
        run_records.enqueue(conn, uuid.uuid4().hex, run_id, payload, now)
    return {"run_id": run_id, "existing": False}


def scan_progress(job: dict, progress: dict | None = None, *, final: bool = False) -> bool:
    """Publish only while this worker still owns the scan. Never overwrite controls."""
    with closing(_connection()) as conn, conn:
        if progress is not None:
            conn.execute("BEGIN IMMEDIATE")
        running = _owns_queue_claim(conn, job)
        if not running and not (final and _owns_queue_claim(conn, job, allow_stop_requested=True)):
            return False
        if progress is not None:
            run = json.loads(conn.execute("SELECT data_json FROM runs WHERE id=?", (job["run_id"],)).fetchone()[0])
            if running:
                run.update(status="running", started_at=run.get("started_at") or _now())
            run["scan"].update(progress, updated_at=_now())
            run["completed"] = progress.get("files", 0)
            run_records.patch_header(conn, job["run_id"], _now(), **run)
        return running


def enqueue_run(run_id: str, payload: dict[str, Any], *, job_id: str | None = None, alias: str | None = None) -> dict:
    job_id = job_id or uuid.uuid4().hex
    now = _now()
    with _connection() as conn:
        run_records.enqueue(conn, job_id, run_id, payload, now)
        if alias:
            conn.execute("INSERT INTO run_aliases VALUES(?, ?) ON CONFLICT(alias) DO UPDATE SET run_id=excluded.run_id", (alias, run_id))
    return {"id": job_id, "run_id": run_id, "status": "queued", "created_at": now}


def resolve_run_alias(alias: str) -> str | None:
    with _connection() as conn:
        row = conn.execute("SELECT run_id FROM run_aliases WHERE alias=?", (alias,)).fetchone()
    return row["run_id"] if row else None


def register_worker(worker_id: str) -> None:
    now = _now()
    with _connection() as conn:
        conn.execute(
            """
            INSERT INTO workers(id, started_at, heartbeat_at) VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET heartbeat_at=excluded.heartbeat_at
            """,
            (worker_id, now, now),
        )


def heartbeat_worker(worker_id: str) -> None:
    with _connection() as conn:
        conn.execute(
            "UPDATE workers SET heartbeat_at = ? WHERE id = ?",
            (_now(), worker_id),
        )


def unregister_worker(worker_id: str) -> None:
    with _connection() as conn:
        conn.execute("DELETE FROM workers WHERE id = ?", (worker_id,))


def worker_status(*, stale_after_seconds: float = 15.0) -> dict[str, Any]:
    if _store_path() is None:
        return {
            "available": False,
            "detail": "The processing job store is not configured.",
            "last_heartbeat": None,
        }
    with _connection() as conn:
        row = conn.execute(
            "SELECT id, heartbeat_at FROM workers ORDER BY heartbeat_at DESC LIMIT 1"
        ).fetchone()
    if row is None:
        return {
            "available": False,
            "detail": "No intake worker has registered.",
            "last_heartbeat": None,
        }
    try:
        age = max(
            0.0,
            datetime.now(UTC).timestamp()
            - datetime.fromisoformat(str(row["heartbeat_at"])).timestamp(),
        )
    except ValueError:
        age = stale_after_seconds + 1
    available = age <= stale_after_seconds
    return {
        "available": available,
        "detail": (
            "The intake worker is responding."
            if available
            else f"The intake worker has not responded for {round(age)} seconds."
        ),
        "last_heartbeat": row["heartbeat_at"],
    }


def heartbeat_queue_job(job_id: str, worker_id: str) -> None:
    with _connection() as conn:
        conn.execute(
            """
            UPDATE queue_jobs SET heartbeat_at = ?
            WHERE id = ? AND worker_id = ? AND status IN ('running', 'pause_requested', 'cancel_requested')
            """,
            (_now(), job_id, worker_id),
        )


def claim_next_queue_job(worker_id: str = "legacy-worker") -> dict | None:
    """Claim one queued job atomically; safe when multiple local workers run."""
    with _connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """SELECT q.*, i.payload_json FROM queue_jobs q JOIN queue_inputs i ON i.job_id=q.id
            WHERE status = 'queued' ORDER BY created_at LIMIT 1"""
        ).fetchone()
        if row is None:
            conn.commit()
            return None
        started_at = _now()
        generation = uuid.uuid4().hex
        conn.execute(
            """
            UPDATE queue_jobs
            SET status = 'running', started_at = ?, worker_id = ?, heartbeat_at = ?, claim_generation=?
            WHERE id = ?
            """,
            (started_at, worker_id, started_at, generation, row["id"]),
        )
        conn.commit()
    return {
        "id": row["id"],
        "run_id": row["run_id"],
        "payload": json.loads(row["payload_json"]),
        "status": "running",
        "created_at": row["created_at"],
        "started_at": started_at,
        "worker_id": worker_id,
        "claim_generation": generation,
    }


def _cancel_pending(conn, run_id):
    affected = conn.execute("SELECT ordinal,data_json FROM run_items WHERE run_id=? AND status IN ('pending','running')", (run_id,))
    run_grid.replace(conn, run_id, ((i, {**json.loads(raw), "status": "cancelled"}) for i, raw in affected))
    conn.execute("""UPDATE run_items SET status='cancelled', data_json=json_set(data_json, '$.status','cancelled')
                    WHERE run_id=? AND status IN ('pending','running')""", (run_id,))


def recover_stale_queue_jobs(*, stale_after_seconds: float = 15.0) -> list[str]:
    """Recover jobs whose owning worker disappeared or stopped heartbeating."""
    cutoff = time.time() - max(0.0, stale_after_seconds)
    recovered: list[str] = []
    with _connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            """
            SELECT id, run_id, status, worker_id, heartbeat_at, started_at
            FROM queue_jobs
            WHERE status IN ('running', 'pause_requested', 'cancel_requested')
            """
        ).fetchall()
        worker_rows = conn.execute(
            "SELECT id, heartbeat_at FROM workers"
        ).fetchall()
        active_workers = {}
        for worker in worker_rows:
            try:
                active_workers[str(worker["id"])] = datetime.fromisoformat(
                    str(worker["heartbeat_at"])
                ).timestamp()
            except ValueError:
                active_workers[str(worker["id"])] = 0.0
        for row in rows:
            owner = str(row["worker_id"] or "")
            heartbeat = str(row["heartbeat_at"] or row["started_at"] or "")
            try:
                job_heartbeat = datetime.fromisoformat(heartbeat).timestamp()
            except ValueError:
                job_heartbeat = 0.0
            if owner and active_workers.get(owner, 0.0) > cutoff and job_heartbeat > cutoff:
                continue
            status = str(row["status"])
            if status == "cancel_requested":
                next_status = "cancelled"
                conn.execute(
                    """
                    UPDATE queue_jobs
                    SET status = 'cancelled', finished_at = ?, worker_id = NULL, heartbeat_at = NULL
                    WHERE id = ?
                    """,
                    (_now(), row["id"]),
                )
            elif status == "pause_requested":
                next_status = "paused"
                conn.execute(
                    """
                    UPDATE queue_jobs
                    SET status = 'paused', worker_id = NULL, heartbeat_at = NULL
                    WHERE id = ?
                    """,
                    (row["id"],),
                )
            else:
                next_status = "queued"
                conn.execute(
                    """
                    UPDATE queue_jobs
                    SET status = 'queued', started_at = NULL, finished_at = NULL,
                        error = NULL, worker_id = NULL, heartbeat_at = NULL
                    WHERE id = ?
                    """,
                    (row["id"],),
                )
            run_id = str(row["run_id"])
            recovered.append(run_id)
            if run_records.read_header(conn, run_id) is None:
                continue
            updates = dict(status=next_status, control_state=next_status if next_status != "queued" else "running")
            if next_status == "cancelled":
                updates["finished_at"] = _now()
                _cancel_pending(conn, run_id)
            elif next_status == "queued":
                affected = conn.execute("SELECT ordinal,data_json FROM run_items WHERE run_id=? AND status='running'", (run_id,))
                run_grid.replace(conn, run_id, ((i, dict(json.loads(raw), status="pending", started_at=None, finished_at=None))
                                               for i, raw in affected))
                conn.execute("""UPDATE run_items SET status='pending',
                    data_json=json_set(data_json, '$.status','pending', '$.started_at',NULL,
                                      '$.finished_at',NULL, '$.duration_seconds',NULL)
                    WHERE run_id=? AND status='running'""", (run_id,))
                run_records.append(conn, run_id, [
                    f"[{datetime.now(UTC):%H:%M:%S}] The previous worker stopped unexpectedly. "
                    "The unfinished run was returned to the queue."
                ])
            run_records.patch_header(conn, run_id, _now(), **updates)
    return recovered


def complete_queue_job(job_id: str, *, error: str | None = None) -> None:
    with _connection() as conn:
        conn.execute(
            """
            UPDATE queue_jobs SET status = ?, finished_at = ?, error = ?,
                worker_id = NULL, heartbeat_at = NULL
            WHERE id = ?
            """,
            ("error" if error else "done", _now(), error, job_id),
        )


def pause_queue_job(job_id: str) -> None:
    with _connection() as conn:
        conn.execute(
            "UPDATE queue_jobs SET status = 'paused', worker_id = NULL, heartbeat_at = NULL WHERE id = ?",
            (job_id,),
        )


def cancel_queue_job(job_id: str) -> None:
    with _connection() as conn:
        conn.execute(
            """
            UPDATE queue_jobs SET status = 'cancelled', finished_at = ?,
                worker_id = NULL, heartbeat_at = NULL
            WHERE id = ?
            """,
            (_now(), job_id),
        )


def queue_status_for_run(run_id: str) -> str | None:
    with _connection() as conn:
        row = conn.execute(
            "SELECT status FROM queue_jobs WHERE run_id = ? ORDER BY created_at DESC LIMIT 1",
            (run_id,),
        ).fetchone()
    return str(row["status"]) if row else None


def can_resume_embeddings(run: dict) -> bool:
    if run.get("status") not in {"done", "error"} or run.get("workflow") not in {"intake", "library"}:
        return False
    if not (run.get("operations") or {}).get("embed"):
        return False
    if run.get("indexing_status") == "error":
        return run.get("file_processing_status") == "done" or run.get("status") == "done"
    if run.get("indexing_status") not in {None, "pending", "queued"}:
        return False
    # Older intake could stop after processing every file and before indexing.
    # Its successful file receipts suffice for an embedding-only recovery.
    items = run.get("items", [])
    return (
        all(item.get("status") in {"done", "partial", "metadata_only", "error"} for item in items)
        and any(item.get("status") in {"done", "partial"} and item.get("file_id") for item in items)
    )


RETRY_STAGES = {"retry-reading": "extraction", "retry-synthesis": "synthesizer", "retry-enrichment": "enricher"}


def matches_retry_stage(item, stage):
    if not (item.get("path") or (item.get("file_id") and item.get("stamp"))) or item.get("status") not in {"error", "partial"}:
        return False
    steps = item.get("steps") or {}
    return stage is None or (
        stage == "extraction" and (
            steps.get("source") == "error" or steps.get("extraction") in {"error", "partial"} or item.get("extract_error")
        )
    ) or steps.get(stage) == "error"


def control_run(run_id: str, action: str) -> dict:
    """Persist a cooperative pause, resume, cancel, or retry request."""
    stage = RETRY_STAGES.get(action)
    if action not in {"pause", "resume", "cancel", "retry", "retry-embeddings", *RETRY_STAGES}:
        raise ValueError("Unknown queue action")
    retry = action == "retry" or action == "retry-embeddings" or stage is not None
    with closing(_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        run = run_records.read_header(conn, run_id)
        if run is None:
            raise KeyError("run not found")
        row = conn.execute(
            "SELECT id, status FROM queue_jobs WHERE run_id = ? ORDER BY created_at DESC LIMIT 1", (run_id,)
        ).fetchone()
        if row is None:
            raise ValueError("this run is not managed by the durable processing queue")
        queue_status = row["status"]
        # Keep terminal worker errors retryable even before a dashboard read.
        if queue_status in {"error", "cancelled"} and run["status"] not in {"done", "error", "cancelled"}:
            run["status"] = queue_status
        embedding_retry = stage is None and retry and run.get("indexing_status") == "error" and (
            run.get("file_processing_status") == "done" or run.get("status") == "done"
        )
        if action == "retry-embeddings":
            receipt = run if run.get("indexing_status") == "error" else run_records.read(conn, run_id, view="queue")
            embedding_retry = can_resume_embeddings(receipt)
            if not embedding_retry:
                raise ValueError("No completed file processing is available to resume embeddings for this run")
        candidates = []
        if retry and not embedding_retry:
            # Keep diagnostic references intact. No need to decode tracebacks
            # or touch a successful file to reset one failed stage.
            candidates = [(i, json.loads(data)) for i, data in conn.execute(
                "SELECT ordinal,data_json FROM run_items WHERE run_id=? AND status IN ('error','partial')",
                (run_id,))]
        file_retry = run.get("workflow") in {"intake", "library"} and any(
            matches_retry_stage(item, stage) for _, item in candidates
        )
        if stage and not file_retry:
            raise ValueError("This run has no files with a failure in the selected stage")
        if run.get("status") == "cancelled" or (run.get("status") == "done" and not (embedding_retry or file_retry)):
            raise ValueError(f"cannot {action} a {run.get('status')} run")
        if run.get("status") == "error" and not retry:
            raise ValueError("a failed run can be retried; it does not need cancellation")

        if retry:
            if run.get("workflow") == "scan" and _active_scan(conn):
                raise ValueError("Finish or cancel the other metadata scan before retrying.")
            if action == "retry-embeddings":
                requested = conn.execute("SELECT json_extract(options_json,'$.build_embeddings') FROM queue_jobs WHERE id=?",
                                         (row["id"],)).fetchone()[0]
                if not requested:
                    raise ValueError("Embeddings were not requested by this run")
            if not ((embedding_retry or file_retry) and queue_status in {"done", "error"}) and (
                queue_status != "error" or run.get("status") != "error"
            ):
                raise ValueError("only a failed run can be retried")
            if file_retry:
                # Recovered files may acquire IDs that were absent from the first
                # embedding pass. Recompute membership, retaining vector checkpoints.
                conn.execute("DELETE FROM run_fields WHERE run_id=? AND name='indexing_file_ids'", (run_id,))
                run["file_processing_status"] = "pending"
                run["error_phase"] = None
                run["retry_stage"] = stage or "all"
                if run.get("operations", {}).get("embed"):
                    run["indexing_status"] = "pending"
                    run["indexing_error"] = None
            if embedding_retry:
                # Older workers left failed embedding phases marked done. Their
                # original-file results are still complete and must be retained.
                run["error_phase"] = "embedding"
                run["file_processing_status"] = "done"
                run["indexing_status"] = "queued"
                run["indexing_error"] = None
                run["retry_stage"] = "embedding"
            conn.execute(
                """
                UPDATE queue_jobs
                SET status = 'queued', started_at = NULL, finished_at = NULL,
                    error = NULL, worker_id = NULL, heartbeat_at = NULL
                WHERE id = ?
                """,
                (row["id"],),
            )
            run["status"] = "queued"
            run["control_state"] = "running"
            run["error"] = None
            if not embedding_retry:
                run["error_phase"] = None
            run["finished_at"] = None
            for ordinal, item in candidates:
                if (matches_retry_stage(item, stage) if file_retry else item.get("status") == "error") and run.get("error_phase") != "embedding":
                    if file_retry and item.get("status") == "partial" and item.get("extraction_variant_id") and not item.get("extract_error"):
                        item["retry_extraction_id"] = item["extraction_variant_id"]
                    if stage == "extraction" or (stage is None and item.get("extract_error")):
                        item.pop("text_ready", None)
                        item.pop("retry_extraction_id", None)
                    item["status"] = "pending"
                    item["error"] = None
                    item["started_at"] = None
                    item["finished_at"] = None
                    item["duration_seconds"] = None
                    run_grid.replace(conn, run_id, [(ordinal, item)])
                    conn.execute("UPDATE run_items SET status='pending',data_json=? WHERE run_id=? AND ordinal=?",
                                 (json.dumps(item, separators=(",", ":")), run_id, ordinal))
            run["completed"] = conn.execute("""SELECT count(*) FROM run_items WHERE run_id=?
                AND status IN ('done','partial','metadata_only','error')""", (run_id,)).fetchone()[0]
        elif action == "pause":
            if queue_status == "paused":
                return {"run_id": run_id, "status": "paused", "queue_status": "paused"}
            if queue_status == "queued":
                conn.execute("UPDATE queue_jobs SET status = 'paused' WHERE id = ?", (row["id"],))
                run["status"] = "paused"
                run["control_state"] = "paused"
            elif queue_status == "running":
                conn.execute("UPDATE queue_jobs SET status = 'pause_requested' WHERE id = ?", (row["id"],))
                run["status"] = "pausing"
                run["control_state"] = "pause_requested"
            else:
                raise ValueError(f"cannot pause a {queue_status} run")
        elif action == "resume":
            if queue_status != "paused":
                raise ValueError(f"cannot resume a {queue_status} run")
            conn.execute(
                "UPDATE queue_jobs SET status = 'queued', finished_at = NULL, error = NULL WHERE id = ?",
                (row["id"],),
            )
            run["status"] = "queued"
            run["control_state"] = "running"
            run["finished_at"] = None
        else:
            if queue_status in {"done", "error", "cancelled"}:
                raise ValueError(f"cannot cancel a {queue_status} run")
            if queue_status in {"running", "pause_requested"}:
                conn.execute("UPDATE queue_jobs SET status = 'cancel_requested' WHERE id = ?", (row["id"],))
                run["status"] = "cancelling"
                run["control_state"] = "cancel_requested"
            else:
                conn.execute(
                    "UPDATE queue_jobs SET status = 'cancelled', finished_at = ? WHERE id = ?",
                    (_now(), row["id"]),
                )
                run["status"] = "cancelled"
                run["control_state"] = "cancelled"
                run["finished_at"] = _now()
                _cancel_pending(conn, run_id)

        if retry:
            timestamp = datetime.now(UTC).strftime("%H:%M:%S")
            message = "Embeddings queued from saved text." if embedding_retry else "Retry requested. Completed files will not be repeated."
            if run.get("workflow") == "scan":
                message = "Retry requested for unfinished folders."
            run_records.append(conn, run_id, [f"[{timestamp}] {message}"])
        # Make the new run receipt and claimable queue row visible together.
        run_records.patch_header(conn, run_id, _now(), **run)
    return {
        "run_id": run_id,
        "status": run["status"],
        "queue_status": "queued" if retry or action == "resume" else (
            "paused" if run["status"] == "paused" else queue_status
        ),
    }


def list_queue_jobs(*, limit: int = 100) -> list[dict]:
    if _store_path() is None:
        return []
    with _connection() as conn:
        rows = conn.execute(
            "SELECT * FROM queue_jobs ORDER BY created_at DESC LIMIT ?", (max(1, min(limit, 500)),)
        ).fetchall()
    return [
        {
            "id": row["id"],
            "run_id": row["run_id"],
            "status": row["status"],
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "error": row["error"],
        }
        for row in rows
    ]


def find_active_jobs_for_paths(paths: list[str]) -> list[dict]:
    """Return queued/running jobs that still reference one of the source paths."""
    if _store_path() is None or not paths:
        return []
    normalized = {str(path).replace("\\", "/") for path in paths if path}
    matches: list[dict] = []
    with _connection() as conn:
        rows = conn.execute(
            """SELECT q.id, q.run_id, i.payload_json, q.status FROM queue_jobs q JOIN queue_inputs i ON i.job_id=q.id
            WHERE status IN ('queued', 'running', 'pause_requested', 'cancel_requested', 'paused')"""
        ).fetchall()
    for row in rows:
        try:
            payload = json.loads(row["payload_json"])
        except json.JSONDecodeError:
            continue
        serialized = json.dumps(payload, ensure_ascii=False).replace("\\\\", "/").replace("\\", "/")
        if any(path in serialized for path in normalized):
            matches.append({"id": row["id"], "run_id": row["run_id"], "status": row["status"]})
    return matches


def find_job_history_for_paths(paths: list[str]) -> list[str]:
    """Return completed or failed run IDs whose records mention a source path."""
    if _store_path() is None or not paths:
        return []
    normalized = {str(path).replace("\\", "/") for path in paths if path}
    normalized.update(json.dumps(path)[1:-1] for path in tuple(normalized))
    with closing(_connection()) as conn:
        rows = conn.execute("""SELECT id, data_json FROM runs
            UNION ALL SELECT run_id,data_json FROM run_fields
            UNION ALL SELECT run_id,data_json FROM run_items
            UNION ALL SELECT run_id,message FROM run_logs
            UNION ALL SELECT run_id,failure_json FROM run_embeddings WHERE failure_json IS NOT NULL
            UNION ALL SELECT run_id,data_json FROM run_diagnostics""")
        matches = set()
        for key, data in rows:
            if key in matches:
                continue
            value = data.replace("\\\\", "/")
            if any(path in value or path in value.replace("\\", "/") for path in normalized):
                matches.add(key)
        return sorted(matches)


def purge_job_history(run_ids: list[str]) -> int:
    """Remove operational history for runs disclosed by a deletion preview."""
    if _store_path() is None or not run_ids:
        return 0
    placeholders = ",".join("?" for _ in run_ids)
    with _connection() as conn:
        conn.execute(f"DELETE FROM intake_embeddings WHERE run_id IN ({placeholders})", run_ids)
        conn.execute(f"DELETE FROM queue_jobs WHERE run_id IN ({placeholders})", run_ids)
        conn.execute(f"DELETE FROM run_aliases WHERE run_id IN ({placeholders})", run_ids)
        cursor = conn.execute(f"DELETE FROM runs WHERE id IN ({placeholders})", run_ids)
    with RUNS_LOCK:
        for run_id in run_ids:
            RUNS.pop((_store_path(), run_id), None)
    return int(cursor.rowcount)


def honor_run_control(run_id: str) -> bool:
    """Stop safely between files when the API requested pause or cancellation."""
    if _store_path() is not None:
        with closing(_connection()) as conn:
            run = run_records.read_header(conn, run_id)
    else:
        run = get_run(run_id)
    if run is None:
        return True
    queue_status = queue_status_for_run(run_id)
    control_state = (
        "pause_requested" if queue_status == "pause_requested"
        else "cancel_requested" if queue_status == "cancel_requested"
        else run.get("control_state")
    )
    if control_state not in {"pause_requested", "cancel_requested"}:
        return False
    if _store_path() is not None:
        state = "paused" if control_state == "pause_requested" else "cancelled"
        with closing(_connection()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            _check_writer(conn, run_id)
            updates = dict(status=state, control_state=state)
            if state == "cancelled":
                updates["finished_at"] = _now()
                _cancel_pending(conn, run_id)
            run_records.patch_header(conn, run_id, _now(), **updates)
            run_records.append(conn, run_id, [
                f"[{datetime.now(UTC):%H:%M:%S}] Run {state} after the current operation completed."
            ])
        return True
    if control_state == "pause_requested":
        run["status"] = "paused"
        run["control_state"] = "paused"
        save_run(run)
        append_log(run_id, "Run paused after the current operation completed.")
        return True
    if control_state == "cancel_requested":
        run["status"] = "cancelled"
        run["control_state"] = "cancelled"
        run["finished_at"] = datetime.now(UTC).isoformat()
        for item in run.get("items", []):
            if item.get("status") in {"pending", "running"}:
                item["status"] = "cancelled"
        save_run(run)
        append_log(run_id, "Run cancelled after the current operation completed.")
        return True
    return False


def queue_job_write(job_id: str, worker_id: str):
    """Fence short batch-file publications against queue ownership recovery."""
    @contextmanager
    def owned():
        with _connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            row = connection.execute('SELECT worker_id,status FROM queue_jobs WHERE id=?', (job_id,)).fetchone()
            if row is None or row['worker_id'] != worker_id or row['status'] not in {'running','pause_requested','cancel_requested'}:
                raise ValueError('Worker no longer owns this scope-tool run')
            yield
            connection.commit()
    return owned()
