from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import tomllib
import uuid
from datetime import UTC, datetime
from pathlib import Path

from osii.domain.artifacts.artifact_staleness import mark_artifacts_stale
from osii.domain.storage.atomic import atomic_write_text
from osii.domain.storage.filesystem import display_path, filesystem_path, resolve_path
from osii.domain.storage.ids import compute_file_id
from osii.domain.storage.store import object_dir
from osii.expert_context import resolve_expert_context, save_expert_context

EXTRACTION_FILES = ("text.txt", "manifest.jsonl", "provenance.toml")


def extractions_dir(osii_root: Path, file_id: str) -> Path:
    path = object_dir(osii_root, file_id) / "extractions"
    filesystem_path(path).mkdir(parents=True, exist_ok=True)
    return path


def extraction_index_path(osii_root: Path, file_id: str) -> Path:
    return extractions_dir(osii_root, file_id) / "index.json"


def _load_index(osii_root: Path, file_id: str) -> dict:
    path = filesystem_path(extraction_index_path(osii_root, file_id))
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        payload = {}
    variants = payload.get("variants")
    return {
        "primary_id": payload.get("primary_id"),
        "variants": variants if isinstance(variants, list) else [],
    }


def _write_index(osii_root: Path, file_id: str, payload: dict) -> Path:
    return atomic_write_text(
        extraction_index_path(osii_root, file_id),
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
    )


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9.-]+", "-", value.lower()).strip("-") or "extractor"


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _provenance_record(bundle: Path) -> tuple[str, str, str]:
    try:
        payload = tomllib.loads((bundle / "provenance.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        payload = {}
    extractor = payload.get("extractor") or {}
    provenance = payload.get("provenance") or {}
    return (
        str(extractor.get("name") or "unknown"),
        str(extractor.get("version") or "unknown"),
        str(provenance.get("status") or "unknown"),
    )


def _copy_extraction_bundle(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=False)
    # Retain the guidance supplied to this extraction, but do not promote an
    # old snapshot over the document's current expert-context.md later.
    for name in (*EXTRACTION_FILES, "expert-context.md"):
        candidate = source / name
        if candidate.is_file():
            shutil.copy2(candidate, destination / name)
    source_artifacts = source / "artifacts"
    if source_artifacts.is_dir():
        shutil.copytree(source_artifacts, destination / "artifacts")
    else:
        (destination / "artifacts").mkdir()


def _variant_record(bundle: Path, variant_id: str, *, created_utc: str | None = None) -> dict:
    extractor_name, extractor_version, status = _provenance_record(bundle)
    return {
        "id": variant_id,
        "created_utc": created_utc or datetime.now(UTC).isoformat(),
        "extractor": {
            "name": extractor_name,
            "version": extractor_version,
        },
        "status": status,
        "text_sha256": _sha256(bundle / "text.txt"),
        "text_chars": len((bundle / "text.txt").read_text(encoding="utf-8")) if (bundle / "text.txt").is_file() else 0,
        "manifest_records": sum(1 for line in (bundle / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()) if (bundle / "manifest.jsonl").is_file() else 0,
    }


def _archive_legacy_primary(osii_root: Path, file_id: str) -> dict | None:
    obj = filesystem_path(object_dir(osii_root, file_id))
    index = _load_index(osii_root, file_id)
    if index["variants"] or not (obj / "text.txt").is_file():
        return None
    extractor_name, _, _ = _provenance_record(obj)
    variant_id = f"legacy-{_slug(extractor_name)}-{uuid.uuid4().hex[:8]}"
    destination = filesystem_path(extractions_dir(osii_root, file_id) / variant_id)
    _copy_extraction_bundle(obj, destination)
    record = _variant_record(destination, variant_id)
    index = {"primary_id": variant_id, "variants": [record]}
    _write_index(osii_root, file_id, index)
    return record


def list_extraction_variants(
    osii_root: Path, file_id: str, *, include_artifacts: bool = False
) -> dict | None:
    obj = object_dir(osii_root, file_id)
    if not filesystem_path(obj).is_dir():
        return None
    _archive_legacy_primary(osii_root, file_id)
    index = _load_index(osii_root, file_id)
    primary_id = index.get("primary_id")
    variants = []
    for record in index["variants"]:
        variant_id = str(record.get("id") or "")
        if not variant_id:
            continue
        artifact_catalog = (
            {"artifacts": _extraction_artifacts(osii_root, file_id, variant_id, maximum_json_bytes=0)}
            if include_artifacts
            else {}
        )
        variants.append({
            **record,
            **artifact_catalog,
            "primary": variant_id == primary_id,
            "text_path": f"objects/{file_id}/extractions/{variant_id}/text.txt",
            "manifest_path": f"objects/{file_id}/extractions/{variant_id}/manifest.jsonl",
            "provenance_path": f"objects/{file_id}/extractions/{variant_id}/provenance.toml",
        })
    return {"file_id": file_id, "primary_id": primary_id, "variants": variants}


def list_extraction_artifacts(
    osii_root: Path,
    file_id: str,
    variant_id: str,
    *,
    maximum_json_bytes: int = 5 * 1024 * 1024,
) -> list[dict]:
    """Return safe preview data for non-text products from one extraction."""
    state = list_extraction_variants(osii_root, file_id)
    if state is None:
        raise FileNotFoundError(f"Object not found: {file_id}")
    if not any(item.get("id") == variant_id for item in state["variants"]):
        raise FileNotFoundError(f"Extraction variant not found: {variant_id}")

    return _extraction_artifacts(osii_root, file_id, variant_id, maximum_json_bytes=maximum_json_bytes)


def _extraction_artifacts(
    osii_root: Path, file_id: str, variant_id: str, *, maximum_json_bytes: int
) -> list[dict]:
    bundle = filesystem_path(extractions_dir(osii_root, file_id) / variant_id).resolve()
    try:
        bundle.relative_to(filesystem_path(extractions_dir(osii_root, file_id)).resolve())
    except ValueError as exc:
        raise FileNotFoundError(f"Extraction variant not found: {variant_id}") from exc

    manifest_path = bundle / "manifest.jsonl"
    if not manifest_path.is_file():
        return []

    artifacts: list[dict] = []
    for line in manifest_path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("kind") == "text" or not record.get("path"):
            continue
        artifact_path = (bundle / str(record["path"])).resolve()
        try:
            artifact_path.relative_to(bundle)
            relpath = display_path(artifact_path).relative_to(resolve_path(osii_root)).as_posix()
        except ValueError:
            continue
        item = {
            "id": str(record.get("id") or artifact_path.name),
            "kind": str(record.get("kind") or "artifact"),
            "media_type": str(record.get("type") or "application/octet-stream"),
            "source_origin": record.get("source_origin") or {},
            "filename": artifact_path.name,
            "relpath": relpath,
            "size_bytes": artifact_path.stat().st_size if artifact_path.is_file() else None,
            "data": None,
        }
        if (
            maximum_json_bytes > 0
            and artifact_path.is_file()
            and item["media_type"] == "application/json"
            and artifact_path.stat().st_size <= maximum_json_bytes
        ):
            try:
                item["data"] = json.loads(artifact_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass
        artifacts.append(item)
    return artifacts


def primary_extraction_dir(osii_root: Path, file_id: str) -> Path | None:
    state = list_extraction_variants(osii_root, file_id)
    if not state or not state.get("primary_id"):
        return None
    path = extractions_dir(osii_root, file_id) / str(state["primary_id"])
    return path if filesystem_path(path).is_dir() else None


def read_extraction_text(osii_root: Path, file_id: str, variant_id: str) -> dict:
    state = list_extraction_variants(osii_root, file_id)
    if not state or not any(item["id"] == variant_id for item in state["variants"]):
        raise FileNotFoundError("Extraction version not found")
    bundle = filesystem_path(extractions_dir(osii_root, file_id) / variant_id).resolve()
    if not bundle.is_relative_to(filesystem_path(extractions_dir(osii_root, file_id)).resolve()):
        raise FileNotFoundError("Extraction version not found")
    text = (bundle / "text.txt").read_text(encoding="utf-8")
    segments = [json.loads(line) for line in (bundle / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return {"file_id": file_id, "extraction_id": variant_id, "text": text,
            "segments": [item for item in segments if item.get("kind") == "text"]}


def promote_extraction_variant(osii_root: Path, file_id: str, variant_id: str) -> dict:
    _archive_legacy_primary(osii_root, file_id)
    index = _load_index(osii_root, file_id)
    if not any(item.get("id") == variant_id for item in index["variants"]):
        raise FileNotFoundError(f"Extraction variant not found: {variant_id}")
    source = filesystem_path(extractions_dir(osii_root, file_id) / variant_id)
    if not (source / "text.txt").is_file():
        raise RuntimeError(f"Extraction variant has no text: {variant_id}")

    previous = index.get("primary_id")
    obj = filesystem_path(object_dir(osii_root, file_id))
    for name in EXTRACTION_FILES:
        candidate = source / name
        target = obj / name
        if candidate.is_file():
            atomic_write_text(target, candidate.read_text(encoding="utf-8"))
        else:
            target.unlink(missing_ok=True)

    with tempfile.TemporaryDirectory(prefix=".a-", dir=obj) as temporary:
        staged_artifacts = Path(temporary) / "a"
        shutil.copytree(source / "artifacts", staged_artifacts)
        current_artifacts = obj / "artifacts"
        if current_artifacts.exists():
            shutil.rmtree(current_artifacts)
        staged_artifacts.replace(current_artifacts)

    index["primary_id"] = variant_id
    _write_index(osii_root, file_id, index)
    if previous and previous != variant_id:
        mark_artifacts_stale(
            osii_root,
            file_id,
            embeddings=True,
            search_chunks=True,
            syntheses=True,
            enrichments=True,
        )
    return list_extraction_variants(osii_root, file_id) or {}


def extract_document_variant(
    *,
    extractor_name: str,
    source_path: Path,
    data_volume_root: Path,
    osii_root: Path,
    expert_context: str | None = None,
    extractor_config: dict | None = None,
    make_primary: bool | None = None,
    dispatcher=None,
    operation_id: str | None = None,
    expected_file_id: str | None = None,
    processing_provenance: dict | None = None,
) -> dict:
    """Run an extractor in isolation, then atomically register its output."""
    if dispatcher is None:
        from osii.extraction.dispatcher import dispatch_extract
        dispatcher = dispatch_extract

    from osii.processor_sdk.diagnostics import retry_file_access
    file_id = retry_file_access(lambda: compute_file_id(source_path))
    if expected_file_id and file_id != expected_file_id:
        raise ValueError("Original changed. Use Intake to register the new file.")
    scope = {"scope_type": "object", "file_id": file_id}
    expert_context = resolve_expert_context(osii_root, scope, expert_context)
    with tempfile.TemporaryDirectory(prefix="ox-") as temporary:
        temporary_root = Path(temporary) / ".osii"
        if expert_context:
            save_expert_context(temporary_root, scope, expert_context)
        result = dispatcher(
            extractor_name=extractor_name,
            source_path=source_path,
            data_volume_root=data_volume_root,
            osii_store=temporary_root,
            expert_context=expert_context,
            extractor_config=extractor_config or {},
        )
        temporary_object = object_dir(temporary_root, file_id)
        temporary_meta = temporary_object / "meta.toml"
        from osii.processor_sdk import (Artifact, DocumentInput, ExtractionRequest, ExtractionResponse,
            ProcessorDescriptor, ProcessorKind, TextSegment)
        from osii.domain.storage.commits import ProcessingCommit, SourceRecord
        from osii.domain.storage.sidecar_commits import SidecarProcessingCommitter
        import base64
        meta = tomllib.loads(temporary_meta.read_text(encoding="utf-8"))
        provenance = tomllib.loads((temporary_object / "provenance.toml").read_text(encoding="utf-8"))
        if provenance.get("provenance", {}).get("status") not in {"done", "partial"}:
            raise RuntimeError("Extractor did not finish a usable staged result")
        extractor_actual, version, _ = _provenance_record(temporary_object)
        descriptor = ProcessorDescriptor(name=extractor_actual, version=version,
            display_name=extractor_actual, description="Core-staged extractor result", kind=ProcessorKind.EXTRACTOR)
        text = (temporary_object / "text.txt").read_text(encoding="utf-8")
        segments, artifacts = [], []
        for line in (temporary_object / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("kind") == "text":
                span = row.get("span", {})
                segments.append(TextSegment(id=str(row.get("source_origin", {}).get("processor_segment_id") or row["id"]),
                    text=text[span["char_start"]:span["char_end"]], segment_type=row.get("type", "text"),
                    source_origin=row.get("source_origin", {}), related_ids=row.get("related_ids", [])))
            else:
                path = (temporary_object / row["path"]).resolve()
                if not path.is_relative_to(temporary_object.resolve()):
                    raise ValueError("Staged artifact escapes its document")
                artifacts.append(Artifact(id=row["id"], kind=row["kind"], media_type=row["type"],
                    data_base64=base64.b64encode(path.read_bytes()).decode(), source_origin=row.get("source_origin", {})))
        request_id = operation_id or str(uuid.uuid4())
        # Keep a usable partial result without consuming the successful retry's receipt.
        if result.get("error"):
            request_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{request_id}:partial:{result['error']}"))
        request = ExtractionRequest(request_id=request_id, document=DocumentInput(file_id=file_id,
            filename=source_path.name, media_type=meta["file"]["mime"]), config=extractor_config or {}, expert_context=expert_context)
        response = ExtractionResponse(request_id=request_id, processor=descriptor, segments=segments, artifacts=artifacts,
            warnings=provenance.get("errors", {}).get("warnings", []))
        index = _load_index(osii_root, file_id)
        previous = next((item for item in index["variants"] if item["id"] == index.get("primary_id")), None)
        same_method = previous and previous.get("extractor", {}).get("name") == extractor_actual
        promote = bool(make_primary) or not index.get("primary_id") or (
            make_primary is None and bool(same_method) and not result.get("error")
        )
        source = SourceRecord(file_id, meta["file"]["source_relpath"], source_path.name,
            meta["file"]["mime"], meta["hash"]["sha256"], meta["file"]["size_bytes"],
            {**meta.get("meta", {}), **{key: meta["file"][key] for key in ("mtime_utc", "birthtime_utc") if key in meta["file"]}})
        saved = SidecarProcessingCommitter(osii_root).commit(ProcessingCommit(request_id, file_id, request, response,
            descriptor, source=source, make_primary=bool(promote), text_separator="\n\n" if result.get("pdf_ocr") else "",
            provenance={**provenance.get("config", {}), **(processing_provenance or {}), "expert_context": expert_context,
                        "expert_context_supplied": bool(expert_context)}))
        return {**result, **saved.result}
