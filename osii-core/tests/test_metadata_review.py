from osii.domain.catalog_db import rebuild_catalog
from osii.domain.document_metadata import synthesis_labels
from osii.domain.processing import jobs
from osii.domain.read.synthesis import get_suggested_metadata
from osii.domain.scopes.library_metadata import _saved_field
from osii.domain.storage.objects import update_synthesis_provenance

ROUTE = "/api/scopes/metadata-review"


def first_pass(root, fid):
    update_synthesis_provenance(root, fid, synthesizer_name="ollama.synthesizer",
        synthesizer_version="test", config={"model": "first-model", "document_metadata": {
            "model": "alias", "title": {}, "author": {"value": "OSII"}, "date": {},
        }})
    rebuild_catalog(root)


def test_author_names_follow_the_same_source_precedence_with_or_without_quotes():
    for method, evidence in (("text_llm", None), ("text_llm", "Published by OSII"), ("human", None)):
        labels = synthesis_labels({"document_metadata": {"title": {}, "date": {}, "method": method,
            "author": {"value": "OSII", "evidence": evidence}}})
        assert _saved_field("author", labels, {})[0] == "OSII"
        expected = "OSII" if method == "human" else "File author"
        assert _saved_field("author", labels, {"author": "File author"})[0] == expected
    assert _saved_field("author", {}, {"author": "OSII"}) == ("OSII", ("file", None))


def test_review_uses_frozen_model_and_rechecks_manual_edits(client, temp_osii_root, sample_osii_object):
    fid = sample_osii_object["file_id"]
    first_pass(temp_osii_root, fid)
    summary = client.post("/api/scopes/overview", json={"scope_type":"root"}).json()["library_metadata"]
    authors = summary["document_fields"]["author"]
    assert authors["recorded_count"] == 1
    assert authors["rows"] == [{"label": "OSII", "count": 1, "sources": [
        {"kind": "ai", "processor": "ollama.synthesizer", "count": 1},
    ]}]
    page = client.get(ROUTE, params={"field":"author", "label":"OSII", "model":"first-model"}).json()
    row, = page["items"]
    assert row["processor"] == "ollama.synthesizer" and row["model"] == "first-model"
    assert row["revision"] and row["value"] == "OSII" and row["evidence"] is None
    assert client.get(ROUTE, params={"field": "author", "only": "unquoted"}).json()["items"] == [row]
    assert not client.get(ROUTE, params={"field":"author", "model":"different"}).json()["items"]
    saved = client.put(f"/api/objects/{fid}/metadata", json={"values":{"author":"Reviewed"}, "expected_revision":None})
    assert saved.is_success, saved.text
    body = {"field":"author", "model":"second", "selected":{fid:row["revision"]}}
    result = client.post(ROUTE + "/queue", json=body).json()
    assert not result["queued"] and len(result["failed"]) == 1
    edited, = client.get(ROUTE, params={"field":"author", "label":"Reviewed"}).json()["items"]
    assert edited["kind"] == "edited" and edited["revision"] is None
    assert client.post(ROUTE + "/queue", json={**body, "selected":{str(n):"rev" for n in range(101)}}).status_code == 422


def test_review_queues_only_metadata_and_runs_on_saved_text(client, temp_osii_root, sample_osii_object, monkeypatch):
    from osii.domain import tool_actions
    from osii.domain.document_metadata import METADATA_ENRICHER
    from osii.processor_sdk import Capability, ProcessorDescriptor, ProcessorKind
    from osii.processors import remote
    from osii.worker import execute_job

    root, fid = temp_osii_root, sample_osii_object["file_id"]
    first_pass(root, fid)
    # An automated review merged an older author with a different model's title.
    # Its top-level model is not the author source. A separate newer synthesis
    # also exists, but was never responsible for that saved author.
    from osii.domain.artifacts.products import publish_product
    from osii.domain.document_metadata import metadata_product_path
    publish_product(root, metadata_product_path(root, fid), {
        "artifact_type": "document_metadata", "title": "Document metadata",
        "document_metadata": {"method": "text_llm", "model": "title-reviewer",
                              "author": {"value":"OSII"}, "title": {}, "date": {}},
        "metadata_sources": {"author": {"kind":"ai", "processor":"earlier.synthesizer"}},
    })
    record, = client.get(ROUTE, params={"field":"author", "model":"earlier.synthesizer"}).json()["items"]
    assert record["model"] is None and record["value"] == "OSII"
    descriptor = ProcessorDescriptor(
        name=METADATA_ENRICHER, version="1.0.0", display_name="Suggest metadata",
        description="Metadata", kind=ProcessorKind.ENRICHER,
        capabilities=Capability(scope_types=["object"], output_kinds=["document_metadata"]),
    ).model_dump(mode="json")
    method = remote.RemoteEnricher({**descriptor, "base_url": "http://metadata.test"})
    monkeypatch.setattr(tool_actions, "resolve_enricher", lambda _: method)
    monkeypatch.setattr(tool_actions, "resolve_tool_models", lambda processor, req, root, overrides: overrides)
    monkeypatch.setattr(tool_actions, "model_connection", lambda alias, root: {"model":"second-model"})

    def complete(url, *, payload):
        assert payload["scope"]["documents"][0]["text"] == "Thermal calibration drift was reduced."
        return {
            "request_id": payload["request_id"], "processor": descriptor,
            "artifacts": [{
                "id": "metadata", "kind": "document_metadata", "media_type": "application/json",
                "standard_data": {"artifact_type": "table", "title": "Suggestions",
                                  "columns": [{"key": "value", "label": "Value"}],
                                  "rows": [{"value": "Thermal calibration"}]},
                "metadata": {"document_metadata": {"model": "second", "title": {
                    "value": "Thermal calibration", "evidence": "Thermal calibration"}, "author": {}, "date": {}}},
            }],
        }

    monkeypatch.setattr(remote, "_request_json", complete)
    result = client.post(ROUTE + "/queue", json={"field":"author", "model":"second",
                         "selected":{fid:record["revision"],"missing":"invalid"}}).json()
    assert len(result["failed"]) == 1 and result["failed"][0]["file_id"] == "missing"
    job, = result["queued"]
    run = jobs.get_run(job["run_id"])
    assert run["tool_id"] == METADATA_ENRICHER and run["model_bindings"] == {"chat":"second"}
    execute_job(jobs.claim_next_queue_job("review-worker"))
    run = jobs.get_run(job["run_id"])
    assert run["status"] == "done", run.get("error")
    labels = get_suggested_metadata(root, fid)
    assert labels["metadata_processor"] == METADATA_ENRICHER
    assert labels["metadata_model"] == "second-model"
    assert not labels["document_metadata"]["author"]["value"]
    title, = client.get(ROUTE, params={"field":"title", "label":"Thermal calibration"}).json()["items"]
    assert title["evidence"] == "Thermal calibration"
