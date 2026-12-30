# OSII API reference

Use the resource routes below to browse scopes, inspect documents and source
spans, manage collections, search, and queue processing. New integrations should
prefer `/api/objects`, `/api/scopes`, `/api/collections`, and `/api/search` over
the compatibility routes under `/api/osii`.

The running API's `/docs` and `/openapi.json` provide exact request and response
schemas. Hosted deployments require an administrator session to inspect them.
See the [resource model](resource-model.md) and
[search semantics](search-semantics.md) for identifiers and result interpretation.

## Processing options in a local library

Use `/api/scopes/processing-options` to review existing files. Keep the same
library selected for all requests. Review does not run a processor.

| Request relative to this path | Purpose |
| --- | --- |
| `GET` | Discover file methods, compatible models and recent plans. |
| `POST` | Supply `scope`, a display `label`, `method` and optional model `bindings`. Narrow the scope with `file_ids` or a catalog `folder` path. Returns a plan ID and counts. |
| `POST /{id}/prepare` | Check another page while `counts.pending` is positive. |
| `GET /{id}` | Read eligibility counts, ordered sample paths, trial and remainder runs, failures and comparison previews. |
| `POST /{id}/queue` | Supply `mode` and boolean `trial`. Use `true` for up to five files and `false` for the outstanding files. Without a trial, false queues the reviewed selection. |

Modes are cumulative. `missing` covers gaps, `refresh` adds outdated results,
`different` includes other models or settings, and `all` includes current
results. Edited or incompatible results stay excluded. The first submission
locks the mode. Repeating either submission returns the existing plan.
A changed processor or model configuration requires a new review.

Use the returned run ID with the usual run controls, including
`POST /api/runs/{run_id}/retry`. See [Processing options](../../extending/processing-options.md)
for the processor contract and recovery behavior.

## Base assumptions

These filesystem locations describe the default sidecar backend. The optional
[local PostgreSQL composition](../local-storage.md) preserves the Workbench route
families but saves library records and processing jobs in PostgreSQL. Runtime
reports `storage_backend`; initialization/import remain explicit CLI commands.
This is still the standalone API without hosted login, not an authentication bypass.

By default the application commonly runs on:

```text
http://localhost:8511
```

The OSII store is typically located at:

```text
.\osii-data\.osii
```

The shared data root is typically:

```text
.\osii-data\source
```

Canonical collection metadata is stored inside the OSII store, typically at:

```text
.\osii-data\.osii\collections\<collection-id>\collection.toml
```

The disposable `.osii\state\catalog.sqlite3` database accelerates API reads and
can always be rebuilt from canonical files.

Collection metadata must survive:

- extraction reruns
- synthesis reruns
- embedding rebuilds

Collection membership must reference stable object identifiers such as `file_id`, not only transient filesystem paths.

## Core endpoint families

### Read-only inspection

The local [Data Viewer](../database-query.md#record-api-for-osii-local) lists
approved tables and reads records by key under `/api/admin/database/records`.
For read-only SQL, use `GET /api/admin/database/schema` and
`POST /api/admin/database/query` on SQLite or PostgreSQL. Both accept a
`scan` query parameter to inspect a single saved SQLite scan in OSII-local.

### Tool compatibility

`GET /api/enrichment-jobs/tools` includes `source_types.file_extensions` and
`source_types.media_types` for extractor methods in OSII-local. Methods
working on saved products continue to declare their input and output kinds.
`GET /api/objects/{file_id}/extractions?include_artifacts=true` adds artifact
names and provenance to the version list without inline payloads. Versioned
sidecar extraction artifacts include `relpath` for downloading via the existing
artifact endpoint.

`GET /api/objects/{file_id}/thumbnail` returns an embedded PNG, JPEG, or GIF
preview from a modern Word, Excel, or PowerPoint package. It returns 404
when a raster preview is unavailable. The dashboard can use saved text for
those tiles.

### Scopes

- `GET /api/scopes/root`
- `GET /api/scopes/folders`
- `GET /api/scopes/collections`
- `POST /api/scopes/describe`

### Collections

- `GET /api/collections`
- `POST /api/collections`
- `GET /api/collections/{collection_id}`
- `PATCH /api/collections/{collection_id}`
- `DELETE /api/collections/{collection_id}`
- `GET /api/collections/{collection_id}/members`
- `POST /api/collections/{collection_id}/members`
- `DELETE /api/collections/{collection_id}/members/{file_id}`
- `GET /api/collections/{collection_id}/export`
- `POST /api/packages/import`

### Objects

- `GET /api/objects/{file_id}`
- `GET /api/objects/{file_id}/manifest`
- `GET /api/objects/{file_id}/extractions/{variant_id}/artifacts`
- `GET /api/objects/{file_id}/texts`
- `GET /api/objects/{file_id}/texts/preferred`
- `GET /api/objects/{file_id}/syntheses`
- `GET /api/objects/{file_id}/governance`
- `PUT /api/objects/{file_id}/governance`
- `POST /api/objects/{file_id}/deletion-preview`
- `DELETE /api/objects/{file_id}`

The extraction-artifact endpoint lists safe previews of non-text products
returned by one extractor version. Standard tables are rendered generically by
the dashboard; large or binary artifacts remain listed without being embedded
in the JSON response.

### Text spans

- `GET /api/text/objects/{file_id}/span`
- `GET /api/text/objects/{file_id}/span/context`

### Enrichments

- `POST /api/enrichments/list`
- `POST /api/enrichments/payload`
- `DELETE /api/enrichments/payload`
- `GET /api/enrichments/objects/{file_id}/{filename}`

### Search

- `GET /api/search`

### Ingestion and derived-data workflows

- `GET /api/intake/readiness`
- `GET /api/browse`
- `POST /api/browse/choose-folder` (local desktop picker, see below)
- `POST /api/browse/choose-files` (local multi-file picker)
- `GET /api/browse/roots` (navigation shortcuts without directory enumeration)
- `GET /api/browse/page?path=...&limit=100` (isolated, nonrecursive directory page)
- `GET /api/browse/page?cursor=...&limit=100` (continue the same directory iterator)
- `DELETE /api/browse/page/{cursor}` (release a browser cursor)
- `POST /api/resolve`
- `GET /api/extractors`
- `GET /api/synthesizers`
- `GET /api/folder-synthesizers`
- `POST /api/runs`
- `GET /api/runs` (run history, durable queue state, and worker heartbeat)
- `GET /api/runs/{run_id}` (full record)
- `GET /api/runs/{run_id}/inspection` (paged diagnostics)
- `GET /api/runs/{run_id}/logs`
- `POST /api/runs/{run_id}/{pause|resume|cancel|retry}`
- `POST /api/runs/recover` safely requeues only work whose worker lease expired
- `POST /api/embeddings/build`
- `GET /api/embeddings/build/{job_id}`
- `GET /api/embeddings/meta`

Use `inspection` for the Run diagnostics page. It returns the run header,
whole-run counters, available controls, 25 file rows from zero-based `offset`
and five failures from `issue_offset`. Optional `query` and `failed_only`
filter Intake file rows. Batched tool sources use the existing
`/api/enrichment-jobs/runs/{run_id}/sources` endpoint. Full traces, products
and log lines stay out of the inspection response.

For log pages, pass `limit` (1–100) to read the newest lines in chronological
order. Pass the returned `start` as the next exclusive `before` to go back.
Omitting `limit` preserves the original full log response.

`POST /api/resolve` supplies the detailed processing plan for Intake review.
`POST /api/runs` queues the selected paths with a lightweight preview instead
of rereading every original to repeat that plan. The worker owns content hashes
and extraction; slow source-folder access during queueing does not block API
health or Queue requests. Completed Intake/library runs with failed
or partially processed files also accept `retry`: successful files stay complete,
failed files return to pending, and the same durable job is requeued. Successful
extraction versions on partial files are retained when their content identity
still matches. Recovered files are included when embedding membership is rebuilt;
existing chunk/vector checkpoints are preserved. Retrying an
embedding failure retains its existing embedding-only behavior. Fully successful
and cancelled runs remain terminal.

`GET /api/queue` returns a paged view of durable processing history. For intake
and index runs, it returns one row per file, plus a rollup for a recorded folder
tree, destination collection, or full index rebuild. A scoped tool produces one
row for the target scope. Rows include stage status, processors, run ID,
run controls and the file count for file-based runs. Open the run for logs
and diagnostics.

- `view=history` (the API default) returns all attempts. The dashboard uses
  `view=current` to group finished runs by target and process before counting,
  sorting and paging. Live runs stay separate. Repeated results include
  `attempts` and a `group` token. Pass that token with `view=history` for
  the matching finished runs.
- `query` matches names, paths, processors, run IDs and status labels.
  `kind` filters the scope. Set `stage` to `scan`, `extraction`, `enrichment`, `analysis`,
  `synthesis` or `embedding` to restrict `disposition` to that step.
  The default `stage=all` uses the row's overall status.
- `counts` summarizes matching rows before the disposition filter and
  pagination. `paused` is a subset of `active`. `failed` includes partial
  and blocked results. `skipped` identifies skipped work. `total` includes
  the disposition filter.
- The dashboard uses `sort=work` for active work first, then newest history.
  The API default remains `sort=priority`. Column sorts accept `descending`.
  All sorting and filtering happens before `offset` and `limit`.

For local libraries, `GET /api/queue` includes `scan_source` and `scan_job`.
The latter is null before the first scan. Otherwise it contains the active or
most recently updated scan for that root, independent of filters and pagination.
It includes `run_id`, `run_status`, `updated_at`, `controls`, `file_count`
and `folders`. Reading this progress uses saved state without walking the drive.
Use `POST /api/runs/{run_id}/retry` to continue unfinished folders after an error.

When `scan_source` is present, `POST /api/queue/scan` queues a metadata-only
walk of the open library folder. The request takes no path. HTTP 202 returns
`run_id` and `existing`. A repeated request opens the live or paused scan.
Standard run controls apply. The run has `workflow=scan`, an empty `items`
list and `scan` progress. A failed scan can have usable partial results.

`GET /api/runs/{run_id}/inventory` returns the source and an `inventory`
object (null before initialization). It includes file and completed folder
counts, bytes, issue count, the 20 most frequent extensions, `entries` and
a `next` cursor. Use `after` with this cursor, `limit` (1–100, default 50),
`suffix=.pdf` or `suffix=` for extensionless files. Set `order` to `largest`,
`smallest`, `newest`, `oldest` or `found` (default). Restart at `after=0`
when changing order or filters. File rows have a relative
folder, name, bytes and Unix millisecond timestamps `modified_ms` and
`created_ms` (nullable). Use `issues=true` to page through folder errors.
`query` matches a case-insensitive literal substring of the relative path.
`folder` selects one exact folder (empty for the root). Counts, `types`
and `largest_types` (up to six by bytes) describe the full snapshot.
The local dashboard requests `include_system=false` on inventory and
`GET /api/catalog/browse` to hide older housekeeping entries before paging.
The API default remains true. New scans omit those files at discovery.

`GET /api/workbench/home` lists up to 20 recent local scan snapshots in
`scans`. To queue a fixed selection, send `scan_run_id`, `scan_entries` and
`processing_flow_id` (for example `quick-start:local`) to `POST /api/runs`.
Copy 1–500 distinct file rows from a single inventory. Core checks each
`id`, `folder`, `name`, `bytes` and `modified_ms` against the local snapshot.
Do not combine these with `queue_paths` or an archived selection. Workers
check source identity, file type, size and modification time around hashing.
The scan itself never reads file contents.

`GET /api/intake/quick-start` returns per-role verification, `ready` when
at least one role is verified and a `flow_id` for the verified combination.
Send that value as `processing_flow_id` to `POST /api/runs`.
`quick-start:language` enables summaries, `quick-start:embedding` enables
indexing, `quick-start` requires both and `quick-start:local` reads text only.
Core checks the requested roles again when queueing. For a named flow, pass
its `fingerprint` as `flow_fingerprint` to reject a change after review with
HTTP 409. A one-time reader uses `extractor_overrides` and `save_variant`
on an extraction-only run.

**Source picker** queries the active library. `GET /api/scopes/sources`
accepts repeated `kind` values (`object`, `folder`, `collection`), a name or path
query `q`, `offset` and `limit` (1–48 per kind). Use `parent=` for top-level
folders or a folder ID for its direct children. The response includes
`items` and `more`. `POST /api/scopes/sources/resolve` accepts an `items`
array of up to 48 `{kind, id}` references for labels and recent sources.

**Document Q&A** is available in OSII-local with filesystem storage.

- `GET /api/document-qa/models` returns enabled chat aliases, models, hosts,
  destination fingerprints and the `remote` flag.
- `POST /api/document-qa/selections` takes `{"file_ids": [...]}` and returns
  a `selection` key and unique file `count`. Core stores the IDs under
  `state/qa-selections/` in the active library so links and jobs can reopen
  the selection. `GET /api/document-qa/selections/{key}` returns `file_ids`.
  Missing files or an unavailable selection require a new choice.
- `POST /api/scopes/sources/folder?path=…` resolves a Files tree path to a
  `folder_id` or a one-off selection when no folder record exists.
- `GET /api/document-qa/preview` returns recent files, file-type counts and
  the metadata-only count for processed sources. Choose at most one of
  `file`, `folder`, `collection`, `selection` or `scan` using its ID or key.
  Omitting the source selects the processed library.
- `POST /api/document-qa` accepts the same optional scope in JSON, plus
  `question`, `alias`, `fingerprint`, optional `previous` (up to four messages)
  and `confirmed` (required true for remote models). A changed destination
  returns 409. The response includes `answer`, `model`, `warning` and `panels`.
  Each panel contains the validated step, rows, and a `more` flag. For a
  single file or one-off selection, passage panels also include
  `files_with_evidence` and `partial_coverage`. The latter is true if any
  selected file is absent from that panel’s returned passages. Row
  references such as `[S1]` are local to that answer. A `prepare_queue`
  panel is a proposal. Only an explicit `POST /api/runs` submits the job.
  For processed sources, an analysis proposal returns an
  `offer` with `documents`, a membership digest and a `study`.
  Use `whole_scope: true` for structured charts. Use `comprehensive: true`
  for any self-contained question over saved text. This second option
  bypasses the model planner, ignores recent chat and needs no remote consent
  until submission. Its local preview includes `characters`, `missing`,
  `sections` and `combine_calls` (maximum additional requests before retries).
  Neither proposal queues work.
- `POST /api/document-qa/analysis` takes the same question, connection and
  scope, plus `approved: true`, `membership` and `study` from the offer. Study
  kinds are `question` (comprehensive, no subjects), `roles` (one role in
  `subjects`), `figures` (one to four named
  subjects) and `themes` (empty subjects). Returns 202 with `run_id`. Changed
  membership or destination requires a new proposal. Comprehensive offers
  also bind the question, preferred text revisions, strategy and section size.
  Confirm remote sharing with `confirmed: true`. Scans are unsupported.
- `GET /api/document-qa/analyses` lists up to 12 recent questions and their
  latest completed run IDs for the chosen source.
- `GET /api/document-qa/analysis/{run_id}` takes the original source query
  parameter if applicable. Returns status, coverage and review progress.
  Comprehensive runs return `review` with whole-run counts and a page of
  `documents`. Filter by filename with `query` and by `outcome` (`found`,
  `none`, `pending`, `failed`, `missing`). Page with `offset` and the returned
  `limit` up to `matched`. Each document has section and character counts
  and any verified quotes. The final `answer` and `citations` are independent
  of the current page. For structured charts, the completed `result`
  includes source rows, distinct counts, periods, any inferred
  vocabulary and exact evidence and count revision references. When no passages
  qualify, groups are empty and only the evidence revision is required.
  Use the regular run controls to pause, resume, cancel or retry.
- `GET /api/document-qa/analysis/{run_id}/coverage.csv` with the original source
  returns one row per file for a completed comprehensive run, including
  outcomes, section counts, character counts, file IDs and saved text digests.

`GET /api/queue/activity` returns counts of running, queued, and paused jobs,
plus worker availability and details for up to three running jobs. Running
counts include jobs finishing a pause or cancellation. Details include the
current filename and stage when available and indicate whether embeddings are
running. The dashboard uses this endpoint for the persistent status indicator.

`POST /api/embeddings/build` optionally accepts 1–10,000 `file_ids` with saved
text. It queues incremental embeddings for those files with the configured
model and preserves other vectors. Omitting `file_ids` keeps the full rebuild
behavior and the legacy polling alias.

### Bounded file discovery and selection

The new directory browser leaves legacy `GET /api/browse` behavior unchanged.
Pages return `current_path`, `parent_path`, `entries`, `has_more`, and an opaque
`cursor` (null when exhausted). Entries have `name`, `path`, `type`,
`size_bytes`, and an optional access `error`; unavailable entries and symbolic
links are not selectable. `limit` is 1–200 inspected entries, including hidden
entries, so an empty page may still have a continuation cursor. Pages use native
directory order, not a global sort. No catalog scan, recursion, or content read
occurs. Cursors are ephemeral, expire after 45 seconds idle, and are not stable
snapshots of a changing directory. `410` requests reopening an expired cursor;
`503` reports a timeout/cancelled read. Disconnecting an in-flight request or
explicitly deleting its cursor stops its isolated reader. Eight browsers may be
open at once; a new request is rejected rather than evicting another user's cursor.
A kernel-blocked filesystem call can still need OS/mount recovery.

Folder-tree intake previews a single folder with `POST /api/resolve` and
`source_tree`. The dashboard uses `metadata_only: true` and bounds the preview
by file count and total size. Discovery skips symbolic links and OSII's own
artifact and configuration directories.
It submits the reviewed file paths to `POST /api/runs` with the optional
`source_tree` path. Core verifies every submitted file belongs to that tree.
The sidecar run records `selection.source_tree` and retains the original folder
paths. An optional `collection` object with a `name` groups the files from
the run in Collections.

`POST /api/volume/selections` retains filter-based selection and adds optional
`entry_ids` (1–10,000 IDs). Explicit selection requires `filters.source_id`, cannot
use sampling, and must fit the requested file/byte limits. Every distinct ID must
be eligible and observed in the latest scan of that source; otherwise the request
fails atomically with `422`. Unknown IDs, wrong-source IDs, and unavailable files
are not silently dropped. Unfinished discovery requires `allow_partial: true`.
Successful selections remain immutable as discovery continues.

`GET /api/volume/runs` retains its default ascending cursor contract. Optional
`recent=true` returns descending IDs, `before=<id>` loads older history, and
`active_only=true` restricts results to queued/running/paused work. `kind=scan`
(or a processing stage) filters jobs before pagination. Scan IDs belong
to the inventory API; they are not interchangeable with Core processing run IDs.
Scan responses include `issue_code: "identity_changed"` when a failed directory
identified a different registered root, allowing contextual recovery without a
filesystem probe during status polling.

### Setup and local administration

- `GET /api/admin/setup` returns the human-facing readiness summary, selected
  methods, provider presence, and capability-service state.
- `PUT /api/admin/model-providers/{provider_id}/credential` accepts an API key
  as a write-only value when local `.env` writes are enabled.
- `DELETE /api/admin/model-providers/{provider_id}/credential` forgets a key
  previously saved by OSII.
- `GET /api/admin/services` lists allowlisted capability services.
- `POST /api/admin/services/{service_id}/{start|stop|restart}` controls only a
  service owned by the local launcher.
- `GET /api/admin/services/{service_id}/logs` returns a bounded recent log tail.

Credential responses report presence and source but never return the value.
The service-control endpoints return `503` in deployments without the local
loopback supervisor.

### Compatibility and artifact serving

- compatibility read routes under `/api/osii/...`
- `GET /artifact/{file_path:path}`

## General conventions

### Stable identifiers

The API prefers stable identifiers in canonical read paths:

- `file_id`
- `folder_id`
- `collection_id`
- `run_id`
- `job_id`

### Relative path conventions

Where relevant, source-relative paths are exposed as canonical relpaths rooted at the shared data root, for example:

```text
reports/FY26/Q2_Status_Report.pdf
```

### Canonical versus derived data

Downstream consumers should distinguish between:

- canonical stored artifacts, such as object text and manifest spans
- derived artifacts, such as enrichments and syntheses
- retrieval/index artifacts, such as embedding chunks and FAISS identifiers

The resource model and search semantics documents define these distinctions more precisely.

## Scope resources

Scope resources provide a uniform way to describe root, folder, collection, and object scopes.

### Root scope

```http
GET /api/scopes/root
```

Example response:

```json
{
  "scope": {
    "scope_type": "root",
    "scope_id": "root",
    "label": "root"
  },
  "member_file_ids": [
    "sha256-test123"
  ]
}
```

### Folder scope catalog

```http
GET /api/scopes/folders
```

This returns a flat catalog of folder scope descriptors. Folder paths are
relative to the source root. `source_namespace` is the source root's folder name,
the first segment of stored source relpaths; it is the name only, never the
host path.

Example response:

```json
{
  "scopes": [
    {
      "scope_type": "folder",
      "scope_id": "folder-root",
      "folder_id": "folder-root",
      "path": "",
      "label": "root-folder"
    }
  ],
  "source_namespace": "source"
}
```

### Collection scope catalog

```http
GET /api/scopes/collections
```

This returns collection scope descriptors, not full collection resources.

Example response:

```json
{
  "scopes": [
    {
      "scope_type": "collection",
      "scope_id": "col-abc123def456",
      "collection_id": "col-abc123def456",
      "label": "sensor-calibration-review",
      "kind": "file-list",
      "description": "Documents related to calibration methods and drift analysis.",
      "document_count": 2
    }
  ]
}
```

### Describe a scope

```http
POST /api/scopes/describe
Content-Type: application/json
```

Supported request variants:

- root
- folder by `folder_id`
- collection by `collection_id`
- object by `file_id`

Example request:

```json
{
  "scope_type": "collection",
  "collection_id": "col-abc123def456"
}
```

Example response:

```json
{
  "scope": {
    "scope_type": "collection",
    "scope_id": "col-abc123def456",
    "collection_id": "col-abc123def456",
    "label": "sensor-calibration-review"
  },
  "member_file_ids": [
    "sha256-test123"
  ]
}
```

Folder scope behavior is subtree-based for filtering and search semantics.

## Collection resources

Collections are curated groupings of documents. They are not canonical OSII hierarchy nodes.

### List collections

```http
GET /api/collections
```

Example response:

```json
{
  "collections": [
    {
      "id": "col-abc123def456",
      "name": "sensor-calibration-review",
      "description": "Documents related to calibration methods and drift analysis.",
      "kind": "file-list",
      "color": "#3366ff",
      "document_count": 2,
      "created_utc": "2026-06-18T12:00:00Z",
      "updated_utc": "2026-06-18T12:05:00Z"
    }
  ]
}
```

### Create a collection

```http
POST /api/collections
Content-Type: application/json
```

Required fields:

- `name`

Optional fields:

- `description`
- `kind`
- `color`

Example request:

```json
{
  "name": "sensor-calibration-review",
  "description": "Documents related to calibration methods and drift analysis.",
  "kind": "file-list",
  "color": "#3366ff"
}
```

Example response:

```json
{
  "collection": {
    "id": "col-abc123def456",
    "name": "sensor-calibration-review",
    "description": "Documents related to calibration methods and drift analysis.",
    "kind": "file-list",
    "color": "#3366ff",
    "document_count": 0,
    "created_utc": "2026-06-18T12:00:00Z",
    "updated_utc": "2026-06-18T12:00:00Z"
  }
}
```

### Update a collection

```http
PATCH /api/collections/{collection_id}
Content-Type: application/json
```

Writable fields:

- `name`
- `description`
- `kind`
- `color`

Example request:

```json
{
  "description": "Updated description",
  "kind": "manual"
}
```

### Read one collection

```http
GET /api/collections/{collection_id}
```

### Delete one collection

```http
DELETE /api/collections/{collection_id}
```

### Read collection membership

```http
GET /api/collections/{collection_id}/members
```

Example response:

```json
{
  "collection": {
    "id": "col-abc123def456",
    "name": "sensor-calibration-review",
    "description": "Documents related to calibration methods and drift analysis.",
    "kind": "file-list",
    "color": "#3366ff",
    "document_count": 2,
    "created_utc": "2026-06-18T12:00:00Z",
    "updated_utc": "2026-06-18T12:05:00Z"
  },
  "file_ids": [
    "sha256-test123"
  ]
}
```

### Add members to a collection

```http
POST /api/collections/{collection_id}/members
Content-Type: application/json
```

Membership addition is batch-oriented and effectively idempotent.

### Remove a member from a collection

```http
DELETE /api/collections/{collection_id}/members/{file_id}
```

Removal is success/no-op style. If the collection exists but the document is not currently a member, the response reports `removed: false` rather than treating that case as an error.

### Export and import an OSII package

```http
GET /api/collections/{collection_id}/export
POST /api/packages/import
```

Export returns a ZIP containing collection and object sidecars plus a versioned
`osii-package.json` checksum manifest; it never includes source files. Import
uses multipart field `package`, validates every member before writing, merges
objects by immutable `file_id`, unions governance labels, and invalidates
corpus-wide derived indexes. See [sensitive data and transfer](../../operations/sensitive-data.md).

## Object resources

Object resources provide the preferred read surface for canonical object metadata, text access, syntheses, and related summaries.

### Read or update governance metadata

```http
GET /api/objects/{file_id}/governance
PUT /api/objects/{file_id}/governance
```

The JSON fields are `sensitivity_labels`, `tags`, and `handling_notes`. They are
stored canonically in `objects/<file_id>/governance.toml` and communicate
awareness; they do not enforce access control.

### Preview and delete one object

```http
POST /api/objects/{file_id}/deletion-preview
DELETE /api/objects/{file_id}
```

Preview accepts mode `sidecar_only` or `source_and_sidecar`. Delete requires the
same mode, the returned `preview_token`, and `confirmation` exactly equal to the
file ID. Active Intake jobs or a stale preview block deletion.

### Read object aggregate

```http
GET /api/objects/{file_id}
```

Example response:

```json
{
  "file_id": "sha256-test123",
  "meta": {
    "file": {
      "source_relpath": "reports/example.pdf",
      "filename": "example.pdf",
      "mime": "application/pdf",
      "size_bytes": 1234,
      "mtime_utc": "2026-05-21T00:00:00Z"
    },
    "hash": {
      "sha256": "test123"
    }
  },
  "overview": {
    "file_id": "sha256-test123",
    "meta": {
      "file": {
        "source_relpath": "reports/example.pdf",
        "filename": "example.pdf",
        "mime": "application/pdf",
        "size_bytes": 1234,
        "mtime_utc": "2026-05-21T00:00:00Z"
      },
      "hash": {
        "sha256": "test123"
      }
    },
    "text_count": 1,
    "image_count": 0,
    "has_synth": true,
    "text_items": [
      {
        "kind": "text",
        "id": "seg-000001",
        "path": "text.txt",
        "type": "page",
        "span": {
          "char_start": 0,
          "char_end": 38
        },
        "source_origin": {
          "source_type": "pdf",
          "unit_type": "page",
          "page": 1
        },
        "related_ids": []
      }
    ],
    "image_items": []
  },
  "collections": [
    {
      "id": "col-abc123def456",
      "name": "sensor-calibration-review",
      "kind": "file-list"
    }
  ],
  "processing": {
    "extractor": {
      "name": null,
      "display_name": null
    },
    "synthesizer": {
      "name": null,
      "display_name": null
    },
    "canonical_text_path": "objects/sha256-test123/text.txt",
    "editable_text_path": null,
    "has_editable_text": false,
    "capabilities": {
      "supports_markdown_render": false
    }
  },
  "enrichments": [
    {
      "name": "keywords--stats_keywords.json",
      "kind": "file",
      "relpath": "objects/sha256-test123/enrichments/keywords--stats_keywords.json"
    }
  ]
}
```

### Read object manifest

```http
GET /api/objects/{file_id}/manifest
```

Example response:

```json
{
  "file_id": "sha256-test123",
  "records": [
    {
      "kind": "text",
      "id": "seg-000001",
      "path": "text.txt",
      "type": "page",
      "span": {
        "char_start": 0,
        "char_end": 38
      },
      "source_origin": {
        "source_type": "pdf",
        "unit_type": "page",
        "page": 1
      },
      "related_ids": []
    }
  ]
}
```

### List object text representations and canonical segments

```http
GET /api/objects/{file_id}/texts
```

Example response:

```json
{
  "file_id": "sha256-test123",
  "representations": [
    {
      "name": "canonical",
      "kind": "canonical_extracted_text",
      "path": "objects/sha256-test123/text.txt",
      "exists": true,
      "preferred": true
    },
    {
      "name": "editable",
      "kind": "editable_text",
      "path": "objects/sha256-test123/editable_text.txt",
      "exists": false,
      "preferred": false
    }
  ],
  "segments": [
    {
      "kind": "text",
      "id": "seg-000001",
      "path": "text.txt",
      "type": "page",
      "span": {
        "char_start": 0,
        "char_end": 38
      },
      "source_origin": {
        "source_type": "pdf",
        "unit_type": "page",
        "page": 1
      },
      "related_ids": []
    }
  ]
}
```

### Read preferred text representation

```http
GET /api/objects/{file_id}/texts/preferred
```

Example response:

```json
{
  "file_id": "sha256-test123",
  "representation": "canonical",
  "kind": "canonical_extracted_text",
  "text": "Thermal calibration drift was reduced.",
  "path": "objects/sha256-test123/text.txt"
}
```

If editable text exists, it may become the preferred representation.

### Read available syntheses

```http
GET /api/objects/{file_id}/syntheses
```

Example response:

```json
{
  "file_id": "sha256-test123",
  "current_text": "This appears to be a technical report about thermal calibration drift.",
  "current_toml": {
    "path": {
      "source_relpath": "reports/example.pdf"
    },
    "synthesis": {
      "synthesis": "Technical report about thermal calibration drift.",
      "doc_type": "technical report",
      "quality": "default"
    },
    "details": {
      "description": "This appears to be a technical report about thermal calibration drift."
    }
  },
  "syntheses": [
    {
      "name": "current",
      "text_path": "C:\\...\\.osii\\objects\\sha256-test123\\synth.txt",
      "toml_path": "C:\\...\\.osii\\objects\\sha256-test123\\synth.toml",
      "scope": "object"
    }
  ]
}
```

## Text-span resources

Text-span routes provide canonical grounding over object text stored in:

```text
objects/<file_id>/text.txt
```

### Read a canonical text span

```http
GET /api/text/objects/{file_id}/span?char_start=0&char_end=10
```

Example response:

```json
{
  "file_id": "sha256-test123",
  "char_start": 0,
  "char_end": 10,
  "text": "Thermal ca"
}
```

Notes:

- `char_start` and `char_end` are required query parameters
- `char_end` is effectively exclusive
- spans are validated against canonical object text
- current invalid-range behavior returns a JSON error body with HTTP 200 rather than strict `400` or `404`

### Read span context

```http
GET /api/text/objects/{file_id}/span/context?char_start=0&char_end=10&context_chars=5
```

Example response:

```json
{
  "file_id": "sha256-test123",
  "char_start": 0,
  "char_end": 10,
  "match_text": "Thermal ca",
  "before_text": "",
  "after_text": "librat",
  "window_start": 0,
  "window_end": 15
}
```

`context_chars` is optional and currently defaults to `200`.

## Enrichment resources

Enrichments are optional, derived, durable-on-disk outputs associated with scopes or objects.

They are not canonical extraction artifacts.

### List enrichments for a scope

```http
POST /api/enrichments/list
Content-Type: application/json
```

Supported request variants:

- root
- folder
- collection
- object

Example request:

```json
{
  "scope_type": "object",
  "file_id": "sha256-test123"
}
```

Example response:

```json
{
  "scope": {
    "scope_type": "object",
    "file_id": "sha256-test123"
  },
  "enrichments": [
    {
      "name": "keywords--stats_keywords.json",
      "kind": "file",
      "relpath": "objects/sha256-test123/enrichments/keywords--stats_keywords.json"
    }
  ]
}
```

### Read or delete a scope enrichment payload

Scope-level JSON artifacts are read with `POST /api/enrichments/payload` and a
body containing `scope` plus a path-free `filename`. The same payload sent with
`DELETE` removes that derived JSON artifact and its `.meta.json` sidecar. A
missing artifact returns `404`; an invalid scope or filename returns `400`.
This never deletes source files, extracted text, or collection membership. The
dashboard uses it for the confirmed **Delete saved wiki** action.

### Read an object enrichment payload

```http
GET /api/enrichments/objects/{file_id}/{filename}
```

This currently returns JSON-wrapped object enrichment payloads rather than arbitrary raw bytes.

Example response:

```json
{
  "file_id": "sha256-test123",
  "filename": "keywords--stats_keywords.json",
  "relpath": "objects/sha256-test123/enrichments/keywords--stats_keywords.json",
  "data": {
    "keywords": [
      {
        "term": "thermal",
        "count": 1
      }
    ],
    "input_object_count": 1
  }
}
```

## Search

### Public search route

```http
GET /api/search?q=thermal calibration drift&top_k=5
```

Example response:

```json
{
  "query": "thermal calibration drift",
  "top_k": 5,
  "results": [
    {
      "faiss_id": 0,
      "chunk_id": "chunk-sha256-test123-000001",
      "file_id": "sha256-test123",
      "source_relpath": "reports/example.pdf",
      "chunk_method": "paragraph",
      "chunk_index": 1,
      "char_start": 0,
      "char_end": 38,
      "source_text_representation": "canonical",
      "source_text_kind": "canonical_extracted_text",
      "truncated": false,
      "score": 0.8123
    }
  ]
}
```

The current public route provides AI-powered search.

Richer scope-aware search behavior exists in backend service logic, but should not be treated as public route behavior unless and until it is exposed as a formal route.

## Search result semantics

Search results may be ranked using derived embedding chunks.

They should be interpreted as retrieval results with canonical grounding information, not as canonical extraction segment identifiers.

Downstream consumers should use returned object identity and text-span grounding fields for navigation and text interaction.

In particular:

- `faiss_id` is an internal retrieval identifier
- `chunk_id` identifies a derived retrieval chunk, not a canonical manifest segment
- `file_id`, `char_start`, and `char_end` are the grounding fields relevant for canonical text interaction

## Discovery and workflow endpoints

The backend also exposes discovery and orchestration routes for extraction, synthesis, run control, and embeddings.

OSII-local opens the desktop folder chooser only on an explicit
`POST /api/browse/choose-folder` from the same loopback origin with
`X-OSII-Dialog: folder`. No body is required. The response contains
`{"path": "/absolute/folder"}` or `{"path": null}` on cancellation. This
request neither registers nor scans the folder. A second dialog returns
`409`. Mounted mode returns `404` and an unavailable desktop picker returns
`503`. The dashboard can fall back to the paged folder browser.

`POST /api/browse/choose-files` uses the same local restrictions with
`X-OSII-Dialog: files`. It returns `files` with absolute paths, names and
byte sizes, `skipped` paths with reasons, and the last selected `directory`.
Cancel returns two empty lists and a null directory. The picker reads only
selected file metadata. It skips hidden files, nonregular files and files over
50 MiB. Selections above 10,000 files or 1 GiB return `422`. Intake combines
successive selections by path and submits the reviewed paths to the run API.

These include:

- `GET /api/intake/readiness`
- `GET /api/browse`
- `GET /api/browse/roots` (navigation shortcuts without directory enumeration)
- `GET /api/browse/page?path=...&limit=100` (isolated, nonrecursive directory page)
- `GET /api/browse/page?cursor=...&limit=100` (continue the same directory iterator)
- `DELETE /api/browse/page/{cursor}` (release a browser cursor)
- `POST /api/resolve`
- `GET /api/extractors`
- `GET /api/synthesizers`
- `GET /api/folder-synthesizers`
- `POST /api/runs`
- `GET /api/runs`
- `GET /api/runs/{run_id}` (full record)
- `GET /api/runs/{run_id}/inspection` (paged diagnostics)
- `GET /api/runs/{run_id}/logs`
- `POST /api/runs/{run_id}/{pause|resume|cancel|retry}`
- `POST /api/runs/recover`
- `POST /api/embeddings/build`
- `GET /api/embeddings/build/{job_id}`
- `GET /api/embeddings/meta`

The existing implementation-aligned examples for these routes may be retained, with one update:

- embeddings metadata should mention chunking method and chunk manifest as part of current implementation detail

## Artifact serving

### Serve an OSII-relative artifact

```http
GET /artifact/{file_path:path}
```

Example:

```text
/artifact/objects/sha256-.../artifacts/artifact-000001.png
```

This route serves OSII-relative artifact paths only.

It is not arbitrary filesystem serving, and path traversal protections are enforced.

## Compatibility

Compatibility read routes under `/api/osii/...` are still implemented.

New consumers should prefer:

- `/api/scopes/...`
- `/api/collections/...`
- `/api/objects/...`
- `/api/text/...`
- `/api/enrichments/...`

Removed route families include:

- `/api/dashboard/...`
- dashboard/workbench HTML routes

See `compatibility.md` for migration-oriented notes.

## Research reports

Open **Research reports** in Tools, select a collection or document, and describe
its audience, question, structure, and desired level of detail. The brief accepts
up to 60,000 characters. A configured chat model writes a Markdown report;
without one, OSII creates clearly labelled extractive research notes. An empty
scope prompts you to process its documents first.

Click any source marker to inspect the exact excerpt alongside the report.
**Open passage in document** opens its preserved text representation, page (when
known), and character range. Source identity includes a SHA-256 fingerprint of
the full extracted text; the document viewer checks that fingerprint when opening
a report reference and flags changed text. Bibliographic entries use available metadata and simple
title/year heuristics; they are best guesses and remain editable. Citation checks
verify reference identity and location, not the model's interpretation.

Use **Edit text** to change prose or bibliography details. **Make it better**
proposes a revision against the report's original scope and brief. Review the
removed and added lines, accept or reject individual changes, or choose
**Accept all**. Pending changes never enter the report or its exports. Editing
and new generation pause during review. **Undo / restore** restores the previous
draft after a generation or completed revision.

Drafts are retained in the current browser tab's session storage (separately per
hosted account), not saved as canonical library artifacts. Export `.md` for normal
Markdown or `.mmd` for LaTeX/Mathpix Markdown. Both preserve equations, clickable
absolute OSII links, bibliography, coverage warnings, and exact excerpt/fingerprint
notes. Document links require access to the same running OSII library; evidence
notes can be read without it. Mathpix rendering uses the existing local renderer;
no Mathpix account or external conversion is required.

`POST /api/research/report` accepts:

```json
{
  "scope": {"scope_type": "collection", "collection_id": "collection-id"},
  "prompt": "Compare the findings and discuss the limitations.",
  "format": "markdown"
}
```

For a revision, also send `current_markdown`, `improvement`, and the `sources`
returned with the report. Core re-reads those sources and ignores client-supplied
paths and links. A changed/deleted extraction or out-of-scope reference returns
409; an empty scope or invalid request returns 422; unusable model output or
unknown references returns 502. The hosted endpoint requires authentication,
collection visibility, CSRF protection, and the shared writing budget.

Reports currently sample the first 24 documents in source-path order, selecting
an introduction and a lexical prompt-matched passage per document (up to 1,400
characters each). Revisions retain previously verified excerpts, with a maximum
of 64 passages. This is bounded evidence sampling, not exhaustive literature
review. The response exposes `documents_in_scope`, `documents_sampled`, source
snapshots, writing provider/model, format, and coverage warnings. Narrow large
collections for fuller coverage. Core rechecks text fingerprints after writing
and rejects changed evidence rather than silently attaching stale locations.

### Extraction routing setup

`GET /api/extractor-routes` returns `routes` and the active `path` to
`processors.toml`. `PUT /api/extractor-routes` preserves other tool configuration and
validates primary and fallback file-type compatibility.

`POST /api/extractor-routes/import` accepts `{"toml": "..."}` (up to 1 MiB)
and returns `ok`, `routes`, `errors`, and `warnings`. It accepts
`[[routes.extractor]]` or legacy `[[routes]]` tables and never saves; clients
review the returned draft before using PUT.

Processor administration records expose `resolved_models` and `model_error`
for per-service model assignment. Missing bindings inherit enabled compatible
library defaults; explicit disabled or missing bindings report a setup error.

### Saved Intake and processor startup defaults

`GET /api/intake/defaults` keeps the existing response fields. `PUT` at the same
path accepts a partial object with `preset`, `chunk_size`, `chunk_overlap`,
`synthesizer`, `enricher`, or legacy discovery-default fields. Unknown keys,
invalid types/presets, and invalid chunk sizes/overlap return 422 without writing.
Saved fields under `[intake]` in `processors.toml` override old startup
`OSII_INTAKE_*` values. Explicit run payloads remain authoritative; saving does
not create a job or change queued/running work.

`GET /api/admin/processor-settings/startup` returns `path` and `processors`
with service `id`, `processor_id`, `display_name`, manifest `schema`, saved
`config`, `environment_overrides` (names only), and optional `credential`
with `present` and `writable` flags. `PUT /api/admin/processor-settings/startup/{service_id}`
accepts `{"config": {...}}`, validates against the manifest, and saves under
`[processor_startup.<service-id>]`. It returns `restart_required: true`; it does
not restart or interrupt the service. Unsupported services return 404, invalid
settings return 422. The launcher rereads the file for each service start, with
explicit environment overrides taking precedence. Existing
`/api/admin/processor-settings/{processor_name}` remains the per-request settings
API, independent of lifecycle settings.

`PUT /api/admin/processor-settings/startup/{service_id}/credential` accepts an
`api_key` for the credential declared by that module's manifest. It returns
`credential_present` after saving to the writable local credential store.

`processors.toml` replaces the old filename `tools.toml`. The first load copies
valid legacy settings when the new file is absent, then removes the migrated file;
an existing new file always wins. `[tools]` registration tables and existing
API payloads remain compatible. Configuration status names the new file
`processors`; the old Python `tools_path()` import remains an alias.

### Explicit Intake operation tests

`POST /api/intake/preflight` accepts `processors` (up to eight
`{"name": "processor.id", "kind": "extractor" | "synthesizer"}` entries) and
`embed` (boolean). It uses registered endpoints, saved processor configuration,
and model bindings to execute tiny synthetic inputs without canonical writes.
Each result contains processor identity, `ok`, detail or redacted diagnostics,
and the response includes `tested_at`. This is an explicit, potentially billable
operation, not an automatic health poll. Invalid targets return 422.

Processor SDK services expose `GET /v1/diagnostics` for processor identity and
Python/package information. Unexpected operation failures return HTTP 500 with
a structured diagnostic `detail`, including the processor's traceback and Python
environment. Existing typed successful responses and 422 validation behavior
remain compatible. Run items may include a `diagnostics` array; embedding failures
may include run-level diagnostics. Older services/runs need not have these fields.


Intake preflight results include `runtime` when the processor provides
`/v1/diagnostics`: its own Python executable, module paths, and package versions.
This is separate from Core's error environment. Sample tests support PDF, image,
plain-text, and CSV readers based on declared extensions. If no synthetic input
is supported, `ok` is null and the result explicitly says no operation was tested.
The test never labels that case as passed.

SDK operation errors wrapped as HTTP 422 retain their existing string `detail`
and add `diagnostics` with the original exception chain. This preserves validation
compatibility while making lazy dependency/import failures visible to Intake.

### Explicit model capability test

`POST /api/admin/model-providers/{provider_id}/test-model` accepts
`{"model": "catalog-model-id", "capability": "chat"}` (or `embedding`).
It performs one small inference request and returns `ok`, `model`, `capability`,
optional `dimensions` for embeddings, or `detail` on failure. It does not change
default assignments or write library artifacts. Clients must invoke it only on
explicit selection or testing, never periodic status refreshes. Existing health
and provider configuration endpoints remain compatible.

Model provider GET/PUT payloads support optional `display_name` (up to 200
characters), persisted in `models.toml`. Updating it changes the friendly label
without renaming stable provider IDs, defaults, credentials, or processor bindings.

Local OpenAI-compatible connections accept an optional `advanced` object on
create and update. It may contain `limits`, `chat`, `embeddings`,
`connect_timeout_seconds`, `read_timeout_seconds`, `organization`, and
`project`. Supply an empty object to clear saved controls. Model tests use the
saved settings. See [Advanced API settings](../../operations/model-endpoints.md#advanced-api-settings)
for field behavior and the scope of rate limits.


### Beta Intake and named processing flows

- Local `GET /api/libraries` includes each library's `emoji` and `color`.
  `POST /api/libraries` and `PATCH /api/libraries/{id}` accept an optional
  emoji and a six-digit hex accent color alongside the name. Omitting these
  fields on rename preserves the current appearance.
- `GET /api/processing-flows` lists built-in and saved named flows, routing order,
  method choices, fingerprint, and any matching sample-test report.
- `PUT /api/processing-flows/{id}` saves `name`, `description`, ordered `routes`,
  `synthesizer_name`, `enricher_name`, `chunk_size` and `chunk_overlap` in
  `processors.toml`. Boolean flags `run_synthesis`, `run_enrichment` and
  `build_embeddings` each default to true for named flows. They enable the
  Synthesizer, Enricher and Embedder respectively. Route validation enforces declared input types. Tests are
  invalidated on edits. The bundled and advanced-OCR flows can be customized.
- `POST /api/processing-flows/{id}/test` tests each reader/fallback with the
  definition page (physical page 6) of bundled
  `scripts/demo-data/nist-cloud-computing.pdf` where appropriate, then tiny
  requests for enabled methods. Reports include processor kinds, resolved
  operations, Enricher actions and runtime/error
  diagnostics. A chain passes when at least one reader passes; failed optional
  fallbacks remain visible. Other steps must all pass. No library artifacts are
  written. Configuration fingerprints include the bundled sample’s content and page,
  preventing reuse of results after sample or settings changes.
- `POST /api/runs` accepts optional `processing_flow_id`. Such jobs always run
  extraction and the enabled per-file steps, with route/method/settings
  snapshots in durable payloads and `processing_flow` in run reports. They do not
  repeat model preflight while queueing. Older callers and explicit flags remain
  compatible when no flow ID is supplied. Runtime provider outages can still fail
  work; existing retries preserve completed phases and vectors.
- Local intake updates per-file `steps` and `text_ready` after saving text.
  During processing, `indexing_progress` can include `running_file_ids` and
  `completed_file_ids` while other stages are still active. Use
  `POST /api/runs/{id}/retry-reading`, `retry-synthesis`, `retry-enrichment`,
  or `retry-embeddings` to resume a failed local stage.
- `POST /api/resolve` accepts `metadata_only: true` for lightweight file previews
  without hashing originals, resolving processor rules, or invoking models.
- `POST /api/collections/{id}/process` accepts `processing_flow_id` and `mode`
  (`missing` or `reprocess`). It resolves only collection members and queues a
  library workflow tagged with the collection ID. Missing originals return a
  diagnostic HTTP 409 without changing historical results.

Scan inventory and recursive discovery UI are archived on
`archive/large-volume-discovery-2026-11-19`. Main preserves read access to
`/api/volume` history but returns HTTP 410 for inventory mutations. Its normal
launcher no longer starts `inventory-worker`. Standalone archived volume APIs
remain available to the archive implementation; no inventory evidence is reset.

Flow sample-test result entries include a `step` identifier (`extract`,
`synthesize`, `enrich`, or `embed`) for presentation independent of processor
names. Saved reports lacking these identifiers remain readable by the UI.
