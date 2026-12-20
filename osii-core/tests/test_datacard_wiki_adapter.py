"""General regression coverage for the wiki-to-data-card prerequisite adapter.

All runs, scopes, identifiers, filenames, and artifacts are synthetic. The tests
exercise arbitrary object, folder, collection, and root scopes; they do not rely
on the IEEE demonstration document or on any real OSII processing data.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from osii.domain.processing.scope_batches_local import (
    _processor_request_scope,
    completed_wiki_context,
)


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def make_scope(kind: str, identity: str = "scope-example") -> dict[str, str]:
    scope: dict[str, str] = {"scope_type": kind}
    key = {
        "object": "file_id",
        "folder": "folder_id",
        "collection": "collection_id",
    }.get(kind)
    if key:
        scope[key] = identity
    return scope


def make_sources(count: int, *, prefix: str = "source") -> list[dict[str, Any]]:
    return [
        {
            "file_id": f"sha256-{prefix}-{index}",
            "filename": f"technical-report-{index}.pdf",
            "media_type": "application/pdf",
            "source_sha256": f"text-digest-{prefix}-{index}",
            "extraction_id": f"extraction-{prefix}-{index}",
            "size_bytes": 1000 + index,
            "source_relpath": f"reports/technical-report-{index}.pdf",
        }
        for index in range(count)
    ]


def standard_artifacts(source_id: str, *, label: str = "General") -> list[dict[str, Any]]:
    return [
        {
            "id": "wiki",
            "data": {
                "artifact_type": "wiki_markdown",
                "title": f"{label} technical collection",
                "markdown": (
                    f"# {label} technical collection\n\n"
                    "## Overview\n\nA source-grounded technical overview.\n\n"
                    "## Caveats\n\n- Coverage is limited to supplied documents.\n"
                ),
                "citations": [{"file_id": source_id}],
            },
        },
        {
            "id": "entities",
            "data": {
                "artifact_type": "entity_list",
                "title": f"{label} entities",
                "entities": [
                    {
                        "id": "organization-1",
                        "name": "Example Research Organization",
                        "entity_type": "organization",
                        "aliases": ["ERO"],
                        "attributes": {
                            "summary": "A source-grounded organization.",
                            "evidence": "Example Research Organization",
                            "location": "title page",
                            "confidence": "high",
                        },
                        "mentions": [{"file_id": source_id}],
                    }
                ],
            },
        },
        {
            "id": "concepts",
            "data": {
                "artifact_type": "table",
                "title": f"{label} concepts",
                "columns": [
                    {"key": "name", "label": "Name"},
                    {"key": "summary", "label": "Summary"},
                    {"key": "evidence", "label": "Evidence"},
                    {"key": "source_file_id", "label": "Source"},
                ],
                "rows": [
                    {
                        "name": "measurement control",
                        "summary": "A reusable technical concept.",
                        "evidence": "measurement control",
                        "source_file_id": source_id,
                    }
                ],
            },
        },
    ]


def write_wiki_run(
    root: Path,
    run_id: str,
    scope: dict[str, str],
    sources: list[dict[str, Any]],
    *,
    batches: list[list[dict[str, Any]]] | None = None,
    completed: bool = True,
    modified_ns: int | None = None,
) -> Path:
    directory = root / "state" / "job-inputs" / run_id
    batches = batches or [standard_artifacts(sources[0]["file_id"])]
    write_json(
        directory / "manifest.json",
        {
            "processor": "toolbox.concept-entity-wiki",
            "scope": scope,
            "member_ids": [source["file_id"] for source in sources],
            "source_inputs": sources,
        },
    )
    total = len(batches)
    write_json(
        directory / "progress.json",
        {
            "summary": {
                "map_batches": total,
                "completed_batches": total if completed else max(0, total - 1),
                "text_characters": 100 * total,
                "processed_characters": 100 * total if completed else 100 * max(0, total - 1),
            }
        },
    )
    for index, artifacts in enumerate(batches):
        write_json(directory / f"result-map-{index}.json", {"artifacts": artifacts})
    if modified_ns is not None:
        os.utime(directory / "manifest.json", ns=(modified_ns, modified_ns))
    return directory


def artifact_types(context: dict[str, Any]) -> list[str]:
    return [item["data"]["artifact_type"] for item in context["artifacts"]]


def test_adapter_supports_every_scope_type_and_arbitrary_pdf_members(tmp_path: Path) -> None:
    cases = [
        (make_scope("object", "sha256-object-a"), make_sources(1, prefix="object")),
        (make_scope("folder", "folder-a"), make_sources(3, prefix="folder")),
        (make_scope("collection", "collection-a"), make_sources(4, prefix="collection")),
        (make_scope("root"), make_sources(5, prefix="root")),
    ]
    for index, (scope, sources) in enumerate(cases):
        write_wiki_run(tmp_path, f"run-{index}", scope, sources)
        context = completed_wiki_context(tmp_path, scope, sources)
        assert artifact_types(context) == ["wiki_markdown", "entity_list", "table"]
        assert {row["wiki_run_id"] for row in context["provenance"]} == {f"run-{index}"}


def test_collection_requires_exact_current_membership_hashes_and_extractions(tmp_path: Path) -> None:
    scope = make_scope("collection", "multi-pdf-collection")
    sources = make_sources(3, prefix="membership")
    write_wiki_run(tmp_path, "current-run", scope, sources)

    assert completed_wiki_context(tmp_path, scope, sources)["artifacts"]

    changed_cases = []
    changed_cases.append(sources[:-1])
    added = [*sources, *make_sources(1, prefix="additional")]
    changed_cases.append(added)
    changed_hash = [dict(item) for item in sources]
    changed_hash[1]["source_sha256"] = "new-text-digest"
    changed_cases.append(changed_hash)
    changed_extraction = [dict(item) for item in sources]
    changed_extraction[2]["extraction_id"] = "new-extraction"
    changed_cases.append(changed_extraction)

    for current_sources in changed_cases:
        assert completed_wiki_context(tmp_path, scope, current_sources) == {
            "artifacts": [],
            "provenance": [],
        }


def test_adapter_selects_newest_completed_current_run(tmp_path: Path) -> None:
    scope = make_scope("folder", "folder-with-history")
    sources = make_sources(2, prefix="history")
    write_wiki_run(
        tmp_path,
        "older-current-run",
        scope,
        sources,
        batches=[standard_artifacts(sources[0]["file_id"], label="Older")],
        modified_ns=1_000_000,
    )
    write_wiki_run(
        tmp_path,
        "newer-current-run",
        scope,
        sources,
        batches=[standard_artifacts(sources[0]["file_id"], label="Newer")],
        modified_ns=2_000_000,
    )
    write_wiki_run(
        tmp_path,
        "newest-incomplete-run",
        scope,
        sources,
        batches=[standard_artifacts(sources[0]["file_id"], label="Incomplete")],
        completed=False,
        modified_ns=3_000_000,
    )

    context = completed_wiki_context(tmp_path, scope, sources)
    assert context["artifacts"][0]["data"]["title"].startswith("Newer")
    assert {row["wiki_run_id"] for row in context["provenance"]} == {
        "newer-current-run"
    }


def test_adapter_rejects_different_scope_and_processor(tmp_path: Path) -> None:
    sources = make_sources(1, prefix="isolation")
    requested = make_scope("object", sources[0]["file_id"])
    write_wiki_run(tmp_path, "other-object", make_scope("object", "sha256-other"), sources)
    directory = write_wiki_run(tmp_path, "wrong-processor", requested, sources)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    manifest["processor"] = "another.enricher"
    write_json(directory / "manifest.json", manifest)

    assert completed_wiki_context(tmp_path, requested, sources) == {
        "artifacts": [],
        "provenance": [],
    }


def test_adapter_validates_ignores_malformed_and_deduplicates_batches(tmp_path: Path) -> None:
    scope = make_scope("root")
    sources = make_sources(2, prefix="validation")
    valid = standard_artifacts(sources[0]["file_id"])
    malformed = {
        "id": "malformed-graph",
        "data": {
            "artifact_type": "knowledge_graph",
            "title": "Not an accepted wiki prerequisite",
            "nodes": [],
            "edges": [],
        },
    }
    invalid_wiki = {
        "id": "invalid-wiki",
        "data": {"artifact_type": "wiki_markdown", "title": "Missing markdown"},
    }
    write_wiki_run(
        tmp_path,
        "multi-batch-run",
        scope,
        sources,
        batches=[valid, [*valid, malformed, invalid_wiki]],
    )

    context = completed_wiki_context(tmp_path, scope, sources)
    assert artifact_types(context) == ["wiki_markdown", "entity_list", "table"]
    assert len(context["provenance"]) == 3
    assert {row["batch_id"] for row in context["provenance"]} == {"map-0"}


def test_whole_scope_datacard_request_contains_every_member_once() -> None:
    scope = make_scope("collection", "request-collection")
    sources = make_sources(4, prefix="request")
    wiki = {"data": standard_artifacts(sources[0]["file_id"])[0]["data"]}
    header = {
        "processor": "osii.datacard-generator",
        "scope": scope,
        "source_inputs": sources,
        "enrichment_artifacts": [wiki],
        "enrichment_artifact_provenance": [
            {"wiki_run_id": "generic-run", "batch_id": "map-0"}
        ],
    }
    row = {
        "id": "map-7",
        "phase": "map",
        "inputs": [
            {
                **sources[0],
                "text": "Only one processing window; it must not define the dataset.",
            }
        ],
    }

    request = _processor_request_scope(header, row)
    assert request.scope_type == "collection"
    assert request.scope_id == "request-collection"
    assert [document.file_id for document in request.documents] == [
        source["file_id"] for source in sources
    ]
    assert len({document.file_id for document in request.documents}) == len(sources)
    assert all(document.text == "" for document in request.documents)
    assert request.metadata["enrichment_artifacts"] == [wiki]
    assert request.metadata["enrichment_artifact_provenance"][0]["wiki_run_id"] == "generic-run"


def test_datacard_request_without_wiki_remains_valid() -> None:
    scope = make_scope("object", "sha256-no-wiki")
    sources = make_sources(1, prefix="no-wiki")
    header = {
        "processor": "osii.datacard-generator",
        "scope": scope,
        "source_inputs": sources,
        "enrichment_artifacts": [],
        "enrichment_artifact_provenance": [],
    }
    row = {"id": "map-0", "phase": "map", "inputs": [{**sources[0], "text": "text"}]}
    request = _processor_request_scope(header, row)
    assert request.metadata["enrichment_artifacts"] == []
    assert request.metadata["enrichment_artifact_provenance"] == []
    assert len(request.documents) == 1


def test_whole_scope_request_propagates_each_recorded_file_size() -> None:
    scope = make_scope("collection", "sized-collection")
    sources = make_sources(3, prefix="sized")
    header = {
        "processor": "osii.datacard-generator",
        "scope": scope,
        "source_inputs": sources,
        "enrichment_artifacts": [],
        "enrichment_artifact_provenance": [],
    }
    row = {"id": "map-0", "phase": "map", "inputs": [{**sources[0], "text": "window"}]}
    request = _processor_request_scope(header, row)
    assert [document.metadata["size_bytes"] for document in request.documents] == [
        1000, 1001, 1002
    ]


def test_collection_scope_metadata_is_attached_without_overwriting_members() -> None:
    scope = make_scope("collection", "collection-metadata-example")
    sources = make_sources(3, prefix="collection-metadata")
    reviewed = {
        "scope_type": "collection",
        "scope_id": "collection-metadata-example",
        "member_ids": [source["file_id"] for source in sources],
        "member_count": 3,
        "name": "Reviewed Multi-PDF Collection",
        "description": "A reviewed collection-level description.",
        "kind": "manual",
        "created_utc": "2026-01-01T00:00:00Z",
        "updated_utc": "2026-02-01T00:00:00Z",
    }
    header = {
        "processor": "osii.datacard-generator",
        "scope": scope,
        "scope_metadata": reviewed,
        "source_inputs": sources,
        "enrichment_artifacts": [],
        "enrichment_artifact_provenance": [],
    }
    row = {"id": "map-0", "phase": "map", "inputs": [{**sources[0], "text": "window"}]}
    request = _processor_request_scope(header, row)

    assert request.scope_type == "collection"
    assert request.scope_id == "collection-metadata-example"
    assert request.metadata["name"] == "Reviewed Multi-PDF Collection"
    assert request.metadata["description"] == "A reviewed collection-level description."
    assert request.metadata["scope_type"] == "collection"
    assert request.metadata["member_count"] == 3
    assert request.metadata["member_ids"] == [source["file_id"] for source in sources]
    assert [document.file_id for document in request.documents] == [
        source["file_id"] for source in sources
    ]
