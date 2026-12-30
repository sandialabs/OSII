"""Compare shared wording without a model or search index."""

from osii.processor_sdk import EmbeddingRequest
from osii_local_embedder.main import LocalHashingEmbedder

phrases = ["solar panel", "solar panel test", "photovoltaic module"]
request = EmbeddingRequest(
    request_id="demo",
    inputs=[{"id": phrase, "text": phrase} for phrase in phrases],
)
result = LocalHashingEmbedder().embed(request)

# The vectors have unit length, so their dot product is cosine similarity.
query = result.vectors[0].vector
print("Similarity to:", phrases[0])
for item in result.vectors:
    score = sum(a * b for a, b in zip(query, item.vector))
    print(f"{score:.2f}  {item.id}")
