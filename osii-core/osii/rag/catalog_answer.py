"""Support archive questions with file-level data from the local text index."""

import json
import re
from collections import Counter
from contextlib import closing
from pathlib import Path

from osii.domain.catalog_db import connect_catalog
from osii.domain.storage.store import embeddings_chunks_manifest_path
from osii.rag.models import ChatResponse
from osii.rag.overview import overview


def _catalog(root, scope):
    from osii.domain.scopes.search import build_scope_filters, file_matches_scope

    filters = build_scope_filters(root, scope.model_dump())
    with closing(connect_catalog(root)) as db:
        return {
            fid: name
            for fid, name, path in db.execute("SELECT file_id, filename, source_relpath FROM documents")
            if file_matches_scope(file_id=fid, source_relpath=path, scope_filters=filters)
        }


def _ground(root, response):
    """Resolve a multi-page match against the same saved text before linking."""
    from osii.domain.read.sidecar import SidecarLibraryReader

    reader = SidecarLibraryReader(root)
    for source in response.citations:
        if source.page is not None or source.char_start is None or source.char_end is None:
            continue
        rep = reader.get_representation(source.file_id, "canonical")
        if not rep:
            continue
        text = rep.text[source.char_start : source.char_end]
        if not text or " ".join(text.split()) not in source.snippet:
            continue
        for seg in rep.segments:
            if seg.char_start is None or seg.char_end is None:
                continue
            if seg.char_start <= source.char_start < seg.char_end:
                source.page = seg.source_origin.get("page")
                source.segment_id = seg.segment_id
                break


def _issue_collection(root, subject, indexed):
    """Show a named subset only when the title identifies one saved collection."""
    from osii.domain.scopes.collections import list_collection_documents, list_collections

    terms = set(re.findall(r"\w+", subject.casefold())) - {"the", "our", "this"}
    options = []
    for collection in list_collections(root):
        words = set(re.findall(r"\w+", collection["name"].casefold()))
        if words.intersection({"issue", "issues", "editions"}) and terms <= words:
            options.append(collection)
    if len(options) != 1:
        return ""
    match = options[0]
    members = set(list_collection_documents(root, match["id"]))
    count = len(indexed & members)
    name = re.sub(r"([\\\[\]<>*_~])", r"\\\1", " ".join(match["name"].split()))
    return (
        f"**{count:,} indexed files** belong to the saved collection “{name}” "
        f"({len(members):,} members). This count reflects the collection’s selection.\n\n"
    )


def index_answer(root: Path, request):
    if request.scope.scope_type not in {"root", "collection", "folder"} or request.history:
        return None
    label = {"root": "open library", "collection": "collection", "folder": "folder"}[request.scope.scope_type]
    if (
        request.scope.scope_type == "collection"
        and not request.scope.collection_id
        or request.scope.scope_type == "folder"
        and not request.scope.folder_id
    ):
        return None
    query = request.query.strip().rstrip("?.!")
    path = embeddings_chunks_manifest_path(root)
    count = re.fullmatch(
        r"(?:how many|count(?: the)?|what is the (?:number|count) of) "
        r"(?:files|documents|items|(?P<issues>(?:(?P<title>[\w'’-]+) )?issues)"
        r"(?: of (?P<subject>[\w '’-]+?))?) "
        r"(?:(?:are |do we have |have been )?(?:indexed|in (?:the |our |my |this )?(?:index|library|folder|collection)))",
        query,
        re.IGNORECASE,
    )
    if not count:
        response = overview(path, query, lambda: _catalog(root, request.scope))
        if response and response.citations:
            _ground(root, response)
        return response

    indexed = set()
    if path.is_file():
        try:
            with path.open(encoding="utf-8") as chunks:
                for line in chunks:
                    if line.strip():
                        indexed.add(json.loads(line)["file_id"])
        except (ValueError, KeyError, OSError):
            return ChatResponse(
                answer="The text index could not be read. A reliable count is unavailable.",
                provider="catalog",
                retrieval_mode="catalog",
                citations=[],
            )
    rows = _catalog(root, request.scope)
    formats = Counter(
        Path(name).suffix.lstrip(".").upper() or "untyped" for fid, name in rows.items() if fid in indexed
    )
    breakdown = ", ".join(f"{number:,} {suffix}" for suffix, number in formats.most_common())
    answer = (
        f"The {label} has **{sum(formats.values()):,} files in its text index**"
        + (f" ({breakdown})" if breakdown else "")
        + f" and {len(rows):,} cataloged files. "
        "This counts files in the selected scope. Multiple copies or formats of one issue count separately."
    )
    if request.scope.scope_type == "root" and count["issues"]:
        subject = count["subject"] or count["title"] or ""
        subset = _issue_collection(root, subject, indexed.intersection(rows))
        if not subset:
            subset = "I couldn’t match a single issue collection. These are library totals.\n\n"
        answer = subset + answer
    return ChatResponse(answer=answer, citations=[], provider="catalog", retrieval_mode="catalog")
