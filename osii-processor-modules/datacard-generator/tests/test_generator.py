from __future__ import annotations

import yaml
from osii.processor_sdk import DocumentInput, EnrichmentRequest, ScopeInput

from osii_datacard_generator.generator import DatacardGenerator


def test_generates_grounded_minimal_card() -> None:
    response = DatacardGenerator().enrich(
        EnrichmentRequest(
            request_id="card-test",
            scope=ScopeInput(
                scope_type="collection",
                scope_id="col-example",
                metadata={
                    "name": "Example reports",
                    "description": "A reviewed collection of technical reports.",
                    "created_utc": "2026-01-01T00:00:00Z",
                    "updated_utc": "2026-02-01T00:00:00Z",
                },
                documents=[
                    DocumentInput(
                        file_id="sha256-a",
                        filename="report.pdf",
                        media_type="application/pdf",
                        metadata={
                            "size_bytes": 1200,
                            "document_metadata": {
                                "author": {"value": "Example Laboratory"},
                                "date": {"value": "2025-05-04"},
                                "document_type": {"value": "report"},
                            },
                        },
                    ),
                    DocumentInput(
                        file_id="sha256-b",
                        filename="measurements.csv",
                        media_type="text/csv",
                        metadata={"size_bytes": 800},
                    ),
                ],
            ),
        )
    )

    artifact = response.artifacts[0]
    assert artifact.standard_data.artifact_type == "datacard"
    card = yaml.safe_load(artifact.standard_data.rendered_yaml)
    assert card == artifact.standard_data.card
    assert artifact.media_type == "application/json"
    assert card["supports_discoverability"] == "Yes"
    assert card["discoverability"]["identification"]["primary_id"]["value"] == "col-example"
    assert card["accessibility"]["dataset_scale"]["record_count"] == 2
    assert card["accessibility"]["dataset_scale"]["uncompressed_bytes"] == 2000
    assert card["interoperability"]["data_structure"]["formats"] == ["application/pdf", "text/csv"]
    assert len(card["interoperability"]["provenance"]["source_data"]) == 2
    assert "governed_use" not in card


def test_omits_byte_total_when_sizes_are_incomplete() -> None:
    response = DatacardGenerator().enrich(
        EnrichmentRequest(
            request_id="incomplete-size",
            scope=ScopeInput(
                scope_type="collection",
                scope_id="col-no-size",
                documents=[DocumentInput(filename="unknown.bin")],
            ),
        )
    )
    card = response.artifacts[0].standard_data.card
    assert "uncompressed_bytes" not in card["accessibility"]["dataset_scale"]
    assert any("byte total was omitted" in warning for warning in response.warnings)


def test_consumes_prior_llm_wiki_artifacts() -> None:
    wiki_artifacts = [
        {
            "filename": "wiki--toolbox.concept-entity-wiki.json",
            "data": {
                "artifact_type": "wiki_markdown",
                "title": "Accelerator diagnostics",
                "markdown": (
                    "# Accelerator diagnostics\n\n"
                    "## Overview\n\nThe source describes accelerator diagnostic measurements.\n\n"
                    "## Caveats\n\nOnly one operating period is represented.\n"
                ),
                "citations": [{"file_id": "sha256-report"}],
            },
        },
        {
            "data": {
                "artifact_type": "table",
                "title": "Accelerator diagnostics — concepts",
                "columns": [
                    {"key": "name", "label": "Concept"},
                    {"key": "summary", "label": "Summary"},
                    {"key": "evidence", "label": "Evidence"},
                    {"key": "source_file_id", "label": "Source file ID"},
                ],
                "rows": [
                    {
                        "name": "beam diagnostics",
                        "summary": "Diagnostic measurements.",
                        "evidence": "beam diagnostics",
                        "source_file_id": "sha256-report",
                    }
                ],
            },
        },
        {
            "data": {
                "artifact_type": "entity_list",
                "title": "Accelerator diagnostics — entities",
                "entities": [
                    {
                        "id": "entity-1",
                        "name": "Example National Laboratory",
                        "entity_type": "organization",
                        "aliases": [],
                        "attributes": {
                            "summary": "Research laboratory.",
                            "evidence": "Example National Laboratory",
                            "location": "title page",
                            "confidence": "high",
                        },
                        "mentions": [{"file_id": "sha256-report"}],
                    }
                ],
            },
        },
    ]
    response = DatacardGenerator().enrich(
        EnrichmentRequest(
            request_id="wiki-card",
            scope=ScopeInput(
                scope_type="object",
                scope_id="sha256-report",
                metadata={"enrichment_artifacts": wiki_artifacts},
                documents=[
                    DocumentInput(
                        file_id="sha256-report",
                        filename="report.pdf",
                        media_type="application/pdf",
                    )
                ],
            ),
        )
    )
    card = response.artifacts[0].standard_data.card
    discoverability = card["discoverability"]
    assert card["xCard"]["card_type"] == "dataset"
    assert discoverability["identification"]["name"] == "report"
    assert discoverability["dataset_description"]["dataset_summary"] == (
        "The source describes accelerator diagnostic measurements."
    )
    assert "beam diagnostics" in discoverability["dataset_description"]["keywords"]
    assert discoverability["dataset_description"]["limitations"] == (
        "Only one operating period is represented."
    )
    assert discoverability["research_organizations"] == [
        {"name": "Example National Laboratory"}
    ]
    assert response.metadata["wiki_sources"]
    assert response.artifacts[0].standard_data.field_provenance["wiki_extracted"]


def test_reviewed_scope_metadata_overrides_wiki_suggestions() -> None:
    response = DatacardGenerator().enrich(
        EnrichmentRequest(
            request_id="wiki-priority",
            scope=ScopeInput(
                scope_type="collection",
                scope_id="col-reviewed",
                metadata={
                    "name": "Reviewed collection name",
                    "description": "Reviewed description.",
                    "keywords": ["reviewed-keyword"],
                    "enrichment_artifacts": [{
                        "data": {
                            "artifact_type": "wiki_markdown",
                            "title": "Suggested wiki title",
                            "markdown": "# Suggested wiki title\n\n## Overview\n\nSuggested summary.\n",
                            "citations": [],
                        }
                    }],
                },
            ),
        )
    )
    card = response.artifacts[0].standard_data.card
    assert card["discoverability"]["identification"]["name"] == "Reviewed collection name"
    assert card["discoverability"]["dataset_description"]["dataset_summary"] == "Reviewed description."
    assert "reviewed-keyword" in card["discoverability"]["dataset_description"]["keywords"]


def test_source_title_filename_organizations_caveats_and_size_are_refined() -> None:
    wiki_artifacts = [
        {
            "data": {
                "artifact_type": "wiki_markdown",
                "title": "sha256-generated Concept and Entity Wiki",
                "markdown": (
                    "# Generated wiki\n\n"
                    "## Overview\n\nA grounded overview.\n\n"
                    "## Caveats\n\n"
                    "- First limitation\n"
                    "- Second limitation.\n"
                ),
                "citations": [],
            }
        },
        {
            "data": {
                "artifact_type": "entity_list",
                "title": "Entities",
                "entities": [
                    {
                        "id": "product",
                        "name": "Act 2000 Motion Control and Instrumentation System",
                        "entity_type": "organization",
                        "aliases": [],
                        "attributes": {"confidence": "high"},
                        "mentions": [],
                    },
                    {
                        "id": "company-short",
                        "name": "National Instruments",
                        "entity_type": "organization",
                        "aliases": ["NI"],
                        "attributes": {"confidence": "high"},
                        "mentions": [],
                    },
                    {
                        "id": "company-legal",
                        "name": "National Instruments Corporation",
                        "entity_type": "organization",
                        "aliases": ["National Instruments"],
                        "attributes": {"confidence": "medium"},
                        "mentions": [],
                    },
                ],
            }
        },
    ]
    response = DatacardGenerator().enrich(
        EnrichmentRequest(
            request_id="refined-card",
            scope=ScopeInput(
                scope_type="object",
                scope_id="sha256-arbitrary",
                metadata={"enrichment_artifacts": wiki_artifacts},
                documents=[DocumentInput(
                    file_id="sha256-arbitrary",
                    filename="Generic Technical Manual.pdf",
                    media_type="application/pdf",
                    metadata={
                        "size_bytes": 4321,
                        "document_metadata": {
                            "descriptive_title": {"value": "Reviewed Source Document Title"}
                        },
                    },
                )],
            ),
        )
    )
    card = response.artifacts[0].standard_data.card
    discoverability = card["discoverability"]
    assert discoverability["identification"]["name"] == "Reviewed Source Document Title"
    assert discoverability["research_organizations"] == [
        {"name": "National Instruments Corporation"}
    ]
    assert discoverability["dataset_description"]["limitations"] == (
        "First limitation. Second limitation."
    )
    assert card["accessibility"]["dataset_scale"]["uncompressed_bytes"] == 4321


def test_filename_precedes_generated_wiki_title_when_document_title_is_missing() -> None:
    response = DatacardGenerator().enrich(
        EnrichmentRequest(
            request_id="filename-priority",
            scope=ScopeInput(
                scope_type="object",
                scope_id="sha256-generic",
                metadata={"enrichment_artifacts": [{
                    "data": {
                        "artifact_type": "wiki_markdown",
                        "title": "sha256-generic Concept and Entity Wiki",
                        "markdown": "# Wiki\n\n## Overview\n\nOverview.\n",
                        "citations": [],
                    }
                }]},
                documents=[DocumentInput(
                    file_id="sha256-generic",
                    filename="Flight_Control_Reference.pdf",
                    media_type="application/pdf",
                )],
            ),
        )
    )
    name = response.artifacts[0].standard_data.card["discoverability"]["identification"]["name"]
    assert name == "Flight Control Reference"
