# Semantic evidence

Use **Toolbox → Semantic evidence** when the same idea may appear in different
words. For a literal phrase, labeled field or name beside a role, try
[Structured evidence](../../concepts/tabular-extraction.md#build-evidence-from-saved-text)
first. That method works offline without models.

## From a question to evidence

1. Choose a document, folder, collection or library with saved text. Start
   with one document. Ask a question each passage could answer, such as
   **What barriers keep people from attending meetings?** Select **?** beside
   the question to preview the instructions and what each model receives.
2. Check the **Chat model** and **Embedding** names. Use **Options** to
   change the embedding model or supply categories such as *Scheduling,
   Transport, Accessibility*. Leave categories blank for model suggestions.
3. Select **Run**. Review **AI evidence** under **Saved products**. Follow a
   source link to read the original in context. **Stated** and **Inferred**
   are the model's judgments. An exact quote can still be misinterpreted.
4. Open **Coverage** to see passages scored, sent to chat, unmatched quotes,
   retained findings and best similarity per window. Check the run for
   documents without usable text. An empty table cannot establish absence.
5. Open **How this was made** for the model names, settings, instructions,
   processor version and run. **History** preserves earlier revisions.
   For comparisons, choose the same scope in [Compare fields](analysis.md),
   count **Category**, count distinct **Document**, and optionally group by
   **Decade**. Dates come from year folders or filenames. Use the coverage
   table to see which documents were examined.

## What leaves the library

The embedding connection receives the question and every nonblank passage.
The chat connection receives the question, categories and eligible passages.
For local-only processing select local endpoints for **both**. Remote providers
may charge per request. OSII uses the existing gateway and short-lived access
for each window. It does not change the search index or send filenames,
library metadata or other saved products as prompt context.

## API and limits

The manifest registers `evidence.semantic` as an [enricher](enrichment.md).
Submit to `POST /api/enrichment-jobs/run` with an existing scope. Omit
`model_bindings` to use the configured connections. Values are connection
aliases from `GET /api/enrichment-jobs/tools`.

```json
{
  "enricher_name": "evidence.semantic",
  "scope": {"scope_type": "collection", "collection_id": "meeting-minutes"},
  "model_bindings": {"embedding": "local-vectors", "chat": "local-chat"},
  "enricher_config": {
    "question": "What barriers keep people from attending meetings?",
    "categories": "Scheduling, Transport, Accessibility",
    "minimum_similarity": 0.4,
    "max_input_chars": 6000,
    "max_tokens": 1200
  }
}
```

| Setting | Behavior |
| --- | --- |
| `question` | Required, 1–800 characters |
| `categories` | Optional comma-separated labels, up to 20 with 64 characters each, 1,000 characters total |
| `minimum_similarity` | Cosine similarity from −1 to 1. Default 0.4. Lower for broader coverage or use −1 for every passage. Scores vary by embedding model. |
| `max_input_chars` | 1,000–20,000 characters per window, default 6,000 |
| `max_tokens` | 256–4,096 output tokens per chat request, default 1,200 |

Core freezes inputs and makes one `POST /v1/enrich` request per document
window. Each window is split into passages of up to 480 characters, respecting
known page breaks. The module embeds the question and passages together.
Only windows with eligible passages use chat. A structured JSON reply may
contain zero to four observations. The model can miss evidence, especially
across passage boundaries. Similarity measures relatedness, not truth.

The processor checks passage IDs and category choices. It matches quotes
within the cited passage, allowing whitespace differences, and copies the
original substring. Unmatched quotes are counted and dropped. Identical
observations are deduplicated per window. Invalid embeddings, schema errors,
unknown passage IDs and truncated replies fail the window. Retry reuses
completed windows. Start a new run to change the question, models or limits.

Both outputs are standard tables with file IDs and half-open character spans.
Core translates offsets to the full saved text and adds pages where available.
The 4 MB limit applies to each combined table. Reduce the scope if necessary.
Changes to input membership or text require a fresh run.

## Extension points

See the [module guide](../../extending/processor-modules.md). In
`osii-processor-modules/semantic-evidence/semantic_evidence/` the independent
steps live in `passages.py`, `ranking.py` and `processor.py`. The SDK supplies
the gateway client. Core owns scheduling, retries and storage. The dashboard
reads the descriptor and renders standard tables. A new method using this
contract needs no new route, queue type or central registration list.
