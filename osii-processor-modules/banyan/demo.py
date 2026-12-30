"""See how a page element becomes text with a bounding box."""

import sys
from base64 import b64encode
from pathlib import Path
from unittest.mock import Mock

import pymupdf
from banyan_extract.integrations.osii_extractor import BanyanOsiiExtractor
from osii.processor_sdk import ExtractionRequest

# Use just the cover of the bundled example.
pdf = Path(__file__).resolve().parents[2] / "scripts/demo-data/nist-cloud-computing.pdf"
with pymupdf.open(pdf) as source:
    image = source[0].get_pixmap().tobytes("png")

reader = BanyanOsiiExtractor()
if "--live" not in sys.argv:
    print("Offline example: using a sample Nemotron reply, not running OCR.")
    title = {
        "type": "Title", "text": "The NIST Definition of Cloud Computing",
        "bbox": {"xmin": 0.1, "ymin": 0.1, "xmax": 0.9, "ymax": 0.3},
    }
    nemotron = Mock()
    nemotron.process_document.return_value.bboxdata = [[title]]
    reader._processor = Mock(return_value=nemotron)

# With --live the configured Nemotron endpoint receives the cover image.
request = ExtractionRequest(
    request_id="demo",
    document={"filename": "cover.png", "content_base64": b64encode(image).decode()},
)
result = reader.extract(request)
for segment in result.segments[:3]:
    print(segment.text[:100], segment.source_origin["bbox"])
