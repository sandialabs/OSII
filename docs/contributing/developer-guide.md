# Contributor guide

## Start here

Read:

1. the [architecture](../concepts/architecture.md);
2. the [OSII store structure](../reference/osii-store.md);
3. the [single-file walkthrough](../tutorials/single-file.md);
4. the [Processor API](../reference/processor-api/index.md) when changing an
   extension boundary.

The main repository boundaries are:

- `osii-core/osii`: core domain logic, persistence, REST API, worker, and grounded RAG under `osii/rag`;
- `osii-core/osii/processor_sdk`: public processor contracts and service helpers, included in `osii`;
- `osii-core/processor-sdk`: copyable processor examples and contract tests;
- `osii-core/services`: guaranteed local, independently addressable processor hosts;
- `osii-dashboard/dashboard`: React and TypeScript user interface;
- `osii-processor-modules`: optional processors with independent dependencies and images.

## Design invariants

- The OSII core owns canonical persistence.
- External processors are replaceable compute services and never receive a
  writable `.osii` mount.
- Preserve the [four processor kinds and five operations](../concepts/architecture.md#processing).
  Group services by kind, track operations in Queue and label actions from the
  tool catalog. For example, a wiki enricher performs synthesis and appears
  under **Create wiki**.
- Dashboard, REST, chat, and MCP interfaces consume the same logical scopes and
  artifacts.
- Derived results retain defensible provenance to source text or structure.
- Public processor compatibility is versioned through Processor API v1.

## Common contribution paths

For intake and worker changes, see [intake queue reliability](queue-reliability.md).

### Core extraction

Read the [extraction architecture](../concepts/extraction.md), then inspect
`osii-core/osii/extraction/`. Preserve canonical text and manifest
semantics, and keep synthesis and embeddings downstream.

### Core synthesis

Read the [synthesis architecture](../concepts/synthesis.md), then inspect
`osii-core/osii/synthesis/`. Synthesizers consume extracted OSII data and
must not reparse source files.

### External processors

Follow [Extend OSII](../extending/index.md). Prefer a small external service
over adding new subject-specific dependencies to the core.

### Dashboard

Frontend code lives under `osii-dashboard/dashboard/src`. Keep API access in
typed client modules, server state in TanStack Query, and user interaction
state in the relevant React component. Standard artifacts should use the
shared renderer rather than processor-specific pages.

## Validate changes

From the repository root:

OSII supports Python 3.11 through 3.13. The checked-in `.python-version`, host
startup script and examples use Python 3.12 so local and deployed
behavior do not drift. Python 3.14 is not yet supported by the pinned
FastAPI/Pydantic dependency set.

```bash
make test
```

To check that OSII can be installed without the monorepo, build its source
distribution and wheel and install into a temporary, clean environment:

```bash
uv run --no-project --python 3.12 --with build python scripts/check_python_distribution.py
```

Run this explicitly when checking standalone package installation. Both
`osii.processor_sdk` and the compatibility imports `osii_processor_sdk` ship in
one distribution. Processor services depend on `osii` and install Core's normal
dependencies; package installation does not launch any services.

For documentation:

```bash
python -m pip install -r docs/requirements.txt
python scripts/check_docs_links.py
mkdocs build --strict
```

Do not commit runtime stores, source documents, generated sites, caches,
credentials, or model weights.

## CI and extension checks

Use the full branch CI commands in `.github/workflows/ci.yml`; do not exclude
known failures to claim a passing suite. The first local Core job intentionally
runs without PostgreSQL drivers. PostgreSQL fixtures must check their explicit
test database URL before importing optional dependencies. CI then exercises real
PostgreSQL contracts in an isolated database. Never point those tests at an app
or corpus database.

`python scripts/check_extensions.py` prevents obsolete backend directory names,
missing manifests, and missing offline test declarations. `--test` runs each
module's declared contract tests independently. Toolbox is frontend UI;
processor modules are backend implementations. Historical `toolbox.*` Processor
API IDs remain compatible and are not directory references.

### Browser workflow tests

Use unit tests for UI logic and API tests for storage contracts. Use browser
tests for user-visible workflows that cross those boundaries. The local tests
run Chromium against the built dashboard and Core API with temporary sidecar
libraries. The PDF test checks saved text during a disconnect and PDF rendering
after Retry. Intake tests exercise model-free reading, optional model checks,
switching roots and processing two subfolders with same-named files and a
damaged PDF. They open saved files through Browse and verify saved text after
a source disconnect. CI uploads a Playwright
trace with browser state and network requests on failure.

From the repository root:

```bash
npm --prefix osii-dashboard/dashboard ci
npm --prefix osii-dashboard/dashboard run build
uv run --frozen --python 3.12 --package osii --extra dev --with playwright==1.65.2 python -m playwright install chromium
uv run --frozen --python 3.12 --package osii --extra dev --with playwright==1.65.2 --with docx2txt==0.9 python -m pytest osii-dashboard/dashboard/tests/test_local_browser.py -q
```

For new browser coverage, prioritize OCR geometry, editing a saved product,
and reopening the library. Use public or
synthetic fixtures and deterministic model responses in CI. Before releasing a
deployment, smoke-test its installed or hosted entry point and the storage it
uses. For local releases, include disconnecting and reconnecting a mounted share.

Optional downloads live on the `osii-demo-notebooks` and `osii-mcp` branches.
Their source trees contain only the respective tool.
