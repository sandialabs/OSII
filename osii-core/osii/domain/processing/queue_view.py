"""A paged operational view over the durable processing runs."""

from collections.abc import Callable, Iterable
from heapq import nlargest, nsmallest
from typing import Literal

from pydantic import BaseModel, Field

from .jobs import RETRY_STAGES, can_resume_embeddings, matches_retry_stage

ScopeKind = Literal["all", "object", "folder", "collection", "root"]
Disposition = Literal["all", "active", "paused", "failed", "completed", "cancelled"]
QueueSort = Literal["priority", "target", "tool", "status", "updated", "extraction", "synthesis", "enrichment", "embedding"]
ACTIVE = {"staged", "pending", "queued", "running", "pausing", "paused", "cancelling"}
BUSY = ACTIVE - {"staged", "paused"}
PROBLEMS = {"error", "partial", "blocked"}
ORDER = ("running", "pausing", "cancelling", "queued", "pending", "staged", "paused",
         "error", "partial", "blocked", "done", "reused", "metadata_only", "skipped", "cancelled")
STAGE_LABELS = {"extraction": "Read text", "synthesis": "Summarize", "enrichment": "Enrich", "embedding": "Build embeddings"}


class QueueQuery(BaseModel):
    kind: ScopeKind = "all"
    disposition: Disposition = "all"
    query: str = Field(default="", max_length=240)
    sort: QueueSort = "priority"
    descending: bool = False
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)


def scope_label(scope, query):
    """Resolve display names from the local catalog, even with originals offline."""
    kind = scope["scope_type"]
    if kind == "object":
        key = scope.get("file_id") or scope.get("scope_id")
        row = query("SELECT filename, source_relpath FROM documents WHERE file_id=:key", key)
        return (row["filename"], row["source_relpath"]) if row else (key or "File", None)
    if kind == "folder":
        key = scope.get("folder_id") or scope.get("scope_id")
        row = query("SELECT path FROM folders WHERE folder_id=:key", key)
        path = row["path"] if row else key
        return (path or "/").rsplit("/", 1)[-1] or "/", path
    if kind == "collection":
        key = scope.get("collection_id") or scope.get("scope_id")
        row = query("SELECT name FROM collections WHERE id=:key", key)
        return row["name"] if row else key or "Collection", None
    return "Library", None


def _run_actions(run, durable_status, *, stage_retries):
    if durable_status in {"queued", "running"}:
        return ["pause", "cancel"]
    if durable_status in {"pausing", "pause_requested"}:
        return ["cancel"]
    if durable_status == "paused":
        return ["resume", "cancel"]
    if durable_status not in {"error", "done"}:
        return []
    if not stage_retries:
        return ["retry"] if durable_status == "error" else []
    actions = []
    if can_resume_embeddings(run):
        actions.append("retry-embeddings")
    if run.get("workflow") in {"intake", "library"}:
        actions.extend(
            action for action, stage in RETRY_STAGES.items()
            if any(matches_retry_stage(item, stage) for item in run.get("items", ()))
        )
    has_failed_files = run.get("workflow") in {"intake", "library"} and any(
        matches_retry_stage(item, None) for item in run.get("items", ())
    )
    if not actions and (durable_status == "error" or has_failed_files):
        actions.append("retry")
    return actions


def _pending_status(status):
    if status in {"staged", "pending", "queued", "paused", "cancelled"}:
        return "queued" if status in {"staged", "pending"} else status
    return "blocked" if status in {"error", "partial"} else "pending"


def _requested_stages(run):
    operations = run.get("operations") or {}
    options = run.get("options") or {}
    return {
        "extraction": operations.get("extract", options.get("run_extraction")),
        "synthesis": operations.get("synthesize") or options.get("synthesizer_name"),
        "enrichment": operations.get("enrich") or options.get("enricher_name"),
        "embedding": operations.get("embed") or options.get("build_embeddings"),
    }


def _process_name(run, requested, recorded=None):
    name = (run.get("processing_flow") or {}).get("name") or run.get("tool_label") or run.get("tool_id")
    if name:
        return name
    return " + ".join(
        label for stage, label in STAGE_LABELS.items()
        if requested.get(stage) or (recorded or {}).get(stage, {}).get("status") not in {None, "skipped"}
    ) or (
        "Intake" if run.get("workflow") == "intake" else "Run"
    )


def _file_stages(run, item, index, configured):
    options = run.get("options") or {}
    steps = item.get("steps") or {}
    status = item.get("status")
    file_id = item.get("file_id")
    target = run.get("embedding_target") or {}
    processors = {
        "extraction": "Core file reader" if steps.get("source") == "error" else item.get("extractor"),
        "synthesis": item.get("synthesizer") or configured["synthesis"],
        "enrichment": item.get("enricher") or configured["enrichment"],
        "embedding": item.get("embedder") or target.get("provider") or options.get("embedder_name"),
    }
    reports = {
        "extraction": ("error" if item.get("extract_error") or steps.get("source") == "error" else
                       steps.get("extraction") or ("done" if item.get("extraction_variant_id") else None)),
        "synthesis": "error" if item.get("synthesis_error") else steps.get("synthesizer") or ("done" if item.get("synthesis") else None),
        "enrichment": "error" if item.get("enrichment_error") else steps.get("enricher") or ("done" if item.get("enrichment") else None),
        "embedding": steps.get("embedding"),
    }
    failed, running, completed, known = index
    if file_id and file_id in failed:
        reports["embedding"] = "error"
    elif file_id and file_id in completed:
        reports["embedding"] = "done"
    elif file_id and file_id in running:
        reports["embedding"] = "running"
    elif not reports["embedding"] and file_id and file_id in known:
        reports["embedding"] = (
            "done" if run.get("indexing_status") == "done" else _pending_status(run["status"])
        )
    for stage in STAGE_LABELS:
        if reports[stage] or not configured[stage]:
            continue
        if status == "metadata_only" or (stage == "embedding" and run.get("indexing_status") == "skipped"):
            reports[stage] = "skipped"
        elif status != "done" or stage == "embedding":
            reports[stage] = _pending_status(status if status in PROBLEMS else run["status"])
    return {
        stage: {"status": result, "processor": processors[stage]}
        for stage, result in reports.items() if result
    }


def _file_status(run, item, stages):
    status = item.get("status") or run["status"]
    states = {stage["status"] for stage in stages.values()}
    if run["status"] == "paused" and (status in ACTIVE or status == "done" and states & ACTIVE):
        return "paused"
    if status in {"pending", "queued", "running"} and run["status"] != "running":
        return "blocked" if run["status"] == "error" and "error" not in states else run["status"]
    if status != "error" and "error" in states:
        return "error" if set(stages) == {"embedding"} else "partial"
    if status == "done" and run["status"] in ACTIVE:
        for active in ("running", "paused", "queued", "pending"):
            if active in states:
                return active
    return status


def _combined_stages(stages):
    combined = {}
    for stage, results in stages.items():
        if not results:
            continue
        statuses, processors = zip(*results)
        states = set(statuses)
        busy = states & ACTIVE
        good = states & {"done", "reused"}
        problems = states & PROBLEMS
        if busy:
            status = next(state for state in ORDER if state in busy)
        elif problems and (good or "partial" in problems):
            status = "partial"
        elif good:
            status = "done"
        else:
            status = next((state for state in ORDER if state in states), statuses[0])
        names = set(processors) - {None}
        combined[stage] = {"status": status, "processor": next(iter(names)) if len(names) == 1 else None}
    return combined


def _rows(run, durable, lookup, *, stage_retries):
    run_status = run["status"]
    actions = _run_actions(run, durable, stage_retries=stage_retries)
    common = {
        "run_id": run["id"], "run_status": run_status, "created_at": run["created_at"],
        "tool_id": run.get("tool_id"), "controls": actions,
    }
    items = run.get("items") or []
    scope = run.get("scope")
    if scope or not items:
        scope = scope or {"scope_type": "root"}
        name, path = lookup(scope)
        synthesis = run.get("processor_kind") in {"synthesis", "synthesizer"} or any(item.get("synthesis") for item in items)
        stage = "synthesis" if synthesis else "enrichment"
        yield {**common, "id": run["id"], "scope": scope, "kind": scope["scope_type"], "tool": _process_name(run, {stage: True}),
               "target": name, "location": path, "path": None,
               "status": run_status, "updated_at": run.get("finished_at") or run.get("started_at") or run["created_at"],
               "stages": {stage: {"status": run_status, "processor": run.get("tool_id")}} if run.get("tool_id") else {}}
        return
    progress = run.get("indexing_progress") or {}
    index = (
        progress.get("failures") or {}, set(progress.get("running_file_ids") or ()),
        set(progress.get("completed_file_ids") or ()), set(run.get("indexing_file_ids") or ()),
    )
    full_index = run.get("tool_label") == "Full index rebuild"
    synthetic = full_index or run.get("tool_label") == "Embed selected files"
    source_tree = (run.get("selection") or {}).get("source_tree") or (run.get("options") or {}).get("source_tree")
    collection_id = run.get("collection_id") or (run.get("options") or {}).get("collection_id")
    group_scope = ({"scope_type": "collection", "collection_id": collection_id} if collection_id
                   else {"scope_type": "root"} if full_index else None)
    configured = _requested_stages(run)
    combined = {stage: set() for stage in STAGE_LABELS} if source_tree or group_scope else None
    has_issues = False
    for ordinal, item in enumerate(items):
        path = item.get("path") if not synthetic else None
        location = item.get("source_relpath") or path
        scope = {"scope_type": "object", "file_id": item["file_id"]} if item.get("file_id") else None
        label = location or item.get("display") or "File"
        stages = _file_stages(run, item, index, configured)
        disposition = _file_status(run, item, stages)
        if combined is not None:
            for stage, data in stages.items():
                combined[stage].add((data["status"], data["processor"]))
            has_issues |= disposition in PROBLEMS
        yield {**common, "id": f"{run['id']}:{ordinal}", "kind": "object", "scope": scope,
               "target": label.replace("\\", "/").rsplit("/", 1)[-1], "location": location, "path": path,
               "status": disposition, "tool": _process_name(run, configured, stages),
               "updated_at": item.get("finished_at") or run.get("finished_at") or item.get("started_at") or run.get("started_at") or run["created_at"],
               "stages": stages}
    if combined is not None:
        stages = _combined_stages(combined)
        aggregate = {
            **common, "path": None, "status": "partial" if run_status == "done" and has_issues else run_status,
            "updated_at": run.get("finished_at") or run.get("started_at") or run["created_at"],
            "stages": stages, "tool": _process_name(run, configured, stages),
        }
        if group_scope:
            name, path = lookup(group_scope)
            yield {**aggregate, "id": run["id"], "kind": group_scope["scope_type"],
                   "scope": group_scope, "target": name, "location": path}
        if source_tree:
            name = source_tree.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
            yield {**aggregate, "id": f"{run['id']}:tree", "kind": "folder",
                   "scope": None, "target": name or "/", "location": source_tree}


def queue_page(
    runs: Iterable, lookup: Callable, *,
    kind: ScopeKind, disposition: Disposition, query: str,
    sort: QueueSort, descending: bool, offset: int, limit: int,
    stage_retries: bool = True,
) -> dict:
    """Sort and filter the entire history before returning one compact page."""
    count = 0
    active = 0
    busy = 0
    needle = query.strip().casefold()
    ranks = {status: index for index, status in enumerate(ORDER)}

    def matching():
        nonlocal count, active, busy
        for run, durable in runs:
            active += int(run["status"] in ACTIVE)
            busy += int(run["status"] in BUSY)
            for row in _rows(run, durable, lookup, stage_retries=stage_retries):
                status = row["status"]
                bucket = ("active" if status in ACTIVE else "failed" if status in PROBLEMS
                          else "cancelled" if status == "cancelled" else "completed")
                if kind != "all" and row["kind"] != kind:
                    continue
                if disposition != "all" and disposition != bucket and not (disposition == "paused" and status == "paused"):
                    continue
                if needle and not any(needle in str(value or "").casefold() for value in (
                    row["target"], row["location"], row["tool"], row["tool_id"], row["run_id"], status,
                    *(stage["processor"] for stage in row["stages"].values()),
                )):
                    continue
                count += 1
                yield row

    def key(row):
        if sort in {"status", "priority"}:
            value = ranks.get(row["status"], len(ORDER))
        elif sort in STAGE_LABELS:
            value = ranks.get(row["stages"].get(sort, {}).get("status"), len(ORDER))
        else:
            value = row["updated_at" if sort == "updated" else sort].casefold()
        return value, row["updated_at"], row["id"]

    # Keep working memory bounded by the requested page window.
    if descending:
        rows = nlargest(offset + limit, matching(), key=key)
    else:
        rows = nsmallest(offset + limit, matching(), key=key)
    return {"rows": rows[offset:], "total": count, "active_runs": active, "busy_runs": busy}
