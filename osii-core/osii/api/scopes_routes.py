from typing import Literal

from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Query, Request

from osii.domain.scopes.metadata_review import PAGE_SIZE, queue_metadata, review_metadata
from osii.domain.scopes import sources
from osii.api.processing_options import router as options_router

from osii.domain.artifacts.scope_artifacts import get_scope_artifact_summary
from osii.domain.read.catalog import load_folders_catalog
from osii.domain.scopes.collections import list_collections
from osii.domain.scopes.descriptors import describe_scope
from osii.domain.scopes.membership import list_scope_file_ids, source_namespace
from osii.domain.scopes.summaries import get_scope_object_summaries
from osii.domain.scopes.overview import get_scope_overview

router = APIRouter(prefix="/api/scopes", tags=["scopes"])
router.include_router(options_router)


SourceKind = Literal["object", "folder", "collection"]


class SourceKey(BaseModel):
    kind: SourceKind
    id: str


class SourceKeys(BaseModel):
    items: list[SourceKey] = Field(max_length=48)


source_router = APIRouter(prefix="/api/scopes", tags=["scopes"])


def _lookup(request, **params):
    state = request.app.state
    if getattr(state, "postgres_library", None) is not None:
        return sources.lookup_postgres(state.postgres_library, **params)
    return sources.lookup(state.osii_root, **params)


@source_router.get("/sources")
def source_page(request: Request, kind: list[SourceKind] = Query(), q: str = Query("", max_length=256),
                parent: str | None = None, offset: int = Query(0, ge=0),
                limit: int = Query(12, ge=1, le=48)):
    try:
        return _lookup(request, kinds=kind, query=q, parent=parent, offset=offset, limit=limit)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@source_router.post("/sources/resolve")
def source_labels(request: Request, payload: SourceKeys):
    items = [item.model_dump() for item in payload.items]
    return _lookup(request, kinds=[i["kind"] for i in items], identities=items, limit=48)


@router.post("/sources/folder")
def folder_source(request: Request, path: str = Query(min_length=1)):
    try:
        return sources.resolve_folder(request.app.state.osii_root, path)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/root")
async def get_root_scope(request: Request):
    osii_root = request.app.state.osii_root.resolve()
    scope = {"scope_type": "root"}
    return {
        "scope": describe_scope(osii_root, scope),
        "member_file_ids": list_scope_file_ids(osii_root, scope),
    }


@router.get("/folders")
async def get_folder_scopes(request: Request):
    osii_root = request.app.state.osii_root.resolve()
    folders = load_folders_catalog(osii_root)

    return {
        "scopes": [
            {
                "scope_type": "folder",
                "scope_id": entry.get("folder_id"),
                "folder_id": entry.get("folder_id"),
                "path": entry.get("path") or "",
                "label": (entry.get("path") or "").strip("/") or "root-folder",
            }
            for entry in folders
            if entry.get("folder_id")
        ],
        # Folder paths are relative to the source root, while file relpaths
        # start with its folder name. Clients need it to place files in folders.
        "source_namespace": source_namespace(osii_root),
    }


@router.get("/collections")
async def get_collection_scopes(request: Request):
    osii_root = request.app.state.osii_root.resolve()
    collections = list_collections(osii_root)

    return {
        "scopes": [
            {
                "scope_type": "collection",
                "scope_id": item["id"],
                "collection_id": item["id"],
                "label": item["name"],
                "kind": item.get("kind", "manual"),
                "description": item.get("description"),
                "document_count": item.get("document_count", 0),
            }
            for item in collections
        ]
    }


@router.post("/describe")
async def describe_scope_route(request: Request, payload: dict):
    osii_root = request.app.state.osii_root.resolve()
    return {
        "scope": describe_scope(osii_root, payload),
        "member_file_ids": list_scope_file_ids(osii_root, payload),
    }


@router.post("/summaries")
async def scope_summaries_route(request: Request, payload: dict):
    osii_root = request.app.state.osii_root.resolve()
    try:
        return get_scope_object_summaries(osii_root, payload.get("scope") or payload)
    except ValueError as exc:
        return {"error": str(exc)}


MetadataField = Literal["author", "agency", "date", "document_type", "title"]


@router.get("/metadata-review")
def review(request: Request, field: MetadataField, label: str | None = None, model: str | None = None,
           only: Literal["all", "unquoted"] = "all", offset: int = Query(0, ge=0)):
    return review_metadata(request.app.state.osii_root.resolve(), field, label=label, model=model,
                           only=only, offset=offset)


class MetadataRerun(BaseModel):
    field: MetadataField
    model: str = Field(min_length=1, max_length=500, pattern=r"\S")
    selected: dict[str, str] = Field(min_length=1, max_length=PAGE_SIZE)


@router.post("/metadata-review/queue")
def rerun_metadata(request: Request, payload: MetadataRerun):
    return queue_metadata(request.app.state.osii_root.resolve(), payload.field, payload.model, payload.selected)


@router.post("/overview")
def scope_overview_route(request: Request, payload: dict):
    try:
        state = request.app.state
        source = state.shared_volume_root if state.filesystem_mode == "local" else None
        return get_scope_overview(state.osii_root.resolve(), payload.get("scope") or payload, source_root=source)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/artifacts")
async def scope_artifacts_route(request: Request, payload: dict):
    osii_root = request.app.state.osii_root.resolve()
    try:
        return get_scope_artifact_summary(osii_root, payload.get("scope") or payload)
    except ValueError as exc:
        return {"error": str(exc)}
