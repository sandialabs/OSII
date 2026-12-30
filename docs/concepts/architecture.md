# OSII architecture

Start with a question about a collection. A client asks **OSII Core** to run a
method. Core supplies the selected evidence to a processor, checks the result
and saves it with links to the source. Only Core writes to the library.

<div class="osii-map" role="group" aria-label="Current architecture. Clients and processors communicate with Core. Core owns the library and rebuildable indexes.">
  <div class="om-key">
    <span class="om-data">Library data</span> <span class="om-product">Saved products</span>
    <span class="om-view">Clients</span> <span class="om-action">Processors</span> <span class="om-infra">Infrastructure</span>
  </div>
  <div class="om-flow">
    <div class="om-node om-view"><strong>Clients</strong> Dashboard, Python and agent tools</div>
    <div class="om-arrow om-both" aria-hidden="true"></div>
    <div class="om-node om-infra"><strong>OSII Core</strong> API, queue and worker</div>
    <div class="om-arrow om-both" aria-hidden="true"></div>
    <div class="om-node om-action"><strong>Processors</strong> Extract, enrich, analyze, synthesize or embed</div>
  </div>
  <div class="om-split om-center" aria-hidden="true"><span class="om-arrow"></span> <span class="om-arrow"></span> <span class="om-arrow"></span></div>
  <strong class="om-owner">Core manages all three</strong>
  <div class="om-options">
    <div class="om-node om-data"><strong>Library records</strong> Document identities, extracted text and collection membership</div>
    <div class="om-node om-product"><strong>Saved products</strong> Tables, summaries and wikis with revisions and citations</div>
    <div class="om-node om-infra"><strong>Search indexes</strong> Keyword and vector indexes that Core can rebuild</div>
  </div>
</div>

OSII has [five operations](five-operations.md). A processor’s **operation**
describes the work it does. Its **kind** selects the API contract.
For example, identifying a lesson is enrichment. Counting how many agencies
report it is [analysis](../reference/processor-api/analysis.md). Both use
the enricher contract and can produce tables. Core records the operation in
the result’s history.

See [Add a processor](../extending/index.md) to choose a contract and find the
implementation, manifest and tests.

## What is stored

Original documents are read in place and remain unchanged. Extracted text,
source locations, processor identities, and derived products retain provenance
so a person can inspect the evidence behind a result.

| Data | Owner and role |
| --- | --- |
| Local library | Portable `.osii` sidecars by default; optional explicitly initialized PostgreSQL |
| Hosted library | PostgreSQL, accessed only by Core and its worker |
| File inventory | Separate canonical SQLite database on the owning machine's local disk |
| Search indexes and sidecar catalog | Derived caches that can be rebuilt |
| Summaries, wikis, and other generated products | Saved outputs with input provenance and revision history |

The inventory database is not a sidecar cache. Rebuilding a catalog must never
replace it. Switching a local library to PostgreSQL requires explicit schema
initialization and a non-destructive import; startup never migrates it silently.
See [local storage](../reference/local-storage.md),
[store layout](../reference/osii-store.md), and
[inventory recovery](../operations/large-volumes.md#backups-schema-changes-and-scale-checks).

## Processing

Intake freezes selected files and processing choices, then queues durable work.
Core validates returned results and commits them. Pause, cancel, resume, and
retry operate at safe stage boundaries; committed work is retained.
A lost model response can still cause a repeated request on retry.

Four API contracts support the five operations.

| Kind | Input | Output |
| --- | --- | --- |
| Extractor | One document's explicit bytes | Text segments, source locations, source artifacts |
| Synthesizer | Supplied text and evidence | Cited narrative or preview |
| Embedder | Identified text chunks | Vectors with model and dimension metadata |
| Enricher | A bounded text snapshot or saved table revision | Typed tables, graphs, entities, wikis, or other artifacts |

Keep three distinctions visible in the dashboard. **Services** groups
processors by kind. **Queue** records the operation. Buttons describe the
specific action from Core’s tool catalog.

| User action | Processor kind | Operation | Processor API |
| --- | --- | --- | --- |
| Summarize (`summary.write`) | Synthesizer | Synthesis | `/v1/synthesize` |
| Create wiki (`wiki.write`) | Enricher | Synthesis | `/v1/enrich` |
| Analyze (`analyze`) | Enricher | Analysis | `/v1/enrich` |

Both wiki processors return typed artifacts. The concept and entity wiki also
returns an entity list and a table. A shared model, operation or Markdown output
alone cannot identify the processor kind or tell the dashboard which action
to offer.

Processors expose `/health`, `/v1/descriptor`, and one kind-specific operation.
They never browse the corpus or write library storage. Descriptors declare
supported inputs, scopes, outputs, model requirements, and settings.
Core validates schemas and provenance and assigns canonical storage paths.

Model connections are shared within the active profile. **Intake & Setup**
sets defaults for chat and writing and for AI-powered search. **Services**
shows the effective model for each compatible processor and lets the user
override each role independently. A choice for one run takes precedence over
the processor setting, which takes precedence over the shared default.
Changing the model leaves the processor kind and operation unchanged.
See [Model providers and bridges](../reference/model-providers.md) for
the gateway and provider adapter paths.

Use the [Processor SDK](../reference/processor-api/index.md) to call and test a
processor directly in Python, then expose the same implementation over HTTP.

## Search and grounded chat

Core owns retrieval, scope enforcement, optional reranking, context assembly,
and answer citations under `osii/rag/`. Keyword search works without a model.
Semantic retrieval needs a matching embedding model and index; vectors from
different model spaces must not be combined.

The browser calls Core rather than a model provider. Chat returns the actual
retrieval mode and provider used. Experimental comparison and iterative modes
have explicit limits; their traces aid inspection and do not prove answer
quality. See [RAG strategies](../extending/rag-strategies.md) and
[search semantics](../reference/api/search-semantics.md).

## Code and extension boundaries

| Location | Responsibility |
| --- | --- |
| `osii-core/osii` | Domain services, storage, API, workers, and grounded chat |
| `osii-core/osii/processor_sdk` | Public request/response contracts and service helpers |
| `osii-core/services` | Baseline local processor hosts and model-provider bridge |
| `osii-processor-modules` | Independently deployable processor implementations |
| `osii-dashboard/dashboard` | Browser workflows and shared artifact viewers |

A frontend **Toolbox** item is a workflow. A backend **processor module** supplies
computation. Existing artifact formats and shared controls let several methods
serve the same workflow without a new page for each processor. Frontend
components receive typed API data; storage, credentials, and hosted permissions
stay behind Core adapters.

The `osii-demo-notebooks` and `osii-mcp` branches contain independent optional
downloads. They install Core as a dependency and do not carry another application
source tree. MCP currently accesses local sidecars through Core's Python
interfaces; it is not a hosted account/permission adapter.

## Local and hosted applications

`main` supports local files without user accounts. The `osii-server` branch
provides shared PostgreSQL storage and hosted authentication. The
`osii-standalone` branch packages the local application for Windows.
Shared domain and UI code uses product-specific storage and transport adapters.

Read the [library read contracts](../reference/library-reads.md),
[processing commits](../reference/processing-commits.md),
[authoring interfaces](../reference/library-authoring.md), and
[retrieval and jobs](../reference/retrieval-jobs.md) when changing those boundaries.


## Libraries and collections in OSII-local

A library defines which documents belong together for analysis. Each local
library has one source root, from a small folder to an entire mounted drive.
**My library** uses the configured source folder. Additional libraries each
record one root and have their own catalog, products, collections, indexes,
chat history and queue. Model connections are shared. Each library's emoji
and accent color are stored in the local registry and identify the open
library in the header and Intake. They never affect paths or file identity.

Use separate libraries for document groups that should stay separate in
Browse, search and analysis. A collection is a set of document identities
within one library. It can span several subfolders, overlap other collections
or group similar documents. Creating one leaves the folder tree intact.

In the local sidecar profile, registering or opening a library does not
enqueue its contents. Intake previews the whole root on request, a chosen
subfolder or specific files. Core checks resolved source paths against the
open root during preview and submission. Uploaded copies belong to the
library's managed storage. Existing records, including older external paths,
keep their identities and provenance. A Browse shortcut only filters saved
entries. It cannot add a source root.

## Processing flows and queue

**Add & Process** brings together **Libraries**, **Intake & Setup**,
**Services** and **Queue**. Intake is the single entry point for choosing
files and connecting a model. **Advanced** opens model connections, processing
flows, readiness and defaults on demand. Services owns processor registration,
settings, tests and service controls.

Simple uses built-in readers and keyword search. **Use models** starts checked.
One verified model is enough. **Chat & writing** enables summaries during
intake and **AI-powered search** enables indexing. Both can run together.
Clearing the checkbox selects text-only processing. The tab remembers this
choice separately for each library. Advanced starts with the same controls
under **Automatic** and adds reusable flows and **Build runs**. Switching
modes preserves the library and reviewed files.

Library membership comes from a single root. A metadata scan inventories that
root without reading file contents. A processing selection only determines
what to work on now. In **Build runs**, each branch assigns a file type from a
folder or selection to one reader or saved flow. Review shows files outside
the plan and blocks overlapping assignments. Each branch submits a separate
job with the reviewed paths. A one-time reader uses an extraction override
for that job and preserves existing primary text. It leaves saved rules intact.

A named flow in `processors.toml` declares ordered extension rules and reader
fallbacks, processor selections and embedding chunk settings. The Extractor
provides saved text. The Synthesizer, Enricher and Embedder can each be enabled
independently. Flow tests and jobs use the same enabled steps. Per-file steps
require methods that accept one document. Saved-table and collection-only
methods belong in their own tools. File selection does not invoke models.

Keep the processor kind, operation and catalog action distinct throughout
Intake & Setup, Services, Queue and reports. A summary uses the Synthesizer
and `summary.write`. A wiki uses the Enricher and `wiki.write`. Both declare
the synthesis operation. Queue groups them under synthesis while run details
and retries keep the two processors separate. An Enricher declaring analysis
appears under analysis. Use the descriptor and catalog, never the processor
name or the model, to decide which action to show.
Queued SQLite payloads snapshot reader order and resolved request settings;
workers and retries use those snapshots. Editing a flow affects later jobs.
Existing embedding identity checks and checkpoints still protect vector reuse.

The durable local queue remains the execution boundary. This change adds no broker
or external queue dependency. The queue UI shows operational evidence and copyable
errors; generated products belong to Files and Collections. Collection reprocessing
uses an explicit collection-scoped endpoint and the same worker.

**Queue library scan** submits a durable, metadata-only library job. Opening
a library or its settings never starts a scan. A live or paused scan is unique
per library and remains visible above filtered Queue results. Reconnect the
original drive and retry an interrupted job to keep its completed folders.
Starting a new scan creates a separate snapshot.
The regular worker uses a separate reader process for bounded directory listings
and stores each snapshot under `state/scans/`. A scan creates one run and no
document objects. The [scan guide](../operations/runbook-development.md#scan-a-library-without-reading-file-contents)
covers results and recovery. The older discovery and staging worker remains on
`archive/large-volume-discovery-2026-11-19` with a separate inventory schema.
