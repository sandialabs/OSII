"""Whole-scope Q&A through the public planner, processors and durable worker."""

from pathlib import Path

import pytest

from osii.domain.document_qa import analysis, candidates, model, review, tools
from osii.domain.processing import jobs
from osii.domain.storage.objects import write_text_file
from osii.processor_sdk import EnrichmentRequest, ProcessorClient
from osii.worker import execute_job


@pytest.mark.parametrize("spec", [
    {"kind": "roles"}, {"kind": "roles", "subjects": ["A", "B"]},
    {"kind": "figures", "subjects": ["A", "a"]}, {"kind": "figures", "subjects": ["a,b"]},
    {"kind": "themes", "subjects": ["manual"]}, {"kind": "sql"},
])
def test_reject_invalid_study(spec):
    with pytest.raises(ValueError):
        candidates.Study(**spec)


def test_analysis_counts_distinct_documents_including_no_match_in_denominator():
    hit = dict(file_id="a", page=1, char_start=1, char_end=3, value="Trees", kind="Theme", excerpt="Trees")
    sources = {key: dict(document=key, year="2001", period="2000s") for key in "ab"}
    table = analysis.evidence_table({"accepted": [hit, hit], "sources": sources}, "What changed?")
    ref = {"filename": "qa-evidence.json", "revision": "abc"}
    counts, _ = analysis.count({"scope_type": "root"}, "example", table, ref, True)
    row, = counts.rows
    assert (row["count"], row["distinct"], row["group_total"], row["share"]) == (2, 1, 2, 50)
    assert counts.row_provenance[0][0].source_origin == {"revision": "abc", "rows": [1, 2]}
    assert table.row_provenance[-1][0].file_id == "b"


def test_figures_check_later_occurrences_pages_and_verbatim_measures():
    first = "ABC office " + "x" * 500 + " "
    text = first + "ABC reviewed 42\nplans."
    doc = {"file_id": "a", "text": text, "pages": [(0, len(first), 1), (len(first), len(text), 2)]}
    item, = candidates.figure_candidates(doc, ["ABC"])
    assert item["char_start"] == len(first) and item["page"] == 2
    assert "office" not in item["excerpt"]
    assert item["quote"] == "ABC reviewed 42 plans"
    for junk in ["ABC Activity 2017", "ABC 12 Main Street", "ABC cost $42 fee"]:
        assert not list(candidates.figure_candidates(dict(doc, text=junk, pages=[]), ["ABC"]))
    report = dict(doc, text="XYZ roster. ABC handled 42 repairs.", pages=[])
    only, = candidates.figure_candidates(report, ["XYZ", "ABC"])
    assert only["value"] == "ABC"
    decision = review.Decisions(decisions=[{"id": 1, "label": "reported"}])
    assert review.select([item], decision) == [item]
    with pytest.raises(model.InvalidReply, match="one decision"):
        review.select([item, item], decision)
    with pytest.raises(model.ModelFailure, match="unknown candidate"):
        review.select([item], review.Picks(ids=[6]))


def test_review_checkpoints_ignore_changed_inputs(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    calls = []
    storage = SimpleNamespace(root=tmp_path, directory=tmp_path, guard=nullcontext)
    options = {"target": {"alias": "test"}}
    monkeypatch.setattr(model, "complete", lambda *args: calls.append(args) or review.Picks(ids=[1]))

    def run(value):
        return review.checkpoint(storage, options, "Review", {"text": value}, review.Picks, lambda p: p.ids)

    assert run("A") == run("A") == run("B") == [1]
    assert len(calls) == 2


@pytest.mark.parametrize("kind,subjects,expected", [
    ("roles", ["Editor"], "Mia Jones"), ("themes", [], "Gardens"), ("figures", ["ABC"], "ABC"),
    ("roles", ["Treasurer"], None),
])
@pytest.mark.parametrize("source_mode", ["library", "file", "selection"])
def test_approved_study_runs_real_structured_evidence_and_analysis(
    kind, subjects, expected, source_mode, client, temp_osii_root, temp_data_root, sample_osii_object, monkeypatch,
):
    modules = Path(__file__).resolve().parents[2] / "osii-processor-modules"
    monkeypatch.syspath_prepend(str(modules / "tabular-dataset-processors"))
    from tabular_processors.evidence import StructuredEvidence

    processor = StructuredEvidence()
    remote = "osii.processors.remote."
    monkeypatch.setattr(remote + "configured_processor_urls", lambda: ["http://example.invalid"])
    monkeypatch.setattr(remote + "_request_json", lambda *a, **kw: processor.descriptor.model_dump(mode="json"))
    text = "Editor: Mia Jones\nGardens and more gardens. ABC reviewed 42 plans."
    write_text_file(temp_osii_root, sample_osii_object["file_id"], text)
    extracted = []

    def post(self, path, payload_json):
        extracted.append(path)
        return processor.enrich(EnrichmentRequest.model_validate_json(payload_json)).model_dump(mode="json")

    def complete(root, target, instruction, data, schema):
        if schema is tools.Plan:
            return schema(steps=[tools.Step(action="analysis", title="Compare",
                                            study=candidates.Study(kind=kind, subjects=subjects))])
        if schema is candidates.Vocabulary:
            return schema(themes=[dict(label="Gardens", terms=["gardens"])])
        assert len(data["passages"]) == 1 and "file_id" not in str(data)
        if schema is review.Decisions:
            return schema(decisions=[{"id": 1, "label": "reported"}])
        return schema(ids=[1])

    monkeypatch.setattr(ProcessorClient, "_post", post)
    monkeypatch.setattr(model, "destination", lambda *_: dict(alias="test", fingerprint="id", remote=True, model="demo"))
    monkeypatch.setattr(model, "complete", complete)
    payload = dict(alias="test", question="What changed?", fingerprint="id", confirmed=True)
    params = {}
    if source_mode != "library":
        from osii.domain.catalog_db import rebuild_catalog
        from osii.extraction.native_text_extractor import NativeTextExtractor

        other = temp_data_root / "outside.txt"
        other.write_text("Editor: Other Name. Gardens. ABC reviewed 999 plans.")
        NativeTextExtractor().extract(source_path=other, data_volume_root=temp_data_root.parent,
                                      osii_store=temp_osii_root)
        rebuild_catalog(temp_osii_root)
        assert client.get("/api/document-qa/preview").json()[1]["total_files"] == 2
    if source_mode == "file":
        params["file"] = sample_osii_object["file_id"]
    elif source_mode == "selection":
        saved = client.post("/api/document-qa/selections", json={"file_ids": [sample_osii_object["file_id"]]})
        assert saved.is_success, saved.text
        params["selection"] = saved.json()["selection"]
    payload.update(params)
    response = client.post("/api/document-qa", json=payload)
    assert response.is_success, response.text
    offer = response.json()["panels"][0]["offer"]
    assert offer["documents"] == 1
    path = "/api/document-qa/analysis"
    start = dict(**payload, membership=offer["membership"], study=offer["study"], approved=True)
    for override, code in [({"approved": False}, 422), ({"confirmed": False}, 409),
                           ({"membership": "a"*64}, 409), ({"scan": "a"*32}, 422)]:
        assert client.post(path, json={**start, **override}).status_code == code
    assert not jobs.claim_next_queue_job("test")
    result = client.post(path, json=start)
    assert result.status_code == 202, result.text
    url = path + "/" + result.json()["run_id"]
    assert client.get(url, params=params).json()["status"] == "queued"
    assert client.get(url + "?collection=missing").status_code == 404
    history = "/api/document-qa/analyses"
    assert client.get(history, params=params).json()["items"] == []
    job = jobs.claim_next_queue_job("test")
    execute_job(job)
    data = client.get(url, params=params).json()
    assert data["status"] == "done" and data["coverage"]["processed_characters"] == len(text)
    report = data["result"]
    assert report["periods"] == {"Undated": 1}
    if expected:
        assert report["rows"][0]["value"] == expected
        assert report["groups"][0]["distinct"] == 1 and report["counts"]["revision"]
    else:
        assert not report["rows"] and not report["groups"]
    assert client.get(history, params=params).json()["items"] == [
        {"id": result.json()["run_id"], "question": payload["question"]}
    ]
    assert not jobs.recent_analyses({"scope_type": "collection", "collection_id": "other"})
    if params:
        assert client.get(url).status_code == 404
        assert client.get(history).json()["items"] == []
    assert len(extracted) == 1
