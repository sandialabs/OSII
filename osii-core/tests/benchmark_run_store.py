"""Opt-in SQLite migration and real worker crash/retry exercise, entirely in a temporary library."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from multiprocessing import get_context
from tempfile import TemporaryDirectory
from time import perf_counter

from osii.domain.processing import jobs
from osii.domain.storage.sidecar_jobs import SidecarJobStore


def seed(root, count, pending):
    source = root.parent / "documents"
    source.mkdir()
    paths = [str(source / f"{i}.txt") for i in range(count)]
    for name in paths[-pending:-1]:
        Path(name).write_text(f"A native text document for {Path(name).stem}.", encoding="utf8")
    diagnostic = {"phase": "synthesis", "processor": "fixture", "error": "old timeout",
                  "traceback": "repeated trace\n" * 40, "python": {"prefix": "/example"}}
    items = []
    for i, path in enumerate(paths):
        item = {"path": path, "display": f"{i}.txt", "status": "pending"}
        if i < count - pending:
            item.update(status="done", file_id=f"{i:064x}", steps={"source": "done", "extraction": "done"})
            if i % 10 == 0:
                item["diagnostics"] = [{**diagnostic, "recorded_at": str(i)}]
        items.append(item)
    legacy = {
        "created_at": "2026-01-01T00:00:00+00:00", "operations": {"extract": True},
        "id": "large", "status": "queued", "workflow": "library", "total": count, "completed": count - pending,
        "items": items, "logs": [f"event {i}" for i in range(count * 2)], "selection": {"paths": paths},
    }
    payload = {
        "osii_store": str(root), "workflow": "library", "resolved_files": paths,
        "queue_items": [], "include_subfolders": True, "include_patterns": [], "exclude_patterns": [],
        "context": "", "intake_name": "", "shared_root": str(source), "data_volume_root": str(root.parent),
        "upload_root": str(root.parent / "uploads"), "parser_routes_path": str(root / "routes.toml"),
        "extractor_overrides": {".txt": "native_text"},
    }
    db = root / "state" / "jobs.sqlite3"
    db.parent.mkdir(parents=True)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("CREATE TABLE runs(id TEXT PRIMARY KEY, data_json TEXT NOT NULL, updated_at TEXT NOT NULL)")
        conn.execute("INSERT INTO runs VALUES ('large', ?, '2026-01-01')", (json.dumps(legacy),))
        conn.execute("""CREATE TABLE queue_jobs(id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
            payload_json TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
            started_at TEXT, finished_at TEXT, error TEXT)""")
        conn.execute("""INSERT INTO queue_jobs(id,run_id,payload_json,status,created_at)
                        VALUES ('job','large',?,'queued','2026-01-01')""", (json.dumps(payload),))
    return payload


def worker(root, phase, remaining):
    from osii.api import runs_routes
    from osii.worker import execute_job

    jobs.configure_job_store(root)
    if phase == "recover":
        # Expire the killed process's heartbeat without a real-time delay.
        assert jobs.recover_stale_queue_jobs(stale_after_seconds=0) == ["large"]
    queue = SidecarJobStore(root, lease_seconds=300)
    claim = queue.claim(phase, include_progress=False)
    assert claim
    job = claim.job.native
    paths = job["payload"]["resolved_files"]
    if phase == "interrupt":
        compute = runs_routes.compute_file_id

        def crash(path):
            if str(path) == paths[-remaining]:
                # Immediately after the running checkpoint, before content access.
                os._exit(23)
            return compute(path)
        runs_routes.compute_file_id = crash
    execute_job(job, library_root=root)
    queue.finish(claim.lease, include_progress=False)


def exercise(root, count, pending):
    remaining = (pending+1)//2
    payload = seed(root, count, pending)
    start = perf_counter()
    db = jobs.configure_job_store(root)
    print(f"{count:,} files, {count*2:,} events migrated in {perf_counter()-start:.2f}s", flush=True)
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT count(*) FROM run_diagnostics").fetchone()[0] == 3
        assert conn.execute("SELECT updated_at FROM runs").fetchone()[0] == "2026-01-01"
        conn.executescript("""
            CREATE TRIGGER protect_success BEFORE UPDATE ON run_items WHEN OLD.status='done'
            BEGIN SELECT RAISE(ABORT, 'Rewrote completed work'); END;
            CREATE TRIGGER protect_files BEFORE DELETE ON run_items
            BEGIN SELECT RAISE(ABORT, 'Lost a file'); END;
            CREATE TRIGGER protect_history BEFORE DELETE ON run_logs
            BEGIN SELECT RAISE(ABORT, 'Lost history'); END;
        """)
    for phase, expected in [
        ("interrupt", {"done": count-remaining, "running": 1, "pending": remaining-1}),
        ("recover", {"done": count-1, "error": 1}),
        ("retry", {"done": count}),
    ]:
        start = perf_counter()
        if phase == "retry":
            Path(payload["resolved_files"][-1]).write_text("The repaired document.", encoding="utf8")
            jobs.control_run("large", "retry-reading")
        process = get_context("spawn").Process(target=worker, args=(root, phase, remaining))
        process.start()
        process.join(timeout=300)
        if process.is_alive():
            process.terminate()
            process.join()
            raise TimeoutError(phase)
        assert process.exitcode == (23 if phase == "interrupt" else 0), process.exitcode
        with closing(sqlite3.connect(db)) as conn:
            counts = dict(conn.execute("SELECT status,count(*) FROM run_items GROUP BY status"))
            assert counts == expected, (phase, counts, conn.execute(
                "SELECT json_extract(data_json,'$.error') FROM run_items WHERE status='error' LIMIT 1").fetchone())
            header = json.loads(conn.execute("SELECT data_json FROM runs").fetchone()[0])
            assert header["completed"] == counts["done"] + counts.get("error", 0)
        print(f"{phase} in {perf_counter()-start:.2f}s {counts}", flush=True)
    page = jobs.read_logs("large", limit=100, before=count*2)
    assert page["logs"] == [f"event {i}" for i in range(count*2-100, count*2)]
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        assert conn.execute("SELECT count(*) FROM run_logs WHERE ordinal<? AND message != 'event '||ordinal",
                            (count*2,)).fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM run_logs WHERE message LIKE '%returned to the queue%'").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM run_items WHERE json_extract(data_json,'$.diagnostics') IS NOT NULL AND ordinal=?",
                            (count-1,)).fetchone()[0] == 1
    print(f"{page['total']:,} events retained in order, integrity OK, no rewrites of completed files.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", type=int, default=100_000)
    parser.add_argument("--pending", type=int, default=3, help="Files to process with the native text reader")
    args = parser.parse_args()
    if not 3 <= args.pending < args.files:
        parser.error("Leave at least one completed file and three pending files.")
    with TemporaryDirectory() as directory:
        os.environ["OSII_CONFIG_DIR"] = str(Path(directory) / "config")
        root = Path(directory) / ".osii"
        os.environ["OSII_ROOT"] = str(root)
        exercise(root, args.files, args.pending)
