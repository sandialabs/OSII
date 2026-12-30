"""Run a reviewed plan in the normal worker, checkpointing every individual file."""

import json

from osii.domain.artifacts.products import read_product
from osii.domain.processing import jobs
from osii.domain.processing.file_methods import apply_method, resolve_method
from osii.domain.processing.file_products import _output, inspect_file, preview
from osii.domain.storage.job_store import JobOwnershipLost
from osii.processor_sdk.diagnostics import redact


def _published(root, fid, spec, run_id):
    """Recover the commit-to-queue gap without another external request."""
    kind = {"extractor": "extraction", "synthesizer": "synthesis", "enricher": "enrichment"}[spec["kind"]]
    operation = f"{run_id}:{fid}:{kind}"
    from osii.domain.storage.commits import document_commit_id
    receipt = root / "runs" / f"commit-{document_commit_id(fid, operation)}.json"
    if receipt.is_file():
        return json.loads(receipt.read_text(encoding="utf-8"))["receipt"]["result"]
    if kind != "extraction":
        path = _output(root / "objects" / fid, spec)
        if path.exists() and any(r.get("provenance", {}).get("run_id") == run_id
                                 for r in read_product(root, path)["revisions"]):
            return {}
    return None


def execute(job, root):
    run_id = job["run_id"]
    run = jobs.run_header(run_id)
    spec = job["payload"]["spec"]
    step, result_key = {
        "extractor": ("extraction", "extraction_variant_id"),
        "synthesizer": ("synthesizer", "synthesis"),
        "enricher": ("enricher", "enrichment"),
    }[spec["kind"]]
    try:
        method = resolve_method(spec["method"])
        current, config = method.resolve(root, spec["bindings"])
        if current["fingerprint"] != spec["fingerprint"]:
            raise ValueError("Model or processor settings changed. Restore them or review a new plan.")
    except Exception as exc:
        jobs.update_run_header(run, status="error", error=redact(str(exc)), finished_at=jobs._now())
        raise
    jobs.update_run_header(run, status="running", started_at=run.get("started_at") or jobs._now())
    jobs.append_log(run_id, f"{spec['label']} · {spec['method']} · {run['total']} files")
    for index, item in jobs.pending_items(run, run["total"]):
        if jobs.honor_run_control(run_id):
            return
        fid = item["file_id"]
        try:
            result = _published(root, fid, spec, run_id)
            if result is None:
                record = inspect_file(root, fid, item["source_relpath"], spec, spec["capabilities"])
                if not record.get("stamp") or record["stamp"] != item["stamp"]:
                    raise ValueError("The saved input or result changed. Review a new plan for this file.")
                if index < 5:
                    item["before"] = preview(root, fid, spec)
                item.update(status="running", error=None, started_at=jobs._now())
                item["steps"][step] = "running"
                jobs.save_item(run, index, item)
                result = apply_method(root, run_id, item, method, spec, config, spec["origins"], record.get("extra", {}))
            variant = result.get("variant_id")
            item[result_key] = variant or result.get("synthesis_rel") or spec["method"]
            if index < 5:
                item["after"] = preview(root, fid, spec, variant)
            item["note"] = " ".join(map(str, result.get("warnings", [])))[:500]
            item["steps"][step] = "done"
            item.update(status="done", error=None)
        except JobOwnershipLost:
            raise
        except Exception as exc:
            message = redact(str(exc)) or type(exc).__name__
            item.update(status="error", error=message)
            item["steps"][step] = "error"
            jobs.append_log(run_id, f"{item['display']} · {spec['method']} · {message}")
        item["finished_at"] = jobs._now()
        run["completed"] += 1
        jobs.save_item(run, index, item)
    if not jobs.honor_run_control(run_id):
        jobs.update_run_header(run, status="done", file_processing_status="done", error=None, retry_stage=None, finished_at=jobs._now())
        jobs.append_log(run_id, "Finished processing the selected files.")
