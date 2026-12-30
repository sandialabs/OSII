# Extraction: original file to saved text

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Inspect the text and files the native reader creates in a temporary sidecar. It
disappears when the script exits.

The input is one original. The result is a version of its text with references
to the source. This is the stage that needs access to the original bytes.
Later text tools can use a saved version. A library scan alone is not extraction.

- **Selectable PDF or Office text:** [Native text](../../services/local-extractor/README.md)
  reads existing text and available title/author properties. The older
  [native_text](native_text_extractor.py) runs inside Core, not via HTTP.
- **Scan or image:** [Full-page Tesseract](../../services/local-tesseract/README.md)
  recognizes words from rendered pixels and supplies boxes for review.
- **Layout elements:** [Banyan](../../../osii-processor-modules/banyan/README.md)
  sends images to Nemotron. The older [pdf_default](banyan_extractor.py)
  also needs an endpoint and can crop picture regions. Despite its old name,
  do not choose it as an offline default.
- **CSV measurements:** use the [CSV table reader](../../../osii-processor-modules/tabular-dataset-processors/README.md)
  for typed rows and source lines. Plain text alone won't build that table.

**Try it:** compare page 6 of the NIST sample and page 1 of Purcell. Only
the former has embedded text on that page. Inspect OCR separately before
making it primary. [Demo setup](../../../scripts/demo-data/README.md).
