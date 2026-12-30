"""End-to-end local Q&A with deterministic model replies and the real Queue."""

import csv
from hashlib import sha256
import json

import pytest

from osii.domain.artifacts.text_representations import get_preferred_text_representation
from osii.domain.catalog_db import rebuild_catalog
from osii.domain.document_qa import model
from osii.domain.processing import jobs
from osii.domain.processing.scope_batches_local import LocalBatchStorage
from osii.domain.scopes.collections import add_documents_to_collection, create_collection
from osii.domain.storage.objects import write_meta_toml, write_text_file
from osii.rag.strategies.comprehensive import Answer, SectionReview
from osii.worker import execute_job

API = "/api/document-qa"
START = API + "/analysis"
QUESTION = "Why did the proposed trail move and where did the alternatives disagree?"
TARGET = dict(alias="test", fingerprint="demo", model="example", host="example.invalid", remote=True)


@pytest.fixture
def library(temp_osii_root, monkeypatch):
    monkeypatch.setattr(model, "destination", lambda *_: TARGET)
    monkeypatch.setattr(model, "complete", lambda *_: pytest.fail("Preview must be local"))
    return temp_osii_root


def add(root, name, text):
    fid = sha256(name.encode()).hexdigest()
    meta = write_meta_toml(root, fid, "source/" + name, name, "text/plain", len(text), "today", fid)
    meta.with_name("provenance.toml").write_text('[provenance]\nstatus="done"\n')
    if text:
        write_text_file(root, fid, text)
    return fid


def proposal(client, **scope):
    request = dict(question=QUESTION, alias="test", fingerprint="demo", comprehensive=True, **scope)
    response = client.post(API, json=request)
    assert response.is_success, response.text
    offer = response.json()["panels"][0]["offer"]
    assert offer["study"] == {"kind": "question"}
    return offer, dict(**request, confirmed=True, approved=True, membership=offer["membership"], study=offer["study"])


def start(client, payload):
    response = client.post(START, json=payload)
    assert response.status_code == 202, response.text
    return response.json()["run_id"]


def finding(quote="wet soil"):
    return SectionReview(findings=[dict(quote=quote, observation="Drainage concern")])


def test_all_343_files_reach_review_and_only_the_collection_can_supply_evidence(client, library, monkeypatch):
    bodies = {f"Issue {i:03}.txt": f"Issue {i}. " + ("wet soil" if i % 2 == 0 else "no change") for i in range(343)}
    ids = [add(library, name, text) for name, text in bodies.items()]
    add(library, "Outside.txt", "secret")
    cid = create_collection(library, name="Issues")["id"]
    add_documents_to_collection(library, cid, ids)
    scope = dict(collection=cid)
    offer, payload = proposal(client, **scope)
    assert offer["documents"] == offer["sections"] == 343
    assert offer["characters"] == sum(map(len, bodies.values()))
    rid = start(client, payload)
    url = START + "/" + rid
    assert client.get(url).status_code == 404
    assert client.get(url + "/coverage.csv", params=scope).status_code == 409
    assert client.get(url, params=scope).json()["review"]["pending"] == 343
    queued = client.get("/api/queue?stage=analysis").json()["rows"][0]
    assert queued["run_id"] == rid and queued["file_count"] == 343 and "pause" in queued["controls"]
    inspection = client.get(f"/api/runs/{rid}/inspection").json()
    assert inspection["study"] and inspection["run"]["scope"]["collection_id"] == cid
    seen, combined, answers = {}, [], []

    def complete(root, target, instruction, data, schema):
        assert target == TARGET and data["question"] == QUESTION
        assert "secret" not in str(data) and "source/" not in str(data) and "file_id" not in str(data)
        if schema is SectionReview:
            assert data["filename"] not in seen
            seen[data["filename"]] = data["text"]
            return finding() if "wet soil" in data["text"] else schema(findings=[])
        assert schema is Answer and 1 <= len(data["items"]) <= 6
        assert data["archive_coverage"]["examined"] == 343
        combined.extend(item["filename"] for item in data["items"] if "filename" in item)
        answers.append(data["final"])
        return schema(answer="Drainage [" + data["items"][0]["refs"][0] + "]")

    monkeypatch.setattr(model, "complete", complete)
    job = jobs.claim_next_queue_job("worker")
    assert jobs.queue_activity()["runs"][0]["total"] == 343
    execute_job(job)
    jobs.complete_queue_job(job["id"])
    assert seen == bodies
    assert sorted(combined) == sorted(name for name, text in bodies.items() if "wet soil" in text)
    assert answers.count(True) == 1 and 1 < len(answers) <= offer["combine_calls"]
    result = client.get(url, params=scope).json()
    report = result["review"]
    assert result["status"] == "done" and report["examined"] == 343
    assert report["found"] == 172 and report["none"] == 171
    assert client.get(url + "/coverage.csv").status_code == 404
    exported = client.get(url + "/coverage.csv", params=scope)
    records = list(csv.DictReader(exported.text.splitlines()))
    assert len(records) == 343 and {row["File ID"] for row in records} == set(ids)
    assert all(row["Saved text SHA-256"] == sha256(bodies[row["Filename"]].encode()).hexdigest()
               and row["Run ID"] == rid for row in records)
    assert not report["pending"] and not report["missing"] and not report["failed"]
    assert "[" + report["citations"][0]["ref"] + "]" in report["answer"]
    assert report["citations"][0]["file_id"] in ids
    pages = [client.get(url, params={**scope, "offset": i}).json()["review"]
             for i in range(0, 343, report["limit"])]
    assert len(report["documents"]) == report["limit"]
    assert {d["file_id"] for p in pages for d in p["documents"]} == set(ids)
    filtered = client.get(url, params={**scope, "query": "issue 341", "outcome": "none"}).json()["review"]
    assert filtered["matched"] == 1 and filtered["documents"][0]["outcome"] == "none"
    assert client.get(API + "/analyses", params=scope).json()["items"] == [{"id": rid, "question": QUESTION}]
    assert client.get(API + "/analyses").json()["items"] == []


def test_pause_crash_recovery_and_retry_during_synthesis(client, library, monkeypatch):
    text = ("wet\nsoil " + "a" * 15990 + "\n") * 8
    fid = add(library, "long.txt", text)
    manifest = library / "objects" / fid / "manifest.jsonl"
    manifest.write_text(json.dumps(dict(kind="text", source_origin={"page": 2},
                                        span={"char_start": 0, "char_end": len(text)})))
    rebuild_catalog(library)
    offer, payload = proposal(client, file=fid)
    rid = start(client, payload)
    url = START + "/" + rid
    parts, groups = [], []

    def complete(root, target, instruction, data, schema):
        if schema is SectionReview:
            parts.append(data["text"])
            if len(parts) == 1:
                jobs.control_run(rid, "pause")
            return finding()
        groups.append(data["items"])
        if len(groups) == 2:
            raise model.ModelFailure("Interrupted synthesis")
        return Answer(answer="Drainage [" + data["items"][0]["refs"][0] + "]")

    monkeypatch.setattr(model, "complete", complete)
    first = jobs.claim_next_queue_job("one")
    execute_job(first)
    jobs.pause_queue_job(first["id"])
    partial = client.get(url, params={"file": fid}).json()
    assert partial["status"] == "paused" and partial["coverage"]["completed_batches"] == 1
    assert partial["review"]["examined"] == 0 and partial["review"]["pending"] == 1
    jobs.control_run(rid, "resume")
    jobs.claim_next_queue_job("lost")
    assert jobs.recover_stale_queue_jobs(stale_after_seconds=0) == [rid]
    job = jobs.claim_next_queue_job("replacement")
    with pytest.raises(model.ModelFailure, match="Interrupted synthesis"):
        execute_job(job)
    jobs.complete_queue_job(job["id"], error="Interrupted synthesis")
    assert not jobs.get_run(rid).get("study_result")
    jobs.control_run(rid, "retry")
    execute_job(jobs.claim_next_queue_job("retry"))
    assert "".join(parts) == text and len(parts) == offer["sections"]
    assert groups.count(groups[0]) == 1
    data = client.get(url, params={"file": fid}).json()
    assert data["status"] == "done" and data["review"]["examined"] == 1
    findings = data["review"]["documents"][0]["findings"]
    assert len(findings) == len(parts) and findings[-1]["char_start"] > 16000
    for item in findings:
        assert item["quote"] == text[item["char_start"]:item["char_end"]] == "wet\nsoil"
        assert item["page"] == 2


def test_missing_text_response_failures_and_review_binding(client, library, monkeypatch):
    fid = add(library, "A.txt", "intact")
    missing = add(library, "B.txt", "")
    rebuild_catalog(library)
    selection = client.post(API + "/selections", json={"file_ids": [fid, missing]}).json()["selection"]
    params = {"selection": selection}
    offer, payload = proposal(client, **params)
    assert offer["missing"] == 1 and offer["documents"] == 2
    for changes, status in [({"question": "Another?"}, 409), ({"fingerprint": "changed"}, 409),
                            ({"confirmed": False}, 409), ({"approved": False}, 422)]:
        assert client.post(START, json={**payload, **changes}).status_code == status
    (library / get_preferred_text_representation(library, fid)["path"]).write_text("edited")
    assert client.post(START, json=payload).status_code == 409
    assert not jobs.claim_next_queue_job()
    _, payload = proposal(client, **params)
    rid = start(client, payload)
    url = START + "/" + rid
    monkeypatch.setattr(model, "complete", lambda *_: finding("fabricated"))
    job = jobs.claim_next_queue_job("worker")
    with pytest.raises(model.InvalidReply):
        execute_job(job)
    jobs.complete_queue_job(job["id"], error="Invalid quote")
    data = client.get(url, params=params).json()["review"]
    assert data["failed"] == data["missing"] == 1 and data["examined"] == 0
    monkeypatch.setattr(model, "complete", lambda *_: SectionReview(findings=[]))
    jobs.control_run(rid, "retry")
    execute_job(jobs.claim_next_queue_job("retry"))
    data = client.get(url, params=params).json()["review"]
    assert data["examined"] == data["none"] == data["missing"] == 1
    assert not data["failed"] and not data["citations"] and "no supporting" in data["answer"]
    assert client.get(url).status_code == 404


def test_foreign_citations_and_changed_model_fail_closed(client, library, monkeypatch):
    add(library, "A.txt", "wet soil")
    rebuild_catalog(library)
    _, payload = proposal(client)
    rid = start(client, payload)
    monkeypatch.setattr(model, "destination", lambda *_: {**TARGET, "host": "other.invalid"})
    job = jobs.claim_next_queue_job("worker")
    with pytest.raises(ValueError, match="connection changed"):
        execute_job(job)
    jobs.complete_queue_job(job["id"], error="Changed model")
    jobs.control_run(rid, "retry")
    monkeypatch.setattr(model, "destination", lambda *_: TARGET)
    monkeypatch.setattr(model, "complete", lambda *args: finding() if args[-1] is SectionReview
                        else Answer(answer="Unrelated [S999]"))
    with pytest.raises(model.InvalidReply):
        execute_job(jobs.claim_next_queue_job("retry"))
    assert not jobs.get_run(rid).get("study_result")
    assert LocalBatchStorage(library, rid).summary()["completed_documents"] == 1


def test_no_model_calls_with_a_damaged_snapshot(client, library):
    add(library, "A.txt", "approved text")
    rebuild_catalog(library)
    _, payload = proposal(client)
    rid = start(client, payload)
    path = LocalBatchStorage(library, rid).directory / "map-0-0.json"
    path.write_text(path.read_text().replace("approved text", "replaced text"))
    with pytest.raises(ValueError, match="Saved text changed"):
        execute_job(jobs.claim_next_queue_job("worker"))
    assert jobs.get_run(rid)["batch_progress"]["completed_documents"] == 0


def test_cancel_stops_between_sections_without_publishing(client, library, monkeypatch):
    add(library, "long.txt", "wet soil " * 3000)
    rebuild_catalog(library)
    _, payload = proposal(client)
    rid = start(client, payload)

    def stop(*args):
        jobs.control_run(rid, "cancel")
        return finding()

    monkeypatch.setattr(model, "complete", stop)
    execute_job(jobs.claim_next_queue_job("worker"))
    run = jobs.get_run(rid)
    assert run["status"] == "cancelled" and "study_result" not in run
    assert run["batch_progress"]["completed_batches"] == 1
    assert client.get(START + "/" + rid).json()["review"]["examined"] == 0
