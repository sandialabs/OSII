# Extractor routing

## Purpose

Extractor routing determines which extractor processes each source file during an ingest run.

The default route uses `local.native-text` for text-layer PDFs, Office files,
and supported text formats. Scanned PDFs and images need an OCR flow. Unsupported
formats may only have metadata. Choose a compatible reader in Advanced intake.

Routing is configured externally so extractor selection is not hardcoded in the run pipeline.

---

## Named flows in Advanced intake

Choose **New flow** in **Intake & Setup → Advanced**.
Name the flow, enter the file extension and select a compatible Extractor.
Use **Services → Register a processor service** if the format needs a new
reader. Add backup readers and optional steps as needed. A new flow starts
with reading alone. **Save flow** writes `[processing_flows.<id>]` in
`processors.toml`. **Test sample** exercises bundled samples when available.
Select the saved name in Advanced intake. Each job keeps its route snapshot.
The first matching extension wins and backups run left to right.

The top-level `[routes.extractor]` format below remains compatible for existing
API callers. If customized, it appears as **Saved extraction routing** among
named flows.

## Config file

Location:

```text
<OSII application data>/profiles/<profile-id>/deployment/processors.toml
```

---

## Current schema

The file contains ordered routes:

Save only custom overrides. To send PDFs through full-page OCR first, use:

```toml
[[routes.extractor]]
name = "pdf-ocr"
extractor = "local.tesseract-page-ocr"
fallbacks = ["local.native-text"]
extensions = [".pdf"]

[[routes.extractor]]
name = "other-native"
extractor = "local.native-text"
fallbacks = []
extensions = ["*"]
```

---

## Rule semantics

Routing is evaluated in order from top to bottom.

For a given file:
1. inspect the file suffix in lowercase
2. test each route in order
3. the first matching route wins
4. OSII tries that route's `extractor`
5. if extraction fails, OSII tries each name in `fallbacks` from left to right
6. if no route matches, fallback behavior should be explicit in configuration

Edit reusable rules in **Intake & Setup → Advanced → Browse flows**. For a single batch, choose a one-time reader in **Queue → Build runs**.

In future grouped-input workflows, routing may evolve to select an extractor for a logical multi-file unit rather than an individual file.

---

## Matching rules

### Exact extension match
If a route contains:
```toml
extensions = [".pdf", ".docx"]
```
then files with those suffixes match.

### Catch-all match
If a route contains:
```toml
extensions = ["*"]
```
it matches all remaining files.

---

## Ordering guidance

Order matters.

Recommended pattern:
1. specific special-case extractors first
2. a single catch-all route last

Example:

```toml
[[routes.extractor]]
name = "dense-pdf"
extractor = "local.tesseract-page-ocr"
fallbacks = ["local.native-text"]
extensions = [".pdf"]

[[routes.extractor]]
name = "other-native"
extractor = "local.native-text"
fallbacks = []
extensions = ["*"]
```

---

## Supported extractor names

Common extractor identifiers:
- `local.native-text`
- `local.tesseract-page-ocr`
- `toolbox.tesseract-opencv` when installed from the `osii-processor-modules` branch

These names should match the dispatcher implementation in:

```text
osii-core/osii/extraction/dispatcher.py
```

---

## Current implementation behavior

### `native_text`
- runs inside the OSII Python process with no service or container
- extracts text-layer PDFs with PyMuPDF
- handles DOCX, PPTX, XLSX, and common text formats
- is the default route for `make dev`, but not for deployment containers
- does not provide OCR for scanned PDFs

### `pdf_default`
- intended for PDFs
- renders pages to images
- sends page images to Nemotron Parse
- writes one page segment per page
- writes `Picture` boxes to `artifacts/`

---

## Validation rules

The validator should check:
- `routes` is a list
- each route has `name`
- each route has `extractor`
- `fallbacks`, when present, is an ordered list without the primary extractor
  or duplicates
- each route has a non-empty `extensions` list
- only one catch-all route is allowed
- catch-all should be last
- extensions should begin with `.` or be `*`
- duplicate route names are not allowed
- routes after a catch-all are unreachable

---

## Design intent

Extractor routing is externalized because:
- extractor inventory will grow
- different deployments may want different defaults
- future UI editing of routes should not require code changes
- routing policy should remain independent from extractor implementation

---

## Flow controls and tool configuration

In **Advanced → Browse flows**, open a flow to edit the ordered file-type
rules. Primary and fallback readers must accept every extension in a rule.
A reader with a limited extension list cannot be used for `*`. Processor API
descriptors supply `capabilities.file_extensions`. Dispatch checks these
before sending files. Register additional extractors in **Services**.

Start with `osii-core/osii/extraction/` and `osii-processor-modules/`,
then read [the extraction API](processor-api/extraction.md) to build a service
that accepts bounded inputs and returns text with source locations.

Model-backed tools such as Wiki have their **Writing model endpoint** selector
in their own service row. Automatic uses the configured library default or an
enabled compatible connection; the resolved alias is displayed. Explicit choices
remain explicit. Endpoint health is shown by Model Connections; an automatic
choice cannot guarantee a remote service will remain reachable during a run.

## Archived Tika integration

The former Tika adapter, managed Java runtime, and their tests are preserved on
`archive/tika-2026-11-19`. They are absent from `main` discovery, startup, and
Services. The archived runtime ran Java directly; it did not require Podman.

Previously saved `tika` / `tika_catchall` routes are adapted in memory to their
remaining fallback chain, or `local.native-text` when none remains. Named flows
use the same adaptation. The saved configuration and historical extraction
bundles are preserved; changed effective routes invalidate prior sample tests.
Retest the flow in Advanced intake. Files outside native text support need a compatible
processor, and scans need an OCR flow.

Existing queued jobs retain their original route snapshots and run history.
A paused job requiring the archived reader must be cancelled and queued again
with an available flow; original results and completed work remain stored.
