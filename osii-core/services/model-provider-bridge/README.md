# Model provider bridge

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Check a sample model reply against the note. Can you tell why the date needs
review?

Use this service for **Suggest metadata**, AI summaries, chat and semantic
embeddings. It connects OSII to a model; it is not a model. A healthy bridge
does not mean a particular model is available. Check the selected connection
in **Intake & Setup**. A remote provider receives the text needed for its task.

## Suggest metadata: what does the model see?

1. **Toolbox → Suggest metadata** runs `core.document-metadata` on one file.
   Core takes a snapshot of its preferred saved text (including a preferred
   edit). It does not send the original PDF, page images or file properties.
2. Up to 24,000 characters, the chat model sees all the text. Beyond that it
   sees the first 16,000 and last 8,000 characters. For a 60,000-character
   report it misses the middle 36,000. This action does not look up a summary.
3. One prompt asks for a short descriptive label, actual title, author,
   publication date, issuing agency and document type. Each can be unknown,
   qualified or supported by a short quote. The label can describe the subject
   even when the original has no title.
4. The processor validates the JSON and returns a six-row review table.
   If a quote isn't in the supplied text, it drops the quote and flags the
   suggestion; it does **not** necessarily drop the value. A matching date
   could still be a meeting date. Check the cover before accepting it.

**Create a summary** works differently. With metadata enabled, model-backed
single-document synthesis also supplies up to 24,000 characters of its
generated summary alongside the opening and closing text. The summary draws
on successive windows of the document; it can lose details. The model-free
[excerpt preview](../local-synthesizer/README.md) does neither AI step.

**Try it:** extract `nist-cloud-computing.pdf`, then suggest metadata with an
approved chat model. Compare the two authors with the issuing organization
on the cover. Inspect the evidence, not just the displayed title. A saved
manual metadata record takes precedence over new suggestions. No step renames
the original. Compare [embedded properties](../local-extractor/README.md).

See the [prompt and quote check](../../osii/processors/document_metadata.py),
[adapter](osii_model_provider_bridge/main.py) and [synthesis contract](../../../docs/reference/processor-api/synthesis.md#suggested-document-metadata-and-long-inputs).

## Endpoints

HTTP-only adapters for Ollama and generic OpenAI-compatible services. The
service never bundles a model or stores credentials. OSII Setup may send an explicit pull request for any Ollama model
directly to a separately running Ollama service. Configure models explicitly,
run it on port 8095, and use these Processor API base URLs:

- `/ollama/embedder`
- `/ollama/synthesizer`
- `/openai/embedder`
- `/openai/synthesizer`
- `/metadata` (chat-backed enrichment, not extraction)

Chat-compatible routes are exposed at `/{provider}/v1/chat/completions`.

The OpenAI-compatible adapter uses standard `GET /models`,
`POST /embeddings`, and `POST /chat/completions` routes. Credentials come from
`OPENAI_API_KEY`.

## Contract emulator

Start the exact fake HTTP surface:

```bash
uv run --package osii-model-provider-bridge --extra dev \
  python -m uvicorn tests.fake_openai_server:app \
  --app-dir osii-core/services/model-provider-bridge --port 8096
```

Then point the OpenAI-compatible profile at it:

```bash
OPENAI_BASE_URL=http://127.0.0.1:8096/api/v1 \
OPENAI_API_KEY=local-emulator-key make dev
```

PowerShell users can run the same emulator command on one line, then use a
second terminal for OSII:

```powershell
uv run --package osii-model-provider-bridge --extra dev python -m uvicorn tests.fake_openai_server:app --app-dir osii-core/services/model-provider-bridge --port 8096

$env:OPENAI_BASE_URL = "http://127.0.0.1:8096/api/v1"
$env:OPENAI_API_KEY = "local-emulator-key"
.\scripts\osii.ps1 dev
```

Set `OPENAI_EMULATOR_UPSTREAM_BASE_URL`,
`OPENAI_EMULATOR_UPSTREAM_API_KEY_ENV`, and
`OPENAI_EMULATOR_UPSTREAM_MODEL` to forward chat to a commercial
OpenAI-compatible provider. Without an upstream it returns deterministic
models, embeddings, and chat fixtures suitable for CI.

The same content-safe contract check runs against either endpoint:

```bash
uv run --package osii-model-provider-bridge python \
  osii-core/services/model-provider-bridge/scripts/live_openai_contract.py
```

It prints only response shape and text length, never the API key or extracted
document text.
