# Local native-text extractor

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Read the NIST PDF’s embedded properties and the opening words of each page.

Start here for **selectable text**. No OCR or model is involved. The service
reads one original at a time, not a folder. Core decides which files to send.

- **PDF:** PyMuPDF reads the existing text layer, returning a segment for each
  page containing text. A mixed PDF can have missing scanned pages even when
  other pages succeeded. Compare the page numbers before relying on the text.
- **Office:** DOCX text and PPTX/XLSX XML become searchable text, not a
  reconstruction of slide layout or spreadsheet cells. Use the
  [CSV tools](../../../osii-processor-modules/tabular-dataset-processors/README.md)
  when you need a sortable table.
- **Text and basic RTF:** non-PDF content is split into character blocks
  (4,000 by default). Changing the block size does not change PDF pagination.

PDF and Office files may also supply embedded title and author properties.
These can be out of date or belong to the template creator. They are separate
from [AI metadata suggestions](../model-provider-bridge/README.md).

**Try it:** read `nist-cloud-computing.pdf` and search its saved text for
`on-demand self-service`. If the PDF has only pictures of words, switch to
[Tesseract](../local-tesseract/README.md). See [the reader](osii_local_extractor/main.py).

Processor API v1 service `local.native-text`. Run from the monorepo with
`make dev`, then open <http://localhost:8092/docs>. It accepts source
bytes at `POST /v1/extract` and returns grounded segments. Text-layer PDFs,
DOCX, PPTX, XLSX, RTF, and common text/data formats are supported; scanned PDFs
return a clear warning that an OCR processor is required.
