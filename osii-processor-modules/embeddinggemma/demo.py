"""See the different prompts for a question and a document."""

import sys
from unittest.mock import Mock

from osii.processor_sdk import EmbeddingRequest
from osii_embeddinggemma import DIMENSIONS
from osii_embeddinggemma.main import EmbeddingGemma, LlamaRuntime

request = EmbeddingRequest(request_id="demo", inputs=[
    {"id": "question", "text": "What turns sunlight into power?", "metadata": {"purpose": "query"}},
    {"id": "note", "text": "Solar panels generate electricity.", "metadata": {"title": "Energy"}},
])

if "--live" in sys.argv:
    runtime = LlamaRuntime()  # Uses your local llama-server and GGUF files.
else:
    print("Offline preview: sample vectors, not a similarity measurement.")
    runtime = Mock(digest="demo")
    runtime.embed.return_value = [[1.0] + [0.0] * (DIMENSIONS - 1)] * 2

try:
    result = EmbeddingGemma(runtime).embed(request)
    if "--live" not in sys.argv:
        for prompt in runtime.embed.call_args.args[0]:
            print(prompt)
    for item in result.vectors:
        print(item.id, item.dimensions, "dimensions, first values:", item.vector[:4])
finally:
    runtime.close()
