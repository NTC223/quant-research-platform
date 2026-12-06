from __future__ import annotations

import asyncpg
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.v1.endpoints.admins.deps import StaffContext, require_web_staff
from app.db import admins_overview as overview_repo
from app.db import community_moderation as mod_repo
from app.db import web_staff_audit as audit_repo
from app.db.pool import get_conn
from app.schemas.admins_audit import (
    ActivityBucket,
    ActivityResponse,
    AuditEntryResponse,
    OverviewResponse,
    OverviewStatsResponse,
    RemovedReasonCount,
)
from app.schemas.admins_moderation import REMOVAL_REASON_LABELS, QueueItemResponse

router = APIRouter()


@router.get("", response_model=OverviewResponse)
async def get_overview(
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> OverviewResponse:
    counts = await overview_repo.get_overview_counts(conn)
    latest_posts = [
        QueueItemResponse.model_validate(q) for q in await mod_repo.list_queue(conn, kind="post", limit=5)
    ]
    latest_comments = [
        QueueItemResponse.model_validate(q) for q in await mod_repo.list_queue(conn, kind="comment", limit=5)
    ]

    if staff.role == "lead":
        audit_rows = await audit_repo.list_entries(conn, limit=5)
        latest_audit = [AuditEntryResponse.model_validate(a) for a in audit_rows]
    else:
        latest_audit = []

    return OverviewResponse(
        posts_24h=counts.posts_24h,
        comments_24h=counts.comments_24h,
        posts_7d=counts.posts_7d,
        comments_7d=counts.comments_7d,
        removed_7d=counts.removed_7d,
        latest_posts=latest_posts,
        latest_comments=latest_comments,
        latest_audit=latest_audit,
    )


@router.get("/stats", response_model=OverviewStatsResponse)
async def get_overview_stats(
    days: int = Query(30, description="1 (hôm nay), 7 hoặc 30"),
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> OverviewStatsResponse:
    if days not in (1, 7, 30):
        raise HTTPException(status_code=422, detail="days must be 1, 7 or 30")
    st = await overview_repo.get_stats(conn, days)
    return OverviewStatsResponse(
        days=st["days"],
        start=st["start"],
        series=[vars_(p) for p in st["series"]],
        current=vars_(st["current"]),
        previous=vars_(st["previous"]),
        removed_by_reason=[
            RemovedReasonCount(reason=r, label=REMOVAL_REASON_LABELS.get(r, r), count=n)
            for r, n in st["removed_by_reason"]
        ],
        top_topics=st["top_topics"],
        open_requests=st["open_requests"],
        oldest_open_request_id=st["oldest_open_request_id"],
        oldest_open_request_hours=st["oldest_open_request_hours"],
    )


def vars_(obj) -> dict:
    return {f: getattr(obj, f) for f in obj.__slots__}


@router.get("/activity", response_model=ActivityResponse)
async def get_overview_activity(
    start: date = Query(..., alias="from"),
    end: date = Query(..., alias="to"),
    bucket: str = Query("day", description="day | week | week4 | month | year"),
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> ActivityResponse:
    if bucket not in overview_repo.ACTIVITY_BUCKETS:
        raise HTTPException(status_code=422, detail="bucket must be one of day, week, week4, month, year")
    if end < start:
        raise HTTPException(status_code=422, detail="'to' must not be before 'from'")
    if len(overview_repo.make_buckets(start, end, bucket)) > overview_repo.MAX_ACTIVITY_BUCKETS:
        raise HTTPException(status_code=422, detail="Range is too long for this bucket size")
    rows = await overview_repo.get_activity(conn, start, end, bucket)
    return ActivityResponse(
        start=start.isoformat(),
        end=end.isoformat(),
        bucket=bucket,
        items=[ActivityBucket(**r) for r in rows],
    )
