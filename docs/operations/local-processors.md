# Guaranteed local processors

The local source-development launcher starts five independent Processor API v1 services. Four need no container,
internet connection, corporate gateway, or downloaded model. The fifth is
ordinary page-by-page Tesseract OCR and requires the native `tesseract`
executable on a bare-metal host.

| Capability | Stable name | Port | Baseline behavior |
|---|---|---:|---|
| Extractor | `local.native-text` | 8092 | Text PDFs, DOCX, PPTX, XLSX, RTF, and common text/data files |
| OCR extractor | `local.tesseract-page-ocr` | 8080 | One full-page Tesseract pass with word boxes and automatic reading order |
| Synthesizer | `local.extractive-preview` | 8093 | Model-free cited Markdown assembled from extracted excerpts; not OCR and does not generate new claims |
| Embedder | `local.hashing` | 8085 | Deterministic normalized 384D token/bigram hashing for shared-wording similarity; lexical, not semantic |
| Enricher | `local.stats-keywords` | 8094 | Standard table artifact with counts and keywords |

Each exposes `/health`, `/v1/descriptor`, its `/v1/...` operation, `/docs`,
`/redoc`, and `/openapi.json`. Source development starts these services
through `make dev`; hosted deployment configures its processors separately.

**Simple intake** and **Intermediate** keep the embedded text on each readable
PDF page. Tesseract reads pages without text and scans with just a running
header or footer. Images and entirely scanned PDFs go straight to full-page
OCR after the type or text check. **Basic** and an explicit native-only
choice still read embedded text alone.

Check **Data Viewer** for the number of pages OCR supplied. A separate OCR
version is labeled as an alternate. If the service fails on a mixed PDF,
Queue marks extraction partial and keeps the native text. Fix the service
and retry extraction. To update previously indexed PDFs, rerun extraction
with the default route and embed just the changed files.
See [page selection and provenance](../reference/processor-api/extraction.md#mixed-pdf-pages).

Under **Processors → Tesseract OCR — full page → Reading order**, choose
**auto** (default) for English prose columns and ruled tables, or **native**
to keep Tesseract’s sequence. Save the setting before queuing new work.
Automatic ordering requires English and page segmentation mode 3. Uncertain
layouts retain native order. Existing extractions stay available. To compare,
save a new extraction alongside the previous version.

If OCR reports a missing TSV header, verify that your installation includes
`configs/tsv`. If you set `TESSDATA_PREFIX`, point it at the full data
directory including the configs folder. Language weights alone can produce
plain text without coordinates.

The optional `tesseract-native` module on the `osii-processor-modules` branch
registers plain Tesseract separately as `local.tesseract-native`. See the
[extraction contract](../reference/processor-api/extraction.md#ocr-confidence-and-geometry)
for word positions and fallback reasons.

BM25 is OSII's zero-model search baseline. Hashing adds approximate lexical
similarity and verifies the vector-index pipeline, but it is not a semantic
language model. Every index records provider, model, dimension, and
normalization metadata. Switching vector spaces requires rebuilding.

The optional OpenCV/Tesseract region extractor is available as `osii-tesseract`
on the `osii-processor-modules` branch. Follow its README to install and
register it. Tabular processors ship in the main checkout’s
`osii-processor-modules/` directory.

## Minimal API examples

Every request includes a caller-generated `request_id`; every response echoes
it and includes the processor descriptor and provenance-bearing outputs.

```python
import base64, requests

result = requests.post("http://127.0.0.1:8092/v1/extract", json={
    "request_id": "demo-1",
    "document": {
        "file_id": "optional-core-id",
        "filename": "notes.txt",
        "media_type": "text/plain",
        "content_base64": base64.b64encode(b"Grounded source text").decode(),
    },
}).json()
print(result["segments"])
```

Synthesis and enrichment receive text explicitly in a standard scope:

```python
scope = {
    "scope_type": "object",
    "scope_id": "file-1",
    "documents": [{"file_id": "file-1", "filename": "notes.txt", "text": "Grounded source text"}],
}
preview = requests.post("http://127.0.0.1:8093/v1/synthesize", json={"request_id": "demo-2", "scope": scope}).json()
table = requests.post("http://127.0.0.1:8094/v1/enrich", json={"request_id": "demo-3", "scope": scope}).json()
```

Embedding preserves input IDs and order:

```python
vectors = requests.post("http://127.0.0.1:8085/v1/embed", json={
    "request_id": "demo-4",
    "inputs": [{"id": "chunk-1", "text": "Grounded source text"}],
}).json()
assert vectors["model"] == "osii-local-hashing-v1"
assert vectors["vectors"][0]["dimensions"] == 384
```

For the complete schemas and interactive requests, use each service's `/docs`
page or the versioned [Processor API reference](../reference/processor-api/index.md).


Tesseract services additionally expose `/ready`. It returns HTTP 503 when the
native executable is missing; `/health` alone only confirms the HTTP process
is alive. Install the native executable and required language data before
queuing OCR. The shared PDF viewer accepts both page `regions` and a segment's
normalized `source_origin.bbox` for overlays.
