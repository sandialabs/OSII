# Data Viewer and SQL explorer

Open **Data Viewer** directly below **Queue** in the left menu or from
**Toolbox**. The local SQLite library opens on **Documents**. No SQL is
required.

## Trace a document

1. **Documents** shows saved text, summaries and search indexing. Choose a
   count to see matching files. Counts can overlap. **Excerpt only** finds
   generated summaries that copied the opening of a file. **Review changes**
   identifies saved warnings or a change in the source text used for a result.
   An indexed file has at least one mapped passage. This says nothing about
   whether every page was readable or every index is current.
2. Open a filename for current results and actions. An alternate OCR version
   stays separate from the primary text. **Processing history & technical
   details** shows the full lineage. Expand a row for IDs, hashes and parent
   revisions. Follow a run for diagnostics. **Compare results** opens the
   selected file when a preview exists. Each run saves up to five previews.
   **Documents** returns to the list with its selection. Use **Refresh
   inspection** after processing.
3. To improve results, check files or **Select all matching** (up to 10,000).
   Open [Processing options](../extending/processing-options.md), review a
   method and **Try 5 first**. Compare the trial before queuing the remainder.
   Changing filters or refreshing clears selection. Inspection itself queues
   nothing. **Replace excerpts** includes other methods by default.
   Review the selection and model before confirming. **Index text** sends
   only the selected files' saved text to the configured embedding model.

**Filters** includes processor or model, protected edits, past failures,
product presence and missing mappings for one index. Search accepts names,
paths and IDs. **Technical details** in the list shows the processor names
and result, revision, passage and run counts.

Products count active current results in revision history. Revisions include
older and archived versions. **Unversioned** means a summary file exists
without an active revision. The current result can be a protected edit with
a newer alternative. Its processor and run describe the inherited source.
A model marked **Target** was requested. A missing model or **Unknown** run
means the exact evidence was unavailable. OSII never joins by date or filename.

A matching hash compares recorded source text with the primary extraction
digest. A version match alone is weaker. Edited inputs and legacy records
can be unverified. A file outcome can record a failure followed by a successful
run. Mapped chunks count index entries across models, including reused chunks.
They do not establish complete coverage of every page or verify vector bytes.

## Inspect raw records

Use **Inspect record** in file, folder or collection details for a direct
link. In **Records**, pick a table, search by name, path or
ID, then select a row. **Related** follows stored keys to other records.
**Clear record filter** returns to the full table. **Refresh records** reads
the latest saved values.

**Fields** expands JSON values for reading. **JSON** shows the database row as
serialized by Core, including nulls and the original strings. **Copy JSON**
copies that entire row. Use the JSON form for precise large numeric values.
Record contents may include sensitive document text or paths.

## What you are looking at

| Selected source | Stored records |
| --- | --- |
| Local catalog | Files, folders, collections, memberships, text versions, artifact paths, semantic indexes and catalog metadata in `state/catalog.sqlite3` |
| Product history | Revision manifests in `state/history.sqlite3` when present, including inactive products |
| Saved scan | File and folder rows in the selected snapshot under `state/scans/`. Choose **Data Viewer** beside the snapshot in **Scanned files**. |
| Local PostgreSQL | Documents, extractions, chunks, artifacts, collections, datasets, scope products and revisions |

A file can have several related rows. The sidecar catalog is a rebuildable
index. The evidence and original files live separately. A missing catalog row
does not establish that a file was deleted. **Library catalog** shows the
catalog version and generation time. Library products use the root scope.
PostgreSQL derives folders from paths and has no separate folder row.

Inspection reads local records without opening originals, contacting a model
or modifying the library. Core builds a temporary SQLite snapshot on demand
from the catalog, local extraction records, product history, job receipts and
index mappings. The first load scales with stored evidence. Subsequent requests
reuse it for up to five minutes per process. Refresh rebuilds it. Concurrent
writes can appear at different times across stores. Check warnings before
interpreting zeros. Raw Records and underlying SQL tables remain live.

## Inspection API for local SQLite

- `GET /api/admin/database/documents` returns 50 documents, total, offsets,
  facets, snapshot time and warnings. The first page includes `overview`
  counts for the same search, method and index before the status filter.
  `changed` covers all flagged inputs and `metadata_review` counts the
  subset flagged for metadata. Rows list successful nonempty alternate
  extractors in `alternate_readers`. Use `search`, `state`, `method`, `index`,
  `sort`, `desc` and `offset`. Examples include `state=excerpt`,
  `state=metadata_review`, `state=missing_run`,
  `state=with:summary` and `state=without:document_metadata`. A named
  `index` selects missing mappings for that index.
- Pass the same filters with `selection=<as_of>` for matching file IDs.
  An expired snapshot or oversized selection is rejected.
- `GET /api/admin/database/lineage/{file_id}` returns text, products, indexes
  and file outcomes. Add `refresh=true` to rebuild either view.
- Scan snapshots and PostgreSQL keep their independent Records and SQL views.

See [processor provenance](../extending/processor-provenance.md) for the
evidence each new method must retain.

## Record API for OSII-local

| Request | Result |
| --- | --- |
| `GET /api/admin/database/records` | Backend, tables, record keys and storage locations. An optional `scan` UUID selects a Queue snapshot. |
| `POST /api/admin/database/records/list` | Send `table` with optional `search`, `filters`, `scan` and `offset`. Returns up to 30 labels and keys, plus previous and next offsets. |
| `POST /api/admin/database/records/row` | Send `table`, the complete `key` from the list, and the same `scan` if applicable. Returns serialized JSON, a version and the next character offset. |

Follow `next` with `start` until it is null. Each response carries up to 65,536
characters. Only concatenate parts with matching versions. If a row changes
during inspection, refresh it. The dashboard assembles the row in memory and
does not persist results. Long values may require substantial browser memory.

The local composition registers these routes with its operator dependency.
The hosted SQL explorer retains its separate administrator checks. To expose
another table, declare its key, display fields and allowed columns in
`osii/domain/storage/record_viewer.py`, add a related link in
`features/admin/recordLinks.ts` where appropriate, and test the projection
against a temporary library. Additional columns stay private by default.

## Run a query

Choose **Data Viewer → SQL**. The SQL tab uses the open library or
the scan selected in **Source**. Record filters do not constrain SQL.
The table picker shows the available columns. **Use table query** and
**By file type** replace the editor contents. Only **Run SELECT** or
Ctrl/⌘ + Enter executes a query. The previous `/admin/database` link still
opens the editor.

Use a single SELECT. Review the results, sort columns or refine the query.
Switching back to Records keeps the editor in memory. Changing sources or
leaving Data Viewer clears it. Queries and results stay out of library history.

## SQLite in OSII-local

The default installation uses Python's SQLite library. No database service,
migration or new credentials are needed. Five additional read-only tables
share the inspection snapshot. Join them to `documents` on `file_id`.

| Table | One row per |
| --- | --- |
| `document_coverage` | Catalog file with current summary, counts, input flags and past issues |
| `text_versions` | Extraction variant or legacy canonical text |
| `product_revisions` | Saved file product revision with origin, input, method and run reference |
| `file_runs` | Saved file outcome or directly scoped run, including separate embedding status |
| `embedding_coverage` | File, index, representation and source version with mapped chunk counts |

For example, find current generated results with no recorded run ID.

```sql
SELECT d.filename, p.product, p.processor, p.model, p.input_state
FROM documents AS d JOIN product_revisions AS p USING (file_id)
WHERE p.is_current = 1 AND p.origin = 'generated' AND p.run_id IS NULL
```

Count catalog files by type with

```sql
SELECT suffix, COUNT(*) AS files, SUM(size_bytes) AS bytes
FROM documents
GROUP BY suffix
ORDER BY files DESC
```

Count members of each collection, including empty collections, with

```sql
SELECT c.name, COUNT(m.file_id) AS files
FROM collections AS c
LEFT JOIN collection_documents AS m ON c.id = m.collection_id
GROUP BY c.id, c.name
ORDER BY files DESC
```

The catalog contains file facts and references to extracted text. It cannot
search inside the separate sidecar files. Query `product_history` for saved
revision manifests when available. A scan exposes only `files` and `folders`
from that snapshot. For example, try `SELECT name, bytes FROM files ORDER BY bytes DESC LIMIT 10`.

Core opens the selected database in read-only mode and enables SQLite query-only
mode. An authorizer restricts access to approved Records fields, the five
inspection projections and a small set of functions. Raw job payloads and
diagnostics are excluded. Joins, common aggregates, nonrecursive CTEs
and JSON field extraction are supported. Use named columns if a physical table
has private fields. Writes, PRAGMAs, attachments, recursive queries, binary
results and extension loading are unavailable.

Preview limits are one active SQLite query per process, 16,000 input characters,
a two-second execution budget checked during SQLite operations, 200 rows, 32
columns, 2,048 characters per cell and about 1 MB of row data. A warning marks
incomplete previews. These safeguards limit ordinary mistakes. A large sort or
a single expensive function can still consume significant resources.

## PostgreSQL

OSII-local uses this query engine when the PostgreSQL backend is explicitly
selected. OSII-server restricts **Database explorer** and its API to
administrators. Existing session, temporary-password, origin and CSRF checks
apply.

The **Schema** panel is the authoritative list for the running library. Only
existing, explicitly approved columns from these library tables are exposed:

| Tables | Information |
| --- | --- |
| `documents`, `extractions`, `chunks` | Source identity, text, metadata, extraction responses, chunks and vectors |
| `artifacts`, `scope_products`, `scope_revisions` | Saved products, scopes, revisions and provenance |
| `collections`, `datasets` | Collection membership, ownership/visibility and dataset revision |
| `jobs` | IDs, kind, status, attempts, worker, lease and creation time; **not payloads or logs** |
| `import_files` | Import IDs, relative paths and hashes; **not binary source content** |

Account/password tables, sessions, provider configuration, credentials, audit
records, system catalogs and unrelated tables are not available. New columns
are not automatically exposed. Views, foreign tables and custom column types
are excluded. Saved library text/products can themselves contain sensitive
source information; administrative access is not a redaction mechanism.

Start small:

```sql
SELECT filename, source_relpath
FROM documents
ORDER BY source_relpath
LIMIT 25
```

Supported SQL includes a single `SELECT`, joins, filters, non-recursive `WITH`,
`UNION`/`INTERSECT`/`EXCEPT`, grouping, common aggregates (`COUNT`, `SUM`, `AVG`,
`MIN`, `MAX`), basic arithmetic/text operations and JSON field access (`->`,
`->>`). Use **unqualified** table names shown in Schema. Some otherwise valid
PostgreSQL expressions are intentionally unsupported; the UI reports this
without echoing the SQL or database connection details.

Writes, DDL, `COPY`, `EXPLAIN`, transaction/session commands, recursive queries,
locking clauses, arbitrary functions and system relations are rejected. This
is deliberately narrower than full PostgreSQL SQL.

## Read-only safeguards and limits

Core parses SQL with the pinned optional PostgreSQL dependency SQLGlot. It
validates an allowlisted syntax tree, rewrites every base relation to an explicit
column projection in the active library schema, and executes **generated SQL**,
not the submitted text. Identifier casing follows PostgreSQL; unresolved
relations and parenthesized table-grouping forms are rejected (use explicit
`FROM`/`JOIN` clauses). Only `pg_catalog` is on the query search path, so a
similarly named function in the library schema cannot intercept built-in calls.

Every query transaction is PostgreSQL **READ ONLY** and always rolled back,
including after errors. Pool connections do not retain query-specific settings.
Bounds are:

- One admitted query per Core process; a concurrent request receives HTTP 429.
- 16,000 input characters and 1,000 parsed syntax nodes.
- Two seconds per database statement, 250 ms lock timeout and 4 MB `work_mem`.
- At most 200 returned rows, 32 columns and approximately 1 MB of row data.
- Each cell capped to 2,048 JSON-text characters **inside PostgreSQL before
  transfer**. Shortened cells are visibly marked; row/byte limits are reported.

These are preview limits, not pagination or a bulk export. Decimal values and
integers beyond JavaScript's safe integer range are displayed as strings to
avoid silently losing precision. Duplicate column labels have separate keys.

Timeouts and `work_mem` reduce accidental load; they are not an absolute CPU,
memory or availability sandbox. Use trusted administrators, normal PostgreSQL
role restrictions and deployment resource limits. The tool does not defend
against a malicious database owner changing built-ins or relation definitions.

SQL and results are not written to browser storage, canonical library products,
or OSII query history. Leaving the page discards its in-memory results. Server
audit records contain the administrator ID, outcome and SHA-256 query
fingerprint, **not SQL or results**; a failed audit prevents a successful
response. Session/audit bookkeeping is separate from the read-only query
transaction. PostgreSQL or infrastructure statement logging can still retain
SQL: operators must configure that logging to their information-handling policy.

## Reusable Core interface and HTTP boundary

`osii.domain.storage.sqlite_query.SQLiteExplorer(root, scan=None)` uses the
open library directory. The optional scan ID comes from Queue.
`osii.domain.storage.database_query.DatabaseExplorer(engine)` accepts an
existing SQLAlchemy PostgreSQL engine. `schema()` discovers the approved
projection; `query(sql, limit=100)` returns columns, ordinal-keyed rows, elapsed
time and preview-limit flags. It neither creates schemas nor knows about users,
launchers, processors or HTTP. Optional PostgreSQL dependencies are not installed
by the ordinary sidecar workflow.

`osii.api.database_routes.create_database_router` requires an explicit
authorization dependency from the composing application. Server supplies its
existing administrator dependency and audit callback; local supplies its
login-free operator boundary. The shared dashboard is only an API client.

| Operation | Request |
| --- | --- |
| Discover schema and limits | `GET /api/admin/database/schema` |
| Run an explicit read-only query | `POST /api/admin/database/query` with `{"sql":"SELECT count(*) FROM documents","limit":100}` |

Server POST requests require the logged-in session cookie and `X-CSRF-Token`.
In OSII-local, append `?scan=<uuid>` to **both** routes to select a saved
snapshot. A missing database returns 503 and is never created by a query.
An application without an explorer returns `available=false` and HTTP 409 on
execution. Rejected SQL returns 422, concurrent queries 429, and database
errors/timeouts or audit failure 503 with sanitized messages. Raw database errors
are not returned. There is no query registration as a Processor API capability,
no direct database access for processor module containers, and no model-driven execution.

See PostgreSQL's [read-only transaction and timeout settings](https://www.postgresql.org/docs/18/runtime-config-client.html)
and the [SQLGlot AST documentation](https://sqlglot.com/sqlglot.html).
