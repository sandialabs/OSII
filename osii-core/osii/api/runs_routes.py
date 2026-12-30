
from osii.processor_sdk.diagnostics import failure, retry_file_access, redact
from osii.domain.file_visibility import EXCLUDED_MESSAGE, excluded_source, managed_roots
from osii.domain.artifacts.products import product_provenance
from osii.processor_sdk import processor_operation
from osii.processors.pdf_pages import PAGE_OCR
from osii.domain.processing.processor_actions import builtin_enrichers, enricher_details, validate_file_method
from datetime import datetime, UTC
import errno
import hashlib
import os
from pathlib import Path
from osii.expert_context import resolve_expert_context
import sqlite3
import threading
from contextlib import closing
from functools import lru_cache, partial
from time import monotonic
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool
from osii.api.intake_routes import folder_tree, resolve_requested_path, require_library_source

from osii.domain.processing.capability_readiness import embedding_readiness
from osii.domain.catalog_db import connect_catalog, rebuild_catalog, upsert_document
from osii.domain.scopes.collections import add_documents_to_collection, create_collection, get_collection
from osii.domain.artifacts.extraction_variants import extract_document_variant, read_extraction_text
from osii.domain.artifacts.text_representations import get_preferred_text_representation
from osii.domain.processing.scan_selection import freeze, verify_source
from osii.domain.processing.scan_inventory import InventoryOrder, inventory_page
from osii.domain.processing.intake import (
    add_extractor_plan,
    add_processed_counts,
    expand_queue_to_files,
    parse_patterns,
)
from osii.domain.processing.jobs import (
    append_log,
    honor_run_control as _honor_run_control,
    control_run,
    can_resume_embeddings,
    create_run_record,
    configure_job_store,
    enqueue_run,
    enqueue_metadata_scan,
    get_run,
    list_queue_jobs,
    list_runs,
    queue_activity,
    queue_status_for_run,
    recover_stale_queue_jobs,
    save_run,
    save_item,
    pending_items,
    run_header,
    verified_sources,
    read_logs,
    update_run_header,
    worker_status,
)
from osii.domain.processing.intake_embeddings import run_with_embedding_progress
from osii.domain.processing.run_inspection import InspectionQuery
from osii.domain.processing import local_pages
from osii.domain.processing.queue_view import QueueQuery, scope_label
from osii.domain.processing.manifests import save_manifest
from osii.domain.processing.quick_intake import SIMPLE_FLOWS
from osii.domain.storage.root_descriptor import write_collection_synthesis, write_collection_toml
from osii.domain.storage.folders import folder_stats, get_or_create_folder_id, write_folder_manifest
from osii.domain.storage.synth import write_folder_synth_text
from osii.domain.storage.filesystem import filesystem_path, path_length_help, resolve_path
from osii.domain.storage.ids import compute_file_id
from osii.domain.storage.store import ensure_osii_store_layout
from osii.domain.processing.pathing import display_rel, source_relpath
from osii.domain.processor_settings import load_processor_settings, merged_processor_settings
from osii.domain.processing.extractor_selection import (
    active_extractor_overrides, active_extractor_routes, extractor_routes_path, has_default_reader,
)
from osii.extraction.common import init_doc_context, record_source_metadata
from osii.extraction.dispatcher import dispatch_extract
from osii.enrichment.registry import resolve_enricher
from osii.indexing.chunking import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    DEFAULT_CHUNKING_METHOD,
    validate_chunking_settings,
)
from osii.synthesis.file.firstn import FirstNSynthesizer
from osii.synthesis.file.recursive import RecursiveSynthesizer

router = APIRouter(prefix="/api", tags=["runs"])
_STAGING_LOCK = threading.Lock()


def _finish_item_timing(item: dict, started: datetime) -> None:
    finished = datetime.now(UTC)
    item["finished_at"] = finished.isoformat()
    item["duration_seconds"] = round(max(0.0, (finished - started).total_seconds()), 3)


def _stage_should_run(item: dict, stage: str, retry_stage: str | None) -> bool:
    status = item.get("steps", {}).get(stage)
    return status not in {"done", "reused"} and (
        status != "error" or retry_stage in {"all", stage}
    )




def _record_failure(run, index, item, exc, processor, phase):
    item.setdefault("diagnostics", []).append(
        failure(exc, processor=processor or "Core", phase=phase))
    save_item(run, index, item)


def load_parser_routes(config_path: Path) -> list[dict]:
    from osii.configuration import processors_path
    from osii.domain.processing.extractor_selection import load_extractor_routes

    return load_extractor_routes(config_path if config_path.exists() and config_path != processors_path() else None)


def choose_parser(path: Path, routes: list[dict]) -> str:
    return choose_parser_chain(path, routes)[0]


def choose_parser_chain(path: Path, routes: list[dict]) -> list[str]:
    suffix = path.suffix.lower()
    for route in routes:
        exts = route.get("extensions", [])
        if "*" in exts or suffix in [e.lower() for e in exts]:
            chain = [str(route["extractor"])]
            chain.extend(str(item) for item in route.get("fallbacks", []) if item)
            return list(dict.fromkeys(chain))
    return ["local.native-text"]


class FallbackSynthesizer:
    def __init__(self, names: list[str]) -> None:
        self.names = names

    def synthesize(self, **kwargs):
        failures: list[str] = []
        last_error = None
        for name in self.names:
            try:
                result = _get_one_synthesizer(name).synthesize(**kwargs)
                if failures:
                    result["fallback_failures"] = list(failures)
                    result["actual_synthesizer"] = name
                return result
            except Exception as exc:
                last_error = exc
                failures.append(f"{name}: {exc}")
        raise RuntimeError("All synthesis providers failed: " + "; ".join(failures)) from last_error


def _get_one_synthesizer(name: str):
    if name == "firstN":
        return FirstNSynthesizer()
    if name == "recursive":
        return RecursiveSynthesizer()
    from osii.processors.remote import RemoteSynthesizer, resolve_remote_processor
    return RemoteSynthesizer(resolve_remote_processor(name, "synthesizer"))


def get_synthesizer(name: str):
    configured = [item.strip() for item in os.getenv("OSII_SYNTHESIZER_FALLBACKS", "").split(",") if item.strip()]
    chain = list(dict.fromkeys([name, *configured]))
    return FallbackSynthesizer(chain)


def build_folder_artifacts(
    file_ids: dict[Path, str],
    data_volume_root: Path,
    shared_root: Path,
    osii_store: Path,
    root_folder_id: str,
    upload_root: Path | None = None,
    source_roots: list[Path] | None = None,
) -> tuple[int, int]:
    folders_to_docs: dict[str, list[Path]] = {}
    folders_to_subfolders: dict[str, set[Path]] = {}
    all_folders: set[Path] = {shared_root}
    boundaries: set[Path] = set()

    for file_path in file_ids:
        parent = file_path.parent
        all_folders.add(parent)
        roots = [shared_root, *(source_roots or [])]
        if upload_root is not None:
            roots.append(upload_root)
        matching_roots = [root for root in roots if file_path.is_relative_to(root)]
        if file_path.is_relative_to(shared_root):
            boundary = shared_root
        elif upload_root is not None and file_path.is_relative_to(upload_root):
            boundary = upload_root
        else:
            boundary = max(matching_roots, key=lambda root: len(root.parts)) if matching_roots else parent
        boundaries.add(boundary)

        cursor = parent
        while True:
            all_folders.add(cursor)
            if cursor == boundary:
                break
            if cursor.parent == cursor:
                break
            cursor = cursor.parent

    for folder in all_folders:
        folders_to_docs[str(folder)] = []
        folders_to_subfolders[str(folder)] = set()

    for file_path in file_ids:
        folders_to_docs[str(file_path.parent)].append(file_path)

    for folder in all_folders:
        if folder == shared_root:
            continue
        parent = folder.parent
        if str(parent) in folders_to_subfolders:
            folders_to_subfolders[str(parent)].add(folder)
    for boundary in boundaries:
        if not boundary.is_relative_to(shared_root):
            folders_to_subfolders[str(shared_root)].add(boundary)

    def folder_path(folder: Path) -> str:
        if folder.is_relative_to(shared_root):
            return "" if folder == shared_root else folder.relative_to(shared_root).as_posix()
        return source_relpath(folder, data_volume_root)

    folder_id_map: dict[str, str] = {}
    for folder in sorted(all_folders):
        relpath = folder_path(folder)
        if folder == shared_root:
            folder_id_map[str(folder)] = root_folder_id
        else:
            folder_id_map[str(folder)] = get_or_create_folder_id(osii_store, relpath)

    for folder in sorted(all_folders):
        folder_id = folder_id_map[str(folder)]
        relpath = folder_path(folder)
        path_hint = relpath

        direct_docs = folders_to_docs[str(folder)]
        direct_subfolders = sorted(list(folders_to_subfolders[str(folder)]), key=lambda p: p.name.lower())

        docs_payload = []
        for doc in sorted(direct_docs, key=lambda p: p.name.lower()):
            docs_payload.append(
                {
                    "source_relpath": source_relpath(doc, data_volume_root),
                    "file_id": file_ids[doc],
                }
            )

        subfolders_payload = []
        for sub in direct_subfolders:
            subfolders_payload.append(
                {
                    "folder_id": folder_id_map[str(sub)],
                    "path_hint": folder_path(sub),
                }
            )

        stats = folder_stats(direct_docs, direct_subfolders)

        write_folder_manifest(
            osii_store=osii_store,
            folder_id=folder_id,
            path_hint=path_hint,
            docs=docs_payload,
            subfolders=subfolders_payload,
            stats=stats,
            entrypoints={
                "recommended_file_ids": [d["file_id"] for d in docs_payload[:3]]
            } if docs_payload else None,
            preserve_members=True,
        )

        folder_label = relpath if relpath else shared_root.name
        write_folder_synth_text(
            osii_store=osii_store,
            folder_id=folder_id,
            folder_label=folder_label,
            direct_doc_count=len(direct_docs),
            direct_subfolder_count=len(direct_subfolders),
        )

    root_direct_docs = folders_to_docs.get(str(shared_root), [])
    root_direct_subfolders = list(folders_to_subfolders.get(str(shared_root), set()))
    return len(root_direct_docs), len(root_direct_subfolders)


def run_worker(
    run_id: str,
    resolved_files: list[Path],
    queue_items: list[dict],
    include_subfolders: bool,
    include_patterns: list[str],
    exclude_patterns: list[str],
    context: str,
    intake_name: str,
    data_volume_root: Path,
    osii_store: Path,
    shared_root: Path,
    upload_root: Path,
    parser_routes_path: Path,
    shared_root_host_path: str | None,
    synthesizer_name: str | None,
    synthesizer_config: dict | None,
    extractor_overrides: dict[str, str] | None = None,
    workflow: str = "intake",
    run_extraction: bool = True,
    extract_mode: str = "always",
    extraction_policy: str = "auto",
    enricher_name: str | None = None,
    enricher_config: dict | None = None,
    collection_id: str | None = None,
    staging: dict | None = None,
    routes_snapshot: list[dict] | None = None,
    continue_to_embeddings: bool = False,
    on_text_ready=None,
    extractor_settings: dict | None = None,
) -> None:
    attempt_started = monotonic()
    run_phase = "prepare library storage"
    try:
        ensure_osii_store_layout(osii_store)
        parser_routes = active_extractor_routes(routes_snapshot) if routes_snapshot is not None else load_parser_routes(parser_routes_path)
        extractor_overrides = active_extractor_overrides(extractor_overrides)

        if _honor_run_control(run_id):
            return
        run = run_header(run_id, with_scan=True)
        if run is None:
            return

        simple_intake = (run.get("processing_flow") or {}).get("id") in SIMPLE_FLOWS
        update_run_header(run, status="running", control_state="running",
                          started_at=run.get("started_at") or datetime.now(UTC).isoformat())

        append_log(run_id, "Run started.")
        append_log(run_id, f"Resolved {len(resolved_files)} file(s) for processing.")
        if collection_id:
            resolve_expert_context(
                osii_store, {"scope_type": "collection", "collection_id": collection_id}, context
            )

        root_folder_id = get_or_create_folder_id(osii_store, "")
        started_at = datetime.fromisoformat(run["started_at"])
        collection_name = intake_name or f"collection-{started_at:%Y%m%d-%H%M%S}"

        if workflow == "intake" and not run.get("manifest_name"):
            run_phase = "save collection descriptor"
            collection_path = write_collection_toml(
                osii_store=osii_store,
                collection_name=collection_name,
                root_folder_id=root_folder_id,
                host_path=shared_root_host_path,
                container_path=str(shared_root),
                notes=context or "",
                tool_versions={"pipeline_version": "osii-v1-draft"},
            )
            append_log(run_id, f"Collection descriptor saved: {collection_path.name}")
            run_phase = "save intake manifest"
            manifest_path = save_manifest(
                resolved_files=resolved_files,
                queue_items=queue_items,
                include_subfolders=include_subfolders,
                include_patterns=include_patterns,
                exclude_patterns=exclude_patterns,
                context=context,
                data_volume_root=data_volume_root,
                osii_root=osii_store,
                shared_root=shared_root,
                upload_root=upload_root,
                staging=staging,
                scan_selection=run.get("scan_selection"),
            )
            update_run_header(run, manifest_name=manifest_path.name, manifest_path=str(manifest_path))
            append_log(run_id, f"Run manifest saved: {manifest_path.name}")

        managed = managed_roots(osii_store)
        run_phase = "process selected files"
        if run["completed"]:
            append_log(run_id, f"Resume: kept {run['completed']} completed file results.")
        for index, item in pending_items(run, len(resolved_files)):
            src = resolved_files[index]
            if staging and monotonic() - attempt_started >= staging["max_seconds"]:
                update_run_header(run, status="paused", control_state="paused")
                append_log(run_id, "Batch time budget reached between files; resume to continue with the frozen selection.")
                return
            if _honor_run_control(run_id):
                return

            extension = src.suffix.lower() or "(no extension)"
            extractor_chain = (
                [extractor_overrides[extension]]
                if extension in extractor_overrides
                else choose_parser_chain(src, parser_routes)
            )
            extractor_name = extractor_chain[0]
            steps = item.setdefault("steps", {})
            retry_stage = run.get("retry_stage")
            saved_text = item.get("text_ready") and item.get("file_id") if retry_stage != "all" else None
            item.update(status="running", current_step="Check source")
            if not saved_text:
                item["extractor"] = extractor_name
                steps["source"] = "running"
            item.setdefault("synthesizer", synthesizer_name)
            item.setdefault("enricher", enricher_name)
            item_started = datetime.now(UTC)
            item["started_at"] = item_started.isoformat()
            item["finished_at"] = None
            item["duration_seconds"] = None
            save_item(run, index, item)

            phase, active_processor = "source access", "Core file reader"
            try:
                # Recheck old/retried queue selections before hashing or opening an original.
                if excluded_source(src, managed) or (
                    not saved_text and excluded_source(retry_file_access(lambda: resolve_path(src)), managed)
                ):
                    raise ValueError(EXCLUDED_MESSAGE)
                if run.get("scan_selection") and not saved_text:
                    retry_file_access(lambda: verify_source(shared_root, run["scan_selection"]["members"][index]))
                if staging and not saved_text:
                    from osii.volume.staging import validate_member
                    retry_file_access(lambda: validate_member(staging, staging["members"][index]))
                file_id = saved_text or retry_file_access(lambda: compute_file_id(src), on_retry=lambda n, e: append_log(run_id, f"File access retry {n}/2: {src.name}: {redact(str(e))}"))
                if run.get("scan_selection") and not saved_text:
                    retry_file_access(lambda: verify_source(shared_root, run["scan_selection"]["members"][index]))
                if staging and not saved_text:
                    retry_file_access(lambda: validate_member(staging, staging["members"][index]))
                item["file_id"] = file_id
                item["steps"]["source"] = "done"
                save_item(run, index, item)
                document_context = resolve_expert_context(
                    osii_store, {"scope_type": "object", "file_id": file_id}, context
                )
                existing_text = get_preferred_text_representation(osii_store, file_id)
                matching_rule = any(
                    extension in {value.lower() for value in rule.get("extensions", ())}
                    or "*" in rule.get("extensions", ()) for rule in parser_routes
                )
                named_flow = bool(run.get("processing_flow")) and not simple_intake
                if not existing_text and ((simple_intake and not has_default_reader(src)) or
                                          (named_flow and not matching_rule and extension not in extractor_overrides)):
                    doc_ctx = retry_file_access(lambda: init_doc_context(src, data_volume_root, file_id=file_id))
                    reader = "No built-in reader for" if simple_intake else "No reader assigned to"
                    reason = f"{reader} {extension}. Saved file details without text."
                    record_source_metadata(osii_store, doc_ctx, reason)
                    if collection_id:
                        add_documents_to_collection(osii_store, collection_id, [file_id])
                    item.update(status="metadata_only", extractor=None, current_step=None,
                                osii=f"objects/{file_id}", error=None, note=reason)
                    item["steps"]["extraction"] = "skipped"
                    _finish_item_timing(item, item_started)
                    run["completed"] += 1
                    save_item(run, index, item)
                    append_log(run_id, f"{src.name}: {reason}")
                    continue
                kept_extraction = bool(saved_text)
                if kept_extraction and (not existing_text or (
                    item.get("text_revision") and item["text_revision"] != hashlib.sha256(existing_text["text"].encode()).hexdigest()
                )):
                    raise ValueError("Saved text changed. Queue a new run to use the current text.")
                if existing_text and item.get("file_id") == file_id and item.get("retry_extraction_id"):
                    try:
                        # A successful secondary OCR is complete too: retrying a
                        # summary must not rerun it or replace the current primary.
                        read_extraction_text(osii_store, file_id, item["retry_extraction_id"])
                    except (OSError, ValueError):
                        pass
                    else:
                        kept_extraction = True
                should_extract = run_extraction and not kept_extraction and (
                    extract_mode == "reprocess" or existing_text is None or steps.get("extraction") in {"error", "partial"}
                )
                extract_result = None
                if should_extract:
                    def settings_for(name):
                        if extractor_settings is not None:
                            return extractor_settings.get(name, {})
                        return merged_processor_settings(osii_store, name, {})

                    extraction_failures: list[str] = []
                    for attempt, candidate in enumerate(extractor_chain):
                        phase, active_processor = "extraction", candidate
                        extractor_name = candidate
                        item["current_step"] = "Read text"
                        item["steps"]["extraction"] = "running"
                        item["extractor"] = extractor_name
                        save_item(run, index, item)
                        append_log(run_id, f"Extracting {src.name} with '{extractor_name}'")
                        try:
                            dispatcher = dispatch_extract
                            if (extension == ".pdf" and candidate == "local.native-text"
                                    and extractor_chain[attempt + 1:attempt + 2] == [PAGE_OCR]):
                                dispatcher = partial(dispatch_extract, pdf_ocr_config=settings_for(PAGE_OCR))
                            extract_result = extract_document_variant(
                                extractor_name=extractor_name,
                                source_path=filesystem_path(src),
                                data_volume_root=data_volume_root,
                                osii_root=osii_store,
                                expert_context=document_context,
                                extractor_config=settings_for(extractor_name),
                                make_primary=None if extraction_policy == "auto" else extraction_policy == "make_primary",
                                dispatcher=dispatcher,
                                operation_id=f"{run_id}:{file_id}:extraction:{extractor_name}",
                                processing_provenance={"run_id": run_id},
                            )
                            break
                        except Exception as exc:
                            _record_failure(run, index, item, exc, extractor_name, "extraction")
                            extraction_failures.append(f"{extractor_name}: {path_length_help(exc) or redact(str(exc))}")
                            append_log(run_id, f"Extractor '{extractor_name}' failed for {src.name}: {exc}")
                            if attempt + 1 < len(extractor_chain):
                                append_log(run_id, f"Trying fallback extractor '{extractor_chain[attempt + 1]}'.")
                    if extract_result is None:
                        if simple_intake and not existing_text:
                            doc_ctx = retry_file_access(lambda: init_doc_context(src, data_volume_root, file_id=file_id))
                            record_source_metadata(osii_store, doc_ctx, "Extraction failed. See the Intake run for details.")
                            append_log(run_id, f"Saved file details without text for {src.name}.")
                        raise RuntimeError("All configured extractors failed: " + "; ".join(extraction_failures))
                    file_id = extract_result["file_id"]
                    upsert_document(osii_store, file_id)
                    append_log(
                        run_id,
                        f"Extraction variant {extract_result['variant_id']} saved"
                        + (" and made primary." if extract_result["made_primary"] else "."),
                    )
                    if page_ocr := extract_result.get("pdf_ocr"):
                        used = page_ocr["used"]
                        append_log(run_id, f"{src.name}: {PAGE_OCR} supplied {len(used)} of "
                                   f"{len(page_ocr['requested'])} requested pages. "
                                   f"Pages: {', '.join(map(str, used[:40])) or 'none'}"
                                   + ("…" if len(used) > 40 else ""))
                    if extract_result.get("error"):
                        append_log(run_id, f"Extraction issue for {src.name} ({extractor_name}): {redact(extract_result['error'])}")
                elif kept_extraction:
                    append_log(run_id, f"Retry: kept completed extraction for {src.name}.")
                elif run_extraction:
                    append_log(run_id, f"Skipped extraction for {src.name}; a primary extraction already exists.")
                elif existing_text is None:
                    raise RuntimeError("This document has no extraction. Select extraction before downstream processing.")

                item["file_id"] = file_id
                if extract_result:
                    item["extraction_variant_id"] = extract_result.get("variant_id")
                    item["extract_error"] = extract_result.get("error")
                    item["steps"]["extraction"] = "partial" if item["extract_error"] else "done"
                elif not saved_text:
                    item["steps"]["extraction"] = "reused"
                    item["extract_error"] = None
                text = get_preferred_text_representation(osii_store, file_id) or {}
                item["text_ready"] = bool(text.get("text", "").strip())
                if item["text_ready"]:
                    revision = hashlib.sha256(text["text"].encode()).hexdigest()
                    if item.get("text_revision", revision) != revision:
                        for key in ("synthesizer", "enricher"):
                            item["steps"].pop(key, None)
                        for key in ("synthesis", "synthesis_provenance", "synthesis_error", "enrichment", "enrichment_error"):
                            item.pop(key, None)
                    item["text_revision"] = revision
                save_item(run, index, item)
                if on_text_ready and item.get("text_ready"):
                    on_text_ready(file_id, item["text_revision"])
                if synthesizer_name and _stage_should_run(item, "synthesizer", retry_stage):
                    synthesis_result = None
                    synthesis_error = None
                    if should_extract and extraction_policy == "save_variant":
                        raise RuntimeError("Downstream processing requires the new extraction to be made primary.")
                    phase, active_processor = "synthesis", synthesizer_name
                    item["current_step"] = "Generate summary"
                    item["steps"]["synthesizer"] = "running"
                    save_item(run, index, item)
                    append_log(run_id, f"Running synthesizer '{synthesizer_name}' for {src.name}")
                    try:
                        target = run.get("model_targets", {}).get("synthesizer") or {}
                        if target.get("connection_fingerprint"):
                            from osii.configuration import load_models_config
                            from osii.domain.model_provider_config import adapter_alias
                            from osii.model_gateway_tokens import connection_fingerprint
                            config = load_models_config(osii_store)
                            alias = adapter_alias(synthesizer_name, config)
                            if connection_fingerprint(config.get("models", {}).get(alias, {})) != target["connection_fingerprint"]:
                                raise ValueError("The summary model changed. Restore it or start a new run.")
                        synthesizer = get_synthesizer(synthesizer_name)
                        if hasattr(synthesizer, "describe"):
                            validate_file_method(synthesizer.describe(), "synthesizer")
                        with product_provenance({
                            "run_id": run_id, "tool": synthesizer_name, "operation": "synthesis",
                            "scope": {"scope_type": "object", "file_id": file_id},
                            "input_text_sha256": item.get("text_revision"),
                            "input_extraction_id": "edited" if text.get("name") == "edited" else text.get("extraction_id"),
                        }):
                            synthesis_result = synthesizer.synthesize(
                                osii_store=osii_store,
                                file_id=file_id,
                                expert_context=document_context,
                                synthesizer_config=synthesizer_config or {},
                            )
                        if synthesis_result.get("fallback_failures"):
                            append_log(run_id, f"Synthesis used fallback {synthesis_result['actual_synthesizer']}; earlier failures: {'; '.join(synthesis_result['fallback_failures'])}")
                        append_log(run_id, f"synthesis complete: {src.name}")
                        for warning in synthesis_result.get("warnings", ()):
                            append_log(run_id, f"{src.name}: {redact(warning)}")
                    except Exception as exc:
                        _record_failure(run, index, item, exc, synthesizer_name, "synthesis")
                        synthesis_error = path_length_help(exc) or redact(str(exc))
                        append_log(run_id, f"synthesis error: {src.name} -> {exc}")
                    item["steps"]["synthesizer"] = "error" if synthesis_error else "done"
                    item["synthesis_error"] = synthesis_error
                    if synthesis_result:
                        item.update(synthesis=synthesis_result.get("synthesis_rel"),
                                              synthesis_provenance=synthesis_result.get("provenance_rel"))
                    if synthesis_result and synthesis_result.get("actual_synthesizer"):
                        item["synthesizer"] = synthesis_result["actual_synthesizer"]
                    save_item(run, index, item)
                if enricher_name and _stage_should_run(item, "enricher", retry_stage):
                    enrichment_result = None
                    enrichment_error = None
                    if should_extract and extraction_policy == "save_variant":
                        raise RuntimeError("Downstream processing requires the new extraction to be made primary.")
                    phase, active_processor = "enrichment", enricher_name
                    operation = "enrichment"
                    try:
                        enricher = resolve_enricher(enricher_name)
                        descriptor = enricher.describe() if hasattr(enricher, "describe") else {}
                        operation = processor_operation(descriptor, "enricher")
                        details = enricher_details(descriptor)
                        run.update(details)
                        validate_file_method(descriptor, "enricher")
                        item["current_step"] = f"Run {operation}"
                        item["steps"]["enricher"] = "running"
                        save_item(run, index, item, **details)
                        append_log(run_id, f"Running {operation} '{enricher_name}' for {src.name}")
                        scope = {"scope_type": "object", "file_id": file_id}
                        with product_provenance({
                            "run_id": run_id, "scope": scope, "operation": operation,
                            "tool": enricher_name, "version": descriptor.get("version"),
                            "input_text_sha256": item.get("text_revision"),
                            "input_extraction_id": "edited" if text.get("name") == "edited" else text.get("extraction_id"),
                        }):
                            enrichment_result = enricher.enrich(
                                osii_store=osii_store,
                                scope=scope,
                                expert_context=document_context,
                                enricher_config=enricher_config or {},
                            )
                        append_log(run_id, f"{operation.title()} complete: {src.name}")
                        for warning in enrichment_result.get("warnings", ()):
                            append_log(run_id, f"{src.name}: {redact(warning)}")
                    except Exception as exc:
                        _record_failure(run, index, item, exc, enricher_name, "enrichment")
                        enrichment_error = path_length_help(exc) or redact(str(exc))
                        append_log(run_id, f"{operation.title()} error: {src.name} -> {exc}")
                    item["steps"]["enricher"] = "error" if enrichment_error else "done"
                    item["enrichment"] = enrichment_result.get("result") if enrichment_result else None
                    item["enrichment_error"] = enrichment_error
                    if enrichment_result and enrichment_result.get("warnings"):
                        item["note"] = " ".join(redact(warning) for warning in enrichment_result["warnings"])
                    save_item(run, index, item)

                if staging:
                    if not saved_text:
                        retry_file_access(lambda: validate_member(staging, staging["members"][index]))
                    from osii.volume.store import VolumeStore
                    VolumeStore(Path(staging["database"])).link_sidecar(staging["members"][index], file_id, run_id)

                if collection_id:
                    add_documents_to_collection(osii_store, collection_id, [file_id])
                    append_log(run_id, f"Added {src.name} to logical collection {collection_id}.")

                errors = [item.get(key) for key in ("extract_error", "synthesis_error", "enrichment_error")]
                errors = [message for message in errors if message]
                item.pop("retry_extraction_id", None)
                item["status"] = "partial" if errors else "done"
                item["current_step"] = None
                item["osii"] = extract_result["osii_rel"] if extract_result else f"objects/{file_id}"
                item["error"] = "; ".join(errors) if errors else None
                _finish_item_timing(item, item_started)
                run["completed"] += 1
                save_item(run, index, item)

                append_log(run_id, f"Done: {src.name}")

            except Exception as exc:
                _record_failure(run, index, item, exc, active_processor, phase)
                step = {"source access": "source", "extraction": "extraction", "synthesis": "synthesizer", "enrichment": "enricher"}[phase]
                item["steps"][step] = "error"
                item["status"] = "error"
                message = path_length_help(exc) or redact(str(exc))
                if phase == "source access" and isinstance(exc, OSError) and exc.errno == errno.EINVAL:
                    message = (
                        "OSII could not read the original file (invalid argument). "
                        "If the file is in a synced folder, make it available offline and retry. "
                        "You can also select a local copy."
                    )
                item["error"] = message
                _finish_item_timing(item, item_started)
                run["completed"] += 1
                save_item(run, index, item)

                append_log(run_id, f"Error: {src.name} -> {exc}")

        if _honor_run_control(run_id):
            return

        # Folder manifests describe sources that have a verified identity. Reuse
        # the read receipts, including those from before a retry, without
        # reopening a cloud placeholder or recording a different file revision.
        file_ids = verified_sources(run, resolved_files) if workflow == "intake" and not staging else {}
        if workflow == "intake" and not staging and file_ids:
            run_phase = "update folder and collection records"
            top_level_doc_count, top_level_subfolder_count = build_folder_artifacts(
                file_ids=file_ids,
                data_volume_root=data_volume_root,
                shared_root=shared_root,
                osii_store=osii_store,
                root_folder_id=root_folder_id,
                upload_root=upload_root,
                source_roots=[Path(item["path"]) for item in queue_items if item.get("kind") == "folder"],
            )
            append_log(run_id, "Folder manifests and synthesis updated.")
            write_collection_synthesis(
                osii_store=osii_store,
                collection_name=collection_name,
                root_folder_label=shared_root.name,
                total_files=len(file_ids),
                top_level_doc_count=top_level_doc_count,
                top_level_subfolder_count=top_level_subfolder_count,
                note=context or None,
            )
            append_log(run_id, "Collection synthesis updated.")
        if on_text_ready is None:
            run_phase = "update library catalog"
            rebuild_catalog(osii_store)

        if _honor_run_control(run_id):
            return

        if not continue_to_embeddings:
            update_run_header(run, error=None, error_phase=None, status="done",
                              finished_at=datetime.now(UTC).isoformat())

        append_log(run_id, "File processing complete. Preparing embeddings." if continue_to_embeddings else "Run complete.")

    except Exception as exc:
        append_log(run_id, f"Run failed while trying to {run_phase}: {redact(str(exc))}")
        run = get_run(run_id)
        if run is not None:
            run["status"] = "error"
            run["control_state"] = "error"
            run["error"] = path_length_help(exc) or redact(str(exc))
            run["error_phase"] = run_phase
            run.setdefault("diagnostics", []).append(failure(exc, processor="Core worker", phase=run_phase))
            run["finished_at"] = datetime.now(UTC).isoformat()
            save_run(run)


@router.post("/runs")
async def start_run(request: Request, payload: dict):
    if payload.get("inventory_selection_id") is not None:
        return await run_in_threadpool(_start_staged_run, request, payload)
    return await run_in_threadpool(_start_run, request, payload)


def _start_staged_run(request: Request, payload: dict):
    # Serialize local handoffs across the two durable stores. A stable run/job ID
    # also recovers the gap if the API exits between their commits.
    with _STAGING_LOCK:
        return _start_run(request, payload)


def _start_run(request: Request, payload: dict):
    if os.getenv("OSII_DESKTOP_INVENTORY_ONLY") == "1":
        raise HTTPException(409, "Reconnect the document folder and reopen the library before starting work.")
    flow = None
    scan_selection = None
    if "scan_run_id" in payload or "scan_entries" in payload:
        key = payload.get("scan_run_id")
        state = request.app.state
        if (state.filesystem_mode != "local" or not isinstance(key, str) or payload.get("queue_paths")
                or payload.get("inventory_selection_id") is not None or payload.get("source_tree") is not None
                or payload.get("workflow", "intake") != "intake"):
            raise HTTPException(422, "Choose files from one local scan.")
        try:
            members = freeze(state.osii_root, state.shared_volume_root, get_run(key), payload.get("scan_entries"))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        scan_selection = {"run_id": key, "members": members}
    if payload.get("processing_flow_id"):
        from osii.domain.processing.flows import resolve_requested_flow, flow_payload
        try:
            flow = resolve_requested_flow(request.app.state.osii_root.resolve(), payload["processing_flow_id"])
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if flow is None:
            raise HTTPException(404, "Processing flow not found")
        if payload.get("flow_fingerprint") and payload["flow_fingerprint"] != flow.get("fingerprint"):
            raise HTTPException(409, "This flow changed. Review the updated flow before queueing.")
        payload = {**payload, **flow_payload(flow)}
    staging = None
    staged_run_id = None
    if payload.get("inventory_selection_id") is not None:
        configure_job_store(request.app.state.osii_root)
        from osii.volume.staging import staged_bundle, selection_id as validate_selection_id
        from osii.volume.store import VolumeStore, database_path
        try:
            store = VolumeStore(database_path(request.app.state.osii_root))
            selection_id = validate_selection_id(payload["inventory_selection_id"])
            store.selection(selection_id)
            staged_run_id = store.handoff(selection_id, payload)
            existing = get_run(staged_run_id)
            if existing and queue_status_for_run(staged_run_id) is not None:
                return {**existing, "run_id": existing["id"], "resolved_count": existing["total"]}
            staging = staged_bundle(request.app.state.osii_root, selection_id)
            staging["max_seconds"] = int(payload.get("max_processing_seconds", 3600))
            if not 1 <= staging["max_seconds"] <= 86400:
                raise ValueError("Processing time budget must be between 1 and 86,400 seconds")
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    shared_root = request.app.state.shared_volume_root
    upload_root = request.app.state.upload_originals_root
    osii_store = request.app.state.osii_root.resolve()
    data_volume_root = shared_root.parent

    queue_paths = payload.get("queue_paths", [])
    include_subfolders = bool(payload.get("include_subfolders", True))
    show_hidden = bool(payload.get("show_hidden", False))

    raw_include = payload.get("include_patterns", "")
    raw_exclude = payload.get("exclude_patterns", "")

    include_patterns = parse_patterns("\n".join(raw_include) if isinstance(raw_include, list) else raw_include)
    exclude_patterns = parse_patterns("\n".join(raw_exclude) if isinstance(raw_exclude, list) else raw_exclude)

    max_files = payload.get("max_files")
    max_total_size_mb = payload.get("max_total_size_mb")
    raw_context = payload.get("expert_context")
    if raw_context is None:
        raw_context = payload.get("context", "")
    if not isinstance(raw_context, str):
        raise HTTPException(status_code=422, detail="expert_context must be a string or null")
    context = raw_context.strip()
    if len(context) > 20_000:
        raise HTTPException(status_code=422, detail="expert_context must not exceed 20,000 characters")
    intake_name = payload.get("intake_name", "")
    workflow = str(payload.get("workflow") or "intake").strip().lower()
    if workflow not in {"intake", "library"}:
        raise HTTPException(status_code=422, detail="workflow must be 'intake' or 'library'")
    run_extraction = bool(payload.get("run_extraction", True))
    extract_mode = str(payload.get("extract_mode") or ("missing" if workflow == "intake" else "reprocess")).strip().lower()
    if extract_mode not in {"missing", "reprocess"}:
        raise HTTPException(status_code=422, detail="extract_mode must be 'missing' or 'reprocess'")
    extraction_policy = str(payload.get("extraction_policy") or "auto").strip().lower()
    if extraction_policy not in {"auto", "make_primary", "save_variant"}:
        raise HTTPException(status_code=422, detail="extraction_policy must be 'auto', 'make_primary', or 'save_variant'")
    synthesizer_name = payload.get("synthesizer_name") or None
    synthesizer_config = merged_processor_settings(
        osii_store,
        synthesizer_name,
        payload.get("synthesizer_config"),
    )
    enricher_name = payload.get("enricher_name") or None
    enricher_config = merged_processor_settings(
        osii_store,
        enricher_name,
        payload.get("enricher_config"),
    )
    extractor_overrides = active_extractor_overrides(payload.get("extractor_overrides"))
    pdf_ocr_mode = payload.get("pdf_ocr_mode")
    tesseract = "local.tesseract-page-ocr"
    if pdf_ocr_mode is not None and (
        pdf_ocr_mode not in ("missing_text", "all_pages") or extractor_overrides.get(".pdf") != tesseract
    ):
        raise HTTPException(422, "Choose missing-text pages or all pages for a PDF using Tesseract.")
    build_embeddings = bool(payload.get("build_embeddings", False))
    chunking_method = str(payload.get("chunking_method") or DEFAULT_CHUNKING_METHOD)
    chunk_size = int(payload.get("chunk_size", DEFAULT_CHUNK_SIZE))
    chunk_overlap = int(payload.get("chunk_overlap", DEFAULT_CHUNK_OVERLAP))
    try:
        validate_chunking_settings(chunking_method, chunk_size, chunk_overlap)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not any((run_extraction, synthesizer_name, enricher_name, build_embeddings)):
        raise HTTPException(status_code=422, detail="Select at least one processing operation.")
    if extraction_policy == "save_variant" and any((synthesizer_name, enricher_name, build_embeddings)):
        raise HTTPException(
            status_code=409,
            detail="A saved secondary extraction cannot feed downstream steps until it is made primary. Queue extraction alone or choose Make primary.",
        )

    max_files_int = int(max_files) if max_files not in (None, "") else None
    max_total_size = int(float(max_total_size_mb) * 1024 * 1024) if max_total_size_mb not in (None, "") else None

    if scan_selection:
        include_subfolders = False
        resolved_files = [shared_root / m["path"] for m in scan_selection["members"]]
        queue_items = [{"path": str(shared_root), "display": str(shared_root), "kind": "folder", "source": "shared"}]
        preview = {"matched_count": len(resolved_files), "total_size": sum(m["bytes"] for m in scan_selection["members"])}
    elif staging:
        if workflow != "intake":
            raise HTTPException(status_code=422, detail="Frozen discovery selections enter the Intake workflow")
        from osii.volume.staging import member_path, selection_preview
        resolved_files = [member_path(member) for member in staging["members"]]
        queue_items = [{"path": member["root"], "display": member["root"], "kind": "folder", "source": "shared"}
                       for member in {m["source_id"]: m for m in staging["members"]}.values()]
        preview = selection_preview(staging, extractor_overrides, payload)["preview"]
    else:
        queue_items = []
        for raw in queue_paths:
            p = resolve_requested_path(request, raw)
            if workflow == "intake":
                require_library_source(request, p)
            if filesystem_path(p).exists():
                queue_items.append(
                    {
                        "path": str(p),
                        "display": display_rel(p, shared_root, upload_root),
                        "kind": "folder" if filesystem_path(p).is_dir() else "file",
                        "source": "upload" if p.is_relative_to(upload_root) else "shared",
                    }
                )

        resolved_files, preview = expand_queue_to_files(
            queue_items=queue_items,
            include_subfolders=include_subfolders,
            include_patterns=include_patterns,
            exclude_patterns=exclude_patterns,
            show_hidden=show_hidden,
            max_files=max_files_int,
            max_total_size=max_total_size,
            shared_root=shared_root,
            upload_root=upload_root,
            excluded_paths=payload.get("excluded_paths", []),
            skipped_roots=managed_roots(osii_store),
            follow_file_links=not (workflow == "intake" and request.scope.get("library_id")),
        )
        if getattr(request.app.state, "filesystem_mode", "local") == "mounted":
            for file in preview["available_files"]:
                resolve_requested_path(request, file["path"])
        add_processed_counts(preview, resolved_files, data_volume_root, osii_store)
        add_extractor_plan(preview, resolved_files, extractor_overrides, **({"routes_snapshot": flow["routes"]} if flow else {}))
        # Intake review computes the detailed plan through /api/resolve. Starting
        # the durable run must not reread every original just to repeat that plan;
        # hashing and extraction belong to the worker. Folder I/O runs in FastAPI's
        # thread pool so a slow shared drive cannot block health and activity reads.

        if workflow == "library" and not run_extraction:
            resolved_files = [
                path
                for path in resolved_files
                if get_preferred_text_representation(osii_store, compute_file_id(path)) is not None
            ]
        if workflow == "library":
            unique_files: dict[str, Path] = {}
            for path in resolved_files:
                unique_files.setdefault(compute_file_id(path), path)
            resolved_files = list(unique_files.values())
    if not resolved_files:
        raise HTTPException(status_code=409, detail="No eligible documents matched this processing plan.")

    source_tree = payload.get("source_tree")
    tree = None
    if source_tree is not None:
        if workflow != "intake" or staging:
            raise HTTPException(422, "Choose a folder for this Intake run.")
        tree, managed = folder_tree(request, source_tree)
        if any(not path.is_relative_to(tree) or any(path.is_relative_to(root) for root in managed) for path in resolved_files):
            raise HTTPException(422, "The selected files must be inside the chosen folder.")
        queue_items = [{"path": str(tree), "display": str(tree), "kind": "folder", "source": "shared"}]
        include_subfolders = True

    collection: dict | None = None
    if workflow == "library" and payload.get("target_collection_id"):
        collection = get_collection(osii_store, payload["target_collection_id"])
        if collection is None:
            raise HTTPException(404, "Collection not found")
    collection_name: str | None = None
    collection_description: str | None = None
    collection_request = payload.get("collection")
    if collection_request is not None:
        if workflow != "intake":
            raise HTTPException(status_code=422, detail="A logical collection can be created only from an Intake run.")
        if not isinstance(collection_request, dict):
            raise HTTPException(status_code=422, detail="collection must be an object with a name and optional description")
        collection_name = collection_request.get("name", "")
        collection_description = collection_request.get("description")
        if not isinstance(collection_name, str):
            raise HTTPException(status_code=422, detail="collection.name must be a string")
        if collection_description is not None and not isinstance(collection_description, str):
            raise HTTPException(status_code=422, detail="collection.description must be a string or null")
    if build_embeddings and flow is None:
        embedding_status = embedding_readiness(osii_store)
        if not embedding_status["available"]:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Search embeddings cannot be queued because no tested embedder "
                    f"is available. {embedding_status['detail']}"
                ),
            )

    if staging and existing and existing.get("collection_id"):
        collection = get_collection(osii_store, existing["collection_id"])
    if collection_name is not None and collection is None:
        try:
            collection = create_collection(
                osii_store,
                name=collection_name,
                description=collection_description.strip() if collection_description else None,
                kind="intake",
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="A collection with that name already exists.") from exc

    displays = None
    if scan_selection:
        displays = {str(shared_root / m["path"]): m["path"] for m in scan_selection["members"]}
    elif staging:
        displays = {str(member_path(m)): m["path"] for m in staging["members"]}
    run = create_run_record(
        resolved_files,
        shared_root,
        upload_root,
        osii_root=osii_store,
        run_id=staged_run_id,
        displays=displays,
    )
    if scan_selection:
        run["scan_selection"] = scan_selection
    run["inventory_selection_id"] = staging["selection_id"] if staging else None
    run["workflow"] = workflow
    run["expert_context"] = context or None
    run["collection_id"] = collection["id"] if collection else None
    run["processing_flow"] = flow
    if enricher_name:
        if flow and flow.get("enricher_operation"):
            run.update(enricher_operation=flow["enricher_operation"], enricher_action=flow.get("enricher_action"))
        elif descriptor := builtin_enrichers().get(enricher_name):
            run.update(enricher_details(descriptor))
    run["operations"] = {
        "extractor_overrides": extractor_overrides,
        "extract": run_extraction,
        "extract_mode": extract_mode,
        "extraction_policy": extraction_policy,
        "synthesize": synthesizer_name,
        "embed": build_embeddings,
        "chunking": {
            "method": chunking_method,
            "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
        } if build_embeddings else None,
        "enrich": enricher_name,
    }
    save_run(run)

    run["selection"] = {
        "inventory_selection_id": payload.get("inventory_selection_id"),
        **({"source_tree": str(tree)} if tree is not None else {}),
        "paths": [str(path) for path in resolved_files],
        "include_subfolders": include_subfolders, "include_patterns": include_patterns,
        "exclude_patterns": exclude_patterns,
    }
    from osii.domain.model_provider_config import selected_processor, processor_model
    embedder = selected_processor("embedder", osii_root=osii_store) if build_embeddings else None
    run["model_targets"] = {
        kind: {"alias": name, "model": processor_model(name, kind, osii_root=osii_store) or ""}
        for kind, name in (("embedder", embedder), ("synthesizer", synthesizer_name)) if name
    }
    from osii.configuration import load_models_config
    from osii.domain.model_provider_config import ADAPTERS, adapter_alias
    from osii.model_gateway_tokens import connection_fingerprint
    model_config = load_models_config(osii_store)
    for target in run["model_targets"].values():
        if target["alias"] in ADAPTERS:
            try:
                alias = adapter_alias(target["alias"], model_config)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            connection = model_config.get("models", {}).get(alias, {})
            target["connection_fingerprint"] = connection_fingerprint(connection)
            target["endpoint"] = connection.get("base_url")
            target["endpoint_type"] = connection.get("type")
    save_run(run)

    parser_routes_path = extractor_routes_path()
    routes_snapshot = flow["routes"] if flow else load_parser_routes(parser_routes_path)
    extractor_names = set(extractor_overrides.values())
    for route in routes_snapshot:
        extractor_names.update([route["extractor"], *route.get("fallbacks", [])])
    saved_reader_settings = load_processor_settings(osii_store)
    flow_reader_settings = dict((flow or {}).get("extractor_settings", {}))
    if pdf_ocr_mode is not None:
        flow_reader_settings[tesseract] = {
            **flow_reader_settings.get(tesseract, {}), "preserve_pdf_text": pdf_ocr_mode == "missing_text",
        }
    from osii.domain.processing.standalone import embedding_binding
    shared_root_host_path = getattr(request.app.state, "shared_volume_host_path", "")

    if staged_run_id:
        run["status"] = "queued"
        run["control_state"] = "running"
        run["queue_job_id"] = staged_run_id
        save_run(run)

    queue_job = enqueue_run(
        run["id"],
        {
            "resolved_files": [str(path) for path in resolved_files],
            "queue_items": queue_items,
            "include_subfolders": include_subfolders,
            "include_patterns": include_patterns,
            "exclude_patterns": exclude_patterns,
            "context": context,
            "intake_name": intake_name,
            "data_volume_root": str(data_volume_root),
            "osii_store": str(osii_store),
            "shared_root": str(shared_root),
            "upload_root": str(upload_root),
            "parser_routes_path": str(parser_routes_path),
            "routes_snapshot": routes_snapshot,
            "extractor_settings": {
                name: {**saved_reader_settings.get(name, {}), **flow_reader_settings.get(name, {})}
                for name in extractor_names
            },
            "shared_root_host_path": shared_root_host_path,
            "synthesizer_name": synthesizer_name,
            "synthesizer_config": synthesizer_config,
            "extractor_overrides": extractor_overrides,
            "workflow": workflow,
            "run_extraction": run_extraction,
            "extract_mode": extract_mode,
            "extraction_policy": extraction_policy,
            "build_embeddings": build_embeddings,
            **({"embedding_binding": embedding_binding(osii_store)} if build_embeddings else {}),
            "embedding_batch_size": int(payload.get("embedding_batch_size", 64)),
            "chunking_method": chunking_method,
            "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
            "enricher_name": enricher_name,
            "enricher_config": enricher_config,
            "collection_id": collection["id"] if collection else None,
            "staging": staging,
        },
        job_id=staged_run_id,
    )
    if not staging:
        run["status"] = "queued"
        run["control_state"] = "running"
        run["queue_job_id"] = queue_job["id"]
        save_run(run)

    return {
        "id": run["id"],
        "run_id": run["id"],
        "queue_job_id": queue_job["id"],
        "status": "queued",
        "created_at": run["created_at"],
        "resolved_count": len(resolved_files),
        "preview": preview,
        "collection": collection,
    }


@router.get("/runs")
async def list_run_status(limit: int = 100):
    return {
        "runs": [run_with_embedding_progress(run) for run in list_runs(limit=limit)],
        "queue": list_queue_jobs(limit=limit),
        "worker": worker_status(),
    }


@router.get("/queue/activity")
def get_queue_activity():
    return {**queue_activity(), "worker_available": worker_status()["available"]}


@router.get("/queue")
def queue_rows(request: Request, filters: Annotated[QueueQuery, Query()]):
    with closing(connect_catalog(request.app.state.osii_root)) as catalog:
        @lru_cache(maxsize=4096)
        def record(statement, key):
            return catalog.execute(statement, {"key": key}).fetchone()

        state = request.app.state
        source = str(state.shared_volume_root) if state.filesystem_mode == "local" else None
        return {**local_pages.queue_page(filters, lambda scope: scope_label(scope, record), source),
                "scan_source": source,
                "worker": worker_status()}


@router.post("/queue/scan", status_code=202)
def start_metadata_scan(request: Request):
    state = request.app.state
    if state.filesystem_mode != "local":
        raise HTTPException(404, "Metadata scans require a local library.")
    source = state.shared_volume_root
    managed = managed_roots(state.osii_root)
    if excluded_source(source, managed) or any(root.is_relative_to(source) for root in managed):
        raise HTTPException(422, "Choose a library folder separate from OSII storage.")
    configure_job_store(state.osii_root)
    return enqueue_metadata_scan(state.osii_root, source)


@router.get("/runs/{run_id}/inventory")
def scan_inventory(request: Request, run_id: str, after: int = Query(0, ge=0, le=2**63-1),
                   limit: int = Query(50, ge=1, le=100), suffix: str | None = Query(None, max_length=512),
                   issues: bool = False, order: InventoryOrder = "found",
                   query: str = Query("", max_length=256), folder: str | None = Query(None, max_length=4096),
                   include_system: bool = True):

    run = get_run(run_id)
    if not run or run.get("workflow") != "scan":
        raise HTTPException(404, "Scan not found.")
    page = inventory_page(request.app.state.osii_root, run_id, after=after, limit=limit,
                          suffix=suffix, issues=issues, order=order, query=query,
                          folder=folder, include_system=include_system)
    if page is None and run["status"] == "done":
        raise HTTPException(404, "The saved inventory is missing.")
    return {"source": run["scan"]["source"], "inventory": page}


@router.post("/runs/recover")
async def recover_run_queue():
    recovered = recover_stale_queue_jobs()
    return {
        "recovered_run_ids": recovered,
        "recovered_count": len(recovered),
        "worker": worker_status(),
    }


@router.get("/runs/{run_id}/review")
def review_run_files(run_id: str):
    items = local_pages.inspect_page(run_id, InspectionQuery(), review=True)
    if items is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    if len(items) > 10_000:
        raise HTTPException(status_code=409, detail="More than 10,000 files need review. Select fewer files in Queue.")
    return {"items": items}


@router.get("/runs/{run_id}/inspection")
def run_inspection(run_id: str, filters: Annotated[InspectionQuery, Query()]):
    job = local_pages.inspect_page(run_id, filters)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return job


@router.get("/runs/{run_id}")
async def get_run_status(run_id: str):
    job = get_run(run_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return {**run_with_embedding_progress(job), "can_resume_embeddings": can_resume_embeddings(job)}


@router.post("/runs/{run_id}/{action}")
async def control_run_status(run_id: str, action: str):
    try:
        return control_run(run_id, action)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/runs/{run_id}/logs")
def get_run_logs(run_id: str, limit: int | None = Query(None, ge=1, le=100),
                 before: int | None = Query(None, ge=0)):
    return read_logs(run_id, limit, before) or {"error": f"Run not found: {run_id}"}
