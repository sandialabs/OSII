"""Exercise model-backed evidence through the public catalog and the durable worker."""

import json

import pytest

from osii.domain import tool_actions
from osii.domain.artifacts.products import product_path, read_product
from osii.domain.processing import jobs
from osii.domain.processing.scope_batches import BatchLimits, input_batches, method_limits
from osii.domain.storage.objects import write_text_file
from osii.processor_sdk import ProcessorClient, ProcessorDescriptor
from osii.worker import execute_job


def descriptor():
    return ProcessorDescriptor(
        name="test.cited", version="1", display_name="Example", kind="enricher",
        description="Identify observations", system_prompt="Use only the supplied passages.",
        model_requirements={"chat": "required", "embedding": "required"},
        capabilities={"batch_reduction": "tables", "output_kinds": ["table"], "max_batch_documents": 1},
        config_schema={
            "required": ["question"],
            "properties": {
                "question": {"type": "string", "minLength": 1, "maxLength": 40, "examples": ["Why?"]},
                "max_input_chars": {"type": "integer", "default": 1100},
            },
        },
    ).model_dump(mode="json")


def test_batch_contract_preserves_legacy_wire_shape_and_never_mixes_sources():
    legacy = ProcessorDescriptor(name="old", version="1", display_name="Original", kind="enricher",
                                 description="Legacy extension").model_dump(mode="json")
    assert "system_prompt" not in legacy and "max_batch_documents" not in legacy["capabilities"]
    assert method_limits(legacy, {}) == BatchLimits()
    limits = method_limits(descriptor(), {"max_input_chars": 1200})
    docs = [{"file_id": "a", "text": "a" * 1300}, {"file_id": "b", "text": "b"}]
    batches = list(input_batches(docs, limits))
    assert [len(batch) for batch in batches] == [1, 1, 1]
    assert [len(batch[0]["text"]) for batch in batches] == [1200, 100, 1]


def test_frozen_method_and_model_provenance_survives_retry(
    client, temp_osii_root, sample_osii_object, monkeypatch,
):
    fid = sample_osii_object["file_id"]
    scope = {"scope_type": "object", "file_id": fid}
    write_text_file(temp_osii_root, fid, "a" * 1200)
    method = descriptor()
    bindings = {"chat": "language", "embedding": "meaning"}
    monkeypatch.setattr("osii.processors.remote.configured_processor_urls", lambda: ["http://example.invalid"])
    monkeypatch.setattr("osii.processors.remote._request_json", lambda *a, **kw: method.copy())
    monkeypatch.setattr(tool_actions, "resolve_tool_models", lambda *a: bindings)
    monkeypatch.setattr(tool_actions, "model_connection", lambda alias, *_: {
        "type": "test", "model": f"{alias}-model", "api_key": "sensitive-test-only",
    })
    monkeypatch.setattr("osii.processors.remote._model_context", lambda **kw: None)
    catalog = client.get("/api/enrichment-jobs/tools").json()["methods"]
    entry = next(item for item in catalog if item["id"] == method["name"])
    assert entry["system_prompt"] == method["system_prompt"]
    assert entry["limits"] == {"documents": 1, "characters": 1100}
    submit = {"enricher_name": method["name"], "scope": scope}
    for invalid in ({}, {"question": "   "}, {"question": "q" * 41}):
        bad = client.post("/api/enrichment-jobs/run", json={**submit, "enricher_config": invalid})
        assert bad.status_code == 400
    assert not jobs.claim_next_queue_job("test")
    result = client.post("/api/enrichment-jobs/run", json={**submit, "enricher_config": {"question": "Why?"}})
    assert result.status_code == 200, result.text
    job = jobs.claim_next_queue_job("test")
    calls = []

    def post(self, path, payload_json):
        payload = json.loads(payload_json)
        doc, = payload["scope"]["documents"]
        calls.append(doc["metadata"]["source_char_start"])
        if len(calls) == 2:
            raise ValueError("Interrupted")
        return {"request_id": payload["request_id"], "processor": method, "artifacts": [{
            "id": "empty", "kind": "table", "media_type": "application/json",
            "standard_data": {"artifact_type": "table", "title": "Matches", "columns": [], "rows": []},
        }]}

    monkeypatch.setattr(ProcessorClient, "_post", post)
    with pytest.raises(ValueError, match="Interrupted"):
        execute_job(job)
    execute_job(job)
    assert calls == [0, 1100, 1100]
    table, = [p for p in client.post("/api/products/list", json=scope).json()["products"]
              if p["artifact_type"] == "table"]
    data = read_product(temp_osii_root, product_path(temp_osii_root, scope, table["filename"]))
    provenance = data["revisions"][0]["provenance"]
    assert provenance["config"] == {"question": "Why?", "max_input_chars": 1100}
    assert provenance["system_prompt"] == method["system_prompt"]
    assert provenance["run_id"] == result.json()["run_id"]
    assert provenance["model_targets"] == {
        key: {"alias": value, "model": f"{value}-model", "endpoint_type": "test"}
        for key, value in bindings.items()
    }
    assert "sensitive-test-only" not in json.dumps(data)
