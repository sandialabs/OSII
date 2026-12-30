"""Regression tests for the local run store. All state lives under tmp_path."""
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from osii.domain.processing import jobs
from osii.domain.storage.sidecar_jobs import SidecarJobStore


def legacy(root, run, embeddings=None):
    path = root / "state" / "jobs.sqlite3"
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE runs(id TEXT PRIMARY KEY, data_json TEXT NOT NULL, updated_at TEXT NOT NULL)")
        conn.execute("INSERT INTO runs VALUES (?, ?, 'old timestamp')", (run["id"], json.dumps(run)))
        conn.execute("CREATE TABLE intake_embeddings(run_id TEXT PRIMARY KEY, progress_json TEXT NOT NULL)")
        if embeddings:
            conn.execute("INSERT INTO intake_embeddings VALUES (?, ?)", (run["id"], json.dumps(embeddings)))
    return path


def test_legacy_roundtrip_deduplication_and_deletion(tmp_path):
    failure = {"processor": "reader", "phase": "extract", "error": "failed", "python": {"version": "3.12"},
               "traceback": "trace includes /private/trace", "recorded_at": "earlier"}
    run = {
        "id": "legacy", "workflow": "intake", "status": "done", "total": 2, "completed": 2,
        "diagnostics": [failure], "selection": {"paths": ["/private/input"]},
        "scan_selection": {"members": [{"index": 0}, {"index": 1}]},
        "items": [
            {"path": "/same/Ω.pdf", "status": "error", "diagnostics": [failure]},
            {"path": "/same/Ω.pdf", "status": "done", "diagnostics": [
                {**failure, "recorded_at": "later"}, {**failure, "error": "another failure"}]},
        ],
        "logs": ["repeat", "repeat", "line\nbreak", "/private/log"],
    }
    receipt = {"running": [], "completed": ["z", "a"], "revisions": {"a": None, "b": "rev"},
               "failures": {"b": "a problem"}, "identity": {"model": "initial"}}
    db = legacy(tmp_path, run, receipt)
    with jobs.using_job_store(tmp_path):
        with ThreadPoolExecutor(2) as pool:
            def startup(_):
                with jobs.using_job_store(tmp_path):
                    return jobs.configure_job_store(tmp_path)
            assert list(pool.map(startup, range(2))) == [db, db]
        assert jobs.configure_job_store(tmp_path) == db
        assert jobs.list_runs() == [run]
        assert jobs.intake_embedding_receipt("legacy") == receipt
        saved = jobs.get_run("legacy")
        saved["diagnostics"][0]["python"]["version"] = "changed"
        assert saved["items"][0]["diagnostics"][0] == failure
        assert jobs.get_run("legacy") == run
        with closing(jobs._connection()) as conn:
            header, updated = conn.execute("SELECT data_json,updated_at FROM runs").fetchone()
            assert updated == "old timestamp"
            assert set(json.loads(header)) == {"id", "workflow", "status", "total", "completed"}
            assert conn.execute("SELECT count(*) FROM run_diagnostics").fetchone()[0] == 4
            assert conn.execute("SELECT count(*) FROM run_embeddings").fetchone()[0] == 3
            assert all("trace includes" not in data for (data,) in conn.execute("SELECT data_json FROM run_items"))
            with pytest.raises(sqlite3.IntegrityError, match="restart"):
                conn.execute("UPDATE runs SET data_json=?", (json.dumps(run),))
        for path in ("/private/log", "/private/input", "/private/trace", "/same/Ω.pdf"):
            assert jobs.find_job_history_for_paths([path]) == ["legacy"]
        assert jobs.purge_job_history(["legacy"]) == 1
        with closing(jobs._connection()) as conn:
            for table in ("runs", "run_fields", "run_items", "run_logs", "run_diagnostics", "run_embeddings"):
                assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()


def test_incomplete_migration_rolls_back_and_can_restart(tmp_path):
    run = {"id": "old", "status": "done", "items": [{"status": "done"}], "logs": ["one"]}
    db = legacy(tmp_path, run)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("INSERT INTO runs VALUES ('z', '{', '')")
    with jobs.using_job_store(tmp_path):
        with pytest.raises(json.JSONDecodeError):
            jobs.configure_job_store(tmp_path)
        with closing(sqlite3.connect(db)) as conn, conn:
            assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
            assert not conn.execute("SELECT name FROM sqlite_master WHERE name='run_items'").fetchone()
            assert json.loads(conn.execute("SELECT data_json FROM runs WHERE id='old'").fetchone()[0]) == run
            conn.execute("DELETE FROM runs WHERE id='z'")
        jobs.configure_job_store(tmp_path)
        assert jobs.get_run("old") == run


def test_pause_mid_checkpoint_logs_survive_stale_snapshot_and_finish(tmp_path):
    queue = SidecarJobStore(tmp_path)
    with jobs.using_job_store(tmp_path):
        run = jobs.create_run_record([tmp_path / "a.txt"], tmp_path, tmp_path)
        key = run["id"]
        run["logs"] = [str(i) for i in range(2100)]
        jobs.save_run(run)
        jobs.enqueue_run(key, {})
        claim = queue.claim("first")
        stale = jobs.get_run(key, cache=False)
        jobs.append_log(key, "late log")
        stale["status"] = "running"
        jobs.save_run(stale)
        jobs.control_run(key, "pause")
        jobs.save_item(stale, 0, {"status": "running", "steps": {"source": "done"}})
        assert jobs.run_header(key)["control_state"] == "pause_requested"
        assert jobs.honor_run_control(key)
        queue.finish(claim.lease, outcome="paused")
        jobs.control_run(key, "resume")
        claim = queue.claim("second")
        assert claim.job.progress["items"][0]["steps"] == {"source": "done"}
        queue.finish(claim.lease, outcome="error", error="worker stopped")
        page = jobs.read_logs(key, limit=3)
        assert page["total"] == 2103
        assert "late log" in page["logs"][0]
        assert "paused" in page["logs"][1]
        assert "worker stopped" in page["logs"][2]
        assert jobs.read_logs(key, limit=100, before=1)["logs"] == ["0"]


def test_index_reports_write_only_changed_outcomes(tmp_path):
    with jobs.using_job_store(tmp_path):
        jobs.configure_job_store(tmp_path)
        run = jobs.create_run_record([tmp_path / "a", tmp_path / "b"], tmp_path, tmp_path)
        run["items"][0].update(file_id="a", status="done")
        run["items"][1].update(file_id="b", status="pending")
        jobs.save_run(run)
        with closing(jobs._connection()) as conn:
            conn.execute("""CREATE TRIGGER protect BEFORE UPDATE ON run_items WHEN OLD.ordinal=0
                            BEGIN SELECT RAISE(ABORT,'Rewrote a completed file'); END""")
        report = {"identity": {"model": "test"}, "completed_file_ids": ["a"], "failures": {"b": "timeout"}}
        jobs.save_index_progress(run, report, full_index=True)
        failed = jobs.get_run(run["id"])
        assert failed["items"][1]["error"] == "timeout"
        assert failed["indexing_progress"]["failures"] == {"b": "timeout"}
        report.update(completed_file_ids=["a", "b"], failures={})
        jobs.save_index_progress(run, report, full_index=True)
        done = jobs.get_run(run["id"])
        assert done["completed"] == 2
        assert done["items"][1]["status"] == "done" and done["items"][1]["error"] is None


def test_embedding_batches_only_write_touched_ids_and_respect_lease(tmp_path):
    with jobs.using_job_store(tmp_path):
        jobs.configure_job_store(tmp_path)
        key = jobs.create_run_record([], tmp_path, tmp_path)["id"]
        jobs.enqueue_run(key, {})
        claim = jobs.claim_next_queue_job("worker")
        receipt = {"completed": ["b", "c"], "running": [], "revisions": {"c": "1"}, "failures": {"a": "failure"}}
        jobs.save_intake_embedding_receipt(key, receipt, claim)
        with closing(jobs._connection()) as conn:
            conn.execute("""CREATE TRIGGER keep_completed BEFORE UPDATE ON run_embeddings WHEN OLD.file_id!='a'
                            BEGIN SELECT RAISE(ABORT,'Touched a completed file'); END""")
        receipt.update(completed={"a", "b", "c"}, failures={}, revisions={"a": "2", "c": "1"})
        jobs.save_intake_embedding_receipt(key, receipt, claim, changed=["a"])
        jobs.recover_stale_queue_jobs(stale_after_seconds=0)
        with pytest.raises(RuntimeError, match="lost ownership"):
            jobs.save_intake_embedding_receipt(key, {}, claim, changed=["a"])
        assert jobs.intake_embedding_receipt(key) == {**receipt, "completed": ["a", "b", "c"]}


def test_reclaimed_worker_cannot_publish_an_old_outcome_or_log(tmp_path):
    with jobs.using_job_store(tmp_path):
        jobs.configure_job_store(tmp_path)
        run = jobs.create_run_record([tmp_path / "a.txt"], tmp_path, tmp_path)
        jobs.enqueue_run(run["id"], {})
        stale = jobs.claim_next_queue_job("worker")
        jobs.recover_stale_queue_jobs(stale_after_seconds=0)
        jobs.claim_next_queue_job("worker")
        with jobs.worker_claim(stale):
            with pytest.raises(jobs.JobOwnershipLost):
                jobs.save_item(run, 0, {"status": "done"})
            with pytest.raises(jobs.JobOwnershipLost):
                jobs.append_log(run["id"], "obsolete")
        assert jobs.get_run(run["id"])["items"][0]["status"] == "pending"
        assert "obsolete" not in str(jobs.read_logs(run["id"]))


def test_pending_files_cross_page_boundary_without_overwriting_success(tmp_path):
    with jobs.using_job_store(tmp_path):
        jobs.configure_job_store(tmp_path)
        run = jobs.create_run_record([tmp_path / f"{i}.txt" for i in range(300)], tmp_path, tmp_path)
        run["items"][129].update(status="done", file_id="saved")
        jobs.save_run(run)
        indices = []
        for index, item in jobs.pending_items(run, 300):
            indices.append(index)
            item["status"] = "done"
            jobs.save_item(run, index, item)
        assert indices == [i for i in range(300) if i != 129]
        assert jobs.get_run(run["id"])["items"][129]["file_id"] == "saved"
