from contextlib import closing

from pydantic import ValidationError
import pytest

from osii.domain.document_qa import model, tools
from osii.domain.catalog_db import connect_catalog, ensure_catalog

TARGET = dict(alias="test", fingerprint="abc", remote=True, model="example")
ASK = {"alias":"test", "fingerprint":"abc", "question":"Show a chart of file types."}


def test_rejects_unbounded_plans():
    for step in ({"action":"shell"}, {"action":"files","sql":"DELETE"}, {"action":"files","limit":31},
                 {"action":"passages","scope":"other"}, {"action":"group","metric":"arbitrary"}):
        with pytest.raises(ValidationError):
            tools.Step.model_validate({"title":"Test", **step})
    with pytest.raises(ValidationError):
        tools.Plan(steps=[tools.Step(title="Files", action="files")] * 5)


def test_agent_scope_approval_and_chart_counts(client, temp_osii_root, monkeypatch):
    from osii.domain.scopes.collections import create_collection
    ensure_catalog(temp_osii_root)
    collection = create_collection(temp_osii_root, name="One")["id"]
    with closing(connect_catalog(temp_osii_root)) as db, db:
        for name in ["one.pdf", "two.pdf", "favicon.ico"]:
            db.execute("""INSERT INTO documents(file_id,filename,source_relpath,suffix,size_bytes,status,sha256,updated_utc)
                          VALUES (?,?,?,?,?,'done','test','today')""", (name,name,name,"."+name.split(".")[-1],42))
        db.execute("INSERT INTO collection_documents VALUES (?, 'one.pdf', 'today')", (collection,))
    calls = []
    def complete(root, target, instruction, data, schema):
        calls.append(data)
        if schema is tools.Plan:
            return schema(steps=[tools.Step(action="group",title="By type",view="bars"),
                                 tools.Step(action="files",title="Files")])
        return schema(answer="One file [S1, S2].")
    monkeypatch.setattr(model, "destination", lambda *_: TARGET)
    monkeypatch.setattr(model, "complete", complete)
    endpoint = "/api/document-qa"
    assert client.post(endpoint, json=ASK).status_code == 409
    assert client.post(endpoint, json={**ASK,"confirmed":True,"fingerprint":"wrong"}).status_code == 409
    assert not calls
    answer = client.post(endpoint, json={**ASK, "confirmed":True, "collection":collection})
    assert answer.is_success, answer.text
    assert answer.json()["answer"] == "One file [S1] [S2]."
    chart, files = answer.json()["panels"]
    assert chart["rows"][0]["n"] == 1 and chart["rows"][0]["size"] == 42
    assert files["rows"][0]["file_id"] == "one.pdf"
    assert "two.pdf" not in str(calls) and "file_id" not in str(calls)
    assert client.post(endpoint, json={**ASK, "confirmed":True}).json()["panels"][0]["total_files"] == 2


def test_agent_queue_is_preview_only_and_bad_citation_does_not_hide_results(client, temp_data_root, temp_osii_root, monkeypatch):
    from osii.domain.storage.sidecar_jobs import SidecarJobStore
    from osii.worker import execute_job
    (temp_data_root / "draft.pdf").touch()
    (temp_data_root / "other.txt").touch()
    key = client.post("/api/queue/scan").json()["run_id"]
    queue = SidecarJobStore(temp_osii_root)
    claim = queue.claim("qa-worker")
    execute_job(claim.job.native, library_root=temp_osii_root)
    queue.finish(claim.lease)
    preview = client.get("/api/document-qa/preview", params={"scan": key}).json()
    assert preview[1]["total_files"] == 2
    assert {row["label"] for row in preview[1]["rows"]} == {".pdf", ".txt"}
    with pytest.raises(ValueError, match="file details only"):
        tools.execute(temp_osii_root, None, key, tools.Step(action="passages", title="Read", query="secret"))

    def complete(root, target, instruction, data, schema):
        if schema is tools.Plan:
            return schema(steps=[tools.Step(action="prepare_queue", title="Read PDFs", suffix="pdf")])
        return schema(answer="Already processed [S7].")
    monkeypatch.setattr(model, "destination", lambda *_: TARGET)
    monkeypatch.setattr(model, "complete", complete)
    answer = client.post("/api/document-qa", json={**ASK, "confirmed":True, "scan":key}).json()
    assert answer["warning"] and "S7" not in answer["answer"]
    row, = answer["panels"][0]["rows"]
    assert row["name"] == "draft.pdf"
    assert len(queue.list()) == 1


def test_ollama_override_requires_confirmation_and_changes_binding(monkeypatch, tmp_path):
    monkeypatch.setattr(model, "model_connection", lambda *_: {
        "capabilities": ["chat"], "type": "ollama-local", "base_url": "http://127.0.0.1:11434", "model": "example",
    })
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    local = model.destination(tmp_path, "test")
    assert not local["remote"]
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://models.example.org")
    remote = model.destination(tmp_path, "test")
    assert remote["remote"] and remote["host"] == "models.example.org"
    assert remote["fingerprint"] != local["fingerprint"]
    with pytest.raises(model.ModelFailure, match="connection changed"):
        model.complete(tmp_path, local, "", {}, tools.Plan)
