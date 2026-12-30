"""Core Q&A orchestration over the same frozen inputs and Queue as scope tools."""

from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from osii.domain.artifacts.products import product_input_state, product_path
from osii.domain.processing import jobs
from osii.domain.processing.scope_batches import BatchLimits
from osii.domain.processing.scope_batches_local import LocalBatchStorage, prepare_batches
from osii.domain.scopes.membership import list_scope_file_ids
from osii.rag.strategies import comprehensive as strategy
from . import coverage, model, review

LIMITS = BatchLimits(characters=16_000, documents=1)
TITLE = "Document Q&A · Comprehensive analysis"


class QuestionStudy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["question"]


def _digest(scope, question, target, sources, method):
    return sha256(json.dumps([scope, question, target["fingerprint"], sources, asdict(method),
                              LIMITS.characters], sort_keys=True).encode()).hexdigest()


def _prepare(root, scope, storage=None):
    members = sorted(set(list_scope_file_ids(root, scope)))
    summary, sources = prepare_batches(root, members, LIMITS, "question", storage)
    if not summary["map_batches"]:
        raise ValueError("No saved text in this source. Read the files in Intake & Setup first.")
    return summary, sources


def offer(root, scope, question, target, method=strategy.DEFAULT):
    """Local review only. No question, evidence or chat history goes to a model."""
    summary, sources = _prepare(root, scope)
    sections = summary["map_batches"]
    return {
        "study": {"kind": "question"}, "documents": len(sources),
        "membership": _digest(scope, question, target, sources, method),
        "characters": summary["text_characters"], "missing": summary["documents_without_text"],
        "sections": sections, "combine_calls": method.combine_calls(sections),
    }


def start(root, scope, question, target, membership, method=strategy.DEFAULT):
    run_id = uuid4().hex
    storage = LocalBatchStorage(root, run_id)
    destination = storage.directory
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as staging:
        # Publish a complete snapshot only if it still matches the reviewed offer.
        storage.directory = Path(staging) / "inputs"
        storage.directory.mkdir()
        summary, sources = _prepare(root, scope, storage)
        if _digest(scope, question, target, sources, method) != membership:
            raise ValueError("The selected documents, question or model changed. Review the analysis again.")
        storage.save_header({
            "scope": scope, "source_inputs": sources, "summary": summary,
            "levels": {"map:0": summary["map_batches"]}, "version": method.version,
            "study": {"kind": "question", "question": question, "target": target, "membership": membership},
        })
        storage.directory.rename(destination)
    path = product_path(root, scope, coverage.filename(run_id))
    run = jobs.create_run_record([path], root, root, osii_root=root, run_id=run_id)
    run.update(
        status="queued", workflow="tool", tool_label=TITLE, operation="analysis",
        study_question=question, scope=scope, control_state="running", batch_progress=summary,
        model_targets={"chat": {"alias": target["alias"], "model": target["model"], "endpoint": target["host"]}},
    )
    run["items"][0]["display"] = TITLE
    jobs.save_run(run)
    jobs.enqueue_run(run_id, {"job_kind": "tool", "batch_version": 1, "osii_store": str(root), "scope": scope})
    return {"run_id": run_id, "status": "queued", "scope": scope, "input_summary": summary}


def _ask(storage, spec):
    def call(instruction, data, schema, validate):
        def check(reply):
            try:
                return validate(reply)
            except ValueError as exc:
                raise model.InvalidReply(str(exc)) from exc
        return review.checkpoint(storage, spec, instruction, data, schema, check)
    return call


def _answer(storage, method, ask, question, documents):
    """Every finding enters a bounded group. No top-k retrieval or corpus-wide row cap."""
    totals = coverage.totals(documents)
    items = []
    for number, doc in enumerate(sorted(documents, key=lambda d: d["filename"].casefold()), 1):
        for section in doc["results"]:
            findings = section["findings"]
            if findings:
                items.append({"document": number, "filename": doc["filename"], "findings": findings,
                              "refs": [f["ref"] for f in findings]})
    if not items:
        return "The model found no supporting passages in the examined text. This does not establish absence."
    total = method.combine_calls(len(items))
    completed = 0
    while True:
        groups = method.groups(items)
        final = len(groups) == 1
        items = []
        for group in groups:
            if jobs.honor_run_control(storage.run_id):
                return None
            review.progress(storage, "Writing answer" if final else "Combining findings", completed, total)
            items.append(method.combine(ask, question, group, totals, final))
            completed += 1
        if final:
            return items[0]["summary"]


def _verify_snapshot(storage, sources):
    """Verify frozen windows against the approved manifest before any remote call."""
    rows = iter(storage.rows("map", 0))
    for source in sources:
        if not source["has_text"]:
            continue
        digest, offset = sha256(), 0
        for _ in range(source["sections"]):
            row = next(rows, None)
            if not row or len(row["inputs"]) != 1:
                raise ValueError("Missing saved section. Review the analysis again.")
            doc = row["inputs"][0]
            if (doc["file_id"] != source["file_id"] or doc["filename"] != source["filename"]
                    or doc["char_start"] != offset or doc["char_end"] != offset + len(doc["text"])):
                raise ValueError("Saved section changed. Review the analysis again.")
            offset = doc["char_end"]
            digest.update(doc["text"].encode())
        if offset != source["full_chars"] or digest.hexdigest() != source["source_sha256"]:
            raise ValueError("Saved text changed. Review the analysis again.")
    if next(rows, None) is not None:
        raise ValueError("Unexpected saved section. Review the analysis again.")


def execute_review(storage, header, method=strategy.DEFAULT):
    run_id, root = storage.run_id, storage.root
    spec, sources = header["study"], header["source_inputs"]
    target, question = spec["target"], spec["question"]
    if method.version != header["version"] or spec["membership"] != _digest(
            header["scope"], question, target, sources, method):
        raise ValueError("The review method or saved inputs changed. Review the analysis again.")
    if model.destination(root, target["alias"]) != target:
        raise ValueError("The model connection changed. Restore it to resume this analysis.")
    _verify_snapshot(storage, sources)
    ask = _ask(storage, spec)
    storage.reconcile()
    run = jobs.get_run(run_id)
    run.pop("failed_document", None)
    run.update(status="running", started_at=run.get("started_at") or datetime.now(UTC).isoformat(),
               batch_progress=storage.summary(), study_progress=None)
    run["items"][0].update(status="running", current_step="Examining saved text")
    jobs.save_run(run)
    for row in storage.rows("map", 0, pending_only=True):
        if jobs.honor_run_control(run_id):
            return
        doc, = row["inputs"]
        try:
            findings = method.examine(ask, question, doc, row["ordinal"])
        except model.ModelFailure:
            if jobs.honor_run_control(run_id):
                return
            run = jobs.get_run(run_id)
            run["failed_document"] = doc["file_id"]
            jobs.save_run(run)
            raise
        storage.save_result(row["id"], {
            "file_id": doc["file_id"], "start": doc["char_start"], "end": doc["char_end"],
            "findings": findings,
        })
    if jobs.honor_run_control(run_id):
        return
    documents = coverage.ledger(storage, sources)
    summary = storage.summary()
    if (summary["completed_batches"] != summary["map_batches"]
            or summary["processed_characters"] != summary["text_characters"]
            or coverage.totals(documents)["examined"] != summary["documents_with_text"]):
        raise ValueError("Incomplete section coverage. Retry this analysis.")
    answer = _answer(storage, method, ask, question, documents)
    if answer is None or jobs.honor_run_control(run_id):
        return
    provenance = {
        "run_id": run_id, "batch_run_id": run_id, "scope": header["scope"], "inputs": sources,
        "member_ids": [d["file_id"] for d in sources], "input_summary": summary,
        "tool": "document-qa", "operation": "analysis", "version": method.version,
        "model_targets": {"chat": target}, "question": question, "answer": answer,
    }
    if product_input_state(root, header["scope"], {
        "current": "frozen", "revisions": [{"id": "frozen", "provenance": provenance}],
    }) != "current":
        raise ValueError("Scope input text or membership changed. Review the analysis again.")
    if jobs.honor_run_control(run_id):
        return
    with storage.guard():
        evidence = coverage.publish(root, documents, provenance)
    run = jobs.get_run(run_id)
    now = datetime.now(UTC).isoformat()
    run["items"][0].update(status="done", error=None, analysis=evidence, finished_at=now)
    run.update(completed=1, status="done", finished_at=now, error=None, error_phase=None,
               study_result={"model": target["model"], "evidence": evidence},
               study_progress={"phase": "Complete", "completed": 1, "total": 1})
    jobs.save_run(run)
