"""Local sidecar workflow for processing already-catalogued documents."""

from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from osii.domain.processing import file_methods, options

router = APIRouter(prefix="/processing-options")


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: dict
    label: str = Field(min_length=1, max_length=512)
    folder: str | None = None
    file_ids: list[str] | None = None
    method: str = Field(min_length=1, max_length=200)
    bindings: dict[str, str] = Field(default_factory=dict)


class Submit(BaseModel):
    mode: Literal["missing", "refresh", "different", "all"]
    trial: bool


def _call(request, func, *args):
    if getattr(request.app.state, "postgres_library", None) is not None:
        raise HTTPException(409, detail="Processing options require a local sidecar library.")
    try:
        return func(request.app.state.osii_root.resolve(), *args)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(409, detail=str(exc)) from exc


@router.get("")
def available(request: Request):
    return {**_call(request, file_methods.catalog), "recent": _call(request, options.recent)}


@router.post("")
def create(request: Request, selection: Selection):
    state = request.app.state
    return _call(request, options.create, selection,
                 [str(state.shared_volume_root), str(state.upload_originals_root)])


@router.post("/{pid}/prepare")
def prepare(request: Request, pid: str):
    return _call(request, options.prepare, pid)


@router.get("/{pid}")
def status(request: Request, pid: str):
    return _call(request, options.status, pid)


@router.post("/{pid}/queue")
def submit(request: Request, pid: str, payload: Submit):
    _call(request, options.queue, pid, payload.mode, payload.trial)
    return status(request, pid)
