from __future__ import annotations

from datetime import datetime
from typing import Literal

import asyncpg
from fastapi import APIRouter, Depends, Query

from app.api.v1.endpoints.admins.deps import StaffContext, require_web_staff
from app.db import web_staff_audit as audit_repo
from app.db.pool import get_conn
from app.schemas.admins_audit import AuditEntryResponse, AuditListResponse

router = APIRouter()


@router.get("", response_model=AuditListResponse)
async def list_audit_entries(
    actor_user_id: int | None = Query(None),
    actor_status: Literal["current", "former"] | None = Query(None),
    actor_role: Literal["moderator", "lead"] | None = Query(None),
    action: str | None = Query(None),
    since: datetime | None = Query(None),
    until: datetime | None = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=100),
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AuditListResponse:
    effective_actor_user_id = staff.user.id if staff.role != "lead" else actor_user_id

    skip = (page - 1) * size
    items = await audit_repo.list_entries(
        conn,
        actor_user_id=effective_actor_user_id,
        actor_status=actor_status,
        actor_role=actor_role,
        action=action,
        since=since,
        until=until,
        skip=skip,
        limit=size,
    )
    total = await audit_repo.count_entries(
        conn,
        actor_user_id=effective_actor_user_id,
        actor_status=actor_status,
        actor_role=actor_role,
        action=action,
        since=since,
        until=until,
    )
    pages = (total + size - 1) // size if total > 0 else 1

    return AuditListResponse(
        items=[AuditEntryResponse.model_validate(row) for row in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )
