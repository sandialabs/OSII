"""Metadata-only discovery for the active local desktop library."""

import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from osii.domain.processing.directory_scan import checked_path
from osii.volume.models import ScanOptions

router = APIRouter(prefix="/api/desktop-inventory")


def _context(request):
    return request.app.state.inventory_store, request.app.state.shared_volume_root


def _source(store, root):
    return next((source for source in store.sources() if source["root"] == str(root)), None)


@router.get("/status")
def status(request: Request):
    store, root = _context(request)
    source = _source(store, root)
    runs = store.source_scans(source["id"]) if source else []
    latest = runs[0] if runs else None
    if latest:
        latest["manageable"] = bool(json.loads(latest.pop("payload")).get("desktop"))
        latest.pop("owner", None)
    return {"source_id": source["id"] if source else None, "accessible": root.is_dir(), "run": latest}


@router.get("/largest-folders")
def largest_folders(request: Request):
    store, root = _context(request)
    source = _source(store, root)
    if source is None:
        return {"items": []}
    with store.connect() as db:
        rows = db.execute(
            """SELECT parent, SUM(size_bytes) AS bytes FROM entries WHERE source_id=?
            AND status='present' AND kind='file' AND metadata_state='known'
            GROUP BY parent ORDER BY bytes DESC, parent LIMIT 5""",
            (source["id"],),
        )
        return {"items": [dict(row) for row in rows]}


@router.post("/scan", status_code=202)
def scan(request: Request):
    store, root = _context(request)
    try:
        source = store.register_source(root)
        options = ScanOptions(show_hidden=False, isolate=True)
        return store.run(store.new_scan(source["id"], options, desktop=True))
    except (ValueError, OSError) as exc:
        raise HTTPException(422, "Could not start the scan. Check folder access and any unfinished scan.") from exc


@router.post("/runs/{run_id}/{action}")
def control(request: Request, run_id: int, action: Literal["pause", "resume", "cancel"]):
    store, root = _context(request)
    try:
        run = store.run(run_id)
        source = _source(store, root)
        if (not source or run["kind"] != "scan" or run["source_id"] != source["id"]
                or not json.loads(run["payload"]).get("desktop")):
            raise KeyError(run_id)
        return store.control(run_id, action)
    except KeyError as exc:
        raise HTTPException(404, "Scan not found for this library") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


class Selection(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


@router.post("/select")
def select(request: Request, payload: Selection):
    store, root = _context(request)
    source = _source(store, root)
    if source is None or not root.is_dir():
        raise HTTPException(422, "Reconnect the document folder before sending files to Intake.")
    with store.connect() as db:
        entries = db.execute(
            """SELECT path, name, size_bytes FROM entries WHERE source_id=? AND kind='file'
            AND status='present' AND metadata_state='known' AND id IN (SELECT value FROM json_each(?))
            ORDER BY id""",
            (source["id"], json.dumps(payload.ids)),
        ).fetchall()
    files = []
    for entry in entries:
        try:
            path = checked_path(root, entry["path"])
            if path.is_file():
                files.append({"path": str(path), "name": entry["name"], "size_bytes": entry["size_bytes"]})
        except (OSError, ValueError):
            continue
    if len(files) != len(set(payload.ids)):
        raise HTTPException(409, "Some selected files are unavailable. Refresh the inventory and select again.")
    return {"files": files}
