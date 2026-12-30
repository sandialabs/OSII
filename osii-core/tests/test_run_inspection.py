"""The diagnostics view should cost a page on the wire, even after a noisy failure."""

from osii.domain.processing import jobs
from osii.domain.processing.run_inspection import InspectionQuery, inspect_run


def test_inspection_bounds_files_problems_and_logs_without_changing_report(client, temp_osii_root):
    jobs.configure_job_store(temp_osii_root)
    run = jobs.create_run_record([], temp_osii_root, temp_osii_root)
    run.update(status="done", workflow="intake", completed=1000, total=1000,
               operations={"extract": True}, selection={"paths": ["private selection"] * 1000},
               logs=[f"line {i}" for i in range(243)], diagnostics=[{"detail": "full details"}])
    for i in range(run["total"]):
        item = {"display": f"letter-{i}.pdf", "path": f"folder/letter-{i}.pdf", "status": "done",
                "extractor": "reader", "steps": {"extraction": "done"}, "enrichment": {"text": "output" * 100}}
        if i >= 975:
            item.update(status="error", steps={"extraction": "error"}, error="failed " + "!" * 2000,
                        diagnostics=[{"phase": "extraction", "processor": "reader", "python": {"executable": "test-python"}}])
        run["items"].append(item)
    jobs.save_run(run)
    url = "/api/runs/" + run["id"]
    first = client.get(url + "/inspection")
    assert first.is_success, first.text
    page = first.json()
    assert len(page["rows"]) == 25 and page["matched"] == 1000
    assert page["stage_counts"]["extraction"] == 975
    assert page["has_issues"] and page["issue_count"] == 25 and len(page["issues"]) == 5
    assert page["controls"] == ["retry-reading"]
    assert page["log_count"] == 243 and len(first.content) < 24_000
    assert not any(word in first.text for word in ("test-python", "line 0", "private selection", "full details", "output"))
    assert page["issues"][0]["label"] == "letter-975.pdf"
    filtered = client.get(url + "/inspection?failed_only=true&query=LETTER-99&issue_offset=5").json()
    assert filtered["matched"] == 10 and filtered["rows"][0]["label"] == "letter-990.pdf"
    assert filtered["issues"][0]["label"] == "letter-980.pdf"
    assert filtered["controls"] == page["controls"] and filtered["stage_counts"] == page["stage_counts"]
    assert client.get(url + "/inspection?offset=25").json()["rows"][0]["label"] == "letter-25.pdf"
    assert client.get(url + "/logs?limit=100").json()["logs"] == run["logs"][-100:]
    assert client.get(url + "/logs?limit=100&before=143").json()["logs"] == run["logs"][43:143]
    assert client.get(url + "/logs?limit=101").status_code == 422
    assert client.get(url + "/inspection?offset=-1").status_code == 422
    assert client.get("/api/runs/missing/inspection").status_code == 404
    assert client.get(url + "/logs").json()["logs"] == run["logs"]
    assert client.get(url).json()["items"] == run["items"]


def test_scope_diagnostics_separate_batch_coverage_from_results():
    batch = {"documents": 3200, "completed_documents": 3200, "map_batches": 64, "completed_batches": 64}
    run = {"id": "analysis", "workflow": "tool", "tool_id": "structured", "status": "done",
           "study_question": "Find patterns", "study_result": {"text": "output", "model": "test-model"}, "batch_progress": batch,
           "items": [{"status": "done", "path": "store"}], "input_summary": {"member_ids": ["a"] * 3200}}
    view = inspect_run(run, InspectionQuery())
    assert view["run"]["batch_progress"] == batch and view["study"] and view["rows"] == []
    assert view["run"]["model_targets"]["analysis"]["model"] == "test-model"
    assert "study_result" not in view["run"] and "input_summary" not in view["run"]
    assert view["processors"] == ["structured"] and not view["has_issues"]


def test_embedding_issues_are_not_duplicated_or_lost_after_paging():
    run = {"id": "index", "status": "done", "workflow": "intake", "operations": {"embed": True},
           "items": [{"file_id": "a", "path": "a.pdf", "status": "done", "display": "A"}],
           "indexing_status": "error", "indexing_progress": {"failures": {"a": "timeout", "b": "other"}}}
    view = inspect_run(run, InspectionQuery(failed_only=True))
    assert view["issue_count"] == 2 and [x["label"] for x in view["issues"]] == ["A", "b"]
    assert view["controls"] == ["retry-embeddings"]
    assert view["rows"][0]["stages"]["embedding"]["status"] == "error"
    assert view["rows"][0]["status"] == "error"


def test_saved_runs_release_memory_without_losing_worker_logs(temp_osii_root):
    import gc
    import weakref

    with jobs.using_job_store(temp_osii_root):
        run = jobs.create_run_record([], temp_osii_root, temp_osii_root, osii_root=temp_osii_root)
        key = run["id"]
        held = weakref.ref(run)
        jobs.get_run(key, cache=False)
        jobs.append_log(key, "live worker")
        assert "live worker" in run["logs"][0]
        del run
        gc.collect()
        assert held() is None
        jobs.append_log(key, "reopened")
        assert [line.split("] ")[1] for line in jobs.get_run(key)["logs"]] == ["live worker", "reopened"]


def test_recovered_batch_keeps_old_attempt_in_diagnostics_only(client, temp_osii_root):
    run = jobs.create_run_record([], temp_osii_root, temp_osii_root, osii_root=temp_osii_root)
    run.update(status="done", workflow="tool", error_phase="tool", batch_progress={"completed_batches": 7},
               items=[{"status":"done", "display":"Evidence", "error":"HTTP 502"}])
    jobs.save_run(run)
    url = "/api/runs/" + run["id"]
    page = client.get(url + "/inspection").json()
    assert not page["has_issues"] and not page["issues"]
    item = client.get(url).json()["items"][0]
    assert item["error"] is None and item["diagnostics"] == [{"phase":"tool", "error":"HTTP 502", "recovered":True}]
    assert jobs._load_run(run["id"])["items"][0]["error"] == "HTTP 502"
