# Processor provenance

Someone reopening a document should be able to tell **what ran, which input
it used, what it saved and which result is current**. Keep this evidence with
the result so a later model or settings change cannot rewrite history.

## What a processor supplies

- Use the [Processor API](processor-development.md). Give the descriptor a
  stable name, version, kind, supported inputs, output kinds and model
  requirements. Increment the version when the implementation changes.
- Return the original request ID and the descriptor of the processor that
  produced the result. For a model call, return the actual model ID in
  response `metadata.model` when known. A requested model or connection alias
  alone cannot confirm what a provider ran. If the response echoes a gateway
  alias, Data Viewer labels the saved binding's model as a target. It never
  consults today's settings to fill gaps in a past run.
- Keep stable artifact kinds and descriptive titles. Preserve source references
  such as file and segment IDs, page numbers, character spans, boxes and
  confidence where available. Report partial coverage, truncation and fallback
  in warnings. Fail explicitly when there is no usable result.
- Return standard artifacts to Core. Keep credentials, gateway grants, endpoint
  URLs, prompts and document text out of identity fields and diagnostics.

## What Core records

| Result | Evidence to preserve |
| --- | --- |
| Extraction | File ID, variant ID, processor and version, timestamp, status, primary choice, text digest and available source references. Intake and Processing options pass the run ID into the variant configuration. |
| Summary or other product | Product path, revision and parent, origin, timestamp, active/current pointers, processor, model if known, input representation ID and source text digest. Preserve the original input and any spans used for excerpts. |
| Embedding | Index, provider, model and per-chunk mapping to the source file, representation, extraction and spans when available. Keep truncation and reuse evidence. A successful receipt can mean the index reused existing vectors. |
| Queue work | Durable run ID, item ordinal and file ID, per-stage outcomes, timing and any trial plan ID. Keep diagnostic detail in the run store. |

For a new file processor, start with [Processing options](processing-options.md).
Reuse the file adapters in `osii-core/osii/domain/processing/file_methods.py`
and Core commit path in `osii-core/osii/domain/storage/sidecar_commits.py`.
The worker supplies the run context. Remote document commits validate the input
revision, attach the responding descriptor and keep an idempotent commit ID.
Local writers must preserve the surrounding `product_provenance` context.
Use `publish_product` for versioned output. Never select the latest timestamp
as a substitute for the stored current pointer. An edit may inherit the source
processor and run while remaining protected from replacement.

## Verify a new method

1. Process a disposable file twice with different settings. Retry a completed
   commit. Check that the retry adds no duplicate revision.
2. Open **Data Viewer → Documents**, choose the file, then open **Processing
   history & technical details**. Expand the result. Check the input ID
   and digest, processor and version, model, run link and current revision.
   Compare them with **Records**.
3. Change the input or edit a result. Verify the prior version remains
   inspectable, an inherited run is labeled, and missing evidence stays unknown.
4. Run the inspection tests in `osii-core/tests/test_inspection.py`.
   New methods publishing standard file products appear automatically.
   A new storage format needs a reader and explicit column allowlist in
   `osii-core/osii/domain/storage/inspection_sources.py`.
   Test partial records, library boundaries and exclusion of private fields.

See [Data Viewer](../reference/database-query.md) for query examples and
the limits of historical evidence.
