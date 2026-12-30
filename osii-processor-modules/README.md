# OSII processor modules

Independently deployable processors receive selected inputs through the
[Processor API](../docs/reference/processor-api/index.md) and return typed results.
Core owns persistence. **Toolbox** refers to frontend tools; this folder holds
backend processor modules.

| Module | Purpose |
| --- | --- |
| [banyan](banyan/README.md) | Nemotron PDF/image extraction with element provenance |
| [llm-wiki-enrichers](llm-wiki-enrichers/README.md) | Readable and concept/entity wikis |
| [tabular-dataset-processors](tabular-dataset-processors/README.md) | CSV extraction, collection tables and offline Structured evidence |
| [semantic-evidence](semantic-evidence/README.md) | Questions over saved text with AI findings, exact quotes and coverage |
| [embeddinggemma](embeddinggemma/README.md) | Opt-in CPU embeddings for local semantic search |

**Where to start:** try the [sample walkthrough](../scripts/demo-data/README.md).
CSV and Structured evidence run without AI. Semantic evidence needs both a
chat and an embedding connection. The wikis need chat, Banyan needs a vision
endpoint and EmbeddingGemma needs staged local files. A running service does
not mean these prerequisites are met. Check **Services** before sending data.
For OCR, native text and metadata see the [bundled services](../osii-core/services/README.md).

`make dev` and `.\scripts\osii.ps1 dev` prepare independent environments and
start enabled modules. Set `OSII_ENABLE_BANYAN=false`
or another module's `OSII_ENABLE_…` switch in `.env` to omit its dependency setup,
service registration, and startup. Shared dependencies remain when another
enabled processor uses the same project. The existing switches are illustrated in `.env.example`; new switches are derived
from each manifest without editing that central file.
`OSII_START_PROCESSOR_MODULES=false` leaves enabled modules available for manual
startup in Setup. The former `OSII_START_TOOLBOX` spelling is a compatibility
fallback; use the new name for new configurations.

Install the optional `osii-tesseract` module from the `osii-processor-modules`
branch for OpenCV region detection. Bundled OCR uses full-page Tesseract.
If you previously selected `toolbox.tesseract-opencv` in a saved flow, install
that module or change the flow to `local.tesseract-page-ocr`.

## Contributor pattern

In each README, explain **each method**: what to choose it for, the input and
scope, what runs locally or leaves the machine, what the result looks like,
one limitation and a small example with a result the reader can check.
Keep one directory per module, containing `processor-module.toml`, `pyproject.toml`, implementation,
README, configuration template if needed, and focused tests. Implement the shared
`osii.processor_sdk` interface; declare accepted file types and model needs in the
Processor API descriptor. Never browse the corpus or write canonical sidecars.
Do not add module dependencies to Core or the root environment.
Declare offline contract tests in `[tool.osii.ci]` in `pyproject.toml`.
`python scripts/check_extensions.py --test` validates and tests the discovered
modules on either branch without a central workflow list.
The manifest declares commands, ports, extras, and registrations. OSII discovers it
automatically; no central launcher or Core list needs editing. See the
[manifest authoring guide](../docs/extending/processor-modules.md).

Banyan's code and host configuration now live together in `banyan/`. Its original
upstream subtree history remains in Git. Copy that directory's `.env.example`
to `.env` to configure Nemotron; existing private configuration moves with it.
See [extending OSII](../docs/extending/index.md) for registration and frontend
integration. Starting a module does not invoke a model or process documents.

The former Tika adapter and managed Java runtime are preserved on
`archive/tika-2026-11-19`. They are not registered or started on `main`.
