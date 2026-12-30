# Discoverable processor modules

A contributor adds one directory under `osii-processor-modules/`, with a
`processor-module.toml`, `pyproject.toml`, implementation, tests, and README.
There is no central Python module list to edit. Restart `make dev` (Windows:
`.\scripts\osii.ps1 dev`) to discover the module, prepare its independent
environment, register its processors, and make service controls available in
Services on OSII-local. OSII-server development requires an explicit
`OSII_START_PROCESSOR_MODULES=true`; it defaults to false. Hosted production
deployment and endpoint registration remain administrator-controlled. No manifest
changes authentication, database access, or the hosted lifecycle allowlist. Discovery reads manifests only; it does not import implementation code.

Toolbox refers to frontend tools. A collection data card **processor** is an
enricher that receives collection text and returns a standard artifact. A
Toolbox page for generating or viewing cards is a separate
[frontend extension](frontend-tools.md). No frontend code is required just to
register a processor or configure its settings in Services.

For an [analysis module](../reference/processor-api/analysis.md), keep
`kind = "enricher"` in the manifest. Set `operation="analysis"` on the SDK
descriptor. The Toolbox lists the method under **Analysis**.

For a working model-backed example, follow
[Semantic evidence](../reference/processor-api/semantic-evidence.md).
Its manifest requests chat and embedding access. Its descriptor supplies
the question field, options and batching limits. Its two standard tables
work with the existing viewer and Compare fields.

## A collection data card manifest

Place this file at `osii-processor-modules/collection-data-card/processor-module.toml`:

```toml
schema_version = 1
id = "collection-data-card"
extras = []

[[processors]]
id = "collection-data-card"
processor_id = "example.collection-data-card"
kind = "enricher"
display_name = "Collection data card"
description = "Creates a data card from a selected collection."
command = ["-m", "uvicorn", "data_card.main:app"]
port = 8110
model_requirements = { chat = "required" }
```

Use `osii.processor_sdk.Enricher` and `create_processor_app` to implement the
service. The Processor API descriptor must use the manifest's `processor_id`
as its `name`, and the same `kind`. Declare collection support in the descriptor's
`capabilities.scope_types`. Return standard artifacts through the API; Core
validates and persists results. See the [enricher contract](../reference/processor-api/enrichment.md).
The manifest registers and launches the service; its runtime descriptor remains
the contract for processing inputs and outputs.

If your processor owns resources such as a model subprocess, pass an async
context manager to `create_processor_app(processor, lifespan=lifespan)`. Release
resources in its `finally` block. See the EmbeddingGemma module for an example.

The example automatically defines these deployment overrides:

```dotenv
OSII_ENABLE_COLLECTION_DATA_CARD=false
OSII_COLLECTION_DATA_CARD_PORT=18110
```

Users put these overrides in the root `.env`; no change to Core, the launcher,
or the central `.env.example` is needed. Document the generated switches in the
module's README or configuration template. An absent enable switch uses the
manifest default, which is enabled for most modules.
A false switch omits dependency preparation, service registration, and startup;
saved overrides and processing history remain intact. When several processors
share a project, its environment remains if another processor still needs it.

`OSII_START_PROCESSOR_MODULES=false` defers enabled processors until they are
started from Services. It does not omit their registrations. The older
`OSII_START_TOOLBOX` spelling remains a fallback when the new switch is absent.

## Manifest version 1

Discovery reads only `*/processor-module.toml` directly below the modules folder,
in deterministic directory order. Nested files, hidden directories, environments,
and source files are not searched. A module directory cannot escape this folder
through a symlink. `OSII_PROCESSOR_MODULES_DIR` can explicitly select another
trusted module directory; relative paths resolve against the checkout.

Top-level fields:

| Field | Meaning |
| --- | --- |
| `schema_version` | Required integer `1` |
| `id` | Required unique module ID, lowercase words separated by hyphens |
| `extras` | Optional list of Python extras to install for the whole module |
| `processors` | One or more `[[processors]]` tables; each is a separate service |

Processor fields:

| Field | Meaning |
| --- | --- |
| `id` | Required unique service ID; derives `OSII_ENABLE_<ID>` and the default port variable |
| `processor_id` | Required Processor API descriptor name, such as `example.collection-data-card` |
| `registration_id` | Optional stable key for `processors.toml`; defaults to `id` |
| `kind` | Required `extractor`, `synthesizer`, `embedder`, or `enricher` |
| `display_name`, `description` | Required text used in Services and logs |
| `command` | Required Python argument array, e.g. `["run.py", "enricher"]`; never a shell command |
| `port` | Required default port, integer 1–65535 |
| `port_env` | Optional override name; defaults to `OSII_<ID>_PORT` |
| `enabled_by_default` | Defaults to `true`. Set `false` for processors that require explicit opt-in before dependency setup and launch. |
| `aliases` | Optional legacy processor IDs |
| `requires` | Optional executables to check for the prerequisite message in Services, e.g. `["tesseract"]` |
| `model_requirements` | Optional table mapping `chat` or `embedding` to `required` or `optional` |
| `model_access` | `gateway` or `none`; inferred from model requirements if omitted |
| `capabilities` | Optional offline metadata, including accepted `file_extensions` |
| `startup_schema` | Optional closed object schema keyed by environment variable names, with scalar types and defaults; Services saves lifecycle settings and the launcher passes them on service start |
| `credential_env` | Optional module-specific API key variable. Services writes to the private credential store and reads only whether a key is present. A module can use `osii.domain.env_credentials.resolve_env_value` to resolve it. |
| `config_schema` | Optional offline settings schema; the live descriptor supplies processing configuration when available |
| `health_path` | Adapter liveness path; defaults to `/health` |
| `readiness_path` | Operational readiness path; defaults to `health_path` |
| `readiness_config` | Saved processor-setting keys to pass as query parameters to the readiness endpoint; non-secret values only |

Hyphens become underscores and IDs are uppercased in environment variable names.
For example `collection-data-card` becomes `COLLECTION_DATA_CARD`.
`command` runs as `uv run … python <command> --host 127.0.0.1 --port <port>` in the
module directory. The entry point must accept those host and port arguments.
The launcher synchronizes each enabled project once with its declared extras;
manual starts also use those extras. Modules do not share Core's environment.

Manifests are trusted local deployment code, not a remote plugin marketplace.
Review contributed commands and dependencies before starting them. Do not store
credentials in manifests. Module-specific environment variables can be read by
the implementation; root `.env` values are forwarded to child processes, apart
from Core-only storage settings. They need no central Python registration. Use the model gateway for model-backed processors;
keep operational secrets in the deployment environment.

## Configuration and readiness

Manifest defaults supply registrations. Existing `processors.toml` overrides take
precedence while preserving module metadata, and explicit environment opt-outs
suppress the module even if it has saved settings. Controls in Services still
save model bindings and processor configuration. Describe processing options in
the descriptor's `config_schema`: Services renders the fields, and Core sends saved
settings with requests. No new environment variable is needed for each processing option.
Declare offline request fields and defaults in the manifest's `config_schema` as
well, so Services remains configurable while the service is stopped. Reuse
that same schema in the live descriptor to avoid two competing definitions.

Use `startup_schema` only for lifecycle options that must exist before a request,
not ordinary processing preferences. For example:

```toml
[processors.startup_schema]
type = "object"
additionalProperties = false
[processors.startup_schema.properties.EXAMPLE_CACHE_ENABLED]
type = "boolean"
title = "Enable runtime cache"
default = true
```

Services renders these fields automatically under the processor's **Startup settings**,
including before the service starts. It saves typed choices under
`[processor_startup.<service-id>]` in `processors.toml`. The launcher rereads them
on each service start. Explicit deployment environment values win over saved
choices, then manifest defaults. Defaults must be non-secret scalar values;
Core storage/configuration and Python environment controls cannot be declared
as module startup fields. Keep independent module startup consistent by reading
its own manifest; include that manifest in built wheels.
Credentials belong in private credential storage or the model gateway, never
this non-secret schema. No central launcher, API field list, or root `.env.example`
change is needed.

If a service is stopped or unavailable, Services retains a gray entry with its
manifest-provided name and configuration schema. Available services use their
live descriptors. Services reports a clear error if a descriptor name or kind does
not match the effective module registration. The help button in Services identifies the implementation
directory, module manifest, and active overrides file.

Adapter liveness and upstream readiness can differ. A module can declare
`readiness_path = "/upstream-health"` and
`readiness_config = ["upstream_endpoint"]`; saved addresses are passed to that
check. The default upstream address remains owned by the module.

Unknown fields, unsupported schema versions, invalid values, duplicate module,
service, registration, or processor identities, and conflicting effective ports
produce errors naming the manifest. Existing IDs, aliases, enable switches, port
variables, and model bindings are preserved for the migrated modules.

## Validate a new module

1. Run its tests in its isolated environment, using the extras declared in the manifest.
2. Inspect the service plan with
   `uv run --no-project --python 3.12 python scripts/dev_stack.py --dry-run`
   (Windows: `.\scripts\osii.ps1 dev -DryRun`). This does not install or start modules.
3. Start the normal development stack and check Services for the processor, settings,
   prerequisites, and service controls. Starting a service does not process documents.
4. Process one selected document or collection and inspect the returned artifact
   and provenance. Core alone owns canonical commits.

The repository's discovery tests add a temporary collection data card module and
exercise discovery, startup planning, overrides, opt-outs, Services registration,
and service controls without editing any central lists.

## Declare offline CI tests

Each project declares its contract tests in `pyproject.toml`:

```toml
[project.optional-dependencies]
dev = ["pytest>=9.0.3,<10", "httpx>=0.27,<1"]

[tool.osii.ci]
paths = ["tests"]
extras = ["dev"]
args = []
```

`python scripts/check_extensions.py` validates manifests, naming, and test
coverage declarations without installing modules. Add `--test` to run every
module's declared tests in its isolated environment. CI uses the same command on
both branches. New modules need no workflow list entry. The runner includes the
manifest's runtime extras plus the declared test extras. Test paths must stay
inside the module; tests must use fixtures/mocks rather than live model endpoints
or corpus data. Mock runtime downloads and subprocess startup in offline tests.

## Hosted deployment

Both branches ship the same module catalog and discovery contract. Server
`make dev` only starts modules after explicit opt-in, preserves independent
module environments, and does not pass Core's PostgreSQL credentials to them.
Choose distinct port overrides when local and server stacks run together.
Hosted deployment must separately install/run reviewed modules and register their
reachable endpoints in the administrator's Setup page. Saved database endpoint
choices remain authoritative; copying a manifest never bypasses them or adds
host lifecycle permissions.
