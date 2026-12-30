"""The SQLite page index must agree with the portable queue/inspection model."""
import sqlite3
from contextlib import closing

from osii.domain.processing import jobs, local_pages
from osii.domain.processing.queue_view import QueueQuery, queue_page
from osii.domain.processing.run_inspection import InspectionQuery, inspect_run


def test_indexed_pages_match_mixed_scope_history(tmp_path):
    def lookup(scope):
        return scope.get("collection_id", "Library"), None

    with jobs.using_job_store(tmp_path):
        jobs.configure_job_store(tmp_path)
        for n in range(3):
            run = jobs.create_run_record([], tmp_path, tmp_path)
            items = [{"display": f"Å{i}.txt", "path": f"docs/Å{i}.txt", "file_id": str(i),
                      "steps": {"extraction": "done"}, "status": "done"} for i in range(80)]
            items[8].update(status="partial", synthesis_error="failed", steps={"synthesizer": "error"})
            items[-1].update(status="error", error="missing", steps={"source": "error"})
            run.update(status=["done", "done", "paused"][n], workflow="library", items=items, total=len(items),
                       operations={"extract": True, "embed": True}, selection={"source_tree": "/docs"},
                       indexing_progress={"completed_file_ids": ["2", "3"], "failures": {"1": "failed", "other": "lost"}})
            jobs.save_run(run)
            for filters in (InspectionQuery(), InspectionQuery(failed_only=True), InspectionQuery(query="å7")):
                report = local_pages.inspect_page(run["id"], filters)
                assert report.pop("sortable")
                assert report == inspect_run(run, filters)
        scope = jobs.create_run_record([], tmp_path, tmp_path)
        scope.update(scope={"scope_type": "collection", "collection_id": "Reports"}, workflow="tool",
                     status="done", operation="analysis", tool_id="processor")
        jobs.save_run(scope)
        runs = list(jobs.iter_queue_runs())
        for options in [
            {"sort": "work"}, {"sort": "target", "descending": True, "offset": 10},
            {"sort": "embedding", "stage": "embedding"}, {"query": "å7"}, {"query": "failed"},
            {"disposition": "failed"}, {"kind": "folder"}, {"kind": "collection"},
            {"disposition": "paused"}, {"view": "history", "stage": "extraction"},
        ]:
            filters = QueueQuery(**{"view": "current", **options})
            actual = local_pages.queue_page(filters, lookup, None)
            assert actual == queue_page(runs, lookup, **filters.model_dump()), options
        group = next(r["group"] for r in local_pages.queue_page(QueueQuery(view="current", limit=100), lookup, None)["rows"]
                     if r.get("group") and r.get("kind") == "object")
        filters = QueueQuery(group=group, view="history")
        assert local_pages.queue_page(filters, lookup, None) == queue_page(runs, lookup, **filters.model_dump())


def test_existing_sqlite_store_backfills_once_and_removes_index_on_purge(tmp_path):
    with jobs.using_job_store(tmp_path):
        db = jobs.configure_job_store(tmp_path)
        run = jobs.create_run_record([tmp_path / "untouched.txt"], tmp_path, tmp_path)
        with closing(sqlite3.connect(db)) as conn:
            conn.executescript("DROP INDEX grid_source; DROP TABLE run_grid; DROP TABLE run_patterns; PRAGMA user_version=1;")
        jobs.configure_job_store(tmp_path)
        jobs.configure_job_store(tmp_path)
        assert jobs.get_run(run["id"]) == run
        assert local_pages.inspect_page(run["id"], InspectionQuery())["matched"] == 1
        assert jobs.purge_job_history([run["id"]]) == 1
        with closing(sqlite3.connect(db)) as conn:
            for table in ("run_grid", "run_patterns"):
                assert not conn.execute(f"SELECT 1 FROM {table}").fetchall()
            assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def test_sorted_run_page_and_failure_review_read_only_visible_files(client, temp_osii_root):
    jobs.configure_job_store(temp_osii_root)
    run = jobs.create_run_record([], temp_osii_root, temp_osii_root)
    items = [{"display": f"{i:04}.txt", "path": f"dir/{i:04}.txt", "status": "done"} for i in range(301)]
    items[200].update(status="error", error="bad", steps={"source": "error"})
    run.update(items=items, status="done", workflow="library", total=len(items))
    jobs.save_run(run)
    url = "/api/runs/" + run["id"]
    assert client.get(url + "/inspection?sort=file&descending=true").json()["rows"][0]["label"] == "0300.txt"
    assert client.get(url + "/inspection?sort=status").json()["rows"][0]["label"] == "0200.txt"
    assert client.get(url + "/inspection?sort=file&offset=300").json()["rows"][0]["label"] == "0300.txt"
    assert client.get(url + "/inspection?sort=invalid").status_code == 422
    assert client.get(url + "/review").json() == {"items": [{"path": "dir/0200.txt", "display": "0200.txt"}]}
