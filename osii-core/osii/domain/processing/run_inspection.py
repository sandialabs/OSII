"""Bound the dashboard's view of a run while preserving the full durable report."""

from collections import Counter
from typing import Literal
from pydantic import BaseModel, Field

from .queue_view import (
    embedding_sets, file_stages, file_status, process_name, requested_stages, run_actions,
)

FILE_PAGE = 25
ISSUE_PAGE = 5


class InspectionQuery(BaseModel):
    offset: int = Field(0, ge=0)
    issue_offset: int = Field(0, ge=0)
    failed_only: bool = False
    sort: Literal["input", "file", "status"] = "input"
    descending: bool = False
    query: str = Field("", max_length=240)


def _brief(value):
    text = str(value or "")
    return text if len(text) <= 640 else text[:640] + "… [see full report]"


def _problem(item, embedding, provider):
    problems = [
        {"processor": item.get(processor), "error": _brief(item[key])}
        for key, processor in (("extract_error", "extractor"), ("synthesis_error", "synthesizer"),
                               ("enrichment_error", "enricher")) if item.get(key)
    ]
    if embedding:
        problems.append({"processor": provider or "Embedding", "error": _brief(embedding)})
    if not problems or (item.get("error") and embedding and item["error"] != embedding):
        last = (item.get("diagnostics") or [{}])[-1]
        processor = " · ".join(str(last[k]) for k in ("phase", "processor") if last.get(k))
        problems.append({"processor": processor, "error": _brief(item.get("error") or "No error message recorded.")})
    return {"label": item.get("display") or item.get("file_id"), "path": item.get("source_relpath") or item.get("path"),
            "problems": problems}


def _row(item, stages, status):
    return {"label": item.get("display") or item.get("file_id"),
            "path": item.get("source_relpath") or item.get("path"), "status": status, "stages": stages,
            "note": _brief(item.get("note")), "seconds": item.get("duration_seconds")}


def inspect_run(run: dict, filters: InspectionQuery, *, durable_status=None, stage_retries=True, page=None) -> dict:
    """Compute whole-run counts and controls independently of the selected file page."""
    scoped = run.get("workflow") == "tool"
    items = run.get("items") or []
    summary = run.get("input_summary") or {}
    progress = run.get("indexing_progress") or {}
    index = embedding_sets(run)
    unreported = set(index[0])
    provider = (run.get("embedding_target") or {}).get("provider")
    processors = dict.fromkeys(name for name in (run.get("tool_id"), provider) if name)
    configured = requested_stages(run)
    query = filters.query.strip().casefold()
    rows, issues = [], []
    issue_count = matched = 0
    has_documents = can_requeue = False
    stages_done = Counter()
    weights = iter(page[0]) if page else None
    for item in items:
        weight = next(weights) if weights else 1
        file_id = item.get("file_id")
        has_documents |= bool(file_id)
        embedding = index[0].get(file_id)
        unreported.discard(file_id)
        stages = file_stages(run, item, index, configured) if not scoped else {}
        status = file_status(run, item, stages) if not scoped else item.get("status")
        failed = bool(item.get("error") or status in {"error", "partial"} or embedding)
        if failed:
            if not page and filters.issue_offset <= issue_count < filters.issue_offset + ISSUE_PAGE:
                issues.append(_problem(item, embedding, provider))
            issue_count += weight
        if scoped:
            continue
        if item.get("path") and (failed or (run["status"] == "error" and status == "blocked")):
            can_requeue = True
        for name, stage in stages.items():
            if stage["status"] in {"done", "reused"}:
                stages_done[name] += weight
            if stage.get("processor") and stage["status"] in {"running", "done", "error", "partial"}:
                processors[stage["processor"]] = None
        if page:
            continue
        if filters.failed_only and not failed:
            continue
        if query and not any(query in (item.get(k) or "").casefold() for k in ("display", "path", "source_relpath", "file_id")):
            continue
        if filters.offset <= matched < filters.offset + FILE_PAGE:
            rows.append(_row(item, stages, status))
        matched += 1

    if page:
        _, matched, selected, problems, missing = page
        for item in selected:
            stages = file_stages(run, item, index, configured)
            rows.append(_row(item, stages, file_status(run, item, stages)))
        issues = [_problem(item, index[0].get(item.get("file_id")), provider) for item in problems]
        unreported = set(missing)

    for file_id, error in index[0].items():
        if file_id in unreported:
            if filters.issue_offset <= issue_count < filters.issue_offset + ISSUE_PAGE:
                issues.append(_problem({"file_id": file_id}, error, provider))
            issue_count += 1

    batch = run.get("batch_progress")
    if scoped and not batch:
        members = summary.get("member_ids") or []
        matched = len(members)
        rows = [{"label": key, "status": "included", "stages": {}}
                for key in members[filters.offset:filters.offset + FILE_PAGE]]
    logs = run.get("logs") or []
    messages = list(dict.fromkeys(_brief(run[k]) for k in ("error", "indexing_error") if run.get(k)))
    if run["status"] == "error" and not messages and not issue_count:
        messages.append(_brief(logs[-1]) if logs else "The worker did not record an error message.")
    status = run["status"]
    controls = run_actions(run, durable_status or status, stage_retries=stage_retries)
    header = {k: run[k] for k in (
        "id", "status", "workflow", "processing_plan_id", "tool_id", "operation", "enricher_operation", "enricher_action",
        "created_at", "started_at", "finished_at", "completed", "total", "scan", "scope", "collection_id",
        "indexing_status", "error_phase", "model_targets", "batch_progress", "study_progress",
    ) if k in run}
    # Some Q&A runs record the final model only alongside the results.
    # Surface its identity without returning any of the result content.
    study_model = (run.get("study_result") or {}).get("model")
    if isinstance(study_model, str) and study_model and not header.get("model_targets"):
        header["model_targets"] = {"analysis": {"model": study_model}}
    return {
        "run": header, "title": process_name(run, configured), "study": bool(run.get("study_question")),
        "source_tree": (run.get("selection") or {}).get("source_tree"), "input_product": summary.get("input_product"),
        "has_documents": has_documents, "can_requeue": can_requeue,
        "controls": controls, "processors": list(processors)[:50], "log_count": run.get("_log_count", len(logs)),
        "messages": messages, "issue_count": issue_count, "issues": issues, "issue_limit": ISSUE_PAGE,
        "has_issues": bool(messages or issue_count or status in {"error", "partial"} or run.get("indexing_status") == "error"),
        "stage_counts": {name: stages_done[name] for name, requested in configured.items() if requested or stages_done[name]},
        "index_completed": progress.get("completed_documents"), "index_total": progress.get("total_documents"),
        "matched": matched, "limit": FILE_PAGE, "rows": rows,
    }


def log_page(run_id, logs, limit=None, before=None):
    if limit is None:
        return {"run_id": run_id, "logs": logs}
    end = min(before, len(logs)) if before is not None else len(logs)
    start = max(0, end - limit)
    return {"run_id": run_id, "logs": logs[start:end], "start": start, "end": end, "total": len(logs)}
