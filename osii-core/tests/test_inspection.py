"""Inspect persisted results without creating history or reading original files."""

from contextlib import closing
import json
import sqlite3
from uuid import uuid4

import pytest

from osii.domain.catalog_db import create_schema
from osii.domain.processing import jobs
from osii.domain.storage import inspection
from osii.domain.storage.database_query import QueryRejected
from osii.domain.storage.product_history import save_manifest
from osii.domain.storage.sqlite_query import SQLiteExplorer
from osii.worker import execute_job


API = "/api/admin/database"


def test_intake_lineage_survives_without_original(client, temp_data_root, temp_osii_root):
    path = temp_data_root / "note.txt"
    path.write_text("Autumn leaves fall. Autumn foliage changes.", encoding="utf-8")
    result = client.post("/api/runs", json={
        "queue_paths": [str(path)], "synthesizer_name": "firstN", "enricher_name": "stats_keywords",
        "extractor_overrides": {".txt": "native_text"}, "build_embeddings": False,
    })
    assert result.is_success, result.text
    job = jobs.claim_next_queue_job("worker")
    execute_job(job)
    jobs.complete_queue_job(job["id"])
    run = jobs.get_run(job["run_id"])
    assert run["status"] == "done", run["items"]
    fid = run["items"][0]["file_id"]
    path.unlink()
    info = client.get(f"{API}/lineage/{fid}").json()
    assert not info["warnings"]
    assert info["document"]["products"] == 2
    assert info["document"]["summary_processor"] == "firstN"
    assert info["text"][0]["run_id"] == job["run_id"]
    for product in info["products"]:
        assert product["linked"] and product["run_id"] == job["run_id"]
        assert product["input_id"] == info["text"][0]["variant_id"]
        assert product["input_state"] == "matched"
    assert json.loads(info["runs"][0]["steps"])["synthesizer"] == "done"
    excerpts = client.get(API + "/documents?method=firstN&state=excerpt").json()
    assert excerpts["total"] == excerpts["overview"]["excerpt"] == 1
    assert excerpts["overview"]["no_summary"] == 0
    assert client.get(API + "/documents?state=missing_run").json()["total"] == 0


@pytest.fixture
def sample(temp_osii_root):
    root = temp_osii_root
    (root / "state").mkdir(exist_ok=True)
    with closing(sqlite3.connect(root / "state/catalog.sqlite3")) as db, db:
        create_schema(db)
        db.executemany("""INSERT INTO documents(file_id,filename,source_relpath,status,updated_utc)
            VALUES (?, ?, ?, 'done','now')""", ((str(i), f"item{i:03}.pdf", f"folder/{i}") for i in range(75)))
        db.execute("""INSERT INTO extraction_variants(file_id,variant_id,is_primary,text_chars,text_sha256,relpath)
            VALUES ('0','b',1,100,'same','test')""")
        db.execute("""INSERT INTO semantic_indexes(index_id,provider_id,model,relpath)
            VALUES ('idx','test','vector-a','index')""")
    (root / "index").mkdir()
    (root / "index/segments.mapping.jsonl").write_text(
        json.dumps({"file_id": "0", "source_extraction_id": "b"}) + "\n" +
        json.dumps({"file_id": "0", "source_extraction_id": "b", "truncated": True}) + "\n")
    provenance = {"processor": {"name": "test.summarize", "version": "1"},
                  "config": {"private": "private-value"}, "input_text_sha256": "same", "input_extraction_id": "b",
                  "model": "writer-alias", "models": {"chat": {"model": "writer-a", "alias": "writer-alias"}}}
    save_manifest(root, root / "objects/0/synth.txt", {"current": "edited", "revisions": [
        {"id": "one", "origin": "generated", "provenance": provenance},
        {"id": "edited", "origin": "human", "parent": "one", "provenance": provenance},
        {"id": "two", "origin": "generated", "provenance": {"tool": "unselected"}},
    ]})
    save_manifest(root, root / "objects/0/enrichments/new-kind--a.json", {"current": "x", "revisions": [
        {"id": "x", "origin": "generated", "provenance": {"tool": "test.a", "input_extraction_id": "a"}},
    ]})
    jobs.configure_job_store(root)
    jobs.save_run({"id": "old", "workflow": "intake", "status": "error", "total": 1,
                   "items": [{"file_id": "0", "status": "error", "error": "private-value"}]})
    return root


def test_current_protected_unmatched_and_unknown(sample, client):
    page = client.get(API + "/documents?state=protected&method=writer-a").json()
    assert page["total"] == 1
    assert client.get(API + "/documents?state=with:new-kind").json()["total"] == 1
    assert client.get(API + "/documents?state=without:new-kind").json()["total"] == 74
    assert page["rows"][0]["revisions"] == 4
    assert page["rows"][0]["chunks"] == 2
    info = client.get(API + "/lineage/0").json()
    assert "private-value" not in json.dumps(info)
    by_id = {r["revision_id"]: r for r in info["products"]}
    assert by_id["edited"]["is_current"] and by_id["edited"]["parent"] == "one"
    assert not by_id["two"]["is_current"]
    assert by_id["x"]["input_state"] == "different"
    assert by_id["one"]["input_state"] == "matched"
    assert by_id["one"]["model_source"] == "target"
    assert by_id["one"]["model"] == "writer-a"
    assert "writer-alias" not in page["methods"]
    assert all(r["run_id"] is None for r in by_id.values())
    assert info["embeddings"][0]["truncated"] == 1
    for state in ("failed", "changed", "missing_run"):
        assert client.get(API + "/documents?state=" + state).json()["total"] == 1
    assert client.get(API + "/documents?index=idx").json()["total"] == 74
    explorer = SQLiteExplorer(sample)
    sql = """SELECT d.filename,p.product,p.model,r.status FROM product_revisions p
          JOIN documents d USING(file_id) JOIN file_runs r USING(file_id) WHERE p.is_current"""
    assert explorer.query(sql)["row_count"] == 2
    for denied in ("SELECT * FROM run_items", "SELECT data_json FROM file_runs",
                   "SELECT * FROM inspection.run_ids", "SELECT * FROM inspection.files", "SELECT config FROM product_revisions"):
        with pytest.raises(QueryRejected):
            explorer.query(denied)


def test_overview_counts_across_pages_and_ignores_only_status(sample):
    with closing(sqlite3.connect(sample / "state/catalog.sqlite3")) as db, db:
        db.executemany("""INSERT INTO extraction_variants
            (file_id,variant_id,extractor_name,status,is_primary,text_chars,relpath)
            VALUES ('0',?,?,?,0,120,'other')""", [("v1", "ocr", "done"), ("v2", "failed", "error")])
    snap = inspection.snapshot(sample)
    page = inspection.documents(snap, state="no_summary")
    assert page["total"] == 74
    assert page["overview"] == dict(total=75, no_text=74, no_summary=74, excerpt=0, no_index=74, changed=1, metadata_review=0)
    assert inspection.documents(snap, offset=50)["overview"] == {}
    filtered = inspection.documents(snap, state="with:new-kind", search="item00")
    assert filtered["total"] == 1 and filtered["overview"]["total"] == 10
    assert filtered["rows"][0]["alternate_readers"] == ["ocr"]
    assert inspection.documents(snap, state="no_text", method="writer-a")["overview"]["total"] == 1
    assert inspection.documents(snap, index="idx")["overview"]["changed"] == 0
    assert inspection.documents(snap, search="no-match")["overview"]["total"] == 0
    assert inspection.documents(snap, state="changed", selection=snap.as_of)["file_ids"] == ["0"]


def test_bounded_snapshot_selection_and_refresh(sample, client):
    url = API + "/documents"
    page = client.get(url + "?desc=true").json()
    assert len(page["rows"]) == page["next"] == 50
    assert page["rows"][0]["file_id"] == "74"
    assert len(client.get(url + "?offset=50").json()["rows"]) == 25
    query = {"selection": page["as_of"], "state": "no_summary", "search": "item00"}
    assert client.get(url, params=query).json()["file_ids"] == list("123456789")
    assert client.get(url + "?sort=x").status_code == 422
    assert client.get(url + "?scan=" + uuid4().hex).status_code == 409
    assert client.get(API + "/lineage/missing").status_code == 422
    with (sample / "index/segments.mapping.jsonl").open("a") as stream:
        stream.write("invalid")
    newer = client.get(url + "?refresh=true").json()
    assert newer["warnings"] and not newer["indexes"][0]["readable"]
    assert newer["rows"][0]["chunks"] == 0
    assert "no_index" not in newer["overview"]
    assert client.get(url + "?index=idx").status_code == 422
    assert client.get(url, params=query).status_code == 422
    assert inspection.documents(inspection.snapshot(sample))["as_of"] == newer["as_of"]


def test_embedding_error_is_visible_even_after_successful_read(sample):
    from osii.domain.storage.run_records import write_embeddings

    with closing(sqlite3.connect(sample / "state/jobs.sqlite3")) as db, db:
        db.execute("UPDATE run_items SET status='done'")
        write_embeddings(db, "old", {"completed": [], "failures": {"0": "private-value"}})
    snap = inspection.snapshot(sample)
    assert inspection.documents(snap, state="failed")["total"] == 1
    row = inspection.lineage(snap, "0")["runs"][0]
    assert row["status"] == "done" and row["embedding_status"] == "error"
    assert "private-value" not in str(row)


def test_processor_reported_model_and_idempotent_commit(temp_osii_root):
    from dataclasses import replace
    from osii.domain.catalog_db import rebuild_catalog
    from osii.domain.read.sidecar import SidecarLibraryReader
    from osii.domain.storage.sidecar_commits import SidecarProcessingCommitter
    from test_processing_commits import FILE_ID, derived, extraction

    writer = SidecarProcessingCommitter(temp_osii_root)
    writer.commit(extraction())
    cmd = derived(SidecarLibraryReader(temp_osii_root))
    cmd = replace(cmd, response=cmd.response.model_copy(update={"metadata": {"model": "test-model"}}),
                  provenance={"run_id": "unknown-run"})
    writer.commit(cmd)
    assert writer.commit(cmd).replayed
    rebuild_catalog(temp_osii_root)
    product, = inspection.lineage(inspection.snapshot(temp_osii_root), FILE_ID)["products"]
    assert product["model"] == "test-model" and product["model_source"] == "reported"
    assert product["run_id"] == "unknown-run" and not product["linked"]


def test_legacy_summary_and_mismatched_vector_do_not_create_history(sample):
    obj = sample / "objects/1"
    obj.mkdir(parents=True, exist_ok=True)
    (obj / "synth.txt").write_text("Legacy summary")
    (sample / "index/segments.mapping.jsonl").write_text(json.dumps({"file_id": "0", "source_extraction_id": "older"}))
    snap = inspection.snapshot(sample)
    info = inspection.lineage(snap, "1")
    assert not info["products"] and info["document"]["summary_origin"] == "unversioned"
    assert inspection.documents(snap, state="no_summary")["total"] == 73
    assert inspection.lineage(snap, "0")["document"]["changed_inputs"] == 2
    assert not (obj / "extractions").exists()
