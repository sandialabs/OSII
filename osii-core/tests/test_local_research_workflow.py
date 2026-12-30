from uuid import uuid4

from osii.rag.prompts import check_abbreviations
from osii.search.evidence_ranking import refine


def test_saved_work_is_persistent_pinnable_and_library_scoped(client, tmp_path, temp_osii_root):
    from osii.domain.processing.jobs import configure_job_store

    configure_job_store(temp_osii_root)
    key = str(uuid4())
    path = "/api/work-history/chat/" + key
    payload = {"title": "Early minutes", "data": {"messages": [{"role": "user", "content": "When?"}]}}
    assert client.put(path, json=payload).status_code == 200
    assert client.get(path).json() == payload["data"]
    assert client.get(path.replace("chat", "report")).status_code == 404
    assert client.patch(path, json={"pinned": True}).status_code == 200
    assert client.put(path, json={**payload, "title": "Earlier minutes"}).status_code == 200
    page = client.get("/api/work-history/chat?q=MINUTES").json()
    assert page["items"][0]["pinned"] and page["items"][0]["title"] == "Earlier minutes"
    assert "data" not in page["items"][0]
    assert not client.get("/api/work-history/chat?q=absent").json()["items"]
    folder = tmp_path / "second"
    folder.mkdir()
    other = client.post("/api/libraries", json={"name": "Second", "path": str(folder)}).json()["id"]
    assert client.post(f"/api/libraries/{other}/open").status_code == 200
    assert client.get(path).status_code == 404
    assert client.post("/api/libraries/default/open").status_code == 200
    assert client.get(path).json() == payload["data"]
    assert client.delete(path).status_code == 200
    assert client.get(path).status_code == 404


def test_hybrid_respects_requested_issue_and_diversifies_timeline():
    rows = [
        {"file_id": name, "source_relpath": name, "snippet": "Garden planning and rainfall"}
        for name in ("July_2021.pdf", "April_2021.pdf", "Mar_1991.pdf")
    ]
    ranked = refine("What did the April 2021 issue say about rainfall?", rows)
    assert [row["file_id"] for row in ranked] == ["April_2021.pdf"]
    timeline = refine("How did rainfall change over time?", rows)
    assert timeline[1]["file_id"] == "Mar_1991.pdf"
    assert "score" not in rows[0]


def test_model_cannot_silently_invent_inline_expansions():
    evidence = [{"snippet": "The Public Works Committee held a meeting."}]
    assert check_abbreviations("PWC (Public Works Committee)", evidence) == "PWC (Public Works Committee)"
    assert "Power" not in check_abbreviations("PWC (Power Water Council)", evidence)


def test_ollama_retries_uncounted_overflow_once_without_clipping():
    from types import SimpleNamespace

    from osii.processors.ollama_context import (
        complete_document_chat,
        raise_for_context_overflow,
    )

    calls = []

    def send(payload):
        calls.append(payload)
        if len(calls) == 1:
            raise_for_context_overflow(
                SimpleNamespace(
                    status_code=400,
                    text="The prompt is longer than the context length currently available to the model.",
                )
            )
        return {"message": {"content": "Summary"}}

    request = {"messages": [{"content": "Document " * 1800}], "options": {"num_predict": 1200}}
    assert complete_document_chat(send, request)["message"]["content"] == "Summary"
    assert len(calls) == 2 and calls[1]["options"]["num_ctx"] == 12288
    assert calls[0]["messages"] == calls[1]["messages"]
    assert not any(call["truncate"] for call in calls)


def _manifest(tmp_path, records):
    import json

    path = tmp_path / "chunks.jsonl"
    with path.open("w", encoding="utf-8") as stream:
        for fid, filename, text in records:
            stream.write(
                json.dumps(
                    {
                        "file_id": fid,
                        "source_relpath": filename,
                        "text": text,
                        "char_start": 0,
                        "char_end": len(text),
                        "source_pages": [3],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    return path


def test_dated_reporting_phrases_are_independent_and_scoped(tmp_path):
    from osii.rag.overview import overview

    path = _manifest(
        tmp_path,
        [
            ("outsider", "1980/Jan.pdf", "XYZ activity log"),
            ("a", "1999/April.pdf", "ABC status report"),
            ("b", "2003/December.pdf", "XYZ activity log\nABC status report"),
            ("b", "2003/December.pdf", "XYZ activity log"),
            ("c", "2003/June.pdf", "XYZ activity log"),
        ],
    )
    found = overview(path, "Since when did we publish ABC and XYZ reports?", lambda: {"a", "b", "c"})
    assert "April 1999" in found.answer and "June 2003" in found.answer
    assert [c.file_id for c in found.citations] == ["a", "c"]
    assert found.answer.count("2 dated files") == 2
    assert found.citations[0].page == 3
    exact = overview(path, "What is the first mention of “activity log”?", lambda: {"b"})
    assert "December 2003" in exact.answer
    assert len(exact.citations) == 1
    assert overview(path, "Summarize the report", lambda: 1 / 0) is None


def test_historical_comparison_uses_files_and_does_not_invent_a_person_count(tmp_path):
    from osii.rag.overview import overview

    rows = [
        (
            str(i),
            f"{1990 + i * 2}/July.pdf",
            "EDITOR: Chris Green " + ("movement planning" if i < 5 else "recycling facilities"),
        )
        for i in range(10)
    ]
    path = _manifest(tmp_path, rows + rows)

    def allowed():
        return {r[0] for r in rows}

    answer = overview(path, "How have the themes changed across decades?", allowed)
    assert "planning (5)" in answer.answer and "recycling (5)" in answer.answer
    assert len(answer.citations) == 2
    people = overview(path, "How many different editors have we had?", allowed)
    assert "needs verification" in people.answer and "10 indexed files" in people.answer
    assert "Chris Green" in people.answer and len(people.citations) == 1


def test_catalog_count_matches_indexed_files_and_format_not_chunks(tmp_path, monkeypatch):
    from osii.rag import catalog_answer
    from osii.rag.models import ChatRequest

    path = _manifest(
        tmp_path,
        [("in", "one.pdf", "first"), ("in", "one.pdf", "last"), ("other", "two.pdf", "other collection")],
    )
    monkeypatch.setattr(catalog_answer, "embeddings_chunks_manifest_path", lambda root: path)
    monkeypatch.setattr(catalog_answer, "_catalog", lambda root, scope: {"in": "one.pdf", "new": "new.txt"})
    answer = catalog_answer.index_answer(
        tmp_path,
        ChatRequest(
            query="How many issues of the magazine are in our index?",
            scope={"scope_type": "collection", "collection_id": "my-magazine"},
        ),
    )
    assert "1 PDF" in answer.answer and "2 cataloged" in answer.answer
    assert answer.provider == "catalog"


def test_issue_count_separates_saved_membership_from_index_size(tmp_path, monkeypatch):
    from osii.domain.scopes import collections
    from osii.rag import catalog_answer
    from osii.rag.models import ChatRequest

    path = _manifest(
        tmp_path,
        [
            ("a", "one.pdf", "a"),
            ("b", "two.pdf", "b"),
            ("c", "copy.pdf", "copy"),
            ("stale", "old.pdf", "old"),
        ],
    )
    monkeypatch.setattr(catalog_answer, "embeddings_chunks_manifest_path", lambda root: path)
    catalog = {"a": "one.pdf", "b": "two.pdf", "c": "copy.pdf"}
    monkeypatch.setattr(catalog_answer, "_catalog", lambda *args: catalog)
    groups = [{"id": "weekly", "name": "Weekly • Issue archive"}, {"id": "extra", "name": "Weekly inserts"}]
    monkeypatch.setattr(collections, "list_collections", lambda root: groups)
    members = ["a", "a", "b", "stale", "new"]
    monkeypatch.setattr(collections, "list_collection_documents", lambda *args: members)

    def ask(q):
        request = ChatRequest(query=q, scope={"scope_type": "root"})
        return catalog_answer.index_answer(tmp_path, request).answer

    for question in (
        "How many issues of the Weekly are in our index?",
        "How many Weekly issues are indexed?",
    ):
        answer = ask(question)
        assert "Weekly • Issue archive" in answer and "2 indexed files" in answer
        assert "4 members" in answer and "3 files in its text index" in answer
    assert "Weekly" not in ask("How many issues of the Monthly are in the library?")
    groups.append({"id": "second", "name": "Weekly issues in June"})
    assert "Weekly" not in ask("How many issues are indexed?")


def test_unicode_separators_keep_the_entire_keyword_record(tmp_path, monkeypatch):
    from osii.search import lexical

    path = _manifest(tmp_path, [("a", "a.pdf", "part\u2028one"), ("b", "b.pdf", "two\u2029parts")])
    monkeypatch.setattr(lexical, "embeddings_chunks_manifest_path", lambda root: path)
    assert [r["text"] for r in lexical.load_chunk_manifest(tmp_path)] == ["part\u2028one", "two\u2029parts"]


def test_scope_is_applied_before_the_lexical_and_vector_cutoffs(tmp_path, monkeypatch):
    import bm25s
    import faiss
    import numpy as np
    from osii.search import common, lexical

    rows = [{"file_id": "outside"}, {"file_id": "inside"}]

    def include(row):
        return row["file_id"] == "inside"

    engine = bm25s.BM25()
    engine.index([["pines"] * 3, ["pines", "trees"]])
    monkeypatch.setattr(lexical, "load_bm25_index", lambda root: (engine, rows))
    results = lexical.lexical_search_chunks(tmp_path, "pines", top_k=1, include=include)
    assert [r["file_id"] for r in results] == ["inside"]
    index = faiss.IndexFlatIP(2)
    index.add(np.array([[1, 0], [0, 1]], dtype=np.float32))
    monkeypatch.setattr(common, "ensure_embeddings_dir", lambda *a, **k: tmp_path)
    monkeypatch.setattr(common, "load_mapping", lambda *a, **k: rows)
    monkeypatch.setattr(common, "load_faiss_index", lambda *a, **k: index)
    monkeypatch.setattr(common, "embed_query", lambda *a, **k: np.array([[1, 0]], dtype=np.float32))
    results = common.search_segments(tmp_path, "pines", top_k=1, include=include)
    assert [r["file_id"] for r in results] == ["inside"]
