"""Independent relevance scoring. Never compare vectors from different requests or models."""

import math

from openai import APIError, APIStatusError

from .passages import Passage


def _unit(values):
    if not values or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
        raise ValueError("The embedding model returned invalid vector values.")
    norm = math.hypot(*values)
    if not norm or not math.isfinite(norm):
        raise ValueError("The embedding model returned an invalid vector length.")
    return [v / norm for v in values]


def similarities(client, model: str, question: str, passages: list[Passage]) -> list[float]:
    """Validate the whole response before trusting any passage-to-vector mapping."""
    if not passages:
        return []
    texts = [question, *(p.text for p in passages)]
    try:
        response = client.embeddings.create(model=model, input=texts, encoding_format="float")
    except APIStatusError as exc:
        raise ValueError(f"Evidence embedding request returned HTTP {exc.status_code}. "
                         "Check the embedding connection and input limits.") from None
    except APIError:
        raise ValueError("Evidence embedding request failed. Check the embedding connection.") from None

    vectors = {item.index: item.embedding for item in response.data}
    if len(response.data) != len(texts) or set(vectors) != set(range(len(texts))):
        raise ValueError("Expected one indexed embedding for the question and each passage.")
    query = _unit(vectors[0])
    scores = []
    for i in range(1, len(texts)):
        vector = _unit(vectors[i])
        if len(vector) != len(query):
            raise ValueError("The embedding model returned inconsistent dimensions.")
        score = math.fsum(a * b for a, b in zip(query, vector))
        scores.append(max(-1.0, min(1.0, score)))
    return scores
