"""Processing options from HTTP selection to durable worker and saved products."""

from collections import Counter

import pytest

from osii.domain.catalog_db import rebuild_catalog
from osii.domain.processing import file_methods, jobs, options, options_worker
from osii.domain.storage.objects import write_meta_toml, write_text_file
from osii.worker import execute_job

API = "/api/scopes/processing-options"


@pytest.fixture
def library(client, temp_osii_root, monkeypatch):
    monkeypatch.setattr(file_methods, "discover_remote_processors", lambda: [])
    jobs.configure_job_store(temp_osii_root)
    for i in range(9):
        path = ("letters/" if i < 8 else "other/") + f"source{i}.txt"
        fid = f"sha256-{i}"
        write_meta_toml(temp_osii_root, file_id=fid, source_relpath=path, filename=path,
                        mime="text/plain", size_bytes=50, mtime_utc="2026-05-21T00:00:00Z",
                        sha256_hex=str(i), extra_meta=None)
        (temp_osii_root / "objects" / fid / "provenance.toml").write_text('[provenance]\nstatus="done"\n')
        if i < 8:
            write_text_file(temp_osii_root, fid, f"Source {i}. Woodpeckers forage in forests. Forests matter.")
    rebuild_catalog(temp_osii_root)
    return temp_osii_root


def post(client, path="", **data):
    response = client.post(API + path, json=data)
    assert response.is_success, response.text
    return response.json()


def plan(client, method="stats_keywords", **kwargs):
    result = post(client, label="Selection", scope={"scope_type": "root"}, method=method, **kwargs)
    while result["counts"].get("pending"):
        result = post(client, "/" + result["id"] + "/prepare")
    return result


def work():
    job = jobs.claim_next_queue_job("test-worker")
    assert job
    execute_job(job)
    jobs.complete_queue_job(job["id"])


def test_trial_restart_compare_and_queue_exact_remainder(client, library, monkeypatch):
    monkeypatch.setattr(options, "PAGE", 3)
    methods = client.get(API).json()["methods"]
    assert any(m["id"] == "stats_keywords" for m in methods)
    preview = plan(client)
    assert preview["counts"] == {"missing": 8, "no_text": 1}
    path = "/" + preview["id"]
    def queue(trial):
        return post(client, path + "/queue", trial=trial, mode="refresh")

    trial = queue(True)["trial"]
    assert trial["total"] == 5
    assert queue(True)["trial"] == trial
    assert client.post(API + path + "/queue", json={"trial": False, "mode": "refresh"}).status_code == 409
    work()
    jobs.configure_job_store(library)
    assert client.get(API).json()["recent"][0]["trial"] == trial["id"]
    result = client.get(API + path).json()["trial"]
    assert result["status"] == "done" and not result["failed"], result["examples"][0]
    assert all(not e["before"] and "forest" in e["after"].lower() for e in result["examples"]), result["examples"][0]
    assert plan(client)["counts"] == {"current": 5, "missing": 3, "no_text": 1}
    rest = queue(False)["remainder"]
    assert rest["total"] == 3
    assert queue(False)["remainder"] == rest
    work()
    assert not jobs.claim_next_queue_job()
    after = client.get(API + path).json()
    assert after["trial"] == result
    assert not after["remainder"]["failed"]
    assert len({e["file_id"] for part in ("trial", "remainder") for e in after[part]["examples"]}) == 8
    assert plan(client)["counts"] == {"current": 8, "no_text": 1}


def test_failure_retry_only_and_modified_input(client, library, monkeypatch):
    calls = Counter()
    original = options_worker.apply_method
    def process(root, run_id, item, *args):
        fid = item["file_id"]
        calls[fid] += 1
        if fid == "sha256-1" and calls[fid] == 1:
            raise ValueError("Temporary outage")
        return original(root, run_id, item, *args)
    monkeypatch.setattr(options_worker, "apply_method", process)
    selection = plan(client, "firstN", folder="letters", file_ids=[f"sha256-{i}" for i in range(7)])
    path = "/" + selection["id"]
    trial = post(client, path + "/queue", trial=True, mode="all")["trial"]
    work()
    result = client.get(API + path).json()["trial"]
    assert result["failed"] == 1, result["examples"][0]
    assert "Temporary outage" in result["examples"][1]["error"]
    from osii.domain.processing import local_pages
    from osii.domain.processing.queue_view import QueueQuery
    rows = local_pages.queue_page(QueueQuery(disposition="failed"), lambda _: ("Library", None), None)["rows"]
    assert rows[0]["status"] == "partial" and rows[0]["file_count"] == 5
    assert rows[0]["stages"]["synthesis"]["processor"] == "firstN"
    assert "retry-synthesis" in rows[0]["controls"]
    inspection = client.get("/api/runs/" + trial["id"] + "/inspection").json()
    assert inspection["run"]["processing_plan_id"] == selection["id"]
    assert inspection["issue_count"] == 1
    jobs.control_run(trial["id"], "retry")
    work()
    assert client.get(API + path).json()["trial"]["failed"] == 0
    write_text_file(library, "sha256-5", "Input changed.")
    assert post(client, path + "/queue", trial=False, mode="all")["remainder"]["total"] == 2
    work()
    assert client.get(API + path).json()["remainder"]["failed"] == 1
    assert calls == Counter(["sha256-1", *(f"sha256-{i}" for i in (0, 1, 2, 3, 4, 6))])


def test_published_result_survives_worker_loss_before_checkpoint(client, library, monkeypatch):
    class Crash(BaseException):
        pass

    original = options_worker.apply_method
    attempts = Counter()

    def fail_after_write(root, run_id, item, *args):
        fid = item["file_id"]
        attempts[fid] += 1
        output = original(root, run_id, item, *args)
        if fid == "sha256-2":
            raise Crash()
        return output

    monkeypatch.setattr(options_worker, "apply_method", fail_after_write)
    path = "/" + plan(client)["id"]
    run = post(client, path + "/queue", trial=True, mode="refresh")["trial"]
    with pytest.raises(Crash):
        execute_job(jobs.claim_next_queue_job("lost-worker"))
    jobs.configure_job_store(library)
    jobs.recover_stale_queue_jobs(stale_after_seconds=0)
    work()
    recovered = client.get(API + path).json()["trial"]
    assert recovered["id"] == run["id"] and recovered["completed"] == 5 and not recovered["failed"]
    assert len(attempts) == 5 and max(attempts.values()) == 1
    assert all(row["after"] for row in recovered["examples"])


def test_topics_keep_keywords_and_pin_model(client, library, monkeypatch):
    import json
    from osii.configuration import save_models_config
    from osii.processor_sdk import EnrichmentRequest
    from osii.processors import remote, file_insights
    from osii.processors.text import LocalStatsKeywordsEnricher

    methods = [file_insights.FileTopics(), LocalStatsKeywordsEnricher(), file_insights.FileSummary()]
    descriptors = [{**m.descriptor.model_dump(mode="json"), "base_url": "http://processor.invalid"} for m in methods]
    monkeypatch.setattr(file_methods, "discover_remote_processors", lambda: descriptors)
    monkeypatch.setenv("OSII_MODEL_GATEWAY_SECRET", "isolated-test-gateway-secret")
    models = {"version": 1, "defaults": {"chat": "small"}, "models": {
        name: {"model": name + "-model", "type": "ollama-local", "capabilities": ["chat"]}
        for name in ("small", "large")
    }}
    save_models_config(models)
    rows = [{"topic": "Bird habitat", "evidence": "Woodpeckers forage in forests"},
            {"topic": "Unverified", "evidence": "Not found in source"}]
    def chat(request, messages, *, structured=False):
        assert request.model_context.bindings["chat"] == "large"
        assert request.model_context.token
        if structured:
            return json.dumps({"topics": rows}), {}
        return "# Habitat\nWoodpeckers forage in forests. [Source 1]", {}

    def enrich(url, *, payload):
        processor = methods[0 if payload["model_context"] else 1]
        return processor.enrich(EnrichmentRequest.model_validate(payload)).model_dump(mode="json")

    monkeypatch.setattr(file_insights, "_chat", chat)
    monkeypatch.setattr(remote, "_request_json", enrich)
    monkeypatch.setattr(remote.ProcessorClient, "synthesize", lambda self, request: methods[2].synthesize(request))
    selected = {"file_ids": ["sha256-0"]}
    def send(method, **kw):
        review = plan(client, method, **selected, **kw)
        path = "/" + review["id"]
        post(client, path + "/queue", trial=False, mode="all")
        work()
        run = client.get(API + path).json()["remainder"]
        assert not run["failed"], run["examples"][0]
        return run["examples"][0]

    stats = send("local.stats-keywords")
    assert "forests" in stats["after"].lower()
    bindings = {"chat": "large"}
    topic = send("core.file-topics", bindings=bindings)
    assert topic["before"] == stats["after"]
    assert topic["after"] == "Bird habitat — Woodpeckers forage in forests"
    assert "Skipped" in topic["note"]
    assert plan(client, "local.stats-keywords", **selected)["counts"] == {"current": 1}
    assert plan(client, "core.file-topics", **selected, bindings=bindings)["counts"] == {"current": 1}
    assert plan(client, "core.file-topics", **selected)["counts"] == {"different": 1}
    first = send("firstN")
    second = send("core.file-summary", bindings=bindings)
    assert first["after"] and second["before"] == first["after"]
    assert "# Habitat" in second["after"]
    assert plan(client, "core.file-summary", **selected, bindings=bindings)["counts"] == {"current": 1}
    frozen = plan(client, "core.file-topics", **selected)
    models["models"]["small"]["model"] = "changed"
    save_models_config(models)
    response = client.post(API + "/" + frozen["id"] + "/queue", json={"mode": "all", "trial": True})
    assert response.status_code == 409 and "model changed" in response.text


def test_edited_summary_protected_and_stale_text(client, library):
    from osii.domain.artifacts.products import publish_product
    path = library / "objects" / "sha256-0" / "synth.txt"
    publish_product(library, path, {"artifact_type": "text", "title": "Summary", "text": "Reviewed"}, origin="human")
    preview = plan(client, "firstN")
    assert preview["counts"] == {"missing": 7, "protected": 1, "no_text": 1}
    post(client, "/" + preview["id"] + "/queue", mode="all", trial=False)
    work()
    assert path.read_text() == "Reviewed"
    write_text_file(library, "sha256-1", "Revised.")
    assert plan(client, "firstN")["counts"] == {"current": 6, "protected": 1, "stale": 1, "no_text": 1}


def test_old_metadata_survives_summary_only_pass(client, library):
    from osii.domain.read.synthesis import get_suggested_metadata
    from osii.domain.storage.objects import update_synthesis_provenance
    fid = "sha256-0"
    update_synthesis_provenance(library, fid, synthesizer_name="old-writer", synthesizer_version="1",
        config={"model": "earlier-model", "document_metadata": {
            "title": {"value": "Bird habitat"}, "author": {}, "date": {},
        }})
    original = get_suggested_metadata(library, fid)
    assert original["metadata_processor"] == "old-writer"
    review = plan(client, "firstN", file_ids=[fid])
    post(client, "/" + review["id"] + "/queue", mode="missing", trial=False)
    work()
    assert get_suggested_metadata(library, fid) == original


def test_collection_membership_frozen_and_trial_errors_excluded_from_remainder(client, library, monkeypatch):
    from osii.domain.scopes.collections import create_collection, add_documents_to_collection
    collection = create_collection(library, name="Birds")
    members = [f"sha256-{i}" for i in range(6)]
    add_documents_to_collection(library, collection["id"], members)
    scope = {"scope_type": "collection", "collection_id": collection["id"]}
    selected = post(client, scope=scope, label="Birds", method="stats_keywords")
    assert selected["counts"] == {"missing": 6}
    path = "/" + selected["id"]
    post(client, path + "/queue", mode="missing", trial=True)
    original = options_worker.apply_method
    calls = []
    def record(root, run_id, item, *args):
        calls.append(item["file_id"])
        if item["file_id"] == members[1]:
            raise ValueError("One unavailable file")
        return original(root, run_id, item, *args)
    monkeypatch.setattr(options_worker, "apply_method", record)
    work()
    add_documents_to_collection(library, collection["id"], ["sha256-6"])
    assert client.post(API + path + "/queue", json={"mode": "all", "trial": False}).status_code == 409
    queued = post(client, path + "/queue", mode="missing", trial=False)
    assert queued["trial"]["failed"] == 1 and queued["remainder"]["total"] == 1
    work()
    assert calls == members
    assert post(client, scope=scope, label="Birds", method="stats_keywords")["counts"] == {"missing": 2, "current": 5}


def test_unregistered_scope_and_incompatible_processors_are_not_widened(client, library, monkeypatch):
    from osii.processor_sdk import Capability, ProcessorDescriptor, ProcessorKind
    def example(name, scopes, outputs):
        return {**ProcessorDescriptor(name=name, display_name=name, kind=ProcessorKind.ENRICHER,
            description="Example", version="1", capabilities=Capability(scope_types=scopes,
            output_kinds=outputs)).model_dump(mode="json"), "base_url": "http://processor.invalid"}
    monkeypatch.setattr(file_methods, "discover_remote_processors", lambda: [
        example("sample.one", ["object"], ["measures"]),
        example("sample.two", ["root"], ["measures"]),
        example("sample.multiple", ["object"], ["measures", "more"]),
    ])
    methods = client.get(API).json()["methods"]
    assert [m["id"] for m in methods if m["id"].startswith("sample.")] == ["sample.one"]
    request = {"scope": {"scope_type": "root"}, "label": "Selected", "method": "sample.one"}
    for data in ({"file_ids": []}, {"file_ids": ["sha256-0", "gone"]}, {"folder": ".."},
                 {"scope": {"scope_type": "root", "selection": "gone"}}):
        assert client.post(API, json={**request, **data}).status_code == 409
    assert not jobs.claim_next_queue_job()
