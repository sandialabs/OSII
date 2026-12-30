"""Adapters for one durable operation per document. No queue or UI dependencies."""

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from osii.configuration import model_connection, resolve_tool_models
from osii.domain.artifacts.enrichment_artifacts import _variant_basename
from osii.domain.artifacts.products import product_provenance
from osii.domain.document_metadata import METADATA_ENRICHER
from osii.domain.processor_settings import merged_processor_settings
from osii.domain.tool_actions import frozen_method_models, model_choices, validate_tool_config
from osii.enrichment.common import frozen_scope_inputs, snapshot_scope
from osii.enrichment.registry import local_enrichers
from osii.expert_context import frozen_scope_context, resolve_expert_context
from osii.extraction.registry import get_extractors
from osii.processors.remote import RemoteEnricher, RemoteExtractor, RemoteSynthesizer, discover_remote_processors
from osii.model_gateway_tokens import connection_fingerprint, gateway_destination
from osii.processor_sdk import processor_operation
from osii.synthesis.file.firstn import FirstNSynthesizer


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


@dataclass
class FileMethod:
    descriptor: dict
    implementation: object
    kind: str
    output: str

    @property
    def name(self):
        return self.descriptor["name"]

    @property
    def label(self):
        return self.descriptor.get("display_name") or self.name

    @property
    def requirements(self):
        return self.descriptor.get("model_requirements") or {}

    def resolve(self, root, bindings):
        aliases = resolve_tool_models(self.name, self.requirements, root, bindings)
        config = merged_processor_settings(root, self.name, {})
        validate_tool_config(self.descriptor.get("config_schema") or {}, config)
        targets, destinations = {}, {}
        for capability, alias in aliases.items():
            connection = gateway_destination(model_connection(alias, root) or {})
            destinations[capability] = connection_fingerprint(connection)
            targets[capability] = {"alias": alias, "model": connection.get("model"),
                                   "endpoint_type": connection.get("type")}
        fingerprint = digest([self.descriptor, config, targets, destinations])
        return {"method": self.name, "label": self.label, "kind": self.kind, "output": self.output,
                "operation": processor_operation(self.descriptor, self.kind).value,
                "bindings": aliases, "targets": targets, "destinations": destinations, "fingerprint": fingerprint}, config


def available_methods():
    # Legacy in-process examples predate the SDK output contract.
    legacy = {"stats_keywords": "keywords", "noun_adjective_ngrams": "keywords", "entity_candidates": "entities"}
    for tool in local_enrichers():
        if tool.name in legacy:
            yield FileMethod(tool.describe(), tool, "enricher", legacy[tool.name])
    basic = FirstNSynthesizer()
    yield FileMethod(basic.describe(), basic, "synthesizer", "summary")
    for reader in get_extractors():
        if reader.name == "native_text":
            yield FileMethod(reader.describe(), reader, "extractor", "text")

    seen = set()
    for descriptor in discover_remote_processors():
        if descriptor["name"] in seen:
            continue
        seen.add(descriptor["name"])
        kind = descriptor["kind"]
        caps = descriptor.get("capabilities") or {}
        outputs = caps.get("output_kinds") or []
        scopes = caps.get("scope_types") or []
        if ("object" not in scopes and (kind != "extractor" or scopes)) or descriptor.get("input_product"):
            continue
        if kind == "extractor" and (caps.get("file_extensions") or caps.get("media_types")):
            yield FileMethod(descriptor, RemoteExtractor(descriptor), kind, "text")
        elif kind == "synthesizer" and outputs == ["summary"]:
            yield FileMethod(descriptor, RemoteSynthesizer(descriptor), kind, "summary")
        elif kind == "enricher" and len(outputs) == 1 and outputs[0] != "wiki_markdown":
            try:
                _variant_basename(outputs[0], descriptor["name"])
            except ValueError:
                continue
            yield FileMethod(descriptor, RemoteEnricher(descriptor), kind, outputs[0])


def resolve_method(name):
    for method in available_methods():
        if method.name == name:
            return method
    raise ValueError("This processor is unavailable. Check Services and try again.")


def catalog(root):
    choices = model_choices(root)
    for model in choices["models"]:
        connection = model_connection(model["id"], root) or {}
        model["provider"] = connection.get("type")
        model["model"] = connection.get("model")
    methods = []
    for method in available_methods():
        try:
            spec, _ = method.resolve(root, {})
            bindings = spec["bindings"]
            error = None
        except ValueError as exc:
            bindings, error = {}, str(exc)
        methods.append({"id": method.name, "label": method.label, "kind": method.kind,
                        "output": method.output, "requirements": method.requirements,
                        "bindings": bindings, "error": error})
    return {**choices, "methods": methods}


@contextmanager
def execution_context(root, scope, spec, run_id, docs, extra):
    context = resolve_expert_context(root, scope, None)
    provenance = {
        "run_id": run_id, "tool": spec["method"], "operation": spec["operation"],
        "models": spec["targets"], "processing_method": spec["fingerprint"],
        "processing_destinations": spec["destinations"],
        "inputs": [{k: v for k, v in doc.items() if k != "text"} for doc in docs], **extra,
    }
    with (frozen_method_models(spec["method"], spec["bindings"], context),
          frozen_scope_inputs(root, scope, docs), frozen_scope_context(root, scope, context),
          product_provenance(provenance)):
        yield context


def apply_method(root, run_id, item, method, spec, config, origins, extra):
    fid = item["file_id"]
    scope = {"scope_type": "object", "file_id": fid}
    if method.kind == "extractor":
        with execution_context(root, scope, spec, run_id, [], extra) as context:
            return read_original(root, run_id, item, method, spec, config, origins, context)

    metadata = method.name == METADATA_ENRICHER
    # Only the metadata processor consumes excerpts. Never silently shorten text for a new method.
    snapshot = snapshot_scope(root, scope, max_documents=1,
                              max_chars=24000 if metadata else 1_000_000, tail_chars=8000 if metadata else 0)
    if snapshot["truncated_documents"] and not metadata:
        raise ValueError("Text exceeds the per-file limit. Use a whole-scope processing tool.")
    docs = snapshot["documents"]
    with execution_context(root, scope, spec, run_id, docs, extra) as context:
        if method.kind == "synthesizer":
            result = method.implementation.synthesize(osii_store=root, file_id=fid,
                expert_context=context, synthesizer_config=config)
        else:
            result = method.implementation.enrich(osii_store=root, scope=scope,
                expert_context=context, enricher_config=config)
    if result.get("error") or result.get("ok") is False:
        raise ValueError(result.get("error") or "The processor did not save a result.")
    if snapshot["truncated_documents"]:
        result.setdefault("warnings", []).append("Metadata used the first 16,000 and last 8,000 characters.")
    return result


def read_original(root, run_id, item, method, spec, config, origins, context):
    from osii.domain.artifacts.extraction_variants import extract_document_variant
    from osii.domain.artifacts.source_files import get_source_file_path
    from osii.domain.catalog_db import upsert_document
    from osii.domain.file_visibility import excluded_source, managed_roots
    from osii.domain.processing.extractor_selection import require_source_type
    from osii.domain.processing.pathing import external_catalog_path
    from osii.processor_sdk.diagnostics import retry_file_access

    fid = item["file_id"]
    shared, upload = (Path(value).resolve() for value in origins)
    source = retry_file_access(lambda: get_source_file_path(root, shared, upload, fid))
    if not source:
        raise ValueError("Original unavailable. Reconnect the library and retry.")
    source = source.resolve()
    # Direct picks outside the root have a canonical catalog path and a
    # content-verified source hint. Never accept a new path from the caller.
    external = item["source_relpath"] == external_catalog_path(source)
    if excluded_source(source, managed_roots(root)) or not (
        source.is_relative_to(shared) or source.is_relative_to(upload) or external
    ):
        raise ValueError("The original is outside this library.")
    require_source_type(source, method.descriptor["capabilities"], method.name)

    def dispatch(**kwargs):
        kwargs.pop("extractor_name")
        return method.implementation.extract(**kwargs)

    volume = (upload if source.is_relative_to(upload) else shared).parent
    result = extract_document_variant(extractor_name=method.name, source_path=source, data_volume_root=volume,
        osii_root=root, expert_context=context, extractor_config=config, make_primary=False, dispatcher=dispatch,
        operation_id=f"{run_id}:{fid}:extraction", expected_file_id=fid,
        processing_provenance={"run_id": run_id, "processing_method": spec["fingerprint"], "models": spec["targets"]})
    upsert_document(root, fid)
    if result.get("error"):
        raise ValueError(result["error"])
    return result
