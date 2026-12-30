"""Loopback Dashboard Builder API for the local sidecar library."""

from contextlib import contextmanager
import json
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from osii.domain import dashboard_answers, dashboard_runs, dashboard_tools
from osii.domain.processing import jobs
from osii.domain.storage.commits import CommitConflict, text_digest
from osii.domain.storage.atomic import atomic_write_text

router = APIRouter(prefix="/api/dashboard-builder", tags=["dashboard-builder"])


@contextmanager
def _errors():
    try:
        yield
    except KeyError as exc:
        raise HTTPException(404, exc.args[0]) from None
    except CommitConflict as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from None


def _root(request: Request) -> Path:
    return request.app.state.osii_root.resolve()


@router.get("/models")
def models(request: Request):
    root = _root(request)
    example = None
    if os.getenv("OSII_DESKTOP_EXAMPLE") == "1":
        example = json.loads((root / "state" / "example.json").read_text(encoding="utf-8"))
    return {**dashboard_tools.model_catalog(root), "library": text_digest(root.as_posix()), "example": example}


@router.get("/workspace")
def read_workspace(request: Request):
    try:
        return json.loads((_root(request) / "state" / "dashboards.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (ValueError, OSError) as exc:
        raise HTTPException(503, "The saved dashboards could not be read.") from exc


@router.put("/workspace")
def save_workspace(request: Request, payload: dict):
    dashboards = payload.get("dashboards")
    active = payload.get("active")
    if (not isinstance(dashboards, list) or not dashboards or not isinstance(active, str)
            or not all(isinstance(item, dict) and isinstance(item.get("id"), str)
                       and isinstance(item.get("cards"), list) for item in dashboards)
            or active not in {item["id"] for item in dashboards}):
        raise HTTPException(422, "The dashboard workspace is incomplete.")
    content = json.dumps({"active": active, "dashboards": dashboards}, ensure_ascii=False)
    if len(content.encode("utf-8")) > 8 * 1024 * 1024:
        raise HTTPException(413, "The saved dashboard workspace is too large.")
    try:
        atomic_write_text(_root(request) / "state" / "dashboards.json", content)
    except OSError as exc:
        raise HTTPException(503, "The dashboard could not be saved.") from exc
    return {"saved": True}


@router.get("/tables")
def tables(request: Request, collection_id: str):
    with _errors():
        return dashboard_runs.saved_tables(_root(request), collection_id)


@router.get("/answer-tables")
def answer_tables(request: Request, collection_id: str):
    with _errors():
        return dashboard_answers.list_tables(_root(request), collection_id)


@router.post("/answers/prepare")
def prepare_answer(request: Request, payload: dashboard_answers.Question):
    with _errors():
        return dashboard_answers.prepare(_root(request), payload)[1]


@router.post("/answers", status_code=202)
def ask(request: Request, payload: dashboard_answers.AnswerRequest):
    with _errors():
        return dashboard_answers.submit(_root(request), payload)


@router.post("/draft")
def draft(request: Request, payload: dashboard_tools.DraftRequest):
    with _errors():
        return dashboard_tools.draft_tool(_root(request), payload)


@router.post("/prepare")
def prepare(request: Request, payload: dashboard_tools.ToolRequest):
    with _errors():
        return dashboard_runs.prepare(_root(request), payload)[1]


@router.post("/runs", status_code=202)
def submit(request: Request, payload: dashboard_tools.RunRequest):
    with _errors():
        return dashboard_runs.submit(_root(request), payload)


@router.get("/runs/{run_id}")
def status(request: Request, run_id: str):
    with _errors():
        return dashboard_runs.status(_root(request), run_id)


@router.post("/runs/{run_id}/cancel")
def cancel(request: Request, run_id: str):
    with _errors():
        current = dashboard_runs.status(_root(request), run_id)
        if current["status"] in {"done", "error", "cancelled"}:
            return current
        return jobs.control_run(run_id, "cancel")


@router.post("/runs/{run_id}/keep")
def keep(request: Request, run_id: str):
    with _errors():
        return dashboard_runs.keep(_root(request), run_id)
