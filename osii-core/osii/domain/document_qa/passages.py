"""Adapt saved, in-scope document passages to Core RAG evidence."""

from collections import defaultdict
from hashlib import sha256
from itertools import zip_longest

from osii.domain.read.segments import list_segments
from osii.indexing.chunking import chunk_saved_text
from osii.rag.strategies import Evidence, Reranker
from osii.rag.strategies.selected_passages import best_passages


def _indexed(row, path):
    text = row["snippet"]
    start, end = row.get("char_start"), row.get("char_end")
    representation = row.get("source_text_representation") or "preferred"
    key = sha256(text.encode()).hexdigest()
    return Evidence(f'{row["file_id"]}:{representation}:{start}:{end}:{key}', row["file_id"], text,
                    path, representation, start, end, {**(row.get("source_origin") or {}), "page": row.get("page")})


def _saved(root, fid, path, preferred):
    """Search the selected text without building or modifying the library index."""
    text = (preferred or {}).get("text", "")
    if not text.strip():
        return
    representation = preferred.get("name", "preferred")
    if preferred.get("extraction_id"):
        representation += ":" + preferred["extraction_id"]
    segments = []
    if preferred.get("kind") == "canonical_extracted_text":
        segments = [{**segment, **(segment.get("span") or {})} for segment in list_segments(root, fid)]
    for chunk in chunk_saved_text(fid, text, segments, size=700):
        yield Evidence(chunk["chunk_id"], fid, chunk["text"], path, representation,
                       chunk["char_start"], chunk["char_end"], chunk["source_origin"])


def _row(item, filename):
    pages = item.source_origin.get("source_pages", [])
    page = item.source_origin.get("page") or (pages[0] if len(pages) == 1 else None)
    return dict(file_id=item.file_id, filename=filename, folder=item.source_relpath.rpartition("/")[0],
                snippet=item.text, page=page, char_start=item.char_start, char_end=item.char_end)


def selected_passages(root, documents, hits, query, limit, *, read_text, ranker: Reranker):
    """Give each chosen document a turn before taking another hit from any file."""
    groups = defaultdict(list)
    for hit in hits:
        if hit.get("snippet"):
            groups[hit["file_id"]].append(hit)
    ranked = []
    for fid, filename, path in documents:
        if groups[fid]:
            candidates = (_indexed(hit, path) for hit in groups[fid])
        else:
            candidates = _saved(root, fid, path, read_text(root, fid))
        best = best_passages(query, candidates, limit + 1, ranker)
        ranked.append([_row(item, filename) for item in best])
    return [row for batch in zip_longest(*ranked) for row in batch if row]
