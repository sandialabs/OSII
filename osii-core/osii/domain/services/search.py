from pathlib import Path
from contextlib import nullcontext

from osii.domain.artifacts.text_spans import get_text_by_span
from osii.domain.scopes.collections import list_collections_for_file
from osii.domain.scopes.search import build_scope_filters, file_matches_scope
from osii.domain.read.segments import list_segments
from osii.search.common import search_segments
from osii.search.hybrid import reciprocal_rank_fusion
from osii.search.lexical import lexical_search_chunks


def _safe_snippet(osii_root: Path, file_id: str, char_start, char_end) -> str | None:
    if char_start is None or char_end is None:
        return None

    snippet = get_text_by_span(
        osii_root,
        file_id,
        char_start=char_start,
        char_end=char_end,
    )
    if snippet:
        return snippet[:1200].strip()
    return None


def _source_grounding(
    osii_root: Path,
    row: dict,
    char_start: int | None,
    char_end: int | None,
) -> tuple[str | None, int | None, dict]:
    segment_ids = [
        value for value in (row.get("source_segment_ids") or []) if isinstance(value, str)
    ]
    pages = [value for value in (row.get("source_pages") or []) if isinstance(value, int)]
    if not segment_ids and char_start is not None and char_end is not None:
        for segment in list_segments(osii_root, row["file_id"]):
            span = segment.get("span") or {}
            segment_start = span.get("char_start")
            segment_end = span.get("char_end")
            if not isinstance(segment_start, int) or not isinstance(segment_end, int):
                continue
            if char_start >= segment_end or char_end <= segment_start:
                continue
            segment_id = segment.get("id")
            if isinstance(segment_id, str):
                segment_ids.append(segment_id)
            page = (segment.get("source_origin") or {}).get("page")
            if isinstance(page, int) and page not in pages:
                pages.append(page)

    source_origin = {
        "grounding_type": "text_span",
        "char_start": char_start,
        "char_end": char_end,
        "segment_ids": segment_ids,
        "pages": pages,
        "overlap_with_previous": row.get("overlap_with_previous", 0),
    }
    return (
        segment_ids[0] if segment_ids else None,
        pages[0] if pages else None,
        source_origin,
    )


def _suppress_redundant_overlaps(results: list[dict], *, top_k: int, excluded: list | None = None) -> list[dict]:
    selected: list[dict] = []
    for index, candidate in enumerate(results):
        start = candidate.get("char_start")
        end = candidate.get("char_end")
        redundant = False
        if isinstance(start, int) and isinstance(end, int) and end > start:
            for existing in selected:
                if existing.get("file_id") != candidate.get("file_id"):
                    continue
                other_start = existing.get("char_start")
                other_end = existing.get("char_end")
                if not isinstance(other_start, int) or not isinstance(other_end, int):
                    continue
                overlap = max(0, min(end, other_end) - max(start, other_start))
                shorter = min(end - start, other_end - other_start)
                if shorter > 0 and overlap / shorter >= 0.65:
                    redundant = True
                    break
        if not redundant:
            selected.append(candidate)
        elif excluded is not None:
            excluded.append({**candidate, "reason": "overlapping passage"})
        if len(selected) >= top_k:
            if excluded is not None:
                excluded.extend({**row, "reason": "passage count limit"} for row in results[index + 1:])
            break
    return selected


def _restrict(filters):
    """Keep in-scope matches from being crowded out by higher global scores."""
    if filters["scope_type"] == "root":
        return {}

    def include(row):
        return file_matches_scope(file_id=row["file_id"], source_relpath=row.get("source_relpath", ""),
                                  scope_filters=filters)

    return {"include": include}


def _lexical_candidates(
    osii_root: Path,
    query: str,
    *,
    top_k: int,
    scope: dict | None = None,
) -> list[dict]:
    scope_filters = build_scope_filters(osii_root, scope)
    rows = lexical_search_chunks(osii_root, query, top_k=max(top_k * 5, top_k), **_restrict(scope_filters))
    results = []

    for row in rows:
        file_id = row["file_id"]
        source_relpath = row.get("source_relpath", "")

        if not file_matches_scope(
            file_id=file_id,
            source_relpath=source_relpath,
            scope_filters=scope_filters,
        ):
            continue

        char_start = row.get("char_start")
        char_end = row.get("char_end")
        snippet = _safe_snippet(osii_root, file_id, char_start, char_end)
        segment_id, page, source_origin = _source_grounding(
            osii_root, row, char_start, char_end
        )

        results.append(
            {
                "file_id": file_id,
                "filename": source_relpath.split("/")[-1],
                "source_relpath": source_relpath,
                "snippet": snippet,
                "score": row["score"],
                "match_type": "lexical",
                "chunk_id": row.get("chunk_id"),
                "chunk_method": row.get("chunk_method"),
                "chunk_index": row.get("chunk_index"),
                "segment_id": segment_id,
                "page": page,
                "char_start": char_start,
                "char_end": char_end,
                "source_text_representation": row.get("source_text_representation"),
                "source_text_kind": row.get("source_text_kind"),
                "source_origin": source_origin,
                "collections": list_collections_for_file(osii_root, file_id),
            }
        )

    results.sort(key=lambda r: (-r["score"], r["source_relpath"]))
    return results[:max(top_k * 5, top_k)]


def _semantic_candidates(
    osii_root: Path,
    query: str,
    top_k: int,
    *,
    scope: dict | None = None,
    trace=None,
) -> list[dict]:
    scope_filters = build_scope_filters(osii_root, scope)

    rows = search_segments(osii_root, query, top_k=max(top_k * 5, top_k), **_restrict(scope_filters),
                           **({"trace": trace} if trace else {}))
    results = []

    for row in rows:
        file_id = row["file_id"]
        source_relpath = row.get("source_relpath", "")

        if not file_matches_scope(
            file_id=file_id,
            source_relpath=source_relpath,
            scope_filters=scope_filters,
        ):
            continue

        char_start = row.get("char_start")
        char_end = row.get("char_end")
        snippet = _safe_snippet(osii_root, file_id, char_start, char_end)
        segment_id, page, source_origin = _source_grounding(
            osii_root, row, char_start, char_end
        )

        results.append(
            {
                "file_id": file_id,
                "filename": source_relpath.split("/")[-1],
                "source_relpath": source_relpath,
                "snippet": snippet,
                "score": row["score"],
                "match_type": "semantic",
                "chunk_id": row.get("chunk_id"),
                "chunk_method": row.get("chunk_method"),
                "chunk_index": row.get("chunk_index"),
                "segment_id": segment_id,
                "page": page,
                "char_start": char_start,
                "char_end": char_end,
                "source_text_representation": row.get("source_text_representation"),
                "source_text_kind": row.get("source_text_kind"),
                "source_origin": source_origin,
                "collections": list_collections_for_file(osii_root, file_id),
            }
        )

    results.sort(key=lambda r: (-r["score"], r["source_relpath"]))
    return results[:max(top_k * 5, top_k)]


def _group_results_by_file(results: list[dict], *, top_k: int) -> list[dict]:
    best_by_file: dict[str, dict] = {}

    for item in results:
        file_id = item["file_id"]
        existing = best_by_file.get(file_id)
        if existing is None or item["score"] > existing["score"]:
            best_by_file[file_id] = item

    grouped = list(best_by_file.values())
    grouped.sort(key=lambda r: (-r["score"], r["source_relpath"]))
    return grouped[:top_k]


def dashboard_search(
    osii_root: Path,
    *,
    query: str,
    mode: str,
    top_k: int = 10,
    scope: dict | None = None,
    group_by: str | None = None,
    trace=None,
) -> tuple[str, list[dict]]:
    mode = mode.strip().lower()
    if mode not in {"semantic", "lexical", "hybrid"}:
        raise ValueError(f"Unsupported search mode: {mode}")

    retrieval_mode_used = mode

    def candidates(kind, label, search, **kwargs):
        with (trace.span(kind, label, query=query, candidate_limit=top_k * 5) if trace else nullcontext()) as stage:
            rows = search(osii_root, query, top_k=top_k, scope=scope, **kwargs)
            if stage:
                stage.items = [{**row, "rank": rank} for rank, row in enumerate(rows, 1)]
                stage.outputs.update(output_count=len(rows))
            return rows

    def semantic():
        return candidates("semantic_search", "Semantic passage ranking", _semantic_candidates,
                          **({"trace": trace} if trace else {}))

    if mode == "semantic":
        results = semantic()
    elif mode == "lexical":
        results = candidates("bm25", "BM25 passage ranking", _lexical_candidates)
    else:
        try:
            sem = semantic()
        except Exception:
            sem = []

        lex = candidates("bm25", "BM25 passage ranking", _lexical_candidates)

        if not sem:
            retrieval_mode_used = "lexical"
            for item in lex:
                item["match_type"] = "hybrid"
            results = lex
        else:
            with (trace.span("rank_fusion", "Reciprocal-rank fusion", input_count=len(sem) + len(lex)) if trace else nullcontext()) as stage:
                fused = reciprocal_rank_fusion([sem, lex])
                if stage:
                    stage.items = [{**row, "rank": rank} for rank, row in enumerate(fused, 1)]
                    stage.outputs.update(output_count=len(fused))
            for item in fused:
                item["match_type"] = "hybrid"
            results = fused

    if mode == "hybrid":
        from osii.search.evidence_ranking import refine
        with (trace.span("rank_refinement", "Rank by match and source diversity", input_count=len(results)) if trace else nullcontext()) as stage:
            results = refine(query, results)
            if stage:
                stage.items = results
    if (group_by or "").strip().lower() == "file":
        results = _group_results_by_file(results, top_k=top_k)
    with (trace.span("passage_selection", "Select non-overlapping passages", input_count=len(results),
                     top_k=top_k) if trace else nullcontext()) as stage:
        excluded = [] if stage else None
        results = _suppress_redundant_overlaps(results, top_k=top_k, excluded=excluded)
        if stage:
            stage.items = [{**row, "rank": rank} for rank, row in enumerate(results, 1)]
            stage.excluded = excluded
            stage.outputs.update(output_count=len(results))

    return retrieval_mode_used, results


def retrieve_dashboard(osii_root: Path, request, *, search=None):
    """Shared typed boundary; the existing dashboard envelope stays compatible."""
    from osii.domain.storage.retrieval import BoundedRetriever
    search = search or dashboard_search
    def native(query):
        used, rows = search(osii_root, query=query.query, mode=query.mode, top_k=query.top_k,
            scope=query.scope_payload(), group_by=query.group_by)
        return {"retrieval_mode_used": used, "results": rows}
    return BoundedRetriever(native).retrieve(request)
