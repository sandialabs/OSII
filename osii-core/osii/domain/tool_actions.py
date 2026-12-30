"""Capability catalog and durable, bounded tool execution owned by Core."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path

from osii.expert_context import frozen_scope_context
from osii.processor_sdk import processor_operation
from osii.domain.processing.processor_actions import enricher_action
from osii.configuration import load_models_config, model_connection, resolve_tool_models
from osii.domain.artifacts.products import product_provenance, validate_scope
from osii.domain.processing.jobs import (
    append_log,
    create_run_record,
    enqueue_run,
    get_run,
    save_run,
)
from osii.domain.document_metadata import METADATA_ENRICHER
from osii.domain.processor_settings import merged_processor_settings
from osii.domain.storage.atomic import atomic_write_text
from osii.enrichment.common import frozen_scope_inputs, snapshot_scope
from osii.enrichment.registry import get_enrichers, resolve_enricher

_BINDINGS = ContextVar("tool_model_bindings", default=None)


@contextmanager
def frozen_method_models(processor, bindings, context):
    token = _BINDINGS.set((processor, bindings, context))
    try:
        yield
    finally:
        _BINDINGS.reset(token)


def frozen_bindings(processor: str) -> dict | None:
    value = _BINDINGS.get()
    return value[1] if value and value[0] == processor else None


def frozen_expert_context(processor: str) -> tuple[bool, str | None]:
    value = _BINDINGS.get()
    return (True, value[2]) if value and value[0] == processor else (False, None)


def _fingerprint(value: dict | None) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def model_choices(root: Path) -> dict:
    configuration = load_models_config(root)
    models = [
        {
            "id": name,
            "label": f"{connection.get('model') or name} · {name}",
            "capabilities": connection.get("capabilities", []),
        }
        for name in configuration.get("models", {})
        if (connection := model_connection(name, root))
    ]
    return {"models": models, "defaults": configuration.get("defaults", {})}


def tool_catalog(root: Path) -> dict:
    from osii.domain.processing.table_analysis import MAX_TABLE_BYTES
    from osii.domain.processing.scope_batches import method_limits

    methods = []
    for enricher in get_enrichers():
        descriptor = enricher.describe()
        outputs = descriptor.get("capabilities", {}).get("output_kinds", [])
        operation = processor_operation(descriptor, "enricher")
        table = descriptor.get("input_product") == "table"
        action = enricher_action(descriptor)
        try:
            bindings = resolve_tool_models(
                enricher.name, descriptor.get("model_requirements") or {}, root
            )
            error = None
        except ValueError as exc:
            bindings, error = {}, str(exc)
        try:
            limits = method_limits(descriptor, {}) if not table else None
        except ValueError as exc:
            error = str(exc)
            limits = method_limits({}, {})
        methods.append(
            {
                "id": enricher.name,
                "action": action,
                "operation": operation,
                "label": descriptor.get("display_name", enricher.name),
                "description": descriptor.get("description") or "",
                "version": descriptor.get("version"),
                **({"system_prompt": descriptor["system_prompt"]} if descriptor.get("system_prompt") else {}),
                "scopes": descriptor.get("capabilities", {}).get("scope_types")
                or ["object", "folder", "collection", "root"],
                "inputs": ["table"] if table else ["text"],
                "outputs": outputs,
                "config_schema": descriptor.get("config_schema") or {},
                "model_requirements": descriptor.get("model_requirements") or {},
                "bindings": bindings,
                "configuration_error": error,
                "limits": {"documents": 0, "characters": 0, "bytes": MAX_TABLE_BYTES} if table else {"documents": limits.documents, "characters": limits.characters},
                "batching": None if table else {"whole_scope": True, "documents": limits.documents, "characters": limits.characters, "reduction": descriptor.get("capabilities", {}).get("batch_reduction", "partitioned")},
                "execution": "scope",
                "resume": "frozen-inputs",
            }
        )
    from osii.extraction.registry import get_extractors
    from osii.synthesis.registry import get_synthesizers
    from osii.synthesis.collection.firstn import CollectionFirstNSynthesizer
    from osii.processors.remote import discover_remote_processors

    descriptors = [("extractor", item.describe()) for item in get_extractors()]
    descriptors += [("synthesizer", item.describe()) for item in get_synthesizers()]
    descriptors.append(("synthesizer", {
        **CollectionFirstNSynthesizer().describe(),
        "capabilities": {"scope_types": ["collection"]},
    }))
    descriptors += [
        (item["kind"], item)
        for item in discover_remote_processors()
        if item.get("kind") != "enricher"
    ]
    for kind, descriptor in descriptors:
        identity = descriptor.get("name")
        if not identity or any(item["id"] == identity for item in methods):
            continue
        capabilities = descriptor.get("capabilities") or {}
        methods.append(
            {
                "id": identity,
                "operation": processor_operation(descriptor, kind),
                "label": descriptor.get("display_name", identity),
                "version": descriptor.get("version"),
                "action": {
                    "extractor": "text.read",
                    "synthesizer": "summary.write",
                    "embedder": "embedding.build",
                }.get(kind, "analyze"),
                "scopes": capabilities.get("scope_types") or ["object"],
                "inputs": ["source" if kind == "extractor" else "text"],
                **(
                    {"source_types": {
                        "file_extensions": capabilities.get("file_extensions") or [],
                        "media_types": capabilities.get("media_types") or [],
                    }}
                    if kind == "extractor"
                    else {}
                ),
                "outputs": capabilities.get("output_kinds") or [],
                "config_schema": descriptor.get("config_schema") or {},
                "model_requirements": descriptor.get("model_requirements") or {},
                "bindings": {},
                "configuration_error": None,
                "execution": "intake",
                "resume": "per-document",
                "limits": {"documents": 10000, "characters": 0},
            }
        )
    return {
        "library_id": hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:20],
        "methods": methods,
        **model_choices(root),
    }


def resolve_scope_method(root: Path, processor: str, scope: dict, method_kind: str):
    if method_kind == "synthesis":
        from osii.domain.processing.standalone import SynthesisAction

        return SynthesisAction(root, processor, scope)
    if method_kind == "table":
        return resolve_enricher(processor, input_product="table")
    if method_kind != "enricher":
        raise ValueError("Unsupported scope operation")
    return resolve_enricher(processor)


def submit_tool(root: Path, payload: dict, *, method_kind: str = "enricher") -> dict:
    processor = str(payload.get("enricher_name") or "").strip()
    # Metadata is one typed suggestion per document. Partitioned table output
    # would discard its field evidence and bypass the document commit path.
    if payload.get("input_product") is not None:
        if method_kind != "enricher":
            raise ValueError("This method does not accept saved tables")
        method_kind = "table"
    if method_kind == "enricher" and processor != METADATA_ENRICHER:
        from osii.domain.processing.scope_batches_local import submit
        return submit(root, payload)
    if not processor:
        raise ValueError("Choose a tool method.")
    scope = validate_scope(payload.get("scope") or {})
    enricher = resolve_scope_method(root, processor, scope, method_kind)
    descriptor = enricher.describe()
    scopes = descriptor.get("capabilities", {}).get("scope_types")
    if scopes and scope["scope_type"] not in scopes:
        raise ValueError("This method does not support the selected scope.")
    bindings = resolve_tool_models(
        processor,
        descriptor.get("model_requirements") or {},
        root,
        payload.get("model_bindings") or {},
    )
    targets = {
        cap: {
            "alias": alias,
            "model": (model_connection(alias, root) or {}).get("model"),
            "endpoint_type": (model_connection(alias, root) or {}).get("type"),
        }
        for cap, alias in bindings.items()
    }
    config = merged_processor_settings(root, processor, payload.get("enricher_config"))
    validate_tool_config(descriptor.get("config_schema") or {}, config)
    operation = "synthesis" if method_kind == "synthesis" else processor_operation(descriptor, "enricher")
    if method_kind == "table":
        from osii.domain.processing.table_analysis import table_snapshot

        snapshot = table_snapshot(root, scope, payload["input_product"], descriptor, config)
    elif method_kind == "synthesis":
        from osii.domain.processing.standalone import synthesis_inputs

        snapshot = synthesis_inputs(root, scope)
    else:
        if scope["scope_type"] != "object":
            raise ValueError("Select one file for metadata suggestions.")
        snapshot = snapshot_scope(root, scope, max_documents=1, max_chars=24000, tail_chars=8000)
        from osii.domain.document_metadata import generated_metadata_product, read_manual_metadata_product

        revision, product = read_manual_metadata_product(root, scope["file_id"])
        if revision and generated_metadata_product(product):
            snapshot["supersedes_generated_metadata"] = revision
    # Freeze expert context at submission, too; retry must not pick up a changed scope note.
    from osii.expert_context import resolve_expert_context

    expert_context = resolve_expert_context(root, scope, payload.get("expert_context"))
    from osii.domain.artifacts.enrichment_artifacts import _scope_enrichment_dir

    scope_directory = _scope_enrichment_dir(root, scope)[1]
    scope_path = (
        scope_directory if scope["scope_type"] == "folder" else scope_directory.parent
    )
    run = create_run_record([scope_path], root, root, osii_root=root)
    run.update(
        status="queued",
        workflow="tool",
        tool_id=processor,
        tool_action=enricher_action(descriptor) if method_kind == "enricher" else method_kind,
        operation=operation,
        tool_label=descriptor.get("display_name", processor),
        scope=scope,
        model_bindings=bindings,
        model_targets=targets,
        input_summary={k: v for k, v in snapshot.items() if k not in {"documents", "table_input"}},
        control_state="running",
    )
    run["items"][0]["display"] = run["tool_label"]
    if scope["scope_type"] == "object":
        run["items"][0]["file_id"] = scope["file_id"]
    if method_kind in {"synthesis", "table"}:
        input_path = root / "state" / "job-inputs" / f"{run['id']}.json"
        atomic_write_text(input_path, json.dumps(snapshot))
        queued_snapshot = {"path": str(input_path.relative_to(root))}
    else:
        queued_snapshot = snapshot
    save_run(run)
    enqueue_run(
        run["id"],
        {
            "job_kind": "tool",
            "osii_store": str(root),
            "processor": processor,
            "method_kind": method_kind,
            "operation": operation,
            "descriptor_version": descriptor.get("version"),
            "descriptor_fingerprint": _fingerprint(descriptor),
            "scope": scope,
            "scope_path": str(scope_path),
            "document_paths": [
                str(root / "objects" / file_id) for file_id in snapshot["member_ids"]
            ],
            "snapshot": queued_snapshot,
            "config": config,
            "expert_context": expert_context,
            "bindings": bindings,
            "model_targets": targets,
            "model_fingerprints": {
                cap: _fingerprint(model_connection(alias, root))
                for cap, alias in bindings.items()
            },
        },
    )
    return {
        "run_id": run["id"],
        "status": "queued",
        "scope": scope,
        "enricher_name": processor,
        "model_bindings": bindings,
        "input_summary": run["input_summary"],
    }


def execute_tool(job: dict):
    if job["payload"].get("batch_version"):
        from osii.domain.processing.scope_batches_local import execute
        return execute(job)
    payload = job["payload"]
    root, run_id = Path(payload["osii_store"]), job["run_id"]
    run = get_run(run_id)
    if not run or run.get("control_state") in {
        "pause_requested",
        "cancel_requested",
        "paused",
        "cancelled",
    }:
        return
    marker = root / "state" / "tool-results" / f"{run_id}.json"
    try:
        if marker.is_file():
            result = json.loads(marker.read_text(encoding="utf-8"))
        else:
            enricher = resolve_scope_method(
                root,
                payload["processor"],
                payload["scope"],
                payload.get("method_kind", "enricher"),
            )
            snapshot = payload["snapshot"]
            if "path" in snapshot:
                snapshot = json.loads(
                    (root / snapshot["path"]).read_text(encoding="utf-8")
                )
            if _fingerprint(enricher.describe()) != payload.get(
                "descriptor_fingerprint"
            ):
                raise ValueError(
                    "This tool changed since submission. Start a new run to use the new version."
                )
            for cap, alias in payload["bindings"].items():
                if (
                    _fingerprint(model_connection(alias, root))
                    != payload["model_fingerprints"][cap]
                ):
                    raise ValueError(
                        "The selected model changed since submission. Start a new run to use it."
                    )
            run.update(
                status="running",
                started_at=run.get("started_at") or datetime.now(UTC).isoformat(),
            )
            run["items"][0]["status"] = "running"
            save_run(run)
            table = payload.get("method_kind") == "table"
            append_log(run_id, "Analyzing the saved table." if table else "Running tool on saved text inputs.")
            provenance = {
                "run_id": run_id,
                "tool": payload["processor"],
                "operation": payload.get("operation"),
                "version": payload.get("descriptor_version"),
                "scope": payload["scope"],
                "models": payload.get("model_targets", payload["bindings"]),
                **({"supersedes_generated_metadata": snapshot["supersedes_generated_metadata"]}
                   if snapshot.get("supersedes_generated_metadata") else {}),
                "member_ids": snapshot["member_ids"],
                **({"processing_revision": snapshot["processing_revision"]} if "processing_revision" in snapshot else {}),
                "inputs": [
                    {k: v for k, v in doc.items() if k not in {"text", "native_text"}}
                    for doc in snapshot["documents"]
                ],
            }
            token = _BINDINGS.set(
                (
                    payload["processor"],
                    payload["bindings"],
                    payload.get("expert_context"),
                )
            )
            try:
                with (
                    frozen_scope_inputs(root, payload["scope"], snapshot["documents"]),
                    product_provenance(provenance),
                    frozen_scope_context(
                        root, payload["scope"], payload.get("expert_context")
                    ),
                ):
                    if table:
                        from osii.domain.processing.table_analysis import analyze_table

                        result = analyze_table(root, job, enricher, snapshot)
                    else:
                        result = enricher.enrich(
                            osii_store=root,
                            scope=payload["scope"],
                            expert_context=payload.get("expert_context"),
                            enricher_config=payload["config"],
                        )
            finally:
                _BINDINGS.reset(token)
            if result.get("ok") is False:
                raise RuntimeError(result.get("error") or "Tool did not save a result")
            if result.get("fallback_failures"):
                append_log(run_id, f"Synthesis used fallback {result['actual_synthesizer']}; earlier failures: {'; '.join(result['fallback_failures'])}")
            atomic_write_text(marker, json.dumps(result))
        # Respect controls received while a provider request was in flight. The
        # saved result is reused on resume; it is never generated again.
        run = get_run(run_id)
        run["items"][0].update(
            status="done", enrichment=result.get("result"), error=None
        )
        if payload.get("operation") == "analysis":
            run["items"][0]["analysis"] = result.get("result")
        if payload.get("method_kind") == "synthesis":
            run["items"][0]["synthesis"] = result.get("result")
            if payload["scope"]["scope_type"] == "object":
                run["items"][0]["file_id"] = payload["scope"]["file_id"]
        run["completed"] = 1
        if run.get("control_state") not in {"pause_requested", "cancel_requested"}:
            run.update(
                status="done", error=None, finished_at=datetime.now(UTC).isoformat()
            )
        save_run(run)
        append_log(run_id, "Results saved.")
    except Exception as exc:
        run = get_run(run_id)
        if run:
            run.update(
                status="error",
                error=str(exc),
                error_phase="tool",
                finished_at=datetime.now(UTC).isoformat(),
            )
            run["items"][0].update(status="error", error=str(exc))
            save_run(run)
            append_log(run_id, f"Tool failed: {exc}")
        raise


def validate_tool_config(schema: dict, config: dict):
    properties = schema.get("properties") or {}
    for name in schema.get("required") or []:
        if name not in config and "default" not in properties.get(name, {}):
            raise ValueError(f"Set {name.replace('_', ' ')} in Options.")
    for name, value in config.items():
        prop = properties.get(name)
        if prop is None:
            if schema.get("additionalProperties") is False:
                raise ValueError(f"Unknown option: {name}")
            continue
        kind = prop.get("type")
        valid = {
            "integer": isinstance(value, int) and not isinstance(value, bool),
            "number": isinstance(value, (int, float)) and not isinstance(value, bool),
            "boolean": isinstance(value, bool),
            "string": isinstance(value, str),
            "array": isinstance(value, list),
            "object": isinstance(value, dict),
        }
        if kind in valid and not valid[kind]:
            raise ValueError(f"Invalid value for {name.replace('_', ' ')}")
        if isinstance(value, str) and (
            len(value.strip()) < prop.get("minLength", 0) or len(value) > prop.get("maxLength", len(value))
        ):
            raise ValueError(f"Check the length of {prop.get('title', name)}")
        if prop.get("enum") and value not in prop["enum"]:
            raise ValueError(f"Choose an available {name.replace('_', ' ')}")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if ("minimum" in prop and value < prop["minimum"]) or (
                "maximum" in prop and value > prop["maximum"]
            ):
                raise ValueError(
                    f"{name.replace('_', ' ')} is outside its allowed range"
                )
