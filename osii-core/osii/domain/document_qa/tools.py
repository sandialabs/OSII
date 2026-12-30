"""Read-only Q&A operations. Scope comes from the user's picker, never from the plan."""

from contextlib import closing
from pathlib import Path
import json
import sqlite3
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from osii.domain.artifacts.text_representations import get_preferred_text_representation
from osii.domain.catalog_db import connect_catalog
from osii.domain.file_visibility import excluded_source
from osii.domain.processing.scan_inventory import inventory_path, inventory_page
from osii.domain.scopes.sources import DOCUMENT, folder_clause, selection_ids
from osii.domain.services.search import dashboard_search
from osii.domain.storage.store import embeddings_lexical_index_path
from osii.rag.strategies.selected_passages import rank_passages, search_terms
from .candidates import Study
from .passages import selected_passages


# Four reads of eight passages was the original per-question evidence budget.
PASSAGES_PER_READ = 8
PASSAGES_PER_QUESTION = 4 * PASSAGES_PER_READ
INDEX_CANDIDATES = 24


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal["files", "group", "passages", "prepare_queue", "analysis"]
    study: Study | None = None
    title: str = Field(min_length=1, max_length=90)
    query: str = Field(default="", max_length=160)
    suffix: str = Field(default="", max_length=40, pattern=r"^\.?[\w+-]*$")
    group: Literal["type", "folder", "year"] = "type"
    metric: Literal["count", "bytes"] = "count"
    view: Literal["bars", "table"] = "table"
    order: Literal["found", "largest", "smallest", "oldest", "newest"] = "found"
    limit: int = Field(default=12, ge=1, le=30)


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[Step] = Field(min_length=1, max_length=4)


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str = Field(min_length=1, max_length=5000)


def read_steps(plan, scope, question):
    """Use a shared topic across the selection. Resolve implicit queries before deduplication."""
    seen = set()
    for step in plan.steps:
        if step.action == "passages" and ("file_id" in scope or "selection" in scope):
            query = step.query or search_terms(question)
            key = " ".join(query.casefold().split())
            if key in seen:
                continue
            seen.add(key)
            step = step.model_copy(update={"query": query})
        yield step


def _restriction(root, db, scope):
    if "selection" in scope:
        return "file_id IN (SELECT value FROM json_each(?))", [json.dumps(selection_ids(root, scope["selection"]))]
    if "file_id" in scope:
        return "file_id=?", [scope["file_id"]]
    if "folder_id" in scope:
        folder = db.execute("SELECT path FROM folders WHERE folder_id=?", (scope["folder_id"],)).fetchone()
        if not folder:
            raise ValueError("The selected folder is unavailable.")
        return folder_clause(root, folder["path"])
    if "collection_id" in scope:
        return "file_id IN (SELECT file_id FROM collection_documents WHERE collection_id=?)", [scope["collection_id"]]
    return "1", []


def _facts(root, scope, scan_id, step, suffix):
    if scan_id:
        db = sqlite3.connect(inventory_path(root, scan_id).as_uri() + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        source = """SELECT f.name, d.path AS folder, f.bytes, f.suffix,
                    f.modified_ms, NULL AS file_id, 1 AS metadata_only FROM files f JOIN folders d ON d.id=f.folder"""
        args = []
    else:
        db = connect_catalog(root)
        source = """SELECT filename AS name, substr(source_relpath,1,max(0,length(source_relpath)-length(filename)-1)) AS folder,
                    size_bytes AS bytes, lower(suffix) AS suffix, unixepoch(mtime_utc)*1000 AS modified_ms,
                    file_id, status='metadata_only' AS metadata_only FROM documents WHERE (sha256 IS NOT NULL OR extractor_name IS NOT NULL)"""
    with closing(db):
        if not scan_id:
            clause, args = _restriction(root, db, scope)
            source += " AND " + clause
        db.execute("PRAGMA query_only=ON")
        deadline = time.monotonic() + 8
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
        if (scan_id and step.action == "group" and step.group == "type" and not step.query
                and db.execute("PRAGMA user_version").fetchone()[0] >= 2):
            # The worker updates these totals in the same transaction as each batch.
            metric = "files" if step.metric == "count" else "bytes"
            clause = " AND suffix=?" if suffix else ""
            return [dict(row) for row in db.execute(f"""
                SELECT coalesce(nullif(suffix,''),'No extension') AS label, files AS n, bytes AS size,
                       sum(files) OVER () AS total_files, sum(bytes) OVER () AS total_bytes
                FROM types WHERE files>0{clause} ORDER BY {metric} DESC, suffix LIMIT ?
            """, ([suffix] if suffix else []) + [step.limit + 1])]
        db.create_function("is_system", 1, excluded_source, deterministic=True)
        db.create_function("casefold", 1, str.casefold, deterministic=True)
        sql = f"WITH source AS ({source}) SELECT * FROM source WHERE NOT is_system(folder || '/' || name)"
        if suffix:
            sql += " AND suffix=?"
            args.append(suffix)
        if step.query:
            sql += " AND instr(casefold(folder || '/' || name),?)>0"
            args.append(step.query.casefold())
        if step.action == "group":
            label = {
                "type": "coalesce(nullif(suffix,''),'No extension')",
                "folder": "coalesce(nullif(folder,''),'/')",
                "year": "coalesce(strftime('%Y',modified_ms/1000,'unixepoch'),'Unknown')",
            }[step.group]
            metric = "n" if step.metric == "count" else "size"
            sql = f"""SELECT {label} AS label, count(*) AS n, sum(bytes) AS size,
                     sum(count(*)) OVER () AS total_files, sum(sum(bytes)) OVER () AS total_bytes,
                     sum(sum(metadata_only)) OVER () AS metadata_only
                     FROM ({sql}) GROUP BY label ORDER BY {metric} DESC, label"""
        else:
            sort = {"found": "name", "largest": "bytes DESC", "smallest": "bytes ASC",
                    "newest": "modified_ms DESC", "oldest": "modified_ms ASC"}[step.order]
            sql += f" ORDER BY {sort},file_id"
        rows = [dict(row) for row in db.execute(sql + " LIMIT ?", (*args, step.limit + 1))]
    return rows


def _sample_text(root, documents, limit):
    """Give direct file questions evidence even without an index or a keyword hit."""
    rows = []
    more = len(documents) > limit
    per_file = max(1, limit // max(1, len(documents)))
    for fid, filename, path in documents[:limit]:
        text = (get_preferred_text_representation(root, fid) or {}).get("text", "")
        if not text.strip():
            continue
        parts = min(per_file, (len(text) + 699) // 700)
        more |= len(text) > parts * 700
        for index in range(parts):
            start = (len(text) - 700) * index // max(1, parts - 1) if len(text) > parts * 700 else index * 700
            snippet = text[start:start + 700]
            rows.append(dict(file_id=fid, filename=filename, folder=path.rpartition("/")[0], char_start=start,
                             char_end=start + len(snippet), snippet=snippet))
    return rows, more


def _passages(root, scope, step, question, ranker, budget):
    direct = "file_id" in scope or "selection" in scope
    query = step.query or (search_terms(question) if direct else "")
    if not query and not direct:
        raise ValueError("The model did not supply search terms. Try a more specific question.")
    limit = min(step.limit, PASSAGES_PER_READ)
    candidate_limit = max(INDEX_CANDIDATES, budget) if direct else limit + 1
    hits = []
    if query and (not direct or embeddings_lexical_index_path(root).is_file()):
        try:
            _, hits = dashboard_search(root, query=query, mode="lexical", scope=scope,
                                       top_k=candidate_limit, group_by=None if direct else "file")
        except (FileNotFoundError, RuntimeError):
            if not direct:
                raise
    with closing(connect_catalog(root)) as db:
        db.create_function("is_system", 1, excluded_source, deterministic=True)
        clause, args = _restriction(root, db, scope)
        sql = f"SELECT file_id,filename,source_relpath FROM documents WHERE {DOCUMENT} AND {clause}"
        if not direct:
            # Recheck against the catalog even if the retrieval index is stale.
            rows = []
            for hit in hits:
                document = db.execute(sql + " AND file_id=?", (*args, hit["file_id"])).fetchone()
                if not document or not hit.get("snippet"):
                    continue
                fid, filename, path = document
                rows.append(dict(file_id=fid, filename=filename, folder=path.rpartition("/")[0],
                                 **{k: hit.get(k) for k in ("page", "char_start", "char_end", "snippet")}))
            return {"rows": rows[:limit], "more": len(rows) > limit}

        # Resolve IDs against the catalog again before passing any text to the ranker.
        # For selections larger than the evidence budget, prefer files with search hits.
        order = " ORDER BY file_id"
        if hits:
            matches = list(dict.fromkeys(hit["file_id"] for hit in hits))
            order = " ORDER BY coalesce((SELECT key FROM json_each(?) WHERE value=file_id), ?), file_id"
            args.extend([json.dumps(matches), len(matches)])
        documents = db.execute(sql + order + " LIMIT ?", (*args, budget + 1)).fetchall()

    # A short limit from the plan must not crowd out another selected file.
    limit = min(budget, max(limit, len(documents)))
    if query:
        prompt = (step.query + "\n" + question).strip() or query
        rows = selected_passages(root, documents[:budget], hits, prompt, limit,
                                 read_text=get_preferred_text_representation, ranker=ranker)
        more = len(rows) > limit or len(hits) == candidate_limit
    else:
        rows, more = _sample_text(root, documents, limit)
    covered = len({row["file_id"] for row in rows[:limit]})
    return {"rows": rows[:limit], "more": more or len(documents) > budget,
            "files_with_evidence": covered, "partial_coverage": covered < len(documents)}


def execute(root: Path, scope, scan_id, step: Step, *, question="", ranker=rank_passages,
            passage_budget=PASSAGES_PER_READ):
    suffix = "." + step.suffix.lower().lstrip(".") if step.suffix else None
    if step.action == "passages":
        if scan_id:
            raise ValueError("A scan contains file details only. Queue files to read their text first.")
        return _passages(root, scope, step, question, ranker, passage_budget)
    if step.action == "prepare_queue" and not scan_id:
        raise ValueError("Choose a metadata scan to prepare files for intake.")
    if scan_id and step.action in {"files", "prepare_queue"}:
        page = inventory_page(root, scan_id, after=0, limit=step.limit, suffix=suffix,
                              order=step.order, query=step.query, include_system=False)
        if page is None:
            raise ValueError("The selected scan is unavailable.")
        return {"rows": page["entries"], "more": page["next"] is not None}
    rows = _facts(root, scope, scan_id, step, suffix)
    panel = {"rows": rows[:step.limit], "more": len(rows) > step.limit}
    if step.action == "group":
        panel["total_files"] = rows[0]["total_files"] if rows else 0
        panel["total_bytes"] = rows[0]["total_bytes"] if rows else 0
        if not scan_id:
            panel["metadata_only"] = rows[0]["metadata_only"] if rows else 0
        if step.group == "year":
            panel["rows"].sort(key=lambda row: row["label"])
    return panel
