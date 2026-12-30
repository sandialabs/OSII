# LLM wiki enrichers

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Compare the two wikis built from the same short note using sample replies. To
send the note to your own endpoint, set `OPENAI_BASE_URL`, `OPENAI_API_KEY` and
`OPENAI_MODEL` in your shell and append `--live`.

Choose between two Processor API enrichers:
They are intentionally not part of OSII Core:

- **Readable LLM wiki** (`toolbox.readable-wiki`, port 8099) creates the
  traditional, narrative wiki used by the original OSII proof of concept.
- **Concept and entity LLM wiki** (`toolbox.concept-entity-wiki`, port 8100)
  adapts the work from `upstream/dev-aditya`. It asks for durable concepts and
  specific named entities, rejects records whose evidence is absent from the
  supplied text, and returns three standard artifacts: Wiki Markdown, an
  entity list, and a sortable concept table.

Both accept object, folder, collection, and root scopes. Neither reads source
folders nor writes `.osii`: Core sends bounded extracted text to `/v1/enrich`,
validates the response, and owns the canonical commit.

## Try both with the same source

Read the NIST cloud paper first. Open **Wikis → Create a wiki** and choose
one file. Both methods need a chat connection. The chosen provider receives
the supplied passages and instructions; use an approved model.

1. Choose **Readable LLM Wiki**. Open the Markdown article and check the
   explanation of a service model against the cited document. A source link
   is not proof of every claim.
2. Choose **Concept and Entity LLM Wiki**. Inspect the concept table and
   entity list alongside the page. A service model is a concept; a named
   organization is an entity. Check the supporting passages. A missing item
   can mean the model omitted it or its proposed evidence did not match.

Try a collection next for a joint product, not one new page per member.
See the [prompts and evidence checks](wiki_enrichers/processors.py).

## Why these are enrichers

The processors use the **Enricher** contract to return typed artifacts,
including the wiki page, citations and any companion tables. Both declare
**synthesis** as their operation because they write an article from the supplied
evidence. Core offers them through the **Create wiki** action (`wiki.write`).
The **Summarize** action (`summary.write`) uses the Synthesizer contract.

## Run from source

Start normal OSII with `make dev` or `.\scripts\osii.ps1 dev`. Check
**Services** before running the commands below: enabled modules normally
start automatically. For manual startup from the repository root:

```bash
uv run --project osii-processor-modules/llm-wiki-enrichers python osii-processor-modules/llm-wiki-enrichers/run.py readable --host 127.0.0.1
uv run --project osii-processor-modules/llm-wiki-enrichers python osii-processor-modules/llm-wiki-enrichers/run.py concept-entity --host 127.0.0.1
```

For manually managed instances, use these Processor API base URLs:

```text
http://127.0.0.1:8099
http://127.0.0.1:8100
```

Each service provides `/health`, `/v1/descriptor`, `/v1/enrich`, `/docs`,
`/redoc`, and `/openapi.json`.

## Deployment status

Container workflows are archived on `archive/workstation-deployment-2026-11-03`.
Use the source commands above while hosted delivery is developed.
