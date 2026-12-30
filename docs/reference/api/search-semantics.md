# API search semantics

## Purpose

This document clarifies the semantics of search results returned by the current backend search implementation.

It is especially important for consumers that need to present search results, navigate to source text, or support grounded text interaction.

## Current public route

The currently documented public route is:

```http
GET /api/search
```

Example:

```http
GET /api/search?q=thermal calibration drift&top_k=5
```

Representative response:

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
      "chunk_method": "sentence_window",
      "chunk_index": 1,
      "source_segment_ids": ["seg-000001"],
      "source_pages": [1],
      "overlap_with_previous": 0,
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

## Search result semantics

Search results may be ranked using derived embedding chunks.

They should be interpreted as retrieval results with canonical grounding information, not as canonical extraction segment identifiers.

Downstream consumers should use returned object identity and text-span grounding fields for navigation and text interaction.

## Important field interpretation

### Canonical grounding fields

These are the fields downstream consumers should use for grounded navigation:

- `file_id`
- `char_start`
- `char_end`

These point back to canonical object identity and canonical text offsets.

### Derived retrieval identifiers

These fields are retrieval-oriented and should not be treated as canonical document identifiers:

- `faiss_id`
- `chunk_id`
- `chunk_index`

These identify derived retrieval artifacts, not canonical extraction segments.

### Representation metadata

These fields describe which text representation was used as the source for the search hit:

- `source_text_representation`
- `source_text_kind`

Consumers should not assume that these fields redefine canonical grounding behavior.

## Distinguishing chunks, manifest segments, and spans

The backend distinguishes between three related but different concepts.

### Manifest text records

Manifest text records are canonical extraction records stored in the object manifest.

They may have stable segment identifiers such as `seg-000001` and provenance such as page information.

### Search chunks

Search chunks are derived retrieval units used for embedding and ranking.

The default uses sentence/paragraph-aligned overlapping windows. Paragraph and
fixed-window compatibility modes remain available.

They are not canonical extraction units.

### Text spans

Text spans are canonical grounded slices over object text, identified by:

- `file_id`
- `char_start`
- `char_end`

For canonical interaction, text spans are the most important grounding layer.

## Current limitations of the public route

The current public `GET /api/search` route:

- exposes `faiss_id`
- exposes `chunk_id`
- exposes `char_start` and `char_end`
- does not currently return `snippet`
- does not currently return `source_origin`
- does not currently return canonical manifest segment identifiers

Consumers that need richer rendering may need to resolve grounded spans separately using text-span routes.

The dashboard uses `POST /api/search`, which additionally resolves the source
manifest `segment_id`, PDF `page`, snippet, collections, and `source_origin`.
Its `source_origin` reports all source pages/segments touched by a chunk and the
actual overlap with the preceding chunk. Highly redundant overlapping results
are suppressed before the requested `top_k` is returned.

## Scope-aware search behavior

Richer scope-aware search behavior exists in backend service logic.

That richer behavior may support:

- scope filtering
- collection-aware results
- object-aware results
- richer display-oriented grounding

However, that behavior should not be documented as public route behavior unless and until it is exposed as a formal API route.

## Consumer guidance

When rendering search results:

1. treat the result as a retrieval hit, not a canonical segment record
2. use `file_id`, `char_start`, and `char_end` as the grounding coordinates
3. use object and text-span routes to retrieve canonical context as needed
4. do not depend on `faiss_id` stability
5. do not treat `chunk_id` as a stable canonical identifier

## Dashboard history and suggestions

In OSII-local, **View all** and **History** open the active library's
[saved work](../catalog.md#local-tool-history) across all sources. Search
records each submission, including repeats and failures. Opening a saved
result does not run a search. Use **Run again** for fresh results.
Filter by query, report prompt or chat question, including follow-ups.

To remove one entry, select its trash icon and confirm. Removing a chat
deletes the whole saved conversation. Removing a report deletes its saved
draft. Source documents and processing records stay intact.

In Chat, select a conversation in **History** to resume it with its original
source. Choose **Reuse** to copy a question into the current chat instead.
For a conversation with follow-ups, select the question you want. The source
stays selected and the question remains editable until you press **Send**.
Older browser shortcuts appear in the same dialog. Hosted sessions without
local library history keep up to 20 prompts in this browser.

Chat, Search and Reports show built-in examples for the task. Opening
these tools makes no model request for suggestions. Choosing a question
or report idea fills the draft. Selecting an example search runs it.

**Search → Explore by keyword** reads up to six terms from the selected
source’s saved keyword enrichment. These terms can be normalized, and
batch samples have no overall rank. They are useful search hints but may
never appear verbatim in the documents. Selecting a term starts hybrid
search in the current scope, with BM25 fallback if semantic retrieval is
unavailable. No history or suggestion state is exported with `.osii`.


## Incremental Intake embeddings

Intake updates embeddings only for document identities in its durable selected
run. Unchanged text/chunk settings reuse saved vectors; a changed preferred text
revision receives fresh vectors. Other documents retain their existing vectors.
Only complete document replacements are published, with contiguous FAISS IDs and
matching mapping/metadata in one immutable snapshot. Search, Topics, overview,
and metadata endpoints read the active snapshot; previous generations remain
available to readers already using them.

A failed embedding phase makes the run retryable rather than reporting a finished
index. Activity exposes selected-document progress and per-document errors.
Retrying reuses successful chunk responses, including successes after a failed
chunk, and does not repeat completed original-file processing. See the
[retrieval and jobs reference](../retrieval-jobs.md)
for persistence and compatibility details.
