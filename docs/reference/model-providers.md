# Model providers and bridges

OSII deliberately distinguishes model providers from Processor API services.

- A **model provider** is Ollama or an OpenAI-compatible HTTP server. A thin
  bridge adapts its API.
- A **Processor service** is a domain extension implementing OSII Processor API
  v1 directly: extractor, synthesizer, embedder, or enricher.
- A **guaranteed local capability** needs neither of those.

## Connect once and choose exceptions

In **Intake & Setup**, select **Connect a model**. A chat and writing model
becomes the shared choice for compatible processors, including the wiki
Enrichers, document metadata suggestions and writing a summary. For
**AI-powered search**, select an embedding model. Both choices belong to the
active profile. **Advanced → Model connections** manages saved connections.

Open **Services** to see the model and provider on each processor that uses
one. A processor that uses both writing and search has two independent
choices. Self-contained processors have no model picker.

1. Select the **Writing** or **Search** button on a processor row.
2. Choose a compatible saved model under **Use only for this processor**.
   For example, give Readable Wiki a longer-context model and leave the
   other wiki and document metadata on **Default**.
3. To follow future changes in Intake again, select **Use default**.

**Override** stays in place when the shared model changes. If a saved
override is disabled or deleted, choose a replacement or reset it in
Services. A choice made for one run takes precedence for that run. Changes
apply to new work. Jobs with a saved model choice keep their binding or
require a new run if the original connection has changed. When switching
embedding models, rebuild any search index made with a different model.

Processor SDK services declare their model requirements. Core supplies a
short-lived token for the **Model Gateway**. The built-in provider
Synthesizers and Embedders use the provider bridge directly, so their
pickers only list connections for their own protocol. Choosing a model on
one of those rows does not switch the processor selected by a flow.

## Where configuration lives

Model and processor configuration belongs to the active library profile, not the
source documents or portable `.osii` sidecar. The launcher keeps an existing
`profiles/<profile-id>/deployment/` directory beside its local `data/` directory:

```text
deployment/
├── models.toml      # connection aliases, model names, and defaults
├── processors.toml  # processors, bindings, routing, and setting overrides
└── secrets.env      # API keys; never returned by the API
```

For `make dev` or `.\scripts\osii.ps1 dev`, the profile is named `development`
and configuration defaults to the checkout's ignored `osii-data/config/`
directory (`OSII_RUNTIME_DIR/config/` if a runtime directory is explicitly set).
On first start with an empty default directory, previous development settings
from the launcher's application-data location are copied here; the originals
are left untouched. Existing checkout settings are never overwritten.
Set `OSII_CONFIG_DIR` to select a different location. Installed launchers still
use their writable profile workspace: a signed application installation is
not an appropriate place for mutable configuration or credentials.
The selected source may be on a read-only shared drive; configuration stays local.
Existing `tools.toml` is copied once when `processors.toml` is absent; the old file
is removed only after the new file is successfully saved. Use processors.toml for subsequent edits.

For a corporate endpoint, choose **OpenAI-compatible endpoint**, give it a clear
connection name, and enter your organization's API base URL and key. No corporate address
is built into OSII. Configure corporate certificate trust in the startup
environment, not by disabling TLS checks.

Each processing-method entry identifies whether it is bundled Core code, an
optional service, a configured processor, or a model connection. **Copy path**
copies the effective TOML location; **Implementation and configuration source**
shows the code or endpoint setting behind the entry. Nemotron is an
older PDF compatibility adapter, shown only when `NEMOTRON_BASE_URL` or an
extraction rule explicitly selects it; OSII does not bundle its model.

`models.toml` names reusable connections such as `base`, `mid`, `top`, and
`minilm`. A processor follows the compatible default unless an override is
saved in `processors.toml`. Registered processors use
`tools.<registration>.model_access.bindings`. Built-in provider adapters and
discovery-only processors use `processor_models."<processor-id>"`. Both store
aliases, never provider keys. Both files are re-read when used. If an edit contains invalid TOML,
OSII keeps the last valid generation and reports the line and column in the
Setup API.

A practical `models.toml` can mix endpoints by cost or quality. Each key is a
stable connection name, not a vendor name:

```toml
version = 1

[defaults]
chat = "base"
synthesis = "base"
embedding = "minilm"

[models.base]
type = "openai-compatible"
base_url = "https://models.example.com/v1"
api_key_env = "OPENAI_BASE_API_KEY"
model = "vendor/small-instruct"
capabilities = ["chat", "synthesis"]

[models.minilm]
type = "ollama-local"
base_url = "http://127.0.0.1:11434"
model = "all-minilm"
capabilities = ["embedding"]
```

The corresponding `processors.toml` states whether a processor is self-contained or
which connection it may use:

```toml
version = 1

[tools.readable-llm-wiki]
enabled = true
processor_id = "toolbox.readable-wiki"
runtime = { mode = "external", endpoint = "http://127.0.0.1:8099" }
model_access = { mode = "gateway", bindings = { chat = "top" } }

[[routes.extractor]]
name = "pdf-with-ocr"
extractor = "local.tesseract-page-ocr"
fallbacks = ["local.native-text"]
extensions = [".pdf"]
```

You can create and bind all of this in Intake & Setup. TOML is also a
deliberately readable power-user interface for review, source-controlled
deployment templates, and local processor development. Never put key values in
either TOML file. OSII writes them to `secrets.env` under the declared
environment-variable names. Select a model for **Chat & writing** or
**AI-powered search** independently in **Model connections**.

The launcher can **Export profile** to one versioned TOML snapshot and **Import
profile** as a new library. It preserves exact source paths and service URLs,
which may reveal internal locations; inspect the file before sharing. It never
exports credentials, original documents, `.osii` artifacts, or caches. An
imported profile needs its credentials re-entered and any unreachable source or
endpoint remapped before it can run. Free-form processor setting overrides
(which can contain sensitive prompt text) are deliberately not exported.
Older YAML/JSON settings are imported on
first use; new edits go only to TOML.

## Ollama

Run Ollama separately; normal `make dev` uses it when reachable. The bridge
calls native `/api/embed` for normalized batch embeddings and `/api/chat` for
generation. OSII calls `/api/tags` to show installed models beside
the endpoint configuration.

First-run selections are Ollama's
[`all-minilm`](https://ollama.com/library/all-minilm) for embeddings and Meta
[`llama3.2:1b`](https://ollama.com/library/llama3.2) for chat and synthesis.
Both are US-origin defaults sized for an ordinary workstation. If either is
absent, OSII can explicitly call Ollama's documented
[`/api/pull`](https://docs.ollama.com/api/pull) endpoint and show download
progress. The starter models are suggestions, not restrictions. OSII accepts any Ollama
model name for an explicit download request; Ollama reports registry/download
errors. OSII installs no Ollama Python package and bundles no server or weights.

Ollama reports some registry and model errors inside its streaming response
even when the HTTP request itself succeeded. OSII treats those updates as
failed jobs and displays the returned detail beside the affected model instead
of briefly showing progress and silently returning to the Download button.
For proxy, certificate, DNS, and other registry failures, the model card makes
clear that OSII reached the local Ollama server and that the outbound failure
occurred inside Ollama. It also provides a copyable `ollama pull <model>`
command for the full native diagnostic. Configure proxy credentials and trust
for the Ollama application or service; OSII never requests or stores them.

Configure the endpoint and exact language/embedding model names through
**Intake & Setup → Advanced → Model connections**. Installed Ollama models are selectable from the same
dialog. Starter cards change from **Download** to **Installed** after model
discovery; a one-click download also selects and validates the model. Language
and embedding choices are independent because not every
generative model supports embeddings. OSII saves the exact installed name,
including its tag. Selecting a different embedding model does not reuse the
previous vector index. For documents already in OSII, open **Toolbox → Search index**
and build the index after selecting the model.
Missing installed models still include copy-paste `ollama pull <model>`
commands for environments where browser-initiated downloads are disabled.

Saving every model provider as disabled is an explicit opt-out: OSII uses
BM25 without embeddings and extractive synthesis/chat. Enabled providers are
selected by priority and capability, so a reliable OpenAI-compatible
endpoint can replace Ollama without changing Intake or the dashboard.

## OpenAI-compatible services

The bridge maps `/embeddings` and `/chat/completions` to Processor API
embedding/synthesis and the shared chat interface. Configure its `/v1` base
URL and explicit model names. The adapter uses:

- `GET /models` for discovery
- `POST /embeddings` for semantic embeddings
- `POST /chat/completions` for synthesis and chat

After model discovery, OSII sends one short test input to the selected
embedding model and reports the returned dimensions. This distinguishes “the
name appears in `/models`” from “this endpoint can actually embed with that
model,” which is the readiness condition Intake uses. For compatible servers
that reject OpenAI's optional `encoding_format` field, the bridge retries using
only the required `model` and `input` fields.

Enter the endpoint, model, and credential in Intake & Setup. `models.toml` stores only
the environment-variable name; a locally saved value lives in `secrets.env`.
`OPENAI_API_KEY` is the conventional default name. Process environment values
take precedence over the file.

Extraction remains local through the Python extractor, Tesseract,
or a custom Processor API extractor. `make dev` automatically selects the
bundled OpenAI-compatible embedding/synthesis/chat adapters when
`OPENAI_BASE_URL` is configured, and keeps Ollama, BM25, and extractive
fallbacks. A test-only OpenAI-compatible emulator lives in
`osii-core/services/model-provider-bridge/tests/fake_openai_server.py`.

Intake advertises the independent `local.native-text` and
`local.extractive-preview` services when they are running. Legacy sanity-check
synthesizers such as `firstN` remain importable for compatibility tests, but
are never advertised or appended to normal fallback chains. Model-provider
choices include the configured model in their label (for example, `Ollama
Synthesizer · llama3.2:1b`).

**Services** groups processors by kind. Select an Extractor, Synthesizer,
Embedder or Enricher to review its settings. Keyword search uses BM25. The
local hashing embedder remains available for compatibility.

The same groups expose schema-driven processor settings. Ollama and generic
OpenAI-compatible synthesizers publish their grounded synthesis prompt,
temperature, and output-token limit. Optional wiki enrichers publish their own
prompts and bounds through Processor API descriptors. Saved defaults apply to
Intake, file actions, and direct enrichment jobs; an explicit request
configuration overrides them.

## Model Gateway for processors

The bridge also exposes the ordinary OpenAI client surface at
`/v1/chat/completions`, `/v1/embeddings`, and `/v1/models`. Core supplies each
gateway-backed processor with a short-lived job token and the gateway URL. The
token is restricted to that tool, job, capability, connection alias, request
count, and expiration. Core revokes it as soon as the synchronous processor
operation returns; its short expiration remains the fallback if the gateway is
temporarily unreachable during revocation. The gateway translates an alias
such as `top` to the actual provider model and attaches the provider credential
itself.

This lets a processor use normal, directly testable code:

```python
response = client.chat.completions.create(
    model=model,
    messages=[{"role": "user", "content": "Create a grounded wiki."}],
)
```

The processor receives neither the upstream base URL nor its API key.

For typed output, pass `response_format=json_schema_format(MyOutput)` to
`chat.completions.create`, where `MyOutput` is a Pydantic model with required
fields and `extra="forbid"` on every object. Import the helper and
`parse_structured_response` from `osii.processor_sdk.structured_output`.
Validate the returned completion with
`parse_structured_response(response, MyOutput, model=model, batch_id=batch_id)`
before creating artifacts. The gateway forwards `json_schema` and
`json_object` to OpenAI-compatible endpoints. It translates them to a schema
or `"json"` in Ollama's `format` field. The selected model and endpoint need
to support the requested format. A provider rejection ends that attempt with
an actionable error.

The Concept and Entity wiki uses this path for both source batches and
combining drafts. Its run errors include the model, batch, and provider stop
reason when available. Ollama stop reasons and token counts are carried
through the gateway. Format errors omit the generated text and source excerpts.

## Secret handling

`models.toml` stores no secret values. In host development, OSII may write a
credential to `secrets.env`. The
backend and provider bridge reread that file, so no restart is required.
Process environment values take precedence and cannot be replaced from the UI.
Managed/container deployments disable file writes. OSII never writes
credentials into `.osii`, browser storage, logs, or API responses.

## Index identity

Embedding failover differs from chat failover: OSII never mixes vector spaces.
Each semantic index records provider ID, endpoint type, model, model digest
when available, dimensions, normalization, chunking settings, and creation
time in a provider/model-specific directory. A model or dimension change
requires a new index; BM25 remains available while it is built.

The bridge exposes live docs at <http://localhost:8095/docs>. Provider-specific
Processor mounts are `/ollama/embedder`, `/ollama/synthesizer`,
`/openai/embedder`, `/openai/synthesizer`, `/openai/embedder`, and
`/openai/synthesizer`.

## Connection setup and configuration ownership

Add a connection using its name, API base URL and optional key, then **Save and check**.
The dialog keeps endpoint, saved-key controls, **Save and check**, and model
selection together. A **Connection name** is suggested
from the endpoint hostname and chosen model. Configure lets you edit that name
without changing stable connection IDs, credential references, or bindings.
Adding an already-connected endpoint offers the existing connection; making a
separate connection requires an explicit choice. Existing duplicates are not deleted.
Save and check saves credentials and reads the endpoint's model catalog; it does not establish
that every listed model works. Choose a listed language or embedding model to save
and test that capability with one small inference request. OSII uses provider capability metadata to filter choices without maintaining
a model-name allowlist. Missing metadata does not add repetitive labels; test
the selected model to check that it works. Tests may
incur provider charges. Manual model entry is no longer offered.

Corporate installations should prepopulate `models.toml` with endpoint URLs,
model choices and capability defaults. Keep keys in private `secrets.env` via
Intake & Setup or a deployment secret source, referenced by name in TOML. Do not duplicate
saved endpoints in `.env`: environment model settings seed fresh profiles;
saved model configuration remains authoritative. `.env` controls startup paths,
certificate/proxy trust and deployment overrides.

Processor manifests declare discovery, service startup and built-in defaults.
`processors.toml` stores user overrides: routing, processor settings, model
bindings, lifecycle settings and Intake defaults. It is not a module inventory
that contributors must maintain. OSII reads and writes this file. Hand editing
is optional. Legacy `[tools]` table names remain compatible with existing APIs.

Idle dashboard status refreshes run every 30 seconds; active Intake jobs update
every 3 seconds. Completed logs stop polling. Hidden tabs use React Query's
foreground-only polling and refresh on focus. Worker recovery heartbeats remain
unchanged. Routine successful status GETs are quiet in terminal access logs;
failed requests, warnings, exceptions and lifecycle messages remain visible.

The beta Intake UI always starts with **All processes**: extraction, synthesis, embeddings
and enrichment. Choose a named flow in Intake; configure and sample-test its
reader/fallback order and methods in Advanced intake. Legacy API presets remain compatible.
The endpoint help button explains model selection and installing/starting Ollama.


Ollama model choices are unrestricted. The **? Endpoints and models** help explains
what Ollama is, links to [installation](https://ollama.com/download), the
[model library](https://ollama.com/library), and the
[getting-started guide](https://docs.ollama.com/quickstart). Install and start Ollama,
follow a model’s download instructions (such as `ollama pull model-name`), then
**Save and check** to refresh installed models and test your selection in OSII.


### Finding connections and test results

Connection names identify the endpoint service, independently of its models.
Suggestions use a word from the URL hostname (with generic API/WWW prefixes
removed), never a corporate service-name list or a selected model name. Existing
custom names and stable IDs are preserved. Writing and embedding models each
have a single row containing selection, **Test**, and inline verification/error
feedback. Credentials remain masked and replaceable.

**Intake & Setup → Advanced** offers separate panels for connections and
processing flows. Tune individual processors in **Services**. Each
flow has **Test sample** and **View results** or **View errors** beside its status.
Testing opens a focused results dialog; saved reports remain accessible after
refresh. The dialog shows numbered stages, readable processor errors and service
addresses, with full tracebacks/runtime details behind **Technical details** and
**Copy report**. A recovered reader failure is labeled **Ready · fallback used**;
a genuinely failed flow is **Needs attention**. Changing the flow or relevant
configuration invalidates its test result rather than showing stale success.

Models sharing the same protocol, normalized endpoint URL, and credential
reference are presented under one connection card. Legacy model aliases (for
example, `base` and `minilm`) remain distinct internally: editing/testing a model
uses its own alias, so defaults, processor bindings, and saved indexes keep their
identities. Different credential references are never grouped. Renaming or
editing the shared endpoint updates its grouped configuration entries; the
confirmation for removing a connection identifies the group being removed.

Earlier automatic hostname-plus-model labels display as endpoint names when they
match the currently configured model; unrelated custom names stay intact. New
connections receive their own generated credential reference in private secret
storage, so setting a key does not replace another endpoint's key. This requires
no extra root `.env` entries. Explicit legacy credential references remain
compatible. **Test** sends a probe without rewriting model configuration.
