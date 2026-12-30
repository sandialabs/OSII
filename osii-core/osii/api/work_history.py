"""Durable local tool history. Only the active library owns its saved work."""

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from osii.domain.processing.jobs import recent_tool_runs

router = APIRouter(prefix="/api/work-history", tags=["history"])
Kind = Literal["chat", "search", "report"]


class Entry(BaseModel):
    title: str = Field(min_length=1, max_length=400)
    data: dict


class Pin(BaseModel):
    pinned: bool


@contextmanager
def database(request: Request):
    if not request.scope.get("library_id"):
        raise HTTPException(404, "History is only available for local libraries.")
    path = request.app.state.osii_root / "state" / "work.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""
            CREATE TABLE IF NOT EXISTS entries (
                kind TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL,
                updated TEXT NOT NULL, data TEXT NOT NULL, pinned INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(kind, id)
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS recent ON entries(kind, pinned DESC, updated DESC)")
        db.execute("CREATE INDEX IF NOT EXISTS chronological ON entries(kind, updated DESC, id)")
        yield db


@router.get("/{kind}")
def history(
    request: Request,
    kind: Kind,
    q: str = Query("", max_length=200),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    order: Literal["pinned", "recent"] = "pinned",
):
    # Keep the original ordering for existing clients. Match follow-up questions
    # and long prompts without sending entire conversations to the dashboard.
    ordering = "updated DESC, id" if order == "recent" else "pinned DESC, updated DESC, id"
    match = {
        "chat": """EXISTS (
            SELECT 1 FROM json_each(entries.data, '$.messages') AS message
            WHERE CASE WHEN message.type = 'object' THEN
                json_extract(message.value, '$.role') = 'user'
                AND instr(lower(json_extract(message.value, '$.content')), lower(:q)) > 0
            END
        )""",
        "report": "instr(lower(json_extract(data, '$.prompt')), lower(:q)) > 0",
        "search": "instr(lower(json_extract(data, '$.response.query')), lower(:q)) > 0",
    }[kind]
    condition = "kind = :kind"
    if q.strip():
        condition += f" AND (instr(lower(title), lower(:q)) > 0 OR {match})"
    params = {"kind": kind, "q": q.strip(), "limit": limit, "offset": offset}
    with database(request) as db:
        db.execute("BEGIN")
        total = db.execute(f"SELECT count(*) FROM entries WHERE {condition}", params).fetchone()[0]
        rows = db.execute(
            f"""
            SELECT id, title, updated, pinned,
                   json_extract(data, '$.failed') IS 1 AS failed,
                   CASE WHEN json_type(data, '$.scope') = 'object'
                        THEN json_extract(data, '$.scope') END AS scope
            FROM entries WHERE {condition}
            ORDER BY {ordering} LIMIT :limit OFFSET :offset
        """,
            params,
        ).fetchall()
    return {
        "items": [
            {**row, "pinned": bool(row["pinned"]), "failed": bool(row["failed"]),
             "scope": json.loads(row["scope"]) if row["scope"] else None}
            for row in rows
        ],
        "total": total,
        "more": offset + len(rows) < total,
    }


@router.get("/runs/{tool}")
def tool_history(
    request: Request,
    tool: Literal["ask", "wiki", "metadata", "summary", "read", "index", "ocr", "processor"],
    method: str = Query("", max_length=256),
    offset: int = Query(0, ge=0),
    limit: int = Query(40, ge=1, le=100),
):
    if not request.scope.get("library_id"):
        raise HTTPException(404, "History is only available for local libraries.")
    if tool == "processor" and not method:
        raise HTTPException(422, "Choose a processor.")
    rows = recent_tool_runs(tool, method, offset=offset, limit=limit + 1)
    return {"items": rows[:limit], "more": len(rows) > limit}


@router.get("/{kind}/{identifier}")
def get_entry(request: Request, kind: Kind, identifier: UUID):
    with database(request) as db:
        entry = db.execute(
            "SELECT data FROM entries WHERE kind=? AND id=?", (kind, str(identifier))
        ).fetchone()
    if not entry:
        raise HTTPException(404, "This saved item could not be found in the open library.")
    return json.loads(entry["data"])


@router.put("/{kind}/{identifier}")
def save_entry(request: Request, kind: Kind, identifier: UUID, entry: Entry):
    data = json.dumps(entry.data, ensure_ascii=False, allow_nan=False)
    if len(data.encode("utf-8")) > 8 * 1024 * 1024:
        raise HTTPException(
            413, "This item is too large to save. Start a new conversation or download the report."
        )
    with database(request) as db:
        db.execute(
            """
            INSERT INTO entries(kind, id, title, updated, data) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(kind, id) DO UPDATE SET
                title=excluded.title, updated=excluded.updated, data=excluded.data
        """,
            (kind, str(identifier), entry.title.strip(), datetime.now(UTC).isoformat(), data),
        )
    return {"id": identifier}


@router.patch("/{kind}/{identifier}")
def pin_entry(request: Request, kind: Kind, identifier: UUID, update: Pin):
    with database(request) as db:
        if not db.execute(
            "UPDATE entries SET pinned=? WHERE kind=? AND id=?", (update.pinned, kind, str(identifier))
        ).rowcount:
            raise HTTPException(404, "This history item no longer exists.")
    return {"pinned": update.pinned}


@router.delete("/{kind}/{identifier}")
def remove_entry(request: Request, kind: Kind, identifier: UUID):
    with database(request) as db:
        db.execute("DELETE FROM entries WHERE kind=? AND id=?", (kind, str(identifier)))
    return {"id": identifier}
