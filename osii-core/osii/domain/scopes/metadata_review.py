"""Review the same saved fields as Analyze Library. Never open originals or call a model here."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from osii.domain.document_metadata import METADATA_ENRICHER, metadata_model
from osii.domain.read.catalog import load_files_catalog
from osii.domain.read.synthesis import get_suggested_metadata
from osii.domain.scopes.library_metadata import _saved_field, field_label, sidecar_file_properties

PAGE_SIZE = 100


def _review_row(root, document, field):
    file_id = document["file_id"]
    labels = get_suggested_metadata(root, file_id)
    value, (kind, processor) = _saved_field(field, labels, sidecar_file_properties(root, file_id))
    record = labels.get("document_metadata") or {}
    inferred = kind == "ai"
    suggestion = (record.get(field) or {}) if inferred else {}
    if not isinstance(value, str) or not value.strip():
        return None
    # A manual product is a reviewed snapshot, including any prefilled fields.
    # Queuing another suggestion for it would never change the visible result.
    reviewed = record.get("method") == "human"
    revision = json.dumps([file_id, field, labels, kind], sort_keys=True)
    return {
        **document,
        "value": field_label(field, value),
        "kind": kind,
        "processor": processor,
        "model": metadata_model(labels, field) if inferred else None,
        "evidence": suggestion.get("evidence"),
        "qualifier": suggestion.get("qualifier"),
        "reviewed": reviewed,
        "revision": sha256(revision.encode()).hexdigest() if inferred and not reviewed else None,
    }


def review_metadata(root: Path, field: str, *, label=None, model=None, only="all", offset=0):
    """A value drill-down includes file properties and edits. General review is AI-only."""
    from osii.domain.tool_actions import model_choices

    models = Counter()
    rows = []
    count = 0
    for doc in load_files_catalog(root):
        row = _review_row(root, doc, field)
        if not row:
            continue
        if label is not None:
            if row["value"] != label:
                continue
        elif row["kind"] != "ai":
            continue
        if only == "unquoted" and (row["evidence"] or row["kind"] != "ai"):
            continue
        # Older suggestions sometimes retain just the processor, without
        # the model ID. Keep those first passes selectable as a group too.
        previous = row["model"] or row["processor"]
        if previous:
            models[previous] += 1
        if model and previous != model:
            continue
        if offset <= count < offset + PAGE_SIZE:
            rows.append(row)
        count += 1
    choices = model_choices(root)
    return {
        "items": rows, "total": count, "limit": PAGE_SIZE,
        "previous_models": dict(models.most_common()),
        "models": [m for m in choices["models"] if "chat" in m["capabilities"]],
        "default_chat": choices["defaults"].get("chat"),
    }


def queue_metadata(root: Path, field: str, model: str, selected: dict[str, str]):
    """Recheck the preview, then submit ordinary independently retryable file jobs."""
    from osii.domain.tool_actions import submit_tool

    docs = {doc["file_id"]: doc for doc in load_files_catalog(root) if doc["file_id"] in selected}
    queued, failed = [], []
    for file_id, revision in selected.items():
        try:
            row = _review_row(root, docs[file_id], field) if file_id in docs else None
            if not row or not row["revision"] or revision != row["revision"]:
                raise ValueError("The file or its metadata changed. Reopen the review before retrying.")
            result = submit_tool(root, {
                "scope": {"scope_type": "object", "file_id": file_id},
                "enricher_name": METADATA_ENRICHER,
                "model_bindings": {"chat": model},
            })
            queued.append({"file_id": file_id, "run_id": result["run_id"]})
        except (KeyError, ValueError, RuntimeError, OSError) as exc:
            failed.append({"file_id": file_id, "error": str(exc)})
    return {"queued": queued, "failed": failed}
