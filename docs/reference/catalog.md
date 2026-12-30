# Rebuildable catalog

OSII's canonical record remains the portable `.osii` file tree. The normal
metadata read path is `.osii/state/catalog.sqlite3`, a derived SQLite catalog
using foreign keys, WAL mode, a busy timeout, and schema versioning.

The catalog indexes documents, paths, hashes, MIME types, processing state,
extractor identity, folders, canonical collections and membership, artifact
paths, and available semantic indexes. It never contains the only copy of user
text, provenance, a synthesis, or an enrichment.

Core writes canonical files atomically first and then reconciles the catalog.
Completed objects are upserted one at a time, so Files can show each document
during a long Intake. Startup creates a missing catalog automatically. An
integrity failure quarantines the corrupt database as
`catalog.corrupt-<timestamp>.sqlite3` and rebuilds it; filesystem reads remain
the compatibility fallback while that happens.

Catalog rebuilds close every SQLite connection before atomically replacing the
derived database. This is required on Windows, where an open database handle
prevents `catalog.sqlite3` or its temporary replacement from being moved or
deleted.

Legacy `.osii/.collections/collections.sqlite` data is migrated once into:

```text
.osii/collections/<collection-id>/
├── collection.toml
└── members.jsonl
```

The old database is retained for recovery but is no longer authoritative.

Use the dashboard's catalog status and rebuild controls when maintenance is
needed. The catalog is derived state, not a normal deployment workflow.

The existing `/api/osii/files` and `/api/osii/folders` endpoints remain. New
catalog endpoints add stable cursor pagination and filtering:

- `GET /api/catalog/status`
- `POST /api/catalog/rebuild`
- `GET /api/catalog/files?limit=100&cursor=...&status=done&suffix=pdf&path=reports/&text=calibration`
- `GET /api/catalog/folders`
- `GET /api/catalog/artifacts?scope_type=object&scope_id=...&kind=enrichment`

Browse uses `GET /api/catalog/browse` in OSII-local for both storage backends.
Each response contains immediate child folders and saved file records for a
recorded `path`. Omit `path` for the library root. `query` filters names and
`sort` accepts `name-asc`, `name-desc`, `modified-desc`, or `size-desc`. Start
with `offset=0` and advance by `limit` while `has_more` is true. The default
page is 48 entries and the maximum is 100. This read uses the stored catalog
paths, so ancestors can be browsed even without a separate folder record or a
connected source drive.

### Local library selection

For local filesystem sidecars, `GET /api/libraries` returns the active ID and
named libraries with paths and local catalog counts. `POST /api/libraries`
takes `name` and the accessible absolute folder `path` and returns an ID.
`PATCH /api/libraries/{id}` accepts a new `name`. `POST /api/libraries/{id}/open`
selects the library for all local clients and the worker. A queued or running
job blocks switching with HTTP 409. Clients can send `X-OSII-Library` with the
expected ID to refuse a stale request after a switch.

The original store remains at `OSII_ROOT`. Its `state/libraries.json` records
the selection and source paths. Additional stores use
`<parent of OSII_ROOT>/libraries/<id>/.osii` with adjacent managed uploads.
Include the registry, all stores and uploads in backups. Keep them on local disk.

Use `GET /api/admin/setup?include_source=false` to inspect connections without
checking the document folder. `POST /api/admin/services/{id}/test` probes the
supervisor's registered health URL. Processor and model checks use
`POST /api/intake/preflight` and `POST /api/admin/model-providers/{id}/test-model`.

### Local tool history

Each library stores search responses, chat turns and report drafts in
`state/work.sqlite3`. Include this file in private backups. It can contain
sensitive queries, generated prose and source excerpts even after an original
is disconnected. History is separate from portable document sidecars.

- `GET /api/work-history/{kind}?order=recent` lists searches, chats or reports
  across the active library, newest first. Use `search`, `chat` or `report`
  for the kind, `q` for a title or user prompt substring, and `offset` and
  `limit` for pages. Chat matches include follow-up questions. Responses
  contain `items`, the matching `total` and `more`. Each row includes the
  original scope when available and a `failed` flag.
  Older clients that omit `order` still get pinned items first. The dashboard
  ignores those flags for both history and suggested questions.
- `PUT /api/work-history/{kind}/{uuid}` stores a title and a JSON `data` object
  up to 8 MiB. Reusing the ID updates a conversation or draft and keeps its pin.
  `GET` returns the data. `PATCH` accepts a boolean `pinned`. `DELETE` removes it.
- Append `?saved={uuid}` to `/search`, `/chat` or `/research` to open saved work in
  the active library. A saved result is a snapshot. The next search can differ.
- `GET /api/work-history/runs/{tool}` pages through all saved run summaries for
  `ask`, `wiki`, `metadata`, `summary`, `read`, `index` or `ocr`. For another
  processor use `/api/work-history/runs/processor?method={processor_id}`.
  Use `offset` and `limit` (default 40, maximum 100) while `more` is true.
  The response omits logs, answers and per-file results. Opening a history
  link shows the saved product or run without submitting work.

### Retrieval and evidence

Local search applies file, folder and collection membership before the
vector and keyword cutoffs. Hybrid retrieval combines the ranks and favors
matching phrases, dates, acronyms and distinct sources. Time-oriented queries
also favor coverage across dated paths. Lexical results remain available when
query embeddings fail. A passage that exceeds the model context can use a
bounded batch of smaller inputs. Core normalizes their length-weighted mean,
records `pooled_parts` in the vector mapping and reuses it on retry. Selecting
a document again refreshes older truncated vectors. Full-text keyword entries
retain Unicode line separators inside a JSON record.

On the first turn of a default chat, `retrieval_mode=catalog` indicates
file counts or a direct index analysis. If an issue count question matches a
single collection by name, the reply separates indexed collection members
from the whole library. Membership alone cannot establish unique editions.

Full-text comparisons use a local
manifest up to 128 MiB. Recurring report phrases are ranked by distinct file
support for each abbreviation. A first match dates the phrase in the archive,
not the underlying event. Repeated name patterns are leads for checking
credits. Decade comparisons rank words by their prevalence relative to other
periods and by context variety. They count each matching file once per word.

`POST /api/research/report` accepts the library root, a collection or one file.
Reports check membership again after ranking. If search is unavailable they
can use reader sampling. The response includes `documents_in_scope`,
`documents_sampled`, warnings and source links with text fingerprints.
Local Ollama Markdown drafts require a supplied source ID and supporting
quotation per paragraph. If the writer omits its evidence, the local endpoint
can discard the draft and return `provider=extractive` with a warning.
Revision requests still fail closed on invalid evidence.

### Browse shortcuts

Use `GET /api/catalog/libraries` to list the configured source and saved Browse
shortcuts. `POST /api/catalog/libraries` accepts an absolute `path`. Update a
shortcut's `name` with `PATCH /api/catalog/libraries/{id}` or remove it with
`DELETE /api/catalog/libraries/{id}`. The default shortcut uses the configured
source and its ID is `source`. Saved shortcuts live in the local profile's
`state/browse-libraries.json`. Adding a shortcut only saves its path.

Pass `library={id}` to `/api/catalog/browse` to browse a shortcut. The request
`path` and returned folder paths are relative to that source root. File paths
keep their saved catalog form, and file IDs keep their existing meaning.
Without `library`, existing catalog paths and pagination behave as before.
Collections can include files from different source roots.

The dashboard's flat file grids provide an immediate browser-local filename,
path, and file-type filter. They can sort the returned files alphabetically,
by original modification date, or by original file size. These controls do not
alter canonical `.osii` data or require a separate search index.

Run the synthetic 1,000/10,000-document benchmark with:

```bash
uv run --package osii python osii-core/tests/benchmark_catalog.py
```
