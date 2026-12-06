from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.v1.endpoints.admins.deps import StaffContext, require_web_staff
from app.db import resources as repo
from app.db.pool import get_conn
from app.schemas.admins_resources import (
    ResourceRunItem,
    ResourceRunPage,
    ResourceSummaryItem,
    ResourceSummaryResponse,
)

router = APIRouter()


def _window(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    to = date_to or date.today()
    frm = date_from or (to - timedelta(days=6))
    if frm > to:
        raise HTTPException(status_code=422, detail="'from' must not be after 'to'")
    return frm, to


@router.get("/runs", response_model=ResourceRunPage)
async def list_resource_runs(
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to"),
    user_id: int | None = None,
    alpha_id: int | None = None,
    trigger_type: str | None = None,
    outcome: str | None = None,
    sort: Literal["ram", "cpu", "wall", "recorded_at"] = "recorded_at",
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> ResourceRunPage:
    frm, to = _window(date_from, date_to)
    rows, total = await repo.list_runs(
        conn, date_from=frm, date_to=to, user_id=user_id, alpha_id=alpha_id,
        trigger_type=trigger_type, outcome=outcome, sort=sort, page=page, size=size,
    )
    return ResourceRunPage(
        items=[ResourceRunItem(**vars_of(r)) for r in rows],
        total=total, page=page, size=size,
    )


@router.get("/summary", response_model=ResourceSummaryResponse)
async def summarize_resources(
    group_by: Literal["user", "alpha", "trigger_type"],
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to"),
    limit: int = Query(50, ge=1, le=500),
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> ResourceSummaryResponse:
    frm, to = _window(date_from, date_to)
    rows = await repo.summarize(conn, date_from=frm, date_to=to, group_by=group_by, limit=limit)
    return ResourceSummaryResponse(
        items=[ResourceSummaryItem(**vars_of(r)) for r in rows],
        group_by=group_by, date_from=frm, date_to=to,
    )


def vars_of(row) -> dict:
    return {k: getattr(row, k) for k in row.__slots__}
