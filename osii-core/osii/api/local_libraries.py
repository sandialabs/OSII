"""One selected sidecar library per local workbench, with request-local bindings."""

from copy import copy
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.datastructures import Headers, State
from starlette.responses import JSONResponse
from starlette.routing import Mount

from osii.domain.processing.jobs import queue_activity, using_job_store
from osii.domain.storage.local_libraries import (
    DEFAULT_ID, LOCK, file_count, library_root, prepare_library, read_registry,
    save_library, save_registry,
)

router = APIRouter(prefix="/api/libraries", tags=["libraries"])


class LibraryName(BaseModel):
    name: str = Field(max_length=120)
    emoji: str | None = Field(default=None, pattern=r"^\p{Extended_Pictographic}\uFE0F?$")
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")


class NewLibrary(LibraryName):
    path: str = Field(min_length=1, max_length=4096)


def _base(request: Request):
    if os.getenv("OSII_STANDALONE") == "1" and request.method != "GET":
        raise HTTPException(409, "Use Open my library in the desktop app to manage libraries.")
    base = request.scope.get("library_base")
    if base is None:
        raise HTTPException(404, "Library switching is available in local file storage.")
    return base


@router.get("")
def libraries(request: Request):
    state = _base(request)
    base = state.osii_root
    registry = read_registry(base)
    return {
        "active": registry["active"],
        "items": [
            {"id": key, "name": item["name"], "path": item.get("source", str(state.shared_volume_root)),
             "emoji": item.get("emoji", "📚"), "color": item.get("color", "#007481"),
             "files": file_count(library_root(base, key))}
            for key, item in registry["items"].items()
        ],
    }


@router.post("")
def create(request: Request, payload: NewLibrary):
    state = _base(request)
    try:
        return {"id": save_library(state.osii_root, state.shared_volume_root, payload.name, payload.path,
                                   emoji=payload.emoji, color=payload.color)}
    except (OSError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.patch("/{identifier}")
def rename(request: Request, identifier: str, payload: LibraryName):
    state = _base(request)
    try:
        return {"id": save_library(state.osii_root, state.shared_volume_root, payload.name, identifier=identifier,
                                   emoji=payload.emoji, color=payload.color)}
    except KeyError as exc:
        raise HTTPException(404, "Unknown library.") from exc
    except (OSError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/{identifier}/open")
def open_library(request: Request, identifier: str):
    base = _base(request).osii_root
    with LOCK:
        registry = read_registry(base)
        if identifier not in registry["items"]:
            raise HTTPException(404, "Unknown library.")
        if registry["active"] != request.scope["library_id"]:
            raise HTTPException(409, "The library changed. Refresh before switching.")
        if identifier != registry["active"]:
            activity = queue_activity()
            if activity["running"] or activity["queued"] or request.scope["library_gate"].writing:
                raise HTTPException(409, "Pause active and queued runs or wait for them to finish before switching libraries.")
            root = library_root(base, identifier)
            if not root.is_dir():
                raise HTTPException(409, "This library’s local data folder is missing. Restore it before opening.")
            if identifier != DEFAULT_ID:
                prepare_library(root)
            registry["active"] = identifier
            save_registry(base, registry)
    return {"active": identifier}


class LibraryRequests:
    """Pin requests, including streaming responses, to the library they started in."""

    def __init__(self, app):
        self.app = app
        self.writing = 0
        self._current = None
        self._inventory = None

    def _library_app(self, original, root, source):
        if self._current is None or self._current.state.osii_root != root:
            current = copy(original)
            current.state = State({
                "osii_root": root, "shared_volume_root": source,
                "shared_volume_host_path": str(source), "source_kind": "auto",
                "filesystem_mode": "local", "upload_originals_root": root.parent / "uploads",
                "rag_reranker": getattr(original.state, "rag_reranker", None),
            })
            self._current = current
            self._inventory = None
        return self._current

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["app"].state.filesystem_mode != "local":
            return await self.app(scope, receive, send)
        original = scope["app"]
        base = original.state.osii_root
        path = scope["path"]
        writing = scope["method"] not in {"GET", "HEAD", "OPTIONS"} and not path.startswith("/api/libraries")
        with LOCK:
            registry = read_registry(base)
            identifier = registry["active"]
            expected = Headers(scope=scope).get("x-osii-library")
            stale = expected and expected != identifier
            if writing and not stale:
                self.writing += 1
        if stale:
            return await JSONResponse({"detail": "Another tab opened a different library. Reload to continue."},
                                      status_code=409)(scope, receive, send)
        try:
            scope.update(library_base=original.state, library_id=identifier, library_gate=self)
            if identifier == DEFAULT_ID:
                return await self.app(scope, receive, send)
            root = library_root(base, identifier)
            source = Path(registry["items"][identifier]["source"])
            scope["app"] = self._library_app(original, root, source)
            with using_job_store(root):
                if path.startswith("/api/volume/"):
                    if self._inventory is None:
                        from osii.volume.api import create_app
                        inventory = create_app(root / "state" / "inventory.sqlite3", api_prefix="", discovery_enabled=False)
                        inventory.state.volume_store.initialize()
                        self._inventory = Mount("/api/volume", app=inventory)
                    return await self._inventory(scope, receive, send)
                await self.app(scope, receive, send)
        finally:
            if writing:
                with LOCK:
                    self.writing -= 1
