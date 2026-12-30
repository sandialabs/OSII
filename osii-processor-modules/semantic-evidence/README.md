# Semantic evidence

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Check a quote against one sentence using sample replies. To send the question
and text to your own endpoint, set `OPENAI_BASE_URL`, `OPENAI_API_KEY`,
`OPENAI_MODEL` and `OPENAI_EMBEDDING_MODEL` in your shell and append `--live`.

Ask a question about saved text. This optional enricher returns cited AI
findings and a coverage table for review in OSII-local.

Open **Toolbox → Semantic evidence**, choose a document and enter a question.
Check both model connections, then select **Run**. Start small. The embedding
provider receives the question and all passages. The chat provider receives
the question, optional categories and qualifying passages. Choose local models
for both if the text must stay on this machine.

**Try it:** select the NIST cloud paper and ask “How can customers obtain
resources without asking the provider’s staff?” Compare the finding with
the source definition of on-demand self-service. Inspect **coverage** as
well as findings: a window below the similarity threshold is different
from one the model examined but could not quote. Neither proves absence.
An exact quote can still be misinterpreted. For literal wording without
models, compare [Structured evidence](../tabular-dataset-processors/README.md).

Start with one document. A folder, collection or library runs in bounded
windows, so more documents can mean more calls. This tool returns tables;
it does not replace the original text or build the library search index.

## How it works

```text
Core freezes saved text and model bindings
  → passages.py splits one window at page and text boundaries
  → ranking.py compares the question and passages with embeddings
  → processor.py asks for structured observations and checks each quote
  → Core validates spans, combines tables and saves revisions
  → Toolbox shows evidence and coverage. Compare fields can analyze either.
```

- [processor-module.toml](processor-module.toml) registers `evidence.semantic`
  on port 8116. Set `OSII_ENABLE_SEMANTIC_EVIDENCE=false` to omit it.
- [app.py](semantic_evidence/app.py) exposes Processor API v1 through the
  shared SDK. The module has no library mount, database connection, provider
  credentials or custom dashboard page.
- [processor.py](semantic_evidence/processor.py) defines the settings, prompt,
  schema, citation checks and output columns. The model chooses a passage
  number and proposes a quote. Only text found in that passage is returned.
- [passages.py](semantic_evidence/passages.py) and
  [ranking.py](semantic_evidence/ranking.py) can be tested separately. Change
  the processor version when altering behavior so a pending run cannot mix
  two methods. Give independent variants a new ID.

Read the [contract and limits](../../docs/reference/processor-api/semantic-evidence.md)
and [module guide](../../docs/extending/processor-modules.md). To run the
[offline tests](tests/test_semantic.py) from this directory, use
`uv run --python 3.12 --extra dev python -m pytest -q tests`.
