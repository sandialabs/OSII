"""A paged operational view over the durable processing runs."""

from collections.abc import Callable, Iterable
from hashlib import sha256
import json
from heapq import nlargest, nsmallest
from typing import Literal

from pydantic import BaseModel, Field

from .jobs import RETRY_STAGES, can_resume_embeddings, matches_retry_stage

ScopeKind = Literal["all", "object", "folder", "collection", "root"]
Disposition = Literal["all", "active", "paused", "failed", "completed", "cancelled", "skipped"]
Stage = Literal["all", "scan", "extraction", "synthesis", "enrichment", "analysis", "embedding"]
QueueSort = Literal["work", "priority", "target", "tool", "status", "updated", "scan", "extraction", "synthesis", "enrichment", "analysis", "embedding"]
ACTIVE = {"staged", "pending", "queued", "running", "pausing", "paused", "cancelling"}
BUSY = ACTIVE - {"staged", "paused"}
PROBLEMS = {"error", "partial", "blocked"}
ORDER = ("running", "pausing", "cancelling", "queued", "pending", "staged", "paused",
         "error", "partial", "blocked", "done", "reused", "metadata_only", "skipped", "cancelled")
STAGE_LABELS = {"scan": "Scan metadata", "extraction": "Read text", "synthesis": "Summarize", "enrichment": "Enrich", "analysis": "Analyze", "embedding": "Build embeddings"}


class QueueQuery(BaseModel):
    view: Literal["current", "history"] = "history"
    group: str = Field(default="", pattern="^(?:[0-9a-f]{32})?$")
    kind: ScopeKind = "all"
    disposition: Disposition = "all"
    stage: Stage = "all"
    query: str = Field(default="", max_length=240)
    sort: QueueSort = "priority"
    descending: bool = False
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)


def scope_label(scope, query):
    """Resolve display names from the local catalog, even with originals offline."""
    kind = scope["scope_type"]
    if scope.get("selection"):
        return "Selected files", None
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


def run_actions(run, durable_status, *, stage_retries):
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


def requested_stages(run):
    operations = run.get("operations") or {}
    options = run.get("options") or {}
    return {
        "extraction": operations.get("extract", options.get("run_extraction")),
        "synthesis": operations.get("synthesize") or options.get("synthesizer_name"),
        "enrichment": operations.get("enrich") or options.get("enricher_name"),
        "embedding": operations.get("embed") or options.get("build_embeddings"),
    }


def process_name(run, requested, recorded=None):
    name = (run.get("processing_flow") or {}).get("name") or run.get("tool_label") or run.get("tool_id")
    if name:
        return name
    labels = STAGE_LABELS
    if requested.get("enrichment"):
        operation = run.get("enricher_operation")
        if operation == "analysis":
            requested = {**requested, "analysis": True, "enrichment": False}
        elif operation == "synthesis":
            label = "Create wiki" if run.get("enricher_action") == "wiki.write" else "Write from sources"
            labels = {**labels, "enrichment": label}
            # A wiki also reports under synthesis, even if no summary was requested.
            if not requested.get("synthesis"):
                recorded = {key: value for key, value in (recorded or {}).items() if key != "synthesis"}
    return " + ".join(
        label for stage, label in labels.items()
        if requested.get(stage) or (recorded or {}).get(stage, {}).get("status") not in {None, "skipped"}
    ) or (
        "Intake" if run.get("workflow") == "intake" else "Run"
    )


def embedding_sets(run):
    progress = run.get("indexing_progress") or {}
    return (
        progress.get("failures") or {}, set(progress.get("running_file_ids") or ()),
        set(progress.get("completed_file_ids") or ()), set(run.get("indexing_file_ids") or ()),
    )


def file_stages(run, item, index, configured):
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
    for stage in reports:
        if reports[stage] or not configured[stage]:
            continue
        if status == "metadata_only" or (stage == "embedding" and run.get("indexing_status") == "skipped"):
            reports[stage] = "skipped"
        elif status != "done" or stage == "embedding":
            reports[stage] = _pending_status(status if status in PROBLEMS else run["status"])
    # Retry slots follow API kinds. The grid groups the same work by operation.
    stages = {}
    for slot, result in reports.items():
        if not result:
            continue
        stage = (run.get("enricher_operation") or slot) if slot == "enrichment" else slot
        processor = processors[slot]
        if stage in stages:
            previous = stages[stage]
            pair = [(previous["status"], previous["processor"]), (result, processor)]
            result = _combined_stages({stage: pair})[stage]["status"]
            processor = " · ".join(dict.fromkeys(str(name) for _, name in pair if name)) or None
        stages[stage] = {"status": result, "processor": processor}
    return stages


def file_status(run, item, stages):
    status = item.get("status") or run["status"]
    states = {stage["status"] for stage in stages.values()}
    if run["status"] == "paused" and (status in ACTIVE or status == "done" and states & ACTIVE):
        return "paused"
    if status in {"pending", "queued", "running"} and run["status"] != "running":
        return "blocked" if run["status"] == "error" and "error" not in states else run["status"]
    if status != "error" and states & {"error", "partial"}:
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


def file_row(run, common, ordinal, item, index, configured, synthetic):
    path = item.get("path") if not synthetic else None
    location = item.get("source_relpath") or path
    scope = {"scope_type": "object", "file_id": item["file_id"]} if item.get("file_id") else None
    label = location or item.get("display") or "File"
    stages = file_stages(run, item, index, configured)
    disposition = file_status(run, item, stages)
    return {**common, "id": f"{run['id']}:{ordinal}", "kind": "object", "scope": scope,
           "target": label.replace("\\", "/").rsplit("/", 1)[-1], "location": location, "path": path,
           "status": disposition, "tool": process_name(run, configured, stages),
           "updated_at": item.get("finished_at") or run.get("finished_at") or item.get("started_at") or run.get("started_at") or run["created_at"],
           "stages": stages}


def _rows(run, durable, lookup, *, stage_retries):
    run_status = run["status"]
    actions = run_actions(run, durable, stage_retries=stage_retries)
    common = {
        "run_id": run["id"], "run_status": run_status, "created_at": run["created_at"],
        "tool_id": run.get("tool_id"), "controls": actions,
        "file_count": len(run.get("items") or []) if not run.get("scope") else None,
    }
    items = run.get("items") or []
    scope = run.get("scope")
    if scope or not items:
        scope = scope or {"scope_type": "root"}
        name, path = lookup(scope)
        if run.get("processing_plan_id"):
            issues = any(item.get("status") in PROBLEMS for item in items)
            status = "partial" if run_status == "done" and issues else run_status
            stage = run["operation"]
            yield {**common, "id": run["id"], "scope": scope, "kind": scope["scope_type"],
                   "processing_plan_id": run["processing_plan_id"], "target": run["processing_source"], "location": path, "path": None,
                   "tool": run["tool_label"], "file_count": run["total"], "status": status,
                   "updated_at": run.get("finished_at") or run.get("started_at") or run["created_at"],
                   "stages": {stage: {"status": status, "processor": run["tool_id"]}}}
            return
        if run.get("workflow") == "scan":
            scan = run["scan"]
            status = "partial" if run_status == "error" and scan.get("files") else run_status
            yield {**common, "id": run["id"], "scope": scope, "kind": "root", "tool": run["tool_label"],
                   "target": name, "location": scan["source"], "path": None, "file_count": scan.get("files", 0),
                   "status": status, "updated_at": run.get("finished_at") or scan.get("updated_at") or run["created_at"],
                   "stages": {"scan": {"status": status, "processor": None}}}
            return
        synthesis = run.get("processor_kind") in {"synthesis", "synthesizer"} or any(item.get("synthesis") for item in items)
        stage = run.get("operation") or ("synthesis" if synthesis else "enrichment")
        has_stage = run.get("tool_id") or run.get("study_question")
        yield {**common, "id": run["id"], "scope": scope, "kind": scope["scope_type"], "tool": process_name(run, {stage: True}),
               "target": name, "location": path, "path": None,
               "file_count": (run.get("batch_progress") or {}).get("documents", common["file_count"]),
               "status": run_status, "updated_at": run.get("finished_at") or run.get("started_at") or run["created_at"],
               "stages": {stage: {"status": run_status, "processor": run.get("tool_id")}} if has_stage else {}}
        return
    index = embedding_sets(run)
    full_index = run.get("tool_label") == "Full index rebuild"
    synthetic = full_index or run.get("tool_label") == "Embed selected files"
    source_tree = (run.get("selection") or {}).get("source_tree") or (run.get("options") or {}).get("source_tree")
    collection_id = run.get("collection_id") or (run.get("options") or {}).get("collection_id")
    group_scope = ({"scope_type": "collection", "collection_id": collection_id} if collection_id
                   else {"scope_type": "root"} if full_index else None)
    configured = requested_stages(run)
    combined = {stage: set() for stage in STAGE_LABELS} if source_tree or group_scope else None
    has_issues = False
    for ordinal, item in enumerate(items):
        row = file_row(run, common, ordinal, item, index, configured, synthetic)
        stages, disposition = row["stages"], row["status"]
        if combined is not None:
            for stage, data in stages.items():
                combined[stage].add((data["status"], data["processor"]))
            has_issues |= disposition in PROBLEMS
        yield row
    if combined is not None:
        stages = _combined_stages(combined)
        aggregate = {
            **common, "path": None, "status": "partial" if run_status == "done" and has_issues else run_status,
            "updated_at": run.get("finished_at") or run.get("started_at") or run["created_at"],
            "stages": stages, "tool": process_name(run, configured, stages),
        }
        if group_scope:
            name, path = lookup(group_scope)
            yield {**aggregate, "id": run["id"], "kind": group_scope["scope_type"],
                   "scope": group_scope, "target": name, "location": path}
        if source_tree:
            name = source_tree.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
            yield {**aggregate, "id": f"{run['id']}:tree", "kind": "folder",
                   "scope": None, "target": name or "/", "location": source_tree}


# Search the friendly labels as well as the persisted machine status.
STATUS_TERMS = {
    "error": "failed", "partial": "completed with issues", "done": "completed",
    "metadata_only": "added without text", "reused": "reused",
}


def _matches(row, needle):
    values = (row["target"], row["location"], row["tool"], row["tool_id"], row["run_id"],
              row["status"], STATUS_TERMS.get(row["status"]))
    if any(needle in str(value or "").casefold() for value in values):
        return True
    for name, step in row["stages"].items():
        if any(needle in str(value).casefold() for value in (
            name, STAGE_LABELS.get(name, "") if name != "synthesis" else "", step.get("processor") or "",
            step["status"], STATUS_TERMS.get(step["status"], ""),
        )):
            return True
    return False


def _group_id(row):
    """Use stable scope IDs or original paths, never the displayed basename."""
    scope = row["scope"] or {}
    kind = row["kind"]
    target = (scope.get("collection_id") or scope.get("folder_id") or scope.get("file_id")
              or scope.get("scope_id") or row["path"] or row["location"] or row["id"])
    if kind == "root":
        target = scope.get("selection") or "root"
    # Equal content may have multiple originals. Keep each independently selectable.
    if row.get("processing_plan_id"):
        # A trial and its remainder are disjoint, independently retryable runs.
        target = row["run_id"]
    key = [kind, target, row["path"], row["tool_id"] or row["tool"]]
    return sha256(json.dumps(key).encode()).hexdigest()[:32]


def _visible_rows(rows, view, group):
    if view == "history" and not group:
        yield from rows
        return
    latest = {}
    for row in rows:
        if row["run_status"] in ACTIVE:
            if not group:
                yield row
            continue
        key = _group_id(row)
        if group:
            if key == group:
                yield row
            continue
        previous = latest.get(key)
        if previous is None:
            latest[key] = row
            continue
        count = previous.get("attempts", 1) + 1
        if (row["created_at"], row["id"]) > (previous["created_at"], previous["id"]):
            latest[key] = row
        latest[key].update(group=key, attempts=count)
    yield from latest.values()


def disposition_for(row, stage):
    # A stage filter narrows both counts and disposition to that step.
    status = row["status"] if stage == "all" else row["stages"][stage]["status"]
    if row["status"] == "paused" and status in ACTIVE:
        status = "paused"
    bucket = ("active" if status in ACTIVE else "failed" if status in PROBLEMS
              else "cancelled" if status == "cancelled" else "skipped" if status == "skipped" else "completed")
    return status, bucket


ranks = {status: index for index, status in enumerate(ORDER)}


def sort_key(row, sort):
    if sort == "work":
        # Keep unfinished work visible, then show history by recency, including successful retries.
        return (-ranks[row["status"]] if row["status"] in ACTIVE else -len(ORDER),
                row["updated_at"], row["id"])
    if sort in {"status", "priority"}:
        value = ranks.get(row["status"], len(ORDER))
    elif sort in STAGE_LABELS:
        value = ranks.get(row["stages"].get(sort, {}).get("status"), len(ORDER))
    else:
        value = row["updated_at" if sort == "updated" else sort].casefold()
    return value, row["updated_at"], row["id"]

def queue_page(
    runs: Iterable, lookup: Callable, *,
    kind: ScopeKind, disposition: Disposition, query: str,
    sort: QueueSort, descending: bool, offset: int, limit: int,
    stage_retries: bool = True, stage: Stage = "all", view: str = "history", group: str = "",
    scan_source: str | None = None,
) -> dict:
    """Sort and filter the entire history before returning one compact page."""
    counts = dict.fromkeys(("all", "active", "paused", "failed", "completed", "cancelled", "skipped"), 0)
    count = 0
    active = 0
    busy = 0
    needle = query.strip().casefold()

    scan_job = None

    def candidates():
        nonlocal active, busy, scan_job
        for run, durable in runs:
            active += int(run["status"] in ACTIVE)
            busy += int(run["status"] in BUSY)
            for row in _rows(run, durable, lookup, stage_retries=stage_retries):
                # Keep the current scan reachable even on a filtered page. Retrying
                # an older snapshot makes it the live job for this library again.
                if scan_source and "scan" in row["stages"] and row["location"] == scan_source:
                    if scan_job is None or (row["run_status"] in ACTIVE, row["updated_at"]) > (
                        scan_job["run_status"] in ACTIVE, scan_job["updated_at"]
                    ):
                        scan_job = {key: row[key] for key in ("run_id", "run_status", "updated_at", "file_count", "controls")}
                        scan_job["folders"] = run["scan"].get("folders", 0)
                if kind != "all" and row["kind"] != kind:
                    continue
                if stage != "all" and stage not in row["stages"]:
                    continue
                if needle and not _matches(row, needle):
                    continue
                yield row

    def matching():
        nonlocal count
        for row in _visible_rows(candidates(), view, group):
            status, bucket = disposition_for(row, stage)
            counts["all"] += 1
            counts[bucket] += 1
            if status == "paused":
                counts["paused"] += 1  # Paused remains a subset of active for v1 callers.
            if disposition not in {"all", bucket} and not (disposition == "paused" and status == "paused"):
                continue
            count += 1
            yield row

    def key(row):
        return sort_key(row, sort)

    # Keep the sort heap bounded by the requested page window.
    if descending or sort == "work":
        rows = nlargest(offset + limit, matching(), key=key)
    else:
        rows = nsmallest(offset + limit, matching(), key=key)
    result = {"rows": rows[offset:], "total": count, "active_runs": active, "busy_runs": busy, "counts": counts}
    if scan_source:
        result["scan_job"] = scan_job
    return result
