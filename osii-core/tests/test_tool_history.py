from uuid import uuid4

from osii.domain.processing.jobs import configure_job_store, create_run_record, save_run


def test_recent_work_order_and_scope_without_answers(client, temp_osii_root):
    configure_job_store(temp_osii_root)
    path = "/api/work-history/search"
    scope = {"scope_type": "collection", "collection_id": "notes"}
    first, second = (str(uuid4()) for _ in range(2))
    for key in [first, second]:
        assert client.put(f"{path}/{key}", json={"title": key, "data": {"scope": scope, "response": "private"}}).is_success
    assert client.patch(f"{path}/{first}", json={"pinned": True}).is_success
    assert client.get(path).json()["items"][0]["id"] == first
    page = client.get(path + "?order=recent&limit=1").json()
    assert page["more"] and page["items"][0]["id"] == second
    assert page["items"][0]["scope"] == scope
    assert "private" not in str(page)
    assert client.get(path + "?order=recent&offset=1").json()["items"][0]["id"] == first


def test_recent_runs_filter_by_tool_before_limit(client, temp_osii_root, tmp_path):
    root = temp_osii_root
    configure_job_store(root)
    scope = {"scope_type": "folder", "folder_id": "notes"}

    def record(**fields):
        run = create_run_record([tmp_path / "a.txt"], tmp_path, tmp_path, osii_root=root)
        run.update(status="done", scope=scope, **fields)
        if fields.get("tool_id") == "data":
            run["items"][0]["enrichment"] = {"data_path": "private/folder/evidence.json"}
        save_run(run)
        return run["id"]

    def recent(kind):
        response = client.get("/api/work-history/runs/" + kind)
        assert response.is_success, response.text
        return response.json()["items"]

    wiki = record(tool_id="custom", tool_action="wiki.write")
    old = record(tool_id="legacy", batch_progress={"reduction": "wiki"})
    study = record(tool_id="data", study_question="How many?", study_result={"private": "sample"})
    record(operation="synthesis")
    record(workflow="intake", operations={"extract": True, "embed": False})
    record(workflow="library", operations={"extract": True, "extractor_overrides": {".png": "ocr"}})
    record(tool_label="Full index rebuild")
    record(tool_id="core.document-metadata")
    for _ in range(42):
        record(tool_id="data")
    assert [row["id"] for row in recent("wiki")] == [old, wiki]
    assert recent("wiki")[0]["scope"] == scope
    questions = recent("ask")
    assert [row["id"] for row in questions] == [study]
    assert questions[0]["title"] == "How many?"
    assert "private" not in str(questions)
    for tool in ["summary", "read", "index", "ocr", "metadata"]:
        assert len(recent(tool)) == 1
    results = recent("processor?method=data")
    assert len(results) == 40 and results[0]["file"] == "evidence.json"
    page = client.get("/api/work-history/runs/processor?method=data&offset=40").json()
    assert len(page["items"]) == 2 and not page["more"]
    assert {row["id"] for row in results}.isdisjoint(row["id"] for row in page["items"])
    assert client.get("/api/work-history/runs/wiki?limit=1").json()["more"]
    assert client.get("/api/work-history/runs/wiki?offset=-1").status_code == 422
    assert "private" not in str(results)
    assert not recent("processor?method=unknown")
    assert client.get("/api/work-history/runs/processor").status_code == 422
    folder = tmp_path / "second"
    folder.mkdir()
    other = client.post("/api/libraries", json={"name": "Second", "path": str(folder)}).json()["id"]
    assert client.post(f"/api/libraries/{other}/open").is_success
    assert not recent("wiki")


def test_full_history_finds_followups_and_deletes_one_attempt(client, temp_osii_root):
    configure_job_store(temp_osii_root)
    path = "/api/work-history/chat"
    ids = [str(uuid4()) for _ in range(23)]
    for index, key in enumerate(ids):
        messages = [{"role": "user", "content": "First question"},
                    {"role": "assistant", "content": "Private answer"}]
        if index == 0:
            messages.append({"role": "user", "content": "Find the treasurer"})
        assert client.put(f"{path}/{key}", json={
            "title": "First question", "data": {"messages": messages},
        }).is_success
    page = client.get(path + "?order=recent&offset=20").json()
    assert page["total"] == 23 and not page["more"]
    assert [row["id"] for row in page["items"]] == ids[2::-1]
    filtered = client.get(path + "?q=TREASURER").json()
    assert filtered["total"] == 1 and filtered["items"][0]["id"] == ids[0]
    assert not client.get(path + "?q=Private").json()["items"]
    assert "Private" not in str(filtered)
    for key in ids[:2]:
        assert client.put(f"/api/work-history/search/{key}", json={
            "title": "Typo", "data": {"failed": True},
        }).is_success
    assert client.delete(f"/api/work-history/search/{ids[0]}").is_success
    rows = client.get("/api/work-history/search").json()["items"]
    assert len(rows) == 1 and rows[0]["failed"] and rows[0]["id"] == ids[1]
    assert client.get(path).json()["total"] == 23
