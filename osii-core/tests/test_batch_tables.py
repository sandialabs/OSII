import json

import pytest

from osii.domain.artifacts.products import product_path, read_product
from osii.domain.processing import jobs
from osii.domain.processing.batch_tables import combine_tables
from osii.domain.processing.table_analysis import sample_table_request
from osii.domain.storage.objects import append_manifest_record, write_text_file
from osii.processor_sdk import ProcessorClient, ProcessorDescriptor
from osii.processors.field_counts import FieldCounts
from osii.worker import execute_job


def partition(text="item", refs=None):
    return {"result": {"artifacts": [{"id": "sample", "data": {
        "artifact_type": "table", "title": "Test", "columns": [{"key": "example", "label": "Example"}],
        "rows": [{"example": text}],
        "row_provenance": refs if refs is not None else [[{"file_id": "a", "char_start": 0, "char_end": 4}]],
    }}]}}


def test_table_partitions_are_bounded_and_require_consistent_grounded_rows(monkeypatch):
    with pytest.raises(ValueError, match="source"):
        combine_tables([partition(refs=[])], "sample", {})
    with pytest.raises(ValueError, match="span"):
        combine_tables([partition(refs=[[{"file_id": "a"}]])], "sample", {})
    later = partition()
    later["result"]["artifacts"][0]["data"]["columns"][0]["key"] = "other"
    with pytest.raises(ValueError, match="schema"):
        combine_tables([partition(), later], "sample", {})
    with pytest.raises(ValueError, match="missing"):
        combine_tables([partition(), {"result": {"artifacts": []}}], "sample", {})
    monkeypatch.setattr("osii.domain.processing.table_analysis.MAX_TABLE_BYTES", 1200)
    with pytest.raises(ValueError, match="4 MB"):
        combine_tables([partition("a" * 620), partition("b" * 620)], "sample", {})


def test_frozen_windows_publish_one_replayable_table(client, temp_osii_root, sample_osii_object, monkeypatch):
    fid = sample_osii_object["file_id"]
    scope = {"scope_type": "object", "file_id": fid}
    text = "alpha " * 17000 + "end"
    write_text_file(temp_osii_root, fid, text)
    append_manifest_record(temp_osii_root, fid, {
        "id": "later", "kind": "text", "span": {"char_start": 36, "char_end": len(text)},
        "source_origin": {"page": 2},
    })
    descriptor = ProcessorDescriptor(
        name="example.tables", version="1", display_name="Example", kind="enricher",
        description="Window results", capabilities={"batch_reduction": "tables", "output_kinds": ["table"]},
        config_schema={"properties": {"field": {"type": "string", "default": "value"}}},
    ).model_dump(mode="json")
    monkeypatch.setattr("osii.processors.remote.configured_processor_urls", lambda: ["http://example.invalid"])
    monkeypatch.setattr("osii.processors.remote._request_json", lambda *a, **kw: descriptor.copy())
    calls = []

    def post(self, path, payload_json):
        payload = json.loads(payload_json)
        document, = payload["scope"]["documents"]
        assert document["file_id"] == fid and "table_input" not in payload["scope"]["metadata"]
        assert payload["config"] == {"field": "value"}
        start = document["metadata"]["source_char_start"]
        if not calls:
            assert document["metadata"]["page_breaks"] == [36]
        calls.append(start)
        if len(calls) == 2:
            raise ValueError("Interrupted")
        result = partition(document["text"][:4], [[{"file_id": fid, "char_start": 0, "char_end": 4}]])
        return {"request_id": payload["request_id"], "processor": descriptor,
                "artifacts": [{"id": "example", "kind": "table", "media_type": "application/json",
                               "standard_data": result["result"]["artifacts"][0]["data"]}]}

    monkeypatch.setattr(ProcessorClient, "_post", post)
    response = client.post("/api/enrichment-jobs/run", json={"scope": scope, "enricher_name": descriptor["name"]})
    assert response.status_code == 200, response.text
    job = jobs.claim_next_queue_job("test")
    with pytest.raises(ValueError, match="Interrupted"):
        execute_job(job)
    assert not any(p["artifact_type"] == "table" for p in client.post("/api/products/list", json=scope).json()["products"])
    execute_job(job)
    assert len(calls) == 3 and calls[0] == 0 < calls[1] == calls[2]
    result, = [p for p in client.post("/api/products/list", json=scope).json()["products"]
               if p["artifact_type"] == "table"]
    table = read_product(temp_osii_root, product_path(temp_osii_root, scope, result["filename"]))
    assert table["revisions"][0]["provenance"]["config"] == {"field": "value"}
    assert [refs[0]["page"] for refs in table["data"]["row_provenance"]] == [1, 2]
    assert table["data"]["row_provenance"][1][0]["char_start"] == calls[1]
    response = client.post("/api/enrichment-jobs/run", json={
        "scope": scope, "enricher_name": FieldCounts.name, "enricher_config": {"field": "example"},
        "input_product": {"filename": result["filename"], "revision": result["revision"]},
    })
    assert response.status_code == 200, response.text


def test_compare_group_shares_deduplicate_files_and_include_empty_windows():
    request = sample_table_request(FieldCounts().describe(), "sample")
    data = request.scope.metadata["table_input"]["data"]
    data["columns"].append({"key": "period", "label": "Period"})
    request.config.update(group_by="period", distinct="agency")
    data["rows"] = [
        {"period": "early", "agency": "A", "lesson": ["one", "two"]},
        {"period": "early", "agency": "a", "lesson": "one"},
        {"period": "early", "agency": "B", "lesson": []},
        {"period": "late", "agency": "C", "lesson": "one"},
    ]
    rows = FieldCounts().enrich(request).artifacts[0].standard_data.rows
    assert [(r["value"], r["count"], r["distinct"], r["group_total"], r["share"]) for r in rows] == [
        ("one", 2, 1, 2, 50.0), ("two", 1, 1, 2, 50.0), ("one", 1, 1, 1, 100.0)]
