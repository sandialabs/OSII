"""A local operator can read library data by key without a general SQL interface."""

from collections.abc import Callable
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from osii.domain.storage.database_query import QueryBusy, QueryRejected, QueryUnavailable
from osii.domain.storage.record_viewer import RecordViewer

Key = dict[Annotated[str, Field(max_length=64)], Annotated[str, Field(max_length=16384)]]


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    table: str = Field(max_length=64)
    scan: UUID | None = None


class Page(Selection):
    search: str = Field(default="", max_length=512)
    filters: Key = Field(default_factory=dict, max_length=4)
    offset: int = Field(default=0, ge=0, le=2**63-1)


class Record(Selection):
    key: Key = Field(min_length=1, max_length=4)
    start: int = Field(default=0, ge=0, le=2**31-2)


def create_record_router(*, authorize: Callable[..., Any]) -> APIRouter:
    def read_only(response: Response):
        response.headers["Cache-Control"] = "no-store"

    router = APIRouter(prefix="/api/admin/database/records", tags=["database-inspection"],
                       dependencies=[Depends(authorize), Depends(read_only)])

    def viewer(request: Request, scan: UUID | None):
        state = request.app.state
        return RecordViewer(state.osii_root, getattr(state, "database_explorer", None), scan.hex if scan else None)

    def read(operation, *args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except QueryRejected as exc:
            raise HTTPException(422, str(exc)) from None
        except QueryBusy as exc:
            raise HTTPException(429, str(exc)) from None
        except QueryUnavailable as exc:
            raise HTTPException(503, str(exc)) from None
        except KeyError:
            raise HTTPException(404, "This record no longer exists. Refresh the list.") from None

    @router.get("")
    def sources(request: Request, scan: UUID | None = None):
        return viewer(request, scan).sources()

    @router.post("/list")
    def records(request: Request, page: Page):
        return read(viewer(request, page.scan).rows, page.table, search=page.search,
                    filters=page.filters, offset=page.offset)

    @router.post("/row")
    def record(request: Request, row: Record):
        return read(viewer(request, row.scan).row, row.table, row.key, row.start)

    return router
