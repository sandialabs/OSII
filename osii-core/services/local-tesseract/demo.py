"""Read just the first page of a scan. Requires Tesseract on PATH."""

from base64 import b64encode
from pathlib import Path
from shutil import which

import pymupdf

from app.main import LocalTesseractPageExtractor
from osii.processor_sdk import ExtractionRequest

if not which("tesseract"):
    raise SystemExit("Install Tesseract with English data and put tesseract on PATH.")

pdf = Path(__file__).resolve().parents[3] / "scripts/demo-data/purcell.pdf"
with pymupdf.open(pdf) as source, pymupdf.open() as sample:
    sample.insert_pdf(source, from_page=0, to_page=0)
    page_bytes = sample.tobytes()

request = ExtractionRequest(
    request_id="demo",
    document={"filename": pdf.name, "content_base64": b64encode(page_bytes).decode()},
)
result = LocalTesseractPageExtractor().extract(request)

for page in result.segments:
    print(page.text[:300])
    print("First five words and their boxes (left, top, right, bottom):")
    for word in page.source_origin["regions"][:5]:
        print(word["text"], [round(n, 3) for n in word["bbox"]])
for warning in result.warnings:
    print(warning)
