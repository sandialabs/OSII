# Extraction architecture

## Purpose

Extraction captures what a source contains and where it appears. For example,
an extractor reading page 2 of a report can return the words “carry spare
batteries” with a page reference. Core validates and saves that evidence.

<div class="osii-map" role="group" aria-label="One unchanged PDF can have more than one extraction version.">
  <div class="om-flow">
    <div class="om-node om-data"><strong>Report B</strong> Original PDF · page 2</div>
    <div class="om-arrow" aria-hidden="true"></div>
    <div class="om-node om-action"><strong>Text reader</strong> Read embedded text</div>
    <div class="om-arrow" aria-hidden="true"></div>
    <div class="om-node om-data"><strong>Version 1 · primary</strong> Text and source spans</div>
  </div>
  <div class="om-flow">
    <div class="om-node om-data"><strong>Same report B</strong> Same page image</div>
    <div class="om-arrow" aria-hidden="true"></div>
    <div class="om-node om-action"><strong>OCR</strong> Read visible characters</div>
    <div class="om-arrow" aria-hidden="true"></div>
    <div class="om-node om-data"><strong>Version 2 · alternate</strong> Text and source spans</div>
  </div>
</div>

This example keeps the first version primary. Compare the results before
[changing the primary extraction](../reference/extraction-versions.md).
Core keeps the earlier evidence so citations can still be checked.

---

## Design goals

- one extractor abstraction for all backends
- one logical extraction unit processed at a time
- minimal coupling to UI, orchestration, or runs
- incremental writes for observability and partial success
- canonical outputs that are easy for both humans and readers to inspect

---

## Package layout

```text
osii-core/osii/extraction/
  __init__.py
  base.py
  common.py
  dispatcher.py
  native_text_extractor.py
  banyan_extractor.py
  registry.py
  cli.py
```

---

## Core abstraction

An [extractor](../reference/processor-api/extraction.md) receives one
document, can use expert context and may call several tools internally.
It returns segments, source locations and optional artifacts. Core owns
validation and publication of the document bundle.

Examples:
- `NativeTextExtractor`
- `PdfDefaultExtractor`

Backend tools are implementation details:
- PyMuPDF
- Nemotron Parse
- future OCR/VLM services

Selecting a collection queues extraction for each document. Use a
[collection product](collections-and-enrichments.md) to combine results.

---

## Extraction contract

In a local sidecar library, Core stores extraction versions under the document
identity. The files at the object level mirror the primary version for
compatibility. See the [version layout](../reference/extraction-versions.md#store-layout)
for the full structure.

```text
objects/<file_id>/
  meta.toml
  text.txt
  manifest.jsonl
  extractions/
    <extraction-id>/
      text.txt
      manifest.jsonl
      provenance.toml
      artifacts/
```

Run/process metadata should be recorded at run scope rather than duplicated inside every object bundle.

### `meta.toml`
What the source file or logical source unit is:
- source path or source identity
- filename or unit label
- mime when applicable
- size
- mtime
- hash

### `manifest.jsonl`
One record per derived output:
- text records
- artifact records
- source provenance for each

### `text.txt`

The extracted text can come from embedded text or OCR. The manifest
links text segments to their source locations. Core derives
[retrieval chunks](retrieval-chunking.md) separately.

### `artifacts/`
Source artifacts include cropped images, figures and
[tables recovered from the original file](tabular-extraction.md).

---

## What extraction does not do

Extraction does **not** currently produce:
- synthesis outputs
- folder synthesis
- embeddings
- vector indexes
- keywords
- Q/A pairs

Those belong to downstream stages and should not be conflated with plain extraction.

---

## Incremental write model

For extractors that process multi-unit inputs such as PDFs:

1. initialize `meta.toml`
2. process one unit at a time, e.g. one page
3. write segment/artifact files as soon as they are produced
4. append corresponding records to `manifest.jsonl`
5. finalize extracted outputs for the logical unit

This supports:
- partial success
- crash observability
- large-document progress reporting
- simpler debugging

Run/process metadata should be tracked at run scope rather than object scope when possible.

---

## Current extractor implementations

### `native_text`
- reads text-layer PDFs, Office documents, and supported text formats
- uses Python parsers without an external service
- reports when scanned pages require an OCR extractor

### `pdf_default`
- PDF-specialized extractor
- renders each page to PNG
- sends each page image to Nemotron Parse
- reconstructs page text from returned boxes
- crops boxes labeled `Picture` into `artifacts/`
- writes one page segment per page

---

## Expert context

Extractors MAY accept optional free-text expert guidance.

When an extractor includes a prompt-driven step, this guidance SHOULD be incorporated into the prompt so that extraction is better informed by domain context.

Examples:
- "These images are electrical schematics."
- "These plots are calibration curves, not performance results."

Requirements:
- expert context is optional
- lack of expert context MUST NOT block extraction
- if expert context influences prompt-driven extraction, run metadata should record that it was used
