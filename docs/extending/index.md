# Extend OSII

To add a browser workflow rather than a processor, follow
[Extend the Workbench frontend](frontend-tools.md). The topic explorer shows
how a tool connects to Core-owned embeddings through a typed API.

For retrieval, reranking, or iterative question-answering ideas, use the
[Core RAG strategy authoring guide](rag-strategies.md). RAG extensions are separate
from the processor contracts below.

An OSII processor is a small HTTP service that performs one specialized task.
It receives a self-contained, validated request and returns grounded text or a
standard artifact. It never writes directly to the OSII store.

## Processor module layout

Use one folder per module under `osii-processor-modules/`: implementation,
`pyproject.toml`, configuration template, tests, and README stay together.
`banyan/` is a consolidated example. Add a `processor-module.toml` to declare launch and registration metadata;
OSII discovers it and derives enable/port switches automatically. No central Python
list or `.env.example` edit is required. Follow the
[manifest authoring guide](processor-modules.md). **Toolbox** is the frontend collection of tools.
Declare offline tests in `[tool.osii.ci]` in the module pyproject.
Existing `toolbox.*` processor IDs remain stable for saved-route compatibility.

For per-file trials and follow-up runs, see
[Processing options](processing-options.md). A compatible processor appears
in the shared panel through its descriptor.

See [Processor provenance](processor-provenance.md) for the evidence needed
to trace an output back to its source in Data Viewer.

## Add a processor

Choose the **operation** by the question your processor answers. Choose the
**kind** by the API it needs. A table can hold source data, enriched evidence
or calculated findings.

| Operation | Question | API kind and working example |
| --- | --- | --- |
| Extraction | What does the source contain? | [Extractor](../reference/processor-api/extraction.md) |
| Enrichment | Which attributes or relationships can we identify? | [Enricher](hello-enricher.md) |
| Analysis | Which patterns emerge from the evidence? | [Enricher with analysis](../reference/processor-api/analysis.md) |
| Synthesis | How do we explain the evidence? | [Synthesizer](../reference/processor-api/synthesis.md) or an enricher for a structured wiki |
| Embedding | How do we represent meaning for retrieval? | [Embedder](../reference/processor-api/embedding.md) |

**Where to work**

- **New method** — create a folder in `osii-processor-modules/`. Keep the
  implementation, [manifest](processor-modules.md) and offline tests together.
- **New input or operation** — start in `osii-core/osii/processor_sdk/models.py`
  with `ProcessorOperation` and `ProcessorDescriptor`. Check catalog and durable
  dispatch in `osii-core/osii/domain/tool_actions.py`, then the Queue and
  Toolbox in `osii-dashboard/dashboard/src/features/`. Test compatibility with
  existing descriptors and histories. See `osii-core/tests/test_analysis.py`.
- **New visualization** — follow the [frontend guide](frontend-tools.md).
  Reuse existing renderers for [standard products](../reference/processor-api/standard-artifacts.md).

## The extension path

1. Start with the [four processor APIs](../reference/processor-api/index.md)
   and the working example for your processor kind.
2. Copy the closest implementation from
   `osii-core/processor-sdk/examples/`.
3. Give the processor a stable descriptor name and semantic version.
4. Implement the one method for its processor kind.
5. Test representative, redistributable examples locally.
6. Add its [module manifest](processor-modules.md), then restart `make dev`.
7. Find it in **Services** and configure any model bindings and processing settings.
8. Use **Health** to test liveness and **Test** to validate the v1 contract.
9. Run it against an ingested file and inspect the result in the dashboard.

For services deployed independently, **Services → Register a processor service** can register an existing endpoint manually. Enter only
the base URL reachable by Core; OSII appends descriptor and operation paths.
Manifest discovery manages local module startup; remote deployments remain explicit.

## What OSII handles for you

- versioned and strict request and response models;
- `/health` and `/v1/descriptor`;
- the kind-specific operation endpoint;
- canonical persistence and provenance;
- dashboard and agent views for standard artifacts.

Read the [processor development rules](processor-development.md) before
building a production processor, then use the
[Processor API reference](../reference/processor-api/index.md) for exact
payloads.

The [hello enricher walkthrough](hello-enricher.md) provides additional context
for integrating a domain service with the dashboard.

Core has commit adapters for all four Processor API kinds. External processors
remain bounded services: they receive explicit data, return a typed response,
and never mount or write the OSII store.


The shared inventory reader lives in `domain/processing/directory_scan.py` and
reads directory entries/stat metadata only. Local `volume/scanner.py` retains
SQLite persistence and processing coordination; hosted Core supplies PostgreSQL
and worker adapters. The shared discovery and scope-tool widgets accept optional
capability metadata rather than embedding hosted accounts or storage access.
`configureApiClient` lets the hosted composition supply transport policy; local
continues to use its account-free loopback API.


Whole-scope processing uses the shared `domain/processing/scope_batches.py`
engine and `BatchStorage` protocol. The request boundary is bounded while the
corpus has no fixed document or total-text cutoff. Follow the
[batch contract](../reference/processor-api/enrichment.md#whole-scope-batches)
when adding a tool: preserve every supplied text window, return relative
citations, and declare whether derived wiki summaries can be combined. The
shared `ScopeBatchResults` component loads result metadata by page and opens
individual results on demand.



For frontend routes, shared controls, and artifact views, follow the
[frontend extension guide](frontend-tools.md).
