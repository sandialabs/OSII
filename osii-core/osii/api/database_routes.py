"""Composition-supplied authorization around the reusable read-only explorer."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from osii.domain.storage import inspection
from osii.domain.storage.database_query import (
    DatabaseExplorer,
    QueryBusy,
    QueryRejected,
    QueryUnavailable,
)
from osii.domain.storage.sqlite_query import SQLiteExplorer


class DatabaseQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=16_000)
    limit: int = Field(default=100, ge=1, le=200, strict=True)


def local_database(request: Request) -> DatabaseExplorer | SQLiteExplorer:
    state = request.app.state
    scan = request.query_params.get("scan")
    if scan is not None:
        try:
            return SQLiteExplorer(state.osii_root, UUID(scan).hex)
        except ValueError:
            raise HTTPException(422, "Select a saved scan.") from None
    return getattr(state, "database_explorer", None) or SQLiteExplorer(state.osii_root)


def create_database_router(
    explorer_for_request: Callable[[Request], DatabaseExplorer | SQLiteExplorer | None],
    *,
    authorize: Callable[..., Any],
    audit: Callable[[Any, str, str], None] | None = None,
) -> APIRouter:
    """Authorization is mandatory at composition time, never inferred in Core."""
    def no_store(response: Response):
        response.headers["Cache-Control"] = "no-store"

    router = APIRouter(prefix="/api/admin/database", tags=["database-inspection"],
                       dependencies=[Depends(no_store)])
    permission = Depends(authorize)

    def inspect(request, reader, *, refresh=False, **kwargs):
        explorer = explorer_for_request(request)
        if not isinstance(explorer, SQLiteExplorer) or explorer.scan:
            raise HTTPException(409, "Choose the local library for document inspection.")
        try:
            return reader(inspection.snapshot(explorer.root, refresh=refresh), **kwargs)
        except QueryRejected as exc:
            raise HTTPException(422, str(exc)) from None
        except QueryUnavailable as exc:
            raise HTTPException(503, str(exc)) from None

    if explorer_for_request is local_database:
        @router.get("/documents")
        def documents(request: Request, search: str = Query("", max_length=512),
                      state: str = "", method: str = "", index: str = "", sort: str = "filename",
                      desc: bool = False, offset: int = Query(0, ge=0, le=2**31-1),
                      selection: str | None = None, refresh: bool = False, principal=permission):
            return inspect(request, inspection.documents, refresh=refresh, search=search, state=state,
                           method=method, index=index, sort=sort, desc=desc, offset=offset, selection=selection)

        @router.get("/lineage/{file_id}")
        def lineage(request: Request, file_id: str, refresh: bool = False, principal=permission):
            return inspect(request, inspection.lineage, refresh=refresh, file_id=file_id)

    @router.get("/schema")
    def schema(request: Request, principal=permission):
        explorer = explorer_for_request(request)
        if explorer is None:
            return {
                "available": False,
                "backend": "sidecar",
                "tables": [],
                "detail": "Database explorer requires the explicitly selected PostgreSQL backend. Sidecars are unchanged.",
            }
        try:
            return explorer.schema()
        except QueryUnavailable as exc:
            raise HTTPException(503, str(exc)) from None

    @router.post("/query")
    def query(request: Request, payload: DatabaseQuery, principal=permission):
        explorer = explorer_for_request(request)
        if explorer is None:
            raise HTTPException(
                409, "Select PostgreSQL explicitly before using database inspection."
            )
        outcome = "rejected"
        try:
            result = explorer.query(payload.sql, limit=payload.limit)
            outcome = "completed"
            return result
        except QueryRejected as exc:
            raise HTTPException(422, str(exc)) from None
        except QueryBusy as exc:
            raise HTTPException(429, str(exc)) from None
        except QueryUnavailable as exc:
            raise HTTPException(503, str(exc)) from None
        finally:
            if audit is not None:
                # Never persist SQL text, results or database credentials.
                try:
                    audit(
                        principal,
                        outcome,
                        hashlib.sha256(payload.sql.encode()).hexdigest(),
                    )
                except Exception:  # noqa: BLE001 -- Fail closed without leaking audit backend errors.
                    raise HTTPException(
                        503, "Database inspection audit is unavailable. Retry later."
                    ) from None

    return router
