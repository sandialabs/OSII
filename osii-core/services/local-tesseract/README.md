# Full-page Tesseract OCR

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Read Purcell’s first page and see the first five word boxes. Install Tesseract
with English language data first.

Use this for **scans**: a person can see words, but a text reader finds
nothing. Supply a PDF, PNG, JPEG or TIFF. No chat model or API key is needed.

Default intake and the Intermediate flow request [only PDF pages missing body text](../../../docs/reference/processor-api/extraction.md#mixed-pdf-pages).
Choose Force OCR to read every page.

1. [The renderer](osii_local_tesseract/plain.py) uses PyMuPDF (the Python interface to MuPDF)
   to draw each page as a PNG.
   This is like taking a screenshot. It does not recognize words in this step.
2. OSII runs the separate Tesseract executable on the pixels. It returns
   words, rectangles and confidence scores, not a trustworthy table of cells.
3. OSII orders the words and returns a text segment per nonblank page, with
   normalized boxes and character offsets. A score is not a guarantee;
   check numbers and columns visually. Blank pages produce warnings.

**Try it:** in OCR Workbench choose a sample PDF and run **Tesseract OCR —
full page**. Compare the saved text with the page beside it. To see why OCR
matters, use the image-only [Purcell sample](../../../scripts/demo-data/README.md#ocr-sample).
The [native reader](../local-extractor/README.md) instead asks for text already
in the document. [PDFium](https://pdfium.googlesource.com/pdfium/+/refs/heads/main/README.md)
is an alternative to [MuPDF](https://pymupdf.readthedocs.io/en/latest/tutorial.html)
for rendering, not an alternative to Tesseract for recognizing words.

`local.tesseract-page-ocr` runs the native Tesseract program once per PDF or
image page. A native PDF reader can send an explicit list of pages in
`document.metadata.ocr_pages` to OCR just those pages, including scans that
have only a native header. Otherwise, with `preserve_pdf_text` enabled, it
keeps native text on pages that already have it and runs OCR on the rest.
Standalone selects its bundled executable through `OSII_TESSERACT_EXECUTABLE`.
On a source installation, put Tesseract on PATH with the requested language
data and `configs/tsv`. Run `make dev` or `.\scripts\osii.ps1 dev` from the
repository root. The baseline service uses port 8080.

On the processor page, choose **Reading order** and **Save settings**.
**auto** handles clear English columns and ruled tables with automatic
segmentation (mode 3).
**native** preserves the sequence returned by Tesseract. This affects future
extractions. Saved versions keep their original text, boxes and offsets.

## Extend the processor

- [plain.py](osii_local_tesseract/plain.py) defines `PlainTesseractExtractor(Extractor)`.
  It owns rendering, the 180-second page timeout, TSV parsing, word identity
  checks and page provenance. The optional catalog's `tesseract-native`
  module serves this template directly as `local.tesseract-native`.
- [main.py](osii_local_tesseract/main.py) shows the whole subclass. It copies the descriptor,
  adds one setting and supplies [reading_order.py](osii_local_tesseract/reading_order.py)
  as the `order_words` hook. The service exposes the standard Processor API.
- To try a different layout algorithm, override that hook and return an
  `Order` with one `(tsv_row, separator_before)` pair per word. Leave
  separator boxes out. The base class emits regions and text in one pass.
  A missing or repeated ID restores native order for the entire page.
- For a separate method, give the subclass a new descriptor ID and version.
  Follow the [module guide](../../../docs/extending/processor-modules.md)
  to register it on a separate port. Keep sidecar writes in Core.

See the [extraction contract](../../../docs/reference/processor-api/extraction.md#ocr-confidence-and-geometry)
for provenance and the [validation notes](READING_ORDER.md) for limitations.
The [contract tests](tests/test_contract.py) use synthetic TSV. Run them from
the repository root.

```sh
uv run --isolated --no-project --python 3.12 \
  --with-editable osii-core --with-editable osii-core/services/local-tesseract \
  --with 'httpx>=0.27,<1' --with pytest \
  python -m pytest osii-core/services/local-tesseract/tests -q
```
