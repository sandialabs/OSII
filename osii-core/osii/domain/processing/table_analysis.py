"""Core owns table selection, the frozen request and publication of findings."""

import hashlib
import json
from pathlib import Path

from osii.domain.artifacts.products import (
    check_input_product,
    current_product_provenance,
    product_path,
    product_provenance,
    publish_product,
)
from osii.domain.processing.jobs import queue_job_write
from osii.domain.processing.scope_batches import request_scope
from osii.processor_sdk import EnrichmentRequest, TableArtifactData, TableInput
from osii.processors.remote import invoke_scope_processor

MAX_TABLE_BYTES = 4_000_000


def table_snapshot(root: Path, scope: dict, selection: dict, descriptor: dict, config: dict) -> dict:
    """One complete table per call. Never compute totals over a silent sample."""
    history = check_input_product(root, scope, selection)
    data = history["data"]
    if not isinstance(data, dict) or data.get("artifact_type") != "table":
        raise ValueError("Choose a saved table in this scope.")
    # Legacy tables can contain extra display fields. Send only the public shape.
    source = TableInput(
        filename=selection["filename"],
        revision=selection["revision"],
        data=TableArtifactData.model_validate({
            key: data[key] for key in TableArtifactData.model_fields if key in data
        }),
    )
    if len(source.model_dump_json().encode()) > MAX_TABLE_BYTES:
        raise ValueError("The selected table exceeds 4 MB. Choose a smaller table.")
    columns = {column.key for column in source.data.columns}
    schema = descriptor.get("config_schema") or {}
    for key, spec in schema.get("properties", {}).items():
        if "default" in spec:
            config.setdefault(key, spec["default"])
        if spec.get("format") == "table-column" and key in config and config[key] not in columns:
            raise ValueError(f"Choose {spec.get('title', key)} from the selected table.")
    return {
        "documents": [],
        "member_ids": [],
        "input_product": {**selection, "title": source.data.title, "rows": len(source.data.rows)},
        "table_input": source.model_dump(mode="json"),
    }


def analyze_table(root: Path, job: dict, tool, snapshot: dict) -> dict:
    payload = job["payload"]
    scope, source = payload["scope"], snapshot["input_product"]
    check_input_product(root, scope, source)
    request = EnrichmentRequest(
        request_id=job["run_id"],
        scope=request_scope(scope, []),
        config=payload["config"],
        expert_context=payload.get("expert_context"),
    )
    request.scope.metadata = {"table_input": snapshot["table_input"]}
    response = invoke_scope_processor(root, tool, request)
    if response.metadata.get("input_truncated"):
        raise ValueError("The processor skipped part of the table. No findings were saved.")

    # Reruns share history. Other tables, options and output IDs stay independent.
    provenance = {
        **current_product_provenance(),
        "input_product": source,
        "config": payload["config"],
        "warnings": response.warnings,
    }
    artifacts = []
    with queue_job_write(job["id"], job["worker_id"]), product_provenance(provenance):
        for artifact in response.artifacts:
            identity = json.dumps([source["filename"], payload["config"], artifact.id], sort_keys=True)
            digest = hashlib.sha256(identity.encode()).hexdigest()[:20]
            filename = f"finding-{digest}--{tool.name}.json"
            path = product_path(root, scope, filename)
            revision = publish_product(root, path, artifact.standard_data.model_dump(mode="json"))
            artifacts.append({"filename": filename, "revision": revision["id"]})
    return {"ok": True, "result": artifacts[0], "artifacts": artifacts, "warnings": response.warnings}


def sample_table_request(descriptor, request_id, config=None, context=None):
    """Small synthetic evidence for the explicit Test button only."""
    schema = descriptor.get("config_schema", {})
    options = dict(config or {})
    keys = ["lesson", "agency"]
    for key in schema.get("required", []):
        if schema.get("properties", {}).get(key, {}).get("format") == "table-column":
            options[key] = keys.pop(0) if keys else "lesson"
    scope_types = descriptor.get("capabilities", {}).get("scope_types") or ["root"]
    source = TableInput(
        filename="sample.json", revision="sample",
        data=TableArtifactData(
            title="Sample",
            columns=[{"key": "lesson", "label": "Lesson"}, {"key": "agency", "label": "Agency"}],
            rows=[{"lesson": "Check radios", "agency": "Transit"}],
        ),
    )
    return EnrichmentRequest(
        request_id=request_id,
        scope={"scope_type": scope_types[0], "scope_id": request_id,
               "metadata": {"table_input": source.model_dump(mode="json")}},
        config=options, model_context=context,
    )
