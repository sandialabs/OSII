"""See how OSII checks a model's metadata suggestions, without a server."""

import json
from unittest.mock import patch

from osii_model_provider_bridge.main import DocumentMetadataEnricher
from osii.processor_sdk import EnrichmentRequest

note = {"filename": "note.txt", "file_id": "note", "text": "Solar Test\nBy Ana Lee"}
request = EnrichmentRequest(
    request_id="demo",
    scope={"scope_type": "object", "scope_id": "note", "documents": [note]},
    model_context={"gateway_url": "https://example.invalid", "token": "demo", "bindings": {"chat": "demo"}},
)

# The model reply is simulated. The date quotation is deliberately missing from the note.
reply = {
    "title": {"value": "Solar Test", "evidence": "Solar Test"},
    "author": {"value": "Ana Lee", "evidence": "By Ana Lee"},
    "date": {"value": "2020", "evidence": "Published in 2020"},
}
print("Sample source:", note["text"])
print("Offline example: checking a simulated model reply.")
with patch("osii_model_provider_bridge.main.model_connection", return_value=None), patch("osii_model_provider_bridge.main.requests.post") as post:
    post.return_value.json.return_value = {"choices": [{"message": {"content": json.dumps(reply)}}]}
    result = DocumentMetadataEnricher().enrich(request)

for row in result.artifacts[0].standard_data.rows:
    print(row["field"], row["value"] or "unknown", row["evidence"] or row["qualifier"] or "")
