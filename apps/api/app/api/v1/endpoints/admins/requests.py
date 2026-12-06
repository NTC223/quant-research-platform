from __future__ import annotations

import math
from typing import Literal

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status as http_status

from app.api.v1.endpoints.admins.deps import StaffContext, require_web_staff
from app.db import support_requests
from app.db import web_staff_audit as audit_repo
from app.db.pool import get_conn
from app.schemas.requests import (
    AdminRequestListResponse,
    AdminRequestStatusUpdate,
    AdminRequestSummary,
    RequestStatus,
)

router = APIRouter()


@router.get("", response_model=AdminRequestListResponse)
async def list_all_requests(
    status: RequestStatus | None = None,
    q: str | None = Query(default=None, max_length=200),
    assignee: Literal["me", "unassigned"] | None = None,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminRequestListResponse:
    kwargs = dict(status=status, q=q, assignee=assignee, viewer_id=staff.user.id)
    rows = await support_requests.list_requests_all(conn, skip=(page - 1) * size, limit=size, **kwargs)
    total = await support_requests.count_requests_all(conn, **kwargs)
    counts = await support_requests.count_by_status(conn)
    return AdminRequestListResponse(
        items=[
            AdminRequestSummary(
                id=r.id,
                subject=r.subject,
                status=r.status,
                help_type=r.help_type,
                category=r.category,
                requester_username=r.requester_username,
                assignee_username=r.assignee_username,
                created_at=r.created_at,
                last_activity_at=r.last_activity_at,
            )
            for r in rows
        ],
        total=total,
        page=page,
        size=size,
        pages=max(1, math.ceil(total / size)),
        counts={s: counts.get(s, 0) for s in ("open", "awaiting_reply", "solved")},
    )


@router.post("/{request_id}/status", response_model=AdminRequestStatusUpdate)
async def update_request_status(
    request_id: int,
    payload: AdminRequestStatusUpdate,
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminRequestStatusUpdate:
    async with conn.transaction():
        old = await support_requests.set_status(conn, request_id, payload.status, assign_to=staff.user.id)
        if old is None:
            raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Not found")
        await audit_repo.record(
            conn,
            actor_user_id=staff.user.id,
            actor_kind="staff",
            action="request.solve" if payload.status == "solved" else "request.status",
            target_type="support_request",
            target_id=request_id,
            before={"status": old},
            after={"status": payload.status},
            reason=None,
        )
    return payload
