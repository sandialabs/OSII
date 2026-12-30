"""Read the words already inside a PDF. No OCR or model needed."""

from base64 import b64encode
from pathlib import Path

from osii_local_extractor.main import LocalNativeTextExtractor
from osii.processor_sdk import ExtractionRequest

# Change this line to try another document.
pdf = Path(__file__).resolve().parents[3] / "scripts/demo-data/nist-cloud-computing.pdf"

request = ExtractionRequest(
    request_id="demo",
    document={"filename": pdf.name, "content_base64": b64encode(pdf.read_bytes()).decode()},
)
result = LocalNativeTextExtractor().extract(request)

print("Embedded properties:", result.document_metadata.get("file_properties", {}))
for page in result.segments:
    print(page.id, " ".join(page.text.split())[:80])
for warning in result.warnings:
    print(warning)
