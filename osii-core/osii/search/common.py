from pathlib import Path
from contextlib import nullcontext
import json

import faiss
from osii.indexing.faiss_io import read_index
import numpy as np
from osii.model_clients import create_embedding_client
from osii.processors.remote import ProcessorEmbeddingClient

from osii.indexing.common import (
    embeddings_index_path,
    embeddings_mapping_path,
    get_embedding_model,
    ensure_embeddings_dir,
)


def load_faiss_index(osii_root: Path, *, directory: Path | None = None):
    path = (
        directory / "segments.faiss" if directory else embeddings_index_path(osii_root)
    )
    if not path.exists():
        raise RuntimeError(f"FAISS index not found: {path}")
    _check_openai_embedding_options(osii_root, path.with_name("segments.meta.toml"))
    return read_index(path)


def _check_openai_embedding_options(root: Path, metadata: Path) -> None:
    import tomllib

    from osii.domain.model_provider_config import active_connection
    from osii.openai_settings import embedding_settings_digest

    _, connection = active_connection("embedding", root)
    if not connection or connection.get("type") != "openai-compatible":
        return
    current = embedding_settings_digest(connection.get("advanced"))
    saved = tomllib.loads(metadata.read_text(encoding="utf-8"))["embeddings"].get("model_digest") if metadata.is_file() else None
    saved_options = saved if isinstance(saved, str) and saved.startswith("openai-options:") else None
    if saved_options != current:
        raise RuntimeError("OpenAI embedding settings changed. Rebuild the search index to use the new settings.")


def load_mapping(osii_root: Path, *, directory: Path | None = None) -> list[dict]:
    path = (
        directory / "segments.mapping.jsonl"
        if directory
        else embeddings_mapping_path(osii_root)
    )
    if not path.exists():
        raise RuntimeError(f"Embeddings mapping not found: {path}")

    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    return rows


def embed_query(text: str, model: str | None = None) -> np.ndarray:
    client = create_embedding_client()
    model_name = get_embedding_model(model)

    embedding = (
        client.embed_query(model=model_name, text=text)
        if isinstance(client, ProcessorEmbeddingClient)
        else client.embed(model=model_name, texts=[text])[0]
    )
    vec = np.array([embedding], dtype="float32")
    faiss.normalize_L2(vec)
    return vec


def search_segments(
    osii_root: Path, query: str, top_k: int = 10, model: str | None = None, *, trace=None, include=None
) -> list[dict]:
    from osii.domain.storage.embedding_snapshot import active_snapshot

    directory = active_snapshot(ensure_embeddings_dir(osii_root, model=model))
    index = load_faiss_index(osii_root, directory=directory)
    mapping = load_mapping(osii_root, directory=directory)

    with (trace.span("query_embedding", "Embed query", query=query, model=get_embedding_model(model))
          if trace else nullcontext()) as stage:
        q = embed_query(query, model=model)
        if stage:
            stage.outputs.update(dimensions=q.shape[-1])
    if include is None:
        scores, ids = index.search(q, top_k)
    else:
        allowed = np.fromiter((i for i, row in enumerate(mapping) if include(row)), dtype="int64")
        if not allowed.size:
            return []
        selector = faiss.IDSelectorBatch(allowed)
        scores, ids = index.search(q, min(top_k, len(allowed)), params=faiss.SearchParameters(sel=selector))

    results = []
    for score, idx in zip(scores[0], ids[0]):
        if idx < 0:
            continue
        if idx >= len(mapping):
            continue

        row = mapping[idx].copy()
        row["score"] = float(score)
        results.append(row)

    return results
