"""An excerpt copies the beginning, even when the conclusion comes last."""

from osii.processor_sdk import SynthesisRequest
from osii.processors.text import LocalExtractivePreviewSynthesizer

text = (
    "River Lab tested two solar panels in January. Both panels faced south. "
    "A meter recorded power every minute. The second panel produced more power."
)
request = SynthesisRequest(
    request_id="demo",
    scope={
        "scope_type": "object",
        "scope_id": "note",
        "documents": [{"file_id": "note", "filename": "test.txt", "text": text}],
    },
    config={"max_chars_per_document": 107},
)
result = LocalExtractivePreviewSynthesizer().synthesize(request)

print(result.markdown)
citation = result.citations[0]
print("Original words:", text[citation.char_start:citation.char_end])
