from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, FileResponse, JSONResponse
from starlette.types import Message, Receive, Scope, Send

from osii.domain.artifacts.artifact_staleness import (
    get_artifact_staleness,
    mark_artifacts_stale,
)
from osii.domain.artifacts.edited_text import (
    delete_edited_text,
    get_edited_text,
    put_edited_text_segments,
)
from osii.domain.artifacts.object_artifacts import get_object_artifact_summary
from osii.domain.artifacts.object_processing import get_object_processing_metadata
from osii.domain.artifacts.object_summaries import get_object_summaries
from osii.domain.artifacts.read_enrichments import list_scope_enrichments
from osii.domain.artifacts.source_files import get_source_file_path
from osii.domain.artifacts.text_representations import (
    list_text_representations,
)
from osii.domain.read.docs import get_doc_meta, get_doc_overview
from osii.domain.read.sidecar import SidecarLibraryReader
from osii.domain.read.manifest import list_manifest_records
from osii.domain.read.segments import list_segments
from osii.domain.read.synthesis import (
    get_synth_text,
    get_synth_toml,
    list_syntheses,
    get_suggested_metadata,
)
from osii.domain.scopes.collections import list_collections_for_file
from osii.domain.keywords.manual import get_manual_keywords, write_manual_keywords
from osii.domain.governance import get_governance, write_governance
from osii.domain.object_deletion import build_deletion_preview, delete_object

router = APIRouter(prefix="/api/objects", tags=["objects"])


@router.get("/{file_id}/governance")
async def get_object_governance(request: Request, file_id: str):
    record = get_governance(request.app.state.osii_root.resolve(), file_id)
    if record is None:
        raise HTTPException(status_code=404, detail="unknown file_id")
    return {"file_id": file_id, "governance": record}


@router.put("/{file_id}/governance")
async def put_object_governance(request: Request, file_id: str, payload: dict):
    try:
        record = write_governance(
            request.app.state.osii_root.resolve(),
            file_id,
            sensitivity_labels=payload.get("sensitivity_labels", []),
            tags=payload.get("tags", []),
            handling_notes=payload.get("handling_notes", ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail="unknown file_id")
    return {"file_id": file_id, "governance": record}


@router.post("/{file_id}/deletion-preview")
async def preview_object_deletion(request: Request, file_id: str, payload: dict):
    try:
        preview = build_deletion_preview(
            request.app.state.osii_root.resolve(),
            request.app.state.shared_volume_root.resolve(),
            request.app.state.upload_originals_root.resolve(),
            file_id,
            str(payload.get("mode") or "sidecar_only"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if preview is None:
        raise HTTPException(status_code=404, detail="unknown file_id")
    return preview


@router.delete("/{file_id}")
async def delete_object_route(request: Request, file_id: str, payload: dict):
    try:
        return delete_object(
            request.app.state.osii_root.resolve(),
            request.app.state.shared_volume_root.resolve(),
            request.app.state.upload_originals_root.resolve(),
            file_id,
            mode=str(payload.get("mode") or ""),
            preview_token=str(payload.get("preview_token") or ""),
            confirmation=str(payload.get("confirmation") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{file_id}/keywords/manual")
async def get_object_manual_keywords(request: Request, file_id: str):
    keywords = get_manual_keywords(request.app.state.osii_root.resolve(), file_id)
    if keywords is None:
        return {"error": "unknown file_id"}
    return {"file_id": file_id, "keywords": keywords}


@router.put("/{file_id}/keywords/manual")
async def put_object_manual_keywords(request: Request, file_id: str, payload: dict):
    try:
        keywords = write_manual_keywords(
            request.app.state.osii_root.resolve(), file_id, payload.get("keywords", [])
        )
    except ValueError as exc:
        return {"error": str(exc)}
    if keywords is None:
        return {"error": "unknown file_id"}
    return {"file_id": file_id, "keywords": keywords}


@router.get("/{file_id}")
async def get_object(request: Request, file_id: str):
    osii_root = request.app.state.osii_root.resolve()

    meta = get_doc_meta(osii_root, file_id)
    if meta is None:
        return {"error": "unknown file_id"}

    overview = get_doc_overview(osii_root, file_id)
    processing = get_object_processing_metadata(osii_root, file_id)
    enrichments = list_scope_enrichments(
        osii_root,
        {"scope_type": "object", "file_id": file_id},
    )
    artifact_summary = get_object_artifact_summary(osii_root, file_id)

    return {
        "file_id": file_id,
        "meta": meta,
        "overview": overview,
        "collections": list_collections_for_file(osii_root, file_id),
        "processing": processing,
        "enrichments": enrichments,
        "artifact_summary": artifact_summary,
        "governance": get_governance(osii_root, file_id),
    }


@router.post("/summaries")
async def get_object_summaries_route(request: Request, payload: dict):
    osii_root = request.app.state.osii_root.resolve()

    file_ids = payload.get("file_ids", [])
    if not isinstance(file_ids, list):
        return {"error": "file_ids must be a list"}

    return {
        "summaries": get_object_summaries(osii_root, file_ids),
    }


def _source_path(request: Request, file_id: str):
    return get_source_file_path(
        request.app.state.osii_root.resolve(),
        request.app.state.shared_volume_root,
        request.app.state.upload_originals_root,
        file_id,
    )


@router.get("/{file_id}/thumbnail")
def get_object_thumbnail(request: Request, file_id: str):
    from osii.domain.artifacts.office_thumbnails import office_thumbnail

    path = _source_path(request, file_id)
    thumbnail = office_thumbnail(path) if path is not None else None
    if thumbnail is None:
        return Response(status_code=404, headers={"Cache-Control": "no-store"})
    image, media_type = thumbnail
    return Response(image, media_type=media_type, headers={"Cache-Control": "private, max-age=300"})


class _OriginalFileResponse(FileResponse):
    """Wait for the first read before committing a successful download or range."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # FileResponse emits headers before opening the file. A folder can allow
        # stat but deny reads, leaving the browser with a truncated 200 or 206.
        pending: Message | None = None
        started = False

        async def send_after_read(message: Message) -> None:
            nonlocal pending, started
            if message["type"] == "http.response.start":
                pending = message
                return
            if pending is not None:
                started = True
                await send(pending)
                pending = None
            await send(message)

        try:
            await super().__call__(scope, receive, send_after_read)
        except PermissionError:
            if started:
                raise
            await JSONResponse(
                status_code=403,
                content={"error": "permission denied reading original file"},
                headers={"Cache-Control": "no-store"},
            )(scope, receive, send)


@router.get("/{file_id}/source", responses={
    403: {"description": "Permission denied reading original file"},
    404: {"description": "Original file unavailable"},
})
def get_object_source(request: Request, file_id: str):
    source_path = _source_path(request, file_id)
    if source_path is None:
        return JSONResponse(
            status_code=404,
            content={"error": "source file not found"},
            headers={"Cache-Control": "no-store"},
        )

    return _OriginalFileResponse(source_path)


@router.get("/{file_id}/texts/edited")
async def get_object_edited_text(request: Request, file_id: str):
    osii_root = request.app.state.osii_root.resolve()

    result = get_edited_text(osii_root, file_id)
    if result is None:
        return {"error": "unknown file_id"}

    return result


@router.put("/{file_id}/texts/edited")
async def put_object_edited_text(request: Request, file_id: str, payload: dict):
    osii_root = request.app.state.osii_root.resolve()

    segments = payload.get("segments")
    if not isinstance(segments, list):
        return {"error": "segments must be a list"}

    try:
        result = put_edited_text_segments(osii_root, file_id, segments)
    except ValueError as exc:
        return {"error": str(exc)}

    if result is None:
        return {"error": "unknown file_id"}

    stale = mark_artifacts_stale(
        osii_root,
        file_id,
        embeddings=True,
        search_chunks=True,
    )

    return {
        **result,
        "stale": stale.get("stale", {}),
    }


@router.delete("/{file_id}/texts/edited")
async def delete_object_edited_text(request: Request, file_id: str):
    osii_root = request.app.state.osii_root.resolve()

    result = delete_edited_text(osii_root, file_id)
    if result is None:
        return {"error": "unknown file_id"}

    stale = mark_artifacts_stale(
        osii_root,
        file_id,
        embeddings=True,
        search_chunks=True,
    )

    return {
        **result,
        "stale": stale.get("stale", {}),
    }


@router.get("/{file_id}/manifest")
async def get_object_manifest(request: Request, file_id: str):
    osii_root = request.app.state.osii_root.resolve()
    return {
        "file_id": file_id,
        "records": list_manifest_records(osii_root, file_id),
    }


@router.get("/{file_id}/texts")
async def get_object_text_representations_route(request: Request, file_id: str):
    osii_root = request.app.state.osii_root.resolve()

    representations = list_text_representations(osii_root, file_id)
    if representations is None:
        return {"error": "unknown file_id"}

    return {
        "file_id": file_id,
        "representations": representations,
        "segments": list_segments(osii_root, file_id),
    }


@router.get("/{file_id}/texts/preferred")
async def get_object_preferred_text(request: Request, file_id: str):
    osii_root = request.app.state.osii_root.resolve()

    reader = SidecarLibraryReader(osii_root)
    preferred = reader.get_representation(file_id)
    if preferred is None:
        return {"error": "unknown file_id or text not found"}

    return {
        "file_id": file_id,
        "representation": "edited" if preferred.kind == "edited_text" else "canonical",
        "kind": preferred.kind,
        "text": preferred.text,
        "path": reader.representation_path(file_id).relative_to(osii_root).as_posix(),
    }


@router.get("/{file_id}/syntheses")
async def get_object_syntheses(request: Request, file_id: str):
    osii_root = request.app.state.osii_root.resolve()
    return {
        "file_id": file_id,
        "current_text": get_synth_text(osii_root, file_id),
        "document_metadata": get_suggested_metadata(osii_root, file_id).get(
            "document_metadata"
        ),
        "current_toml": get_synth_toml(osii_root, file_id),
        "syntheses": list_syntheses(osii_root, file_id),
    }


@router.get("/{file_id}/metadata")
def get_document_metadata(request: Request, file_id: str):
    from osii.domain.document_metadata import read_manual_metadata

    root = request.app.state.osii_root.resolve()
    if get_doc_meta(root, file_id) is None:
        raise HTTPException(status_code=404, detail="Unknown file_id")
    revision, _ = read_manual_metadata(root, file_id)
    return {
        "file_id": file_id,
        "revision": revision,
        "document_metadata": get_suggested_metadata(root, file_id).get(
            "document_metadata"
        ),
    }


@router.put("/{file_id}/metadata")
def put_document_metadata(request: Request, file_id: str, payload: dict):
    from osii.domain.document_metadata import save_manual_metadata

    if "expected_revision" not in payload or (
        payload["expected_revision"] is not None
        and not isinstance(payload["expected_revision"], str)
    ):
        raise HTTPException(
            status_code=400,
            detail="expected_revision is required (null for the first edit)",
        )
    try:
        revision, metadata = save_manual_metadata(
            request.app.state.osii_root.resolve(),
            file_id,
            payload.get("values"),
            payload["expected_revision"],
        )
        return {"file_id": file_id, "revision": revision, "document_metadata": metadata}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
