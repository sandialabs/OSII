from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from osii.domain.catalog_db import (
    list_documents,
    list_artifact_records,
    page_folders,
    rebuild_catalog,
    verify_catalog,
)
from osii.domain.processing.pathing import external_catalog_path
from osii.domain.read.browse import BrowseSort, browse_catalog, library_prefixes, normalize_browse_path
from osii.domain.storage.browse_libraries import add_library, list_libraries, normalize_library_path, update_library


router = APIRouter(prefix="/api/catalog", tags=["catalog"])
browse_router = APIRouter(prefix="/api/catalog", tags=["catalog"])


@browse_router.get("/browse")
def browse(
    request: Request,
    path: str = Query("", max_length=4096),
    query: str = Query("", max_length=256),
    sort: BrowseSort = "name-asc",
    limit: int = Query(48, ge=1, le=100),
    offset: int = Query(0, ge=0),
    library: str | None = Query(None, max_length=40),
    include_system: bool = True,
):
    state = request.app.state
    source = state.shared_volume_root
    prefixes = None
    details_path = None
    if library is not None:
        item = next((item for item in list_libraries(state.osii_root, source) if item["id"] == library), None)
        if item is None:
            raise HTTPException(404, "This library shortcut is no longer available.")
        root = Path(item["path"])
        path = normalize_browse_path(path)
        suffix = Path(path)
        folder = root / suffix
        if suffix.anchor or ".." in suffix.parts or not folder.is_relative_to(root) or not _can_browse(request, folder):
            raise HTTPException(422, "Choose a folder inside this library.")
        volume = source.parent
        prefixes = library_prefixes(folder, volume)
        details_path = (normalize_browse_path(folder.relative_to(volume).as_posix()) if folder.is_relative_to(volume)
                        else external_catalog_path(folder).rstrip("/"))
    return {
        **browse_catalog(
            state.osii_root, path=path, query=query, sort=sort, limit=limit, offset=offset,
            postgres=getattr(state, "postgres_library", None), prefixes=prefixes, include_system=include_system,
        ),
        "source_name": source.name,
        **({"details_path": details_path} if library is not None else {}),
    }


def _can_browse(request: Request, path: Path) -> bool:
    state = request.app.state
    return getattr(state, "filesystem_mode", "local") != "mounted" or any(
        path.is_relative_to(root) for root in (state.shared_volume_root, state.upload_originals_root)
    )


class LibraryPath(BaseModel):
    path: str = Field(max_length=4096)


class LibraryName(BaseModel):
    name: str = Field(max_length=120)


@browse_router.get("/libraries")
def browse_libraries(request: Request):
    state = request.app.state
    return {"items": [
        item for item in list_libraries(state.osii_root, state.shared_volume_root)
        if _can_browse(request, Path(item["path"]))
    ]}


@browse_router.post("/libraries")
def add_browse_library(request: Request, payload: LibraryPath):
    try:
        path = normalize_library_path(payload.path)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    if not _can_browse(request, path):
        raise HTTPException(403, "Choose a folder inside a connected source.")
    state = request.app.state
    return add_library(state.osii_root, state.shared_volume_root, path)


@browse_router.patch("/libraries/{library_id}")
def rename_browse_library(request: Request, library_id: str, payload: LibraryName):
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, "Enter a library name.")
    try:
        return update_library(request.app.state.osii_root, library_id, name)
    except KeyError as exc:
        raise HTTPException(404, "This library shortcut is no longer available.") from exc


@browse_router.delete("/libraries/{library_id}")
def remove_browse_library(request: Request, library_id: str):
    try:
        update_library(request.app.state.osii_root, library_id, None)
    except KeyError as exc:
        raise HTTPException(404, "This library shortcut is no longer available.") from exc
    return {"removed": library_id}


@router.get("/status")
def catalog_status(request: Request):
    return verify_catalog(request.app.state.osii_root.resolve())


@router.post("/rebuild")
def rebuild(request: Request):
    return rebuild_catalog(request.app.state.osii_root.resolve())


@router.get("/files")
def files(
    request: Request,
    limit: int = Query(100, ge=1, le=500),
    cursor: str | None = None,
    status: str | None = None,
    suffix: str | None = None,
    path: str | None = None,
    text: str | None = None,
):
    return list_documents(
        request.app.state.osii_root.resolve(),
        limit=limit,
        cursor=cursor,
        status=status,
        suffix=suffix,
        path=path,
        text=text,
    )


@router.get("/folders")
def folders(request: Request, limit: int = Query(100, ge=1, le=500), cursor: str | None = None, path: str | None = None, text: str | None = None):
    return page_folders(request.app.state.osii_root.resolve(), limit=limit, cursor=cursor, path=path, text=text)


@router.get("/artifacts")
def artifacts(request: Request, scope_type: str | None = None, scope_id: str | None = None, kind: str | None = None):
    items = list_artifact_records(request.app.state.osii_root.resolve(), scope_type=scope_type, scope_id=scope_id, kind=kind)
    return {"items": items, "total": len(items)}
