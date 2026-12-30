"""Ask about a measurement and check the answer against the original words."""

import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

from openai import OpenAI
from osii.processor_sdk import EnrichmentRequest
from semantic_evidence.processor import enrich

if "--live" in sys.argv:
    client = OpenAI(base_url=os.environ["OPENAI_BASE_URL"], api_key=os.environ["OPENAI_API_KEY"])
    model = os.environ["OPENAI_MODEL"]
    embedding = os.environ["OPENAI_EMBEDDING_MODEL"]
else:
    print("Offline example: sample vectors and a sample model reply.")
    model, embedding = "demo-chat", "demo-embedding"
    client = Mock()
    client.embeddings.create.return_value.data = [
        SimpleNamespace(index=0, embedding=[1, 0]),  # question
        SimpleNamespace(index=1, embedding=[4, 3]),  # passage
    ]
    fact = dict(passage=1, quote="42 watts", category="Power", finding="Output was 42 W.", basis="Stated")
    message = SimpleNamespace(content=json.dumps({"observations": [fact]}))
    client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason="stop")]
    )

# Change 42 to 43 here to see what happens to an unmatched quote.
note = {"file_id": "note", "filename": "test.txt", "text": "The solar panel produced 42 watts."}
request = EnrichmentRequest(
    request_id="demo",
    scope={"scope_type": "object", "scope_id": "note", "documents": [note]},
    config={"question": "How much power did the panel produce?"},
    model_context={
        "gateway_url": "https://example.invalid", "token": "demo",
        "bindings": {"embedding": embedding, "chat": model},
    },
)
result = enrich(request, client=client, model=model)
evidence, coverage = result.artifacts
print(evidence.standard_data.title)
for row in evidence.standard_data.rows:
    print(row["finding"], "Quoted words:", row["excerpt"])
print("Unmatched quotes:", coverage.standard_data.rows[0]["unmatched"])
