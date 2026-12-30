"""Queue filters, activity ordering, and counts use all attempts in the current library."""

import pytest

from osii.domain.processing.queue_view import QueueQuery, queue_page


def intake(key, day, status, steps):
    return ({
        "id": key,
        "created_at": f"2026-05-{day:02d}T12:00:00Z",
        "workflow": "intake",
        "status": status,
        "items": [{
            "path": "/sample/notes.pdf",
            "status": status,
            "steps": steps,
            "extractor": "example.reader",
        }],
    }, status)


def page(**filters):
    runs = [
        intake("old", 3, "error", {"extraction": "error"}),
        intake("latest", 7, "done", {"extraction": "done", "embedding": "done"}),
        intake("waiting", 1, "paused", {"extraction": "queued"}),
        intake("working", 2, "running", {"extraction": "running"}),
        intake("partial", 4, "done", {"extraction": "done", "embedding": "error"}),
        intake("without-text", 5, "done", {"embedding": "skipped"}),
    ]
    return queue_page(runs, lambda scope: ("Test", None), **QueueQuery(**filters).model_dump())


def test_unfinished_work_first_then_recent_history_including_old_errors():
    rows = page(sort="work")["rows"]
    assert [row["run_id"] for row in rows] == ["working", "waiting", "latest", "without-text", "partial", "old"]
    assert rows[1]["controls"] == ["resume", "cancel"]
    assert rows[0]["file_count"] == 1
    assert page(sort="updated", descending=True)["rows"][0]["run_id"] == "latest"


def test_stage_disposition_and_counts_are_independent_of_pagination():
    result = page(stage="embedding", disposition="failed", limit=1)
    assert result["counts"] == {"all": 3, "active": 0, "paused": 0, "completed": 1, "failed": 1, "skipped": 1, "cancelled": 0}
    assert [row["run_id"] for row in result["rows"]] == ["partial"]
    assert page(stage="extraction", disposition="failed")["rows"][0]["run_id"] == "old"
    assert page(stage="extraction", disposition="completed")["total"] == 2
    assert page(stage="extraction", disposition="paused")["rows"][0]["run_id"] == "waiting"
    assert page(stage="embedding", disposition="skipped")["rows"][0]["run_id"] == "without-text"
    assert page(kind="folder")["counts"]["all"] == 0
    assert page(query="EXAMPLE.READER", limit=1, offset=2)["counts"]["all"] == 5  # Five recorded reads.


@pytest.mark.parametrize("query,expected", [
    ("failed", {"old", "partial"}), ("completed with issues", {"partial"}),
    ("build embeddings", {"latest", "partial", "without-text"}), ("paused", {"waiting"}),
])
def test_search_understands_visible_labels_and_step_outcomes(query, expected):
    assert {row["run_id"] for row in page(query=query)["rows"]} == expected


def test_queue_api_step_filter_validates_before_listing(client):
    assert client.get("/api/queue?stage=unsupported").status_code == 422
    body = client.get("/api/queue?stage=analysis&sort=work").json()
    assert body["total"] == body["counts"]["all"] == 0


def test_wiki_and_summary_share_synthesis_without_losing_either_processor():
    run, status = intake("wiki", 8, "done", {"enricher": "done"})
    run.update(operations={"enrich": "docs.wiki"}, enricher_operation="synthesis", enricher_action="wiki.write")

    def row():
        return queue_page([(run, status)], lambda scope: ("Test", None), **QueueQuery().model_dump())["rows"][0]

    assert row()["tool"] == "Create wiki"
    assert row()["stages"] == {"synthesis": {"status": "done", "processor": "docs.wiki"}}
    run["operations"]["synthesize"] = "docs.summary"
    run["items"][0]["steps"]["synthesizer"] = "error"
    assert row()["tool"] == "Summarize + Create wiki"
    assert row()["stages"] == {"synthesis": {"status": "partial", "processor": "docs.summary · docs.wiki"}}
    assert row()["status"] == "partial"
    run.update(enricher_operation="analysis", enricher_action="analyze")
    assert set(row()["stages"]) == {"synthesis", "analysis"}
