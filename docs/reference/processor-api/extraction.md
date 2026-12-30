# Extractor API: read the source

An **extractor** turns one source document into text with enough location
information to trace it back to the original. PDF parsers, OCR services and
specialist instrument-file readers all fit here.

**Python:** `Extractor.extract(request: ExtractionRequest) -> ExtractionResponse`

**HTTP:** `POST /v1/extract`

## When should I use it?

Use an extractor when you are defining what the source contains: reading a
scan, recovering a table's original rows, or decoding a proprietary format.
Use a [synthesizer](synthesis.md) to explain existing text, or an
[enricher](enrichment.md) to add an interpretation alongside it.

This separation matters when you improve a method. Better OCR can produce a
new extraction version while the original remains unchanged. A generated
conclusion should not quietly become canonical source text.

## Endpoint

`POST /v1/extract`

Request and response `Content-Type: application/json`. Success: `200 OK`.
The Python method and the HTTP route use the same typed contract.
Unknown model fields are rejected; dictionaries such as `config` remain
method-specific. Omitted optional fields use the defaults below.

## Request format

### Example request

This is the exact request used by the Python example later on this page.

```json
{
  "api_version": "v1",
  "request_id": "read-1",
  "document": {
    "file_id": "file-1",
    "filename": "sensor.txt",
    "media_type": "text/plain",
    "content_base64": "VGhlIHNlbnNvciBwYXNzZWQu"
  }
}
```

| Field | Type | Required / default | Meaning |
| --- | --- | --- | --- |
| `api_version` | string | No; `"v1"` | Only v1 is accepted |
| `request_id` | string | Yes | Caller-generated operation ID; echo unchanged |
| `document` | DocumentInput | Yes | One source; never an implicit filesystem mount |
| `document.filename` | string | Yes | Source label, not a path to open |
| `document.content_base64` | string or null | No; `null` in schema | Inline bytes; this example and OCR require it |
| `document.media_type` | string | No; `"application/octet-stream"` | MIME type; supported formats are processor-specific |
| `document.file_id` | string or null | No; `null` | Core source identity, when known |
| `document.text` | string or null | No; `null` | Shared model allows text; raw extraction need not include it |
| `document.segments` | TextSegment[] | No; `[]` | Shared model allows existing segments; do not assume they are supplied |
| `document.metadata` | object | No; `{}` | Explicit source metadata |
| `expert_context` | string or null | No; `null` | Human guidance, not evidence |
| `config` | object | No; `{}` | Non-secret settings validated by the method |
| `model_context` | ModelContext or null | No; `null` | Short-lived gateway access, normally supplied by Core |

v1 sends source bytes inline. The schema does not validate base64, require a
payload, or impose a byte limit; the processor must validate what it can read.
An empty file and an absent payload are different cases.

## Response format

### Example response

This is the matching example result. Optional nulls and some default-valued
nested fields are omitted for readability; the SDK HTTP helper normally
serializes those defaults too. This is valid response JSON, not a schematic
with placeholders.

```json
{
  "api_version": "v1",
  "request_id": "read-1",
  "processor": {
    "name": "demo.utf8",
    "version": "1.0.0",
    "display_name": "UTF-8 text reader",
    "description": "Reads UTF-8 source bytes without modifying their text.",
    "kind": "extractor",
    "capabilities": {
      "media_types": [
        "text/plain"
      ],
      "file_extensions": [
        ".txt"
      ]
    }
  },
  "segments": [
    {
      "id": "document",
      "text": "The sensor passed.",
      "segment_type": "text",
      "source_origin": {
        "filename": "sensor.txt"
      }
    }
  ],
  "artifacts": [],
  "document_metadata": {},
  "warnings": []
}
```

| Field | Type | Required / default | Meaning |
| --- | --- | --- | --- |
| `api_version` | string | No; `"v1"` | Protocol version |
| `request_id` | string | Yes | Unchanged request ID |
| `processor` | ProcessorDescriptor | Yes | Method identity and version |
| `segments` | TextSegment[] | Yes; may be empty in schema | Ordered text; IDs unique within this response |
| `artifacts` | Artifact[] | No; `[]` | Source-derived images/tables/other payloads |
| `document_metadata` | object | No; `{}` | Document-level facts, such as page count |
| `warnings` | string[] | No; `[]` | Partial reading, blank pages, or other limitations |

### TextSegment

| Field | Type | Required / default | Meaning |
| --- | --- | --- | --- |
| `id` | string | Yes | Unique processor-local segment ID |
| `text` | string | Yes | Recovered text; empty string is schema-valid |
| `segment_type` | string | No; `"text"` | Descriptive, extensible label; not an enum |
| `source_origin` | object | No; `{}` | Defensible page/region/row location and method-specific details |
| `related_ids` | string[] | No; `[]` | Related segment identifiers; references are not schema-validated |

Return segments in your documented reading order. Core persists that order and
preserves `source_origin`, adding `processor_segment_id` to retain the local ID.
The SDK does not validate geometry, reading order, or confidence.

**Empty extraction:** HTTP 200 with `segments: []` is SDK-valid; explain why in
`warnings`. Core's current remote extractor treats it as a failed extraction,
even if artifacts are present. A partial result with segments and warnings can
be committed; callers must inspect warnings.

An extraction artifact carries exactly one payload (`data_base64`, `text`,
`json_data`, or `standard_data`). Its complete envelope is in the
[shared contract](index.md#artifact-envelope). Keep it source-derived.

## Errors and operational behavior

These are synchronous JSON endpoints, not multipart uploads or background
job submissions. `200` returns the result, not a saved Core object.
The SDK helper returns `422` for malformed/invalid requests or a method's
`ValueError`; unhandled failures normally return `500`.
See [error examples and transport limits](index.md#errors-and-transport-limits)
for exact shapes, timeouts, authentication, and retry limits.

## Compliance checklist

- [ ] Accept one explicit document; reject unsupported/missing source content.
- [ ] Echo the request ID and identify the extractor/version.
- [ ] Return unique segment IDs in documented reading order.
- [ ] Preserve source locations and distinguish coordinate units.
- [ ] Report unread pages, filtering, and empty/partial extraction.
- [ ] Return only source-derived artifacts; leave persistence to Core.

These are implementation obligations, not a claim that every rule is
automatically enforced by the SDK. The
[backend review](index.md#backend-review-what-is-enforced-today) separates
schema checks from remaining hardening decisions.

## A small working example

This example reads a UTF-8 text file from the bytes in the request. It needs
no model or running OSII stack. Copy blocks 1–4, in order, into
`my_processor.py` or a Python session.

### 1. Import the contract

```python
import base64

from osii.processor_sdk import (
    Capability, DocumentInput, Extractor,
    ExtractionRequest, ExtractionResponse,
    ProcessorDescriptor, ProcessorKind, TextSegment,
    create_processor_app,
)
```

### 2. Describe and implement your method

The descriptor tells people what this method can read. The method receives
the document itself; `filename` is a label, not permission to open a host path.

```python
DESCRIPTOR = ProcessorDescriptor(
    name="demo.utf8", version="1.0.0",
    display_name="UTF-8 text reader",
    description="Reads UTF-8 source bytes without modifying their text.",
    kind=ProcessorKind.EXTRACTOR,
    capabilities=Capability(media_types=["text/plain"], file_extensions=[".txt"]),
)
```

```python
class UTF8Extractor(Extractor):
    descriptor = DESCRIPTOR

    def extract(self, request: ExtractionRequest) -> ExtractionResponse:
        encoded = request.document.content_base64
        if encoded is None:
            raise ValueError("Supply the source bytes in document.content_base64.")
        text = base64.b64decode(encoded, validate=True).decode("utf-8")
        return ExtractionResponse(
            request_id=request.request_id,
            processor=self.descriptor,
            segments=[TextSegment(
                id="document", text=text, segment_type="text",
                source_origin={"filename": request.document.filename},
            )],
        )
```

### 3. Call it directly

Use the SDK to construct the request. Base64 is only the transport encoding;
you still write ordinary Python around your parser.

```python
request = ExtractionRequest(
    request_id="read-1",
    document=DocumentInput(
        file_id="file-1", filename="sensor.txt", media_type="text/plain",
        content_base64=base64.b64encode(b"The sensor passed.").decode("ascii"),
    ),
)
processor = UTF8Extractor()
result = processor.extract(request)
print(result.segments[0].text)
```

Output:

```text
The sensor passed.
```

### 4. Expose the same implementation over HTTP

```python
app = create_processor_app(processor)
```

With blocks 1–4 saved as `my_processor.py`, install the package from the
OSII checkout root in your active Python environment, then start the service
from the folder containing that file (same commands on Mac, Windows, Linux):

```sh
python -m pip install ./osii-core
python -m uvicorn my_processor:app --host 127.0.0.1 --port 8091
```

If you have already installed `osii`, skip the install command.
Open `http://127.0.0.1:8091/docs`, choose the operation's **Try it out**,
and paste the request JSON above. Stop with Ctrl+C.
[Shared setup](index.md#run-your-processor) also covers `uv` and registration.

The same request can be sent through the typed HTTP client:

```python
from osii.processor_sdk import ProcessorClient

client = ProcessorClient("http://127.0.0.1:8091")
remote_result = client.extract(request)
print(remote_result.segments[0].text)
```

Neither direct call saves into a library. Core owns validation, extraction
versioning and persistence when you run extraction through its workflows.

## OCR confidence and geometry

Both `local.tesseract-page-ocr` and the experimental
`toolbox.tesseract-opencv` provide confidence and geometry in extensible provenance,
rather than universal typed v1 fields. The OpenCV method returns one segment per accepted region. Here is an illustrative segment,
not the output of the UTF-8 example above:

```json
{
  "id": "page-2-region-1",
  "text": "Grounded OCR text",
  "segment_type": "ocr_region",
  "source_origin": {
    "page": 2,
    "bbox": [0.1, 0.2, 0.7, 0.3],
    "polygon": [[0.1, 0.2], [0.7, 0.2], [0.7, 0.3], [0.1, 0.3]],
    "confidence": 0.96,
    "coordinate_space": "normalized-page",
    "page_width": 1000,
    "page_height": 1400
  }
}
```

| Existing processor module field / setting | Interpretation |
| --- | --- |
| `source_origin.page` | One-based document page |
| `source_origin.bbox` | `[left, top, right, bottom]`, normalized by rendered page width/height |
| `source_origin.polygon` | Normalized region corner points; may be null; pipeline orders TL, TR, BR, BL |
| Coordinate frame | Origin at page top-left; x rightward, y downward; not pixel coordinates |
| `page_width`, `page_height` | Rendered raster dimensions in pixels, not PDF points |
| `source_origin.confidence` | Region score in 0–1, computed from recognized word scores |
| `config.confidence_threshold` | Default `0.5`; allowed 0–1; rejects regions below it |
| Ordering | Pages in order; detected regions sorted top-to-bottom then left-to-right before filtering |

The score is an arithmetic mean of usable Tesseract word confidences divided
by 100, clamped to 0–1. It is not a calibrated probability that the text is
correct, nor a score comparable across all engines. The OpenCV adapter reports region scores; the baseline method retains individual
word scores in nested regions. Nonempty text with no usable word
scores currently falls back to **1.0**; that is an implementation limitation,
not evidence of certainty. Missing/unknown should be represented explicitly
in any future quality convention.

The threshold filters output; it does not report rejected-region counts or
scores. If no segment survives, the adapter returns a warning. A lower
threshold can retain more uncertain text, but cannot recover regions the
detector missed. Top/left sorting is a heuristic, not guaranteed reading order
for multi-column, rotated, or right-to-left layouts.

The bundled `local.tesseract-page-ocr` emits one segment per nonblank page.
Set `config.reading_order` to `auto` (default) or `native`. Both modes use the
same single full-page pass. Automatic ordering supports English (`eng`)
with `page_segmentation_mode=3`. The document retains `ocr_mode=full_page`.

| Field in `source_origin` | Meaning |
| --- | --- |
| `reading_order_requested` | Requested mode |
| `reading_order` | Applied mode, either `native`, `columns` or `ruled_table` |
| `reading_order_fallback` | Optional reason, such as `no_clear_columns`, `ambiguous_grid`, `invalid_geometry`, `unsupported_script`, `unsupported_language_or_psm` or `word_id_mismatch` |
| `regions[].tsv_row` | Original row within the page, counting the header as line 1. Block, paragraph, line and word numbers are retained too. |
| `regions[].bbox_pixels` | Original left, top, right and bottom pixel edges. `bbox` uses normalized page coordinates when dimensions are available. |
| `regions[].char_start`, `char_end` | Start and exclusive end in the final page text, with `offset_space=segment-text`. |

Word records keep their own boxes and scores even when text repeats. Search
can highlight a literal word or phrase within the matched passage on the
original page. A semantic match alone supplies no exact word position.
Other extractors may omit this optional provenance.

The bundled example in `osii-core/services/local-tesseract/osii_local_tesseract/` extends
`Extractor` through `PlainTesseractExtractor` in `plain.py`. See `main.py`
for the subclass and `reading_order.py` for its ordering hook.

See the `osii-tesseract` module on the `osii-processor-modules` branch for its
implementation, tuning UI, and module-specific routes. Use `/v1/extract` for
portable Processor API calls.

## Guidance and limitations

`expert_context` can explain instrument names, units or an unusual document
layout. It is not citable source text. Core can save and reuse that guidance
with [expert context](../osii-store.md#expert-context); your processor receives
it explicitly. If a method requires it, reject missing guidance with an
actionable `ValueError`.

An extraction artifact must carry exactly one payload:
`data_base64`, `text`, `json_data` or `standard_data`. Keep its content
source-derived. Generated entity interpretations, summaries and wikis belong
to other kinds; see [canonical outputs](canonical-outputs.md).

## Troubleshooting

| What you see | What to check |
| --- | --- |
| HTTP 422 for source content | Confirm base64 bytes and the parser's expected encoding/file type |
| Duplicate segment-ID validation error | Assign IDs unique within one response, such as `page-2-region-3` |
| Correct text, weak grounding | Return the original page/region/row locations in `source_origin` |
| Direct result does not appear in OSII | Direct SDK calls do not commit it; register the service and run Core extraction |
| New parser quality needs testing | Compare a [new extraction version](../extraction-versions.md) against the original evidence |

Next: [synthesis](synthesis.md) for explaining the extracted text, or
[enrichment](enrichment.md) for adding a standard knowledge artifact.


## Optional source provenance and OCR regions

`TextSegment.source_origin` is an extensible object. A method may provide a page,
geometry, confidence, source character/byte spans, combinations of them, or none.
Consumers must not fabricate a location or interpret missing confidence as zero.
Core preserves these fields across remote transport, immutable extraction
versions, and primary promotion. The baseline Tesseract extractor now emits
word-level TSV regions; the OpenCV processor module method emits detected text regions.

For the shared source viewer, use one-based `page` and top-left-origin normalized
`bbox: [x1,y1,x2,y2]` with `coordinate_space: "normalized-page"`. Values lie in
0–1. A segment can have a box directly or nested `regions`, for example:

```json
{
  "page": 1,
  "coordinate_space": "normalized-page",
  "regions": [{
    "text": "Calibration",
    "bbox": [0.10, 0.20, 0.35, 0.24],
    "coordinate_space": "normalized-page",
    "confidence": 0.96,
    "char_start": 0,
    "char_end": 11,
    "offset_space": "segment-text"
  }]
}
```

The viewer also accepts explicit `coordinate_space: "page-pixels"` with positive
`page_width` and `page_height`; unlabelled pixel/PDF-point geometry is not guessed.
Confidence is optional, normalized to 0–1, method-specific, and uncalibrated.
Tesseract converts its 0–100 word scores and omits unavailable scores.

**Offsets name their representation.** Manifest `span.char_start/end` are
half-open Python character offsets in saved extracted `text.txt`. Nested
Tesseract region spans are half-open offsets in the containing page segment.
Neither denotes PDF file bytes or an original-file character stream. A parser
that actually knows source character/byte ranges can add separately named fields
and an explicit offset space in `source_origin`; a PDF/OCR method must not invent
such ranges. Corrections and Markdown rendering retain original provenance but
do not silently rebase geometry or assert that edited spans remain grounded.

All extracted text uses the common Mathpix Markdown viewer with a Plain text
fallback. This is presentation, not an OCR conversion or a modification of the
original extraction. See [extraction versions](../extraction-versions.md) for
additive extraction defaults and explicit promotion.


## Source compatibility and OCR

Declare accepted source extensions in `capabilities.file_extensions` (for
example, `[".pdf", ".png"]`). If extensions are absent, Core can use
`capabilities.media_types`, including subtype wildcards. MIME is inferred from
the source filename. Existing generic extractors may omit both declarations.

To appear in OCR Workbench, advertise `ocr_text` in
`capabilities.output_kinds` and declare supported extensions or MIME types.
Return the standard text segments and include source coordinates and confidence
where the engine provides them.


## Mixed PDF pages

In local intake, a route with `local.native-text` followed immediately by
`local.tesseract-page-ocr` supports page fallback. A fully textless document
continues through the ordinary whole-file fallback.

1. The native reader returns `document_metadata.page_count` and
   `document_metadata.ocr_pages`. It flags missing text, plus pages with
   at most 160 characters confined to the top and bottom 12% and a raster
   image covering at least a quarter of the page. A short body paragraph
   still counts as native text. This heuristic can miss scans with a caption
   in the body and cannot detect a poor existing OCR layer.
2. Core passes the original PDF and those one-based numbers in
   `document.metadata.ocr_pages` to Tesseract. The list must be nonempty,
   ordered, unique and in range. Omit it for full OCR. The response echoes
   the list and original page count. Only selected pages are rendered.
3. Core validates the response, then assembles one version in page order.
   A nonblank OCR result replaces the selected page, including any printed
   folio. A blank result leaves any native text intact. On an OCR service
   error Core saves native text and marks extraction partial for retry.

Read `config.pdf_ocr` in the version's `provenance.toml` for requested and
used pages. The manifest keeps original page numbers, reader and version,
and segment-relative OCR word boxes, confidence and character offsets.
Data Viewer exposes `page_ocr_count` in `text_versions` for each version and
`document_coverage` for the primary version. It counts pages supplied by
fallback, excluding standalone full-document OCR runs.
