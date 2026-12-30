"""Action names shared by Core's tool catalog, readiness, tests and run history."""

from osii.processor_sdk import processor_operation


def enricher_action(descriptor: dict) -> str:
    if processor_operation(descriptor, "enricher") == "analysis":
        return "analyze"
    actions = {
        "wiki_markdown": "wiki.write",
        "document_metadata": "metadata.suggest",
        "topics": "topics.model",
        "recommendations": "documents.recommend",
        "embedding_projection": "topics.project",
    }
    outputs = descriptor.get("capabilities", {}).get("output_kinds", [])
    return next((actions[kind] for kind in outputs if kind in actions), "enrich")


def validate_file_method(descriptor: dict, kind: str) -> None:
    """Intake supplies one file's saved text to each enabled method."""
    if descriptor.get("kind", kind) != kind:
        raise ValueError(f"Select a {kind} for this step.")
    if descriptor.get("input_product"):
        raise ValueError("This processor requires a saved product. Run it from Toolbox.")
    scopes = descriptor.get("capabilities", {}).get("scope_types")
    if scopes and "object" not in scopes:
        raise ValueError("Choose a processor that accepts individual files.")


def builtin_enrichers() -> dict[str, dict]:
    """Resolve built-in operations without contacting services during intake."""
    from osii.enrichment.registry import local_enrichers
    from osii.processors.text import LocalStatsKeywordsEnricher

    bundled = LocalStatsKeywordsEnricher.descriptor
    return {
        **{item.name: {**item.describe(), "kind": "enricher"} for item in local_enrichers()},
        bundled.name: bundled.model_dump(mode="json"),
    }


def enricher_details(descriptor: dict) -> dict:
    return {"enricher_operation": processor_operation(descriptor, "enricher").value,
            "enricher_action": enricher_action(descriptor)}
