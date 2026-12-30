"""Compare words, phrases and possible names in the same two notes."""

from pathlib import Path
from tempfile import TemporaryDirectory

from osii.domain.artifacts.enrichment_artifacts import capture_batch_outputs
from osii.enrichment.common import frozen_scope_inputs
from osii.enrichment.linguistic_examples import EntityCandidateEnricher, NounAdjectiveNgramEnricher
from osii.enrichment.stats_keywords import StatsKeywordsEnricher

notes = [
    {"file_id": "one", "text": "River Lab tests a solar panel. The solar panel is blue."},
    {"file_id": "two", "text": "River Lab tests another solar panel."},
]
scope = {"scope_type": "root"}

# Give the processors these notes instead of opening an existing library.
with TemporaryDirectory() as folder, frozen_scope_inputs(Path(folder), scope, notes):
    for tool in [StatsKeywordsEnricher(), NounAdjectiveNgramEnricher(), EntityCandidateEnricher()]:
        with capture_batch_outputs() as outputs:
            tool.enrich(osii_store=Path(folder), scope=scope)

        print(tool.display_name)
        data = outputs[0]["data"]
        for row in data.get("rows", []):
            print(row)
        for entity in data.get("entities", []):
            print(entity["name"], entity["attributes"])
