"""Source boundaries are enforced by Core, including after links are reopened."""

from contextlib import closing
import json
import pytest

from osii.domain.catalog_db import connect_catalog, ensure_catalog
from osii.domain.document_qa import model, tools
from osii.domain.scopes.search import build_scope_filters, file_matches_scope

ASK = "/api/document-qa"
QUESTION = dict(alias="model", question="Compare these files", fingerprint="test", confirmed=True)


@pytest.fixture
def library(temp_osii_root, monkeypatch):
    root = temp_osii_root
    ensure_catalog(root)
    with closing(connect_catalog(root)) as db, db:
        for i, path in enumerate(["source/A/report.txt", "source/A/old/index.txt",
                                  "source/AB/report.txt", "source/.osii/debug.txt"]):
            db.execute("""INSERT INTO documents(file_id,filename,source_relpath,suffix,size_bytes,status,sha256,updated_utc)
                          VALUES (?,?,?,'.txt',10,'done','hash','today')""", (str(i), path.split("/")[-1], path))
        db.execute("INSERT INTO folders VALUES ('a','A','.','today'),('old','A/old','A','today')")
        db.execute("INSERT INTO collections VALUES ('c','Archive','Primary issues','manual',NULL,'today','today')")
        db.execute("INSERT INTO collection_documents VALUES ('c','0','today')")
    monkeypatch.setattr(model, "destination", lambda *_: dict(fingerprint="test", remote=True, model="fixture"))
    return root


def test_paged_source_chooser_disambiguates_duplicates_and_browses_one_level(client, library):
    url = "/api/scopes/sources"
    first = client.get(url, params=dict(kind="object", limit=1, q="REPORT")).json()
    assert first["more"] and first["items"][0]["path"] == "source/A/report.txt"
    second = client.get(url, params=dict(kind="object", limit=1, offset=1, q="report")).json()
    assert not second["more"] and second["items"][0]["path"] == "source/AB/report.txt"
    assert not client.get(url, params=dict(kind="object", q="debug")).json()["items"]
    assert client.post(url + "/folder?path=source/A").json() == {"folder_id": "a"}
    virtual = client.post(url + "/folder?path=source/AB").json()
    assert client.get(ASK + "/selections/" + virtual["selection"]).json()["file_ids"] == ["2"]
    assert client.post(url + "/folder?path=source/missing").status_code == 404
    rows = client.get(url + "?kind=folder&kind=object&parent=a").json()["items"]
    assert {row["id"] for row in rows} == {"0", "old"}
    item = client.get(url + "?kind=collection&q=primary").json()["items"][0]
    assert item["count"] == 1 and item["description"] == "Primary issues"
    assert client.get(url + "?kind=object&parent=missing").status_code == 404


def test_selection_is_library_local_immutable_and_never_expands_on_error(client, library, monkeypatch):
    path = ASK + "/selections"
    first = client.post(path, json={"file_ids": ["2", "0", "2"]}).json()
    assert client.post(path, json={"file_ids": ["0", "2"]}).json() == first
    assert first["count"] == 2
    key = first["selection"]
    assert client.get(path + "/" + key).json()["file_ids"] == ["0", "2"]
    for ids in [[], ["0", "missing"], ["3"]]:
        assert client.post(path, json={"file_ids": ids}).status_code == 422
    monkeypatch.setattr(model, "complete", lambda *a: pytest.fail("invalid source reached the model"))
    for query in ["file=0&file=2", "file_id=0", "selection=", "file=0&collection=c"]:
        assert client.get(ASK + "/preview?" + query).status_code == 422
    for selection in [dict(file="missing"), dict(folder="missing"), dict(selection="1"*64),
                      dict(selection=key, collection="c"), dict(file="0", folder="a")]:
        assert client.post(ASK, json={**QUESTION, **selection}).status_code in (404, 422)
        assert client.get(ASK + "/preview", params=selection).status_code in (404, 422)
    with closing(connect_catalog(library)) as db, db:
        assert db.execute("SELECT count(*) FROM collections").fetchone()[0] == 1
        db.execute("DELETE FROM documents WHERE file_id='2'")
    assert client.get(ASK + "/preview", params={"selection": key}).status_code == 404


@pytest.mark.parametrize("which,expected", [("file", {"0"}), ("folder", {"0", "1"}), ("selection", {"0", "2"})])
def test_preview_facts_and_evidence_use_the_same_boundary(client, library, monkeypatch, which, expected):
    key = client.post(ASK + "/selections", json={"file_ids": ["0", "2"]}).json()["selection"]
    source = {which: {"file": "0", "folder": "a", "selection": key}[which]}
    files, facts = client.get(ASK + "/preview", params=source).json()
    assert {row["file_id"] for row in files["rows"]} == expected
    assert facts["total_files"] == len(expected)
    calls = []

    def complete(root, target, instruction, data, schema):
        calls.append(data)
        if schema is tools.Plan:
            return schema(steps=[tools.Step(title="Read", action="passages", query="revenue"),
                                 tools.Step(title="Count", action="group")])
        return schema(answer="Results [S1]")

    index = tools.embeddings_lexical_index_path(library)
    index.parent.mkdir(exist_ok=True, parents=True)
    index.touch()

    def search(root, **kwargs):
        filters = build_scope_filters(root, kwargs["scope"])
        # Simulate an out-of-date index returning all candidates including a different report.
        hits = [dict(file_id=str(i), filename="report.txt", snippet=f"revenue evidence-{i}", source_relpath=path)
                for i, path in enumerate(["source/A/report.txt", "source/A/old/index.txt", "source/AB/report.txt"])]
        assert {hit["file_id"] for hit in hits if file_matches_scope(
            file_id=hit["file_id"], source_relpath=hit["source_relpath"], scope_filters=filters)} == expected
        return "lexical", hits

    monkeypatch.setattr(tools, "dashboard_search", search)
    monkeypatch.setattr(model, "complete", complete)
    response = client.post(ASK, json={**QUESTION, **source})
    assert response.is_success, response.text
    passages, counts = response.json()["panels"]
    assert {row["file_id"] for row in passages["rows"]} == expected
    assert counts["total_files"] == len(expected)
    assert all((f"evidence-{i}" in json.dumps(calls)) == (str(i) in expected) for i in range(3))
    assert key not in json.dumps(calls) and "source/" not in json.dumps(calls)
    assert all(row["folder"].startswith("source/") for row in passages["rows"])
    assert len({row["document_number"] for row in calls[-1]["results"][0]["rows"]}) == len(expected)


def test_metadata_only_counts_are_scoped(client, library):
    with closing(connect_catalog(library)) as db, db:
        db.execute("UPDATE documents SET status='metadata_only' WHERE file_id IN ('1','2')")
    _, facts = client.get(ASK + "/preview?folder=a").json()
    assert facts["metadata_only"] == 1 and facts["total_files"] == 2


def test_direct_file_summary_uses_saved_text_without_an_index(library, monkeypatch):
    monkeypatch.setattr(tools, "get_preferred_text_representation",
                        lambda root, fid: {"text": ("test " * 1800 + "end of report") if fid == "0" else "outside"})
    panel = tools.execute(library, {"scope_type": "object", "file_id": "0"}, None,
                          tools.Step(action="passages", title="Read"))
    assert len(panel["rows"]) == 8 and panel["more"]
    assert panel["rows"][-1]["snippet"].endswith("end of report") and "outside" not in str(panel)


def test_postgres_picker_uses_active_library_without_sidecar_fallback(client, library, monkeypatch):
    from types import SimpleNamespace

    from osii.main import app

    def query(statement, **values):
        assert "WHERE active" in statement and "LIMIT :limit OFFSET :offset" in statement
        assert values["term0"] == "other" and values["limit"] == 13
        return [dict(file_id="other", filename="Other.txt", source_relpath="New/Other.txt", status=None)]

    lib = SimpleNamespace(query=query, folders=lambda: [dict(path="New", folder_id="new")])
    monkeypatch.setattr(app.state, "postgres_library", lib, raising=False)
    url = "/api/scopes/sources"
    assert client.get(url + "?kind=object&q=other").json()["items"][0]["id"] == "other"
    rows = client.post(url + "/resolve", json={"items": [{"kind": "folder", "id": "new"}]}).json()["items"]
    assert rows[0]["label"] == "New"


def test_queue_separates_selection_from_whole_library():
    from osii.domain.processing.queue_view import _group_id, scope_label

    scope = {"scope_type": "root", "selection": "a"*64}
    assert scope_label(scope, None)[0] == "Selected files"
    row = dict(kind="root", tool_id="test", path=None, location=None, id="run")
    assert _group_id(dict(row, scope=scope)) != _group_id(dict(row, scope={"scope_type": "root"}))


def test_selection_filters_real_index_before_ranking(temp_data_root, temp_osii_root, monkeypatch):
    from osii.domain.catalog_db import rebuild_catalog
    from osii.domain.scopes.sources import save_selection
    from osii.extraction.native_text_extractor import NativeTextExtractor
    from osii.indexing.chunking import write_chunk_manifest
    from osii.search.lexical import build_bm25_index

    root = temp_osii_root
    files = []
    for i in range(3):
        path = temp_data_root / f"file-{i}.txt"
        path.write_text(f"Document {i}. Calibration confirmed." if i < 2 else "Calibration outside. " * 100)
        files.append(NativeTextExtractor().extract(
            source_path=path, data_volume_root=temp_data_root.parent, osii_store=root)["file_id"])
    rebuild_catalog(root)
    write_chunk_manifest(root, chunk_size=100, overlap=20)
    build_bm25_index(root)
    key = save_selection(root, files[:2])["selection"]
    monkeypatch.setattr(tools, "get_preferred_text_representation",
                        lambda *args: pytest.fail("Expected both files in the index"))
    scope = {"scope_type": "root", "selection": key}
    panel = tools.execute(root, scope, None, tools.Step(title="Read", action="passages", query="calibration", limit=2))
    assert {row["file_id"] for row in panel["rows"]} == set(files[:2])
    assert "outside" not in str(panel)


@pytest.mark.parametrize("indexed", [True, False])
def test_comparison_finds_the_topic_in_each_document_even_when_plan_is_blank(
        client, temp_data_root, temp_osii_root, monkeypatch, indexed):
    from osii.domain.catalog_db import rebuild_catalog
    from osii.domain.scopes.sources import save_selection
    from osii.extraction.native_text_extractor import NativeTextExtractor
    from osii.indexing.chunking import write_chunk_manifest
    from osii.search.lexical import build_bm25_index

    root = temp_osii_root
    texts = {}
    for i, date in enumerate(["April 12", "April 16", "April 20"]):
        path = temp_data_root / f"Bulletin-{i}.txt"
        prefix = "Advertisements for local businesses. " * 37
        suffix = "Other news. " * 1700
        # Put the answer between the old fixed sample positions.
        text = prefix + f"Turbine inspection date: {date}. " + suffix
        if i == 2:
            text = f"Turbine inspection {date}. " * 500
        path.write_text(text)
        fid = NativeTextExtractor().extract(source_path=path, data_volume_root=temp_data_root.parent,
                                            osii_store=root)["file_id"]
        texts[fid] = text
    rebuild_catalog(root)
    if indexed:
        write_chunk_manifest(root, chunk_size=500, overlap=50)
        build_bm25_index(root)
    ids = list(texts)[:2]
    key = save_selection(root, ids)["selection"]
    calls = []

    def complete(root, target, instruction, data, schema):
        calls.append(data)
        if schema is tools.Plan:
            step = tools.Step(title="Read", action="passages", limit=1)
            return schema(steps=[step, step])
        return schema(answer="The dates differ [S1] [S2].")

    monkeypatch.setattr(model, "destination", lambda *_: dict(fingerprint="test", remote=True, model="fixture"))
    monkeypatch.setattr(model, "complete", complete)
    question = "Compare the turbine inspection dates. Cite each bulletin separately."
    result = client.post(ASK, json={**QUESTION, "question": question, "selection": key})
    assert result.is_success, result.text
    panel, = result.json()["panels"]
    assert "turbine inspection" in panel["step"]["query"]
    assert not panel["partial_coverage"] and panel["files_with_evidence"] == 2
    assert {r["file_id"] for r in panel["rows"]} == set(ids)
    for row in panel["rows"]:
        assert row["snippet"] == texts[row["file_id"]][row["char_start"]:row["char_end"]]
    assert len(calls) == 2
    prompt = json.dumps(calls[-1])
    assert "April 12" in prompt and "April 16" in prompt and "April 20" not in prompt
    assert not any(fid in prompt for fid in texts)
    assert tools.embeddings_lexical_index_path(root).is_file() == indexed


def test_one_file_cannot_take_all_the_passages(client, library, monkeypatch):
    key = client.post(ASK + "/selections", json={"file_ids": ["0", "2"]}).json()["selection"]
    index = tools.embeddings_lexical_index_path(library)
    index.parent.mkdir(exist_ok=True, parents=True)
    index.touch()
    hits = [dict(file_id="0", snippet=f"Target passage {i}.") for i in range(24)]
    monkeypatch.setattr(tools, "dashboard_search", lambda *args, **kwargs: ("lexical", hits))
    reads = []

    def read(root, fid):
        reads.append(fid)
        return {"text": "Target mentioned in this file too."}

    monkeypatch.setattr(tools, "get_preferred_text_representation", read)
    panel = tools.execute(library, {"scope_type": "root", "selection": key}, None,
                          tools.Step(action="passages", title="Find", query="Target"))
    assert [row["file_id"] for row in panel["rows"][:2]] == ["0", "2"]
    assert len(panel["rows"]) == 8 and panel["more"]
    assert reads == ["2"]


def test_injected_ranker_only_receives_authorized_candidates(client, library, monkeypatch):
    from osii.api.document_qa import passage_ranker
    from osii.rag.strategies import RankedEvidence

    def complete(root, target, instruction, data, schema):
        if schema is tools.Plan:
            return schema(steps=[tools.Step(title="Read", action="passages", query="topic")])
        return schema(answer="Final paragraph [S1]")

    seen = []

    def last(request):
        seen.append({item.file_id for item in request.candidates})
        assert "topic" in request.query
        return [RankedEvidence(request.candidates[-1].id, 1)]

    monkeypatch.setattr(model, "complete", complete)
    monkeypatch.setattr(tools, "get_preferred_text_representation", lambda root, fid: {"text": "topic " * 300 + "END"})
    monkeypatch.setitem(client.app.dependency_overrides, passage_ranker, lambda: last)
    result = client.post(ASK, json={**QUESTION, "file": "0"})
    assert result.is_success, result.text
    row, = result.json()["panels"][0]["rows"]
    assert seen == [{"0"}] and row["snippet"].endswith("END")


@pytest.mark.parametrize("count", [12, 36])
def test_one_off_coverage_is_explicit_and_bounded(client, library, monkeypatch, count):
    from osii.domain.scopes.sources import save_selection

    ids = [f"file-{i}" for i in range(count)]
    with closing(connect_catalog(library)) as db, db:
        db.executemany("""INSERT INTO documents(file_id,filename,source_relpath,status,sha256,updated_utc)
                       VALUES (?,?,?,'done','hash','today')""", [(fid, fid, fid) for fid in ids])
    key = save_selection(library, ids)["selection"]
    monkeypatch.setattr(tools, "get_preferred_text_representation",
                        lambda root, fid: {"text": "Solar panel output."})

    def complete(root, target, instruction, data, schema):
        if schema is tools.Plan:
            return schema(steps=[tools.Step(action="passages", title="Compare", query="solar")])
        return schema(answer="See the sources [S1]")

    monkeypatch.setattr(model, "complete", complete)
    result = client.post(ASK, json={**QUESTION, "selection": key})
    assert result.is_success, result.text
    panel, = result.json()["panels"]
    assert panel["files_with_evidence"] == min(count, tools.PASSAGES_PER_QUESTION)
    assert panel["partial_coverage"] == (count > tools.PASSAGES_PER_QUESTION)
    assert len({r["file_id"] for r in panel["rows"]}) == panel["files_with_evidence"]


def test_unread_or_unmatched_files_are_not_replaced_by_random_text(library, monkeypatch):
    from osii.domain.scopes.sources import save_selection

    key = save_selection(library, ["0", "1", "2"])["selection"]
    texts = {"0": {"text": "Solar output."}, "1": {"text": "Unrelated."}, "2": None}
    monkeypatch.setattr(tools, "get_preferred_text_representation", lambda root, fid: texts[fid])
    panel = tools.execute(library, {"scope_type": "root", "selection": key}, None,
                          tools.Step(action="passages", title="Read", query="solar"))
    assert [r["file_id"] for r in panel["rows"]] == ["0"]
    assert panel["partial_coverage"] and panel["files_with_evidence"] == 1
