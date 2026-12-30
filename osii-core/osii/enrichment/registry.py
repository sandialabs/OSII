from osii.enrichment.linguistic_examples import (
    EntityCandidateEnricher,
    NounAdjectiveNgramEnricher,
)
from osii.enrichment.stats_keywords import StatsKeywordsEnricher
from osii.processors.field_counts import FieldCounts
from osii.processors.remote import RemoteEnricher, discover_remote_processors


def local_enrichers():
    return [
        StatsKeywordsEnricher(),
        NounAdjectiveNgramEnricher(),
        EntityCandidateEnricher(),
        FieldCounts(),
    ]


def get_enrichers():
    remote = [
        RemoteEnricher(item)
        for item in discover_remote_processors()
        if item.get("kind") == "enricher"
    ]
    return [*local_enrichers(), *remote]


def list_enricher_descriptions() -> list[dict]:
    return [item.describe() for item in get_enrichers()]


def resolve_enricher(name: str, *, input_product: str | None = None):
    for item in get_enrichers():
        if item.name == name:
            if item.describe().get("input_product") != input_product:
                raise ValueError("Choose a saved table only for a table analysis processor.")
            return item
    raise RuntimeError(f"Enricher '{name}' is not supported.")
