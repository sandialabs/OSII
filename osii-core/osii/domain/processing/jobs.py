from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .pathing import display_rel

RUNS: dict[str, dict] = {}
RUNS_LOCK = threading.Lock()
_STATE_DB: Path | None = None
_STORE_OVERRIDE = ContextVar('osii_job_store', default=None)


def _store_path():
    return _STORE_OVERRIDE.get() or _STATE_DB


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
    return conn


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _write_run(conn: sqlite3.Connection, run: dict) -> None:
    conn.execute(
        """
        INSERT INTO runs(id, data_json, updated_at) VALUES (?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET data_json=excluded.data_json, updated_at=excluded.updated_at
        """,
        (run["id"], json.dumps(run), _now()),
    )


def save_run(run: dict) -> None:
    if _store_path() is None:
        return
    with _connection() as conn:
        _write_run(conn, run)


def intake_embedding_receipt(run_id: str) -> dict | None:
    with _connection() as conn:
        row = conn.execute("SELECT progress_json FROM intake_embeddings WHERE run_id = ?", (run_id,)).fetchone()
    return json.loads(row[0]) if row else None


def _owns_intake_embedding_claim(conn, job, *, allow_stop_requested=False):
    row = conn.execute("SELECT worker_id, started_at, status FROM queue_jobs WHERE id = ?", (job["id"],)).fetchone()
    allowed = {"running", "pause_requested", "cancel_requested"} if allow_stop_requested else {"running"}
    return bool(row and row["worker_id"] == job["worker_id"] and row["started_at"] == job["started_at"] and row["status"] in allowed)


def intake_embedding_should_stop(job: dict) -> bool:
    from contextlib import closing

    with closing(_connection()) as conn:
        return not _owns_intake_embedding_claim(conn, job)


def save_intake_embedding_receipt(run_id: str, receipt: dict, job: dict) -> None:
    with _connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not _owns_intake_embedding_claim(conn, job, allow_stop_requested=True):
            raise RuntimeError("The embedding worker lost ownership of this run")
        conn.execute("""
            INSERT INTO intake_embeddings VALUES (?, ?)
            ON CONFLICT(run_id) DO UPDATE SET progress_json = excluded.progress_json
        """, (run_id, json.dumps(receipt)))


def append_log(run_id: str, message: str) -> None:
    with RUNS_LOCK:
        run = RUNS.get(run_id)
        if run is None:
            run = _load_run(run_id)
            if run is None:
                return
            RUNS[run_id] = run
        timestamp = datetime.now(UTC).strftime("%H:%M:%S")
        run["logs"].append(f"[{timestamp}] {message}")
        save_run(run)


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
    run = {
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
    }
    with RUNS_LOCK:
        existing = _load_run(run_id)
        if existing is not None:
            return existing
        RUNS[run_id] = run
        save_run(run)
    return run


def _load_run(run_id: str) -> dict | None:
    if _store_path() is None:
        return None
    with _connection() as conn:
        row = conn.execute("SELECT data_json FROM runs WHERE id = ?", (run_id,)).fetchone()
    return json.loads(row["data_json"]) if row else None


def _latest_queue_state(run_id: str) -> dict | None:
    if _store_path() is None:
        return None
    with _connection() as conn:
        row = conn.execute(
            """
            SELECT status, finished_at, error
            FROM queue_jobs
            WHERE run_id = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (run_id,),
        ).fetchone()
    return dict(row) if row else None


def _reconcile_terminal_queue_state(run: dict) -> dict:
    """Keep the user-facing run truthful when the worker fails outside its task."""
    queue = _latest_queue_state(str(run["id"]))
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

    if changed:
        save_run(run)
    return run


def get_run(run_id: str) -> dict | None:
    with RUNS_LOCK:
        # API and worker are separate host processes. The durable store is the
        # shared authority; a process-local cache can otherwise leave Activity
        # showing a run as pending after the worker has already completed it.
        run = _load_run(run_id)
        if run is not None:
            run = _reconcile_terminal_queue_state(run)
            RUNS[run_id] = run
            return run
        return RUNS.get(run_id)


def list_runs(*, limit: int = 100) -> list[dict]:
    if _store_path() is None:
        return []
    with _connection() as conn:
        rows = conn.execute(
            "SELECT data_json FROM runs ORDER BY updated_at DESC LIMIT ?", (max(1, min(limit, 500)),)
        ).fetchall()
    return [
        _reconcile_terminal_queue_state(json.loads(row["data_json"]))
        for row in rows
    ]


def iter_queue_runs():
    """Read the full durable history without changing records or loading job inputs."""
    if _store_path() is None:
        return
    from contextlib import closing

    with closing(_connection()) as conn:
        rows = conn.execute(
            """
            SELECT json_remove(r.data_json, '$.logs', '$.diagnostics') AS data_json,
                   q.status AS queue_status, q.finished_at,
                   json_extract(q.payload_json, '$.method_kind') AS method_kind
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


def enqueue_run(run_id: str, payload: dict[str, Any], *, job_id: str | None = None, alias: str | None = None) -> dict:
    job_id = job_id or uuid.uuid4().hex
    now = _now()
    with _connection() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO queue_jobs(id, run_id, payload_json, status, created_at)
               VALUES (?, ?, ?, 'queued', ?)""",
            (job_id, run_id, json.dumps(payload), now),
        )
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
            "SELECT * FROM queue_jobs WHERE status = 'queued' ORDER BY created_at LIMIT 1"
        ).fetchone()
        if row is None:
            conn.commit()
            return None
        started_at = _now()
        conn.execute(
            """
            UPDATE queue_jobs
            SET status = 'running', started_at = ?, worker_id = ?, heartbeat_at = ?
            WHERE id = ?
            """,
            (started_at, worker_id, started_at, row["id"]),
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
    }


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
            saved = conn.execute("SELECT data_json FROM runs WHERE id = ?", (run_id,)).fetchone()
            if saved is None:
                continue
            run = json.loads(saved["data_json"])
            run["status"] = next_status
            run["control_state"] = next_status if next_status != "queued" else "running"
            if next_status == "cancelled":
                run["finished_at"] = _now()
                for item in run.get("items", []):
                    if item.get("status") in {"pending", "running"}:
                        item["status"] = "cancelled"
            elif next_status == "queued":
                for item in run.get("items", []):
                    if item.get("status") == "running":
                        item.update(status="pending", started_at=None, finished_at=None, duration_seconds=None)
                timestamp = datetime.now(UTC).strftime("%H:%M:%S")
                run.setdefault("logs", []).append(
                    f"[{timestamp}] The previous worker stopped unexpectedly. "
                    "The unfinished run was returned to the queue."
                )
            _write_run(conn, run)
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
    if not item.get("path") or item.get("status") not in {"error", "partial"}:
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
    run = get_run(run_id)
    if run is None:
        raise KeyError("run not found")
    embedding_retry = stage is None and retry and run.get("indexing_status") == "error" and (
        run.get("file_processing_status") == "done" or run.get("status") == "done"
    )
    if action == "retry-embeddings":
        embedding_retry = can_resume_embeddings(run)
        if not embedding_retry:
            raise ValueError("No completed file processing is available to resume embeddings for this run")
    file_retry = not embedding_retry and retry and run.get("workflow") in {"intake", "library"} and any(
        matches_retry_stage(item, stage) for item in run.get("items", [])
    )
    if stage and not file_retry:
        raise ValueError("This run has no files with a failure in the selected stage")
    if run.get("status") == "cancelled" or (run.get("status") == "done" and not (embedding_retry or file_retry)):
        raise ValueError(f"cannot {action} a {run.get('status')} run")
    if run.get("status") == "error" and not retry:
        raise ValueError("a failed run can be retried; it does not need cancellation")

    with _connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT id, status, payload_json FROM queue_jobs WHERE run_id = ? ORDER BY created_at DESC LIMIT 1",
            (run_id,),
        ).fetchone()
        if row is None:
            raise ValueError("this run is not managed by the durable processing queue")

        queue_status = str(row["status"])
        if retry:
            if action == "retry-embeddings" and not json.loads(row["payload_json"]).get("build_embeddings"):
                raise ValueError("Embeddings were not requested by this run")
            if not ((embedding_retry or file_retry) and queue_status in {"done", "error"}) and (
                queue_status != "error" or run.get("status") != "error"
            ):
                raise ValueError("only a failed run can be retried")
            if file_retry:
                # Recovered files may acquire IDs that were absent from the first
                # embedding pass. Recompute membership, retaining vector checkpoints.
                run.pop("indexing_file_ids", None)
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
            for item in run.get("items", []):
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
            run["completed"] = sum(
                1
                for item in run.get("items", [])
                if item.get("status") in {"done", "partial", "metadata_only"}
                or item.get("status") == "error"
            )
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
                for item in run.get("items", []):
                    if item.get("status") in {"pending", "running"}:
                        item["status"] = "cancelled"

        if retry:
            timestamp = datetime.now(UTC).strftime("%H:%M:%S")
            message = "Embeddings queued from saved text." if embedding_retry else "Retry requested. Completed files will not be repeated."
            run["logs"].append(f"[{timestamp}] {message}")
        # Make the new run receipt and claimable queue row visible together.
        _write_run(conn, run)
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
            "SELECT id, run_id, payload_json, status FROM queue_jobs WHERE status IN ('queued', 'running', 'pause_requested', 'cancel_requested', 'paused')"
        ).fetchall()
    for row in rows:
        try:
            payload = json.loads(row["payload_json"])
        except json.JSONDecodeError:
            continue
        serialized = json.dumps(payload).replace("\\", "/")
        if any(path in serialized for path in normalized):
            matches.append({"id": row["id"], "run_id": row["run_id"], "status": row["status"]})
    return matches


def find_job_history_for_paths(paths: list[str]) -> list[str]:
    """Return completed or failed run IDs whose records mention a source path."""
    if _store_path() is None or not paths:
        return []
    normalized = {str(path).replace("\\", "/") for path in paths if path}
    with _connection() as conn:
        rows = conn.execute("SELECT id, data_json FROM runs").fetchall()
    return sorted(
        row["id"]
        for row in rows
        if any(path in row["data_json"].replace("\\", "/") for path in normalized)
    )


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
            RUNS.pop(run_id, None)
    return int(cursor.rowcount)


def honor_run_control(run_id: str) -> bool:
    """Stop safely between files when the API requested pause or cancellation."""
    run = get_run(run_id)
    if run is None:
        return True
    queue_status = queue_status_for_run(run_id)
    control_state = (
        "pause_requested" if queue_status == "pause_requested"
        else "cancel_requested" if queue_status == "cancel_requested"
        else run.get("control_state")
    )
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
    from contextlib import contextmanager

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
