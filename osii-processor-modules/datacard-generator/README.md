# OSII data-card generator

This independently deployable OSII enricher creates a YAML Genesis data card
for an explicit object, folder, collection, or root scope supplied by OSII Core.
It follows the Genesis schema and examples in the external `data-cards-main`
resource without copying that repository into OSII.

The generator fills minimal discoverability metadata and adds deterministic
accessibility dataset scale, interoperability, and provenance fields. It never
browses the OSII store and does not infer governance assertions.

## Local development

```bash
uv sync --extra dev
uv run pytest
uv run python -m uvicorn osii_datacard_generator.main:app --port 8115
```

Validate generated YAML against the authoritative external schema with:

```bash
uv run linkml-validate \
  --schema /path/to/data-cards-main/datacard_schema/src/genesis_datacard/schema/genesis_datacard.yaml \
  generated-card.yaml \
  --target-class GenesisDatacardClass
```

See [docs/FIELD_AUTOMATION.md](docs/FIELD_AUTOMATION.md) for field counts,
automation status, and exact OSII sources.
