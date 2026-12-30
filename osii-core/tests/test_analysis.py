import pytest
from fastapi.testclient import TestClient

from osii.domain.artifacts.products import (
    edit_product_data, product_path, publish_product, read_product,
)
from osii.domain.processing import jobs
from osii.processor_sdk import (
    ProcessorClient, ProcessorDescriptor, create_processor_app, processor_operation,
)
from osii.processors.field_counts import FieldCounts
from osii.worker import execute_job

SCOPE = {"scope_type": "root"}
FILENAME = "evidence--test.json"
DATA = {
    "artifact_type": "table", "title": "Lessons",
    "columns": [{"key": name, "label": name.title()} for name in ("user", "agency", "lesson")],
    "rows": [
        {"user": "Driver", "agency": "North", "lesson": "Test radios"},
        {"user": "Medic", "agency": " north ", "lesson": "test   RADIOS"},
        {"user": "Medic", "agency": "South", "lesson": "Test radios"},
        {"user": "Driver", "agency": "North", "lesson": None},
    ],
}


@pytest.fixture
def submission(temp_osii_root):
    revision = publish_product(temp_osii_root, product_path(temp_osii_root, SCOPE, FILENAME), DATA)
    return {
        "scope": SCOPE,
        "enricher_name": FieldCounts.name,
        "input_product": {"filename": FILENAME, "revision": revision["id"]},
        "enricher_config": {"field": "lesson", "group_by": "agency"},
    }


def test_operations_do_not_change_legacy_v1_payloads():
    descriptor = FieldCounts().describe()
    legacy = {k: v for k, v in descriptor.items() if k not in {"operation", "input_product"}}
    assert ProcessorDescriptor.model_validate(legacy).model_dump(mode="json") == legacy
    assert processor_operation(legacy, "enricher") == "enrichment"
    assert processor_operation(descriptor, "enricher") == "analysis"
    with pytest.raises(ValueError):
        ProcessorDescriptor.model_validate({**descriptor, "kind": "extractor"})
    with pytest.raises(ValueError):
        ProcessorDescriptor.model_validate({**descriptor, "operation": "enrichment"})


def test_table_analysis_end_to_end(client, temp_osii_root, submission):
    tools = client.get("/api/enrichment-jobs/tools").json()["methods"]
    method = next(row for row in tools if row["id"] == FieldCounts.name)
    assert method["inputs"] == ["table"] and method["operation"] == "analysis"
    table = client.post("/api/products/list", json=SCOPE).json()["products"][0]
    assert table["revision"] == submission["input_product"]["revision"]
    assert table["columns"] == DATA["columns"] and table["row_count"] == 4
    response = client.post("/api/enrichment-jobs/run", json=submission)
    assert response.status_code == 200, response.text
    assert "Test radios" not in response.text
    job = jobs.claim_next_queue_job("worker")
    execute_job(job)
    execute_job(job)
    jobs.complete_queue_job(job["id"])
    rows = client.get("/api/queue?sort=analysis").json()["rows"]
    row = next(item for item in rows if item["run_id"] == job["run_id"])
    assert row["stages"] == {"analysis": {"status": "done", "processor": FieldCounts.name}}
    products = client.post("/api/products/list", json=SCOPE).json()["products"]
    finding, = [item for item in products if item.get("operation") == "analysis"]
    address = {"scope": SCOPE, "filename": finding["filename"]}
    history = client.post("/api/products/revisions", json=address).json()
    assert history["input_state"] == "current"
    revision, = history["revisions"]
    provenance = revision["provenance"]
    assert provenance["operation"] == "analysis" and provenance["tool"] == FieldCounts.name
    assert provenance["input_product"]["revision"] == table["revision"]
    assert provenance["config"] == submission["enricher_config"]
    data = revision["data"]
    assert data["rows"] == [
        {"group": "North", "value": "Test radios", "count": 2},
        {"group": "South", "value": "Test radios", "count": 1},
    ]
    assert data["row_provenance"][0][0]["source_origin"]["rows"] == [1, 2]
    assert "1 skipped" in data["description"]
    edit_product_data(temp_osii_root, SCOPE, FILENAME, {**DATA, "rows": []}, table["revision"])
    assert client.post("/api/products/revisions", json=address).json()["input_state"] == "stale"


@pytest.mark.parametrize("bad", [
    {"input_product": None}, {"enricher_name": "stats_keywords"},
    {"enricher_config": {"field": "unknown"}},
    {"scope": {"scope_type": "folder", "folder_id": "elsewhere"}},
    {"input_product": {"filename": "../table.json", "revision": "anything"}},
])
def test_bad_selections_never_reach_the_queue(client, submission, bad):
    assert client.post("/api/enrichment-jobs/run", json={**submission, **bad}).status_code == 400


def test_edited_input_before_execution_is_not_silently_replaced(client, submission, temp_osii_root):
    response = client.post("/api/enrichment-jobs/run", json=submission)
    assert response.status_code == 200
    edit_product_data(temp_osii_root, SCOPE, FILENAME, {**DATA, "rows": []}, submission["input_product"]["revision"])
    with pytest.raises(ValueError, match="table changed"):
        execute_job(jobs.claim_next_queue_job("worker"))
    assert len(client.post("/api/products/list", json=SCOPE).json()["products"]) == 1
    assert client.post("/api/enrichment-jobs/run", json=submission).status_code == 400


def test_external_module_discovered_and_called_over_v1(client, temp_osii_root, submission, monkeypatch):
    class Example(FieldCounts):
        descriptor = FieldCounts.descriptor.model_copy(update={"name": "example.compare"})

    service = TestClient(create_processor_app(Example()))
    url = "http://example.invalid"
    monkeypatch.setattr("osii.processors.remote.configured_processor_urls", lambda: [url])
    monkeypatch.setattr("osii.processors.remote._request_json", lambda *args, **kwargs: service.get("/v1/descriptor").json())
    methods = client.get("/api/enrichment-jobs/tools").json()["methods"]
    assert any(item["id"] == "example.compare" and item["operation"] == "analysis" for item in methods)
    calls = []

    def post(self, path, payload_json):
        import json
        payload = json.loads(payload_json)
        calls.append(path)
        assert not payload["scope"]["documents"]
        assert payload["scope"]["metadata"]["table_input"]["revision"] == submission["input_product"]["revision"]
        return service.post(path, json=payload).json()

    monkeypatch.setattr(ProcessorClient, "_post", post)
    submission["enricher_name"] = "example.compare"
    assert client.post("/api/enrichment-jobs/run", json=submission).status_code == 200
    execute_job(jobs.claim_next_queue_job("worker"))
    assert calls == ["/v1/enrich"]


def test_analysis_on_text_uses_existing_worker(client, sample_osii_object, temp_osii_root):
    scope = {"scope_type": "object", "file_id": sample_osii_object["file_id"]}
    response = client.post("/api/enrichment-jobs/run", json={"scope": scope, "enricher_name": "stats_keywords"})
    assert response.status_code == 200, response.text
    execute_job(jobs.claim_next_queue_job("worker"))
    product = read_product(temp_osii_root, product_path(temp_osii_root, scope, "keywords--stats_keywords.json"))
    assert product["revisions"][0]["provenance"]["operation"] == "analysis"


def test_preflight_runs_a_sample_table_without_writing_a_product(client):
    result = client.post("/api/intake/preflight", json={
        "processors": [{"name": FieldCounts.name, "kind": "enricher"}],
    })
    assert result.json()["results"][0]["ok"], result.text
    assert not client.post("/api/products/list", json=SCOPE).json()["products"]


def test_distinct_entities_and_multiple_lessons_are_counted_per_row():
    from osii.domain.processing.table_analysis import sample_table_request

    request = sample_table_request(FieldCounts().describe(), "sample")
    request.config["distinct"] = "agency"
    request.scope.metadata["table_input"]["data"]["rows"] = [
        {"agency": "City Transit", "lesson": ["Test radios"]},
        {"agency": "city transit", "lesson": ["Test radios", "Carry batteries", " carry BATTERIES"]},
        {"agency": "Water", "lesson": ["Carry batteries"]},
        {"agency": None, "lesson": []},
    ]
    output = FieldCounts().enrich(request).artifacts[0].standard_data
    assert [(row["value"], row["count"], row["distinct"]) for row in output.rows] == [
        ("Carry batteries", 2, 2), ("Test radios", 2, 1),
    ]
    assert output.row_provenance[0][0].source_origin["rows"] == [2, 3]
    assert "1 skipped" in output.description and "1 blank Agency" in output.description


def test_oversize_table_fails_before_submission(client, submission, monkeypatch):
    monkeypatch.setattr("osii.domain.processing.table_analysis.MAX_TABLE_BYTES", 10)
    response = client.post("/api/enrichment-jobs/run", json=submission)
    assert response.status_code == 400 and "smaller table" in response.text


def test_table_change_during_analysis_prevents_publication(client, temp_osii_root, submission, monkeypatch):
    original = FieldCounts.enrich

    def edit_input(self, request):
        result = original(self, request)
        edit_product_data(temp_osii_root, SCOPE, FILENAME, {**DATA, "rows": []}, submission["input_product"]["revision"])
        return result

    monkeypatch.setattr(FieldCounts, "enrich", edit_input)
    assert client.post("/api/enrichment-jobs/run", json=submission).status_code == 200
    with pytest.raises(ValueError, match="table changed"):
        execute_job(jobs.claim_next_queue_job("worker"))
    assert len(client.post("/api/products/list", json=SCOPE).json()["products"]) == 1


def test_intake_reports_the_processors_operation(client, temp_osii_root, temp_data_root):
    text = temp_data_root / "review.txt"
    text.write_text("Drivers tested radios. Dispatchers tested radios.", encoding="utf-8")
    response = client.post("/api/runs", json={
        "queue_paths": [str(text)], "enricher_name": "stats_keywords",
        "extractor_overrides": {".txt": "native_text"}, "build_embeddings": False,
    })
    assert response.status_code == 200, response.text
    job = jobs.claim_next_queue_job("worker")
    execute_job(job)
    jobs.complete_queue_job(job["id"])
    run = jobs.get_run(job["run_id"])
    assert run.get("enricher_operation") == "analysis", run["items"]
    row = next(row for row in client.get("/api/queue?query=analysis").json()["rows"]
               if row["run_id"] == run["id"])
    assert row["stages"]["analysis"]["status"] == "done"
    assert "enrichment" not in row["stages"]
    scope = {"scope_type": "object", "file_id": run["items"][0]["file_id"]}
    saved = read_product(temp_osii_root, product_path(temp_osii_root, scope, "keywords--stats_keywords.json"))
    assert saved["revisions"][0]["provenance"]["operation"] == "analysis"
