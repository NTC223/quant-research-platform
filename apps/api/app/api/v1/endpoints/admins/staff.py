from __future__ import annotations

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.v1.endpoints.admins.deps import StaffContext, require_web_staff
from app.db import users as users_repo
from app.db import web_staff as staff_repo
from app.db import web_staff_audit as audit_repo
from app.db.pool import get_conn
from app.schemas.admins import (
    AdminMeResponse,
    CandidateListResponse,
    CandidateResponse,
    StaffGrant,
    StaffListResponse,
    StaffResponse,
    StaffTermResponse,
)

router = APIRouter()


def _staff_row_to_audit_dict(row: staff_repo.StaffRow | None) -> dict | None:
    if row is None:
        return None
    return {
        "user_id": row.user_id,
        "username": row.username,
        "role": row.role,
        "granted_by": row.granted_by,
        "granted_at": row.granted_at.isoformat() if row.granted_at else None,
        "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None,
        "revoked_by": row.revoked_by,
    }


@router.get("/me", response_model=AdminMeResponse)
async def get_admins_me(
    staff: StaffContext = Depends(require_web_staff("moderator")),
) -> AdminMeResponse:
    return AdminMeResponse(
        user_id=staff.user.id,
        username=staff.user.username,
        role=staff.role,
    )


@router.get("/staff", response_model=StaffListResponse)
async def list_staff_members(
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> StaffListResponse:
    rows = await staff_repo.list_staff(conn)
    user_ids = [r.user_id for r in rows]
    terms_by_user = await staff_repo.list_terms(conn, user_ids)
    items: list[StaffResponse] = []
    for r in rows:
        item = StaffResponse.model_validate(r)
        item.terms = [StaffTermResponse.model_validate(t) for t in terms_by_user.get(r.user_id, [])]
        items.append(item)
    return StaffListResponse(items=items)


@router.get("/staff/candidates", response_model=CandidateListResponse)
async def search_candidates(
    q: str = Query(..., min_length=2, description="Từ khoá tìm kiếm username/email"),
    limit: int = Query(20, ge=1, le=100),
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> CandidateListResponse:
    rows = await staff_repo.search_candidates(conn, q=q, limit=limit)
    return CandidateListResponse(items=[CandidateResponse.model_validate(r) for r in rows])


@router.post(
    "/staff",
    status_code=status.HTTP_201_CREATED,
    response_model=StaffResponse,
)
async def grant_staff(
    payload: StaffGrant,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> StaffResponse:
    target_user = await users_repo.get_user(conn, payload.user_id)
    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    existing_staff = await staff_repo.get_staff(conn, payload.user_id)
    if existing_staff is not None and existing_staff.role == "lead":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Lead roles are managed internally",
        )
    if existing_staff is not None and existing_staff.role == "moderator" and existing_staff.revoked_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Already a moderator",
        )

    before_state = _staff_row_to_audit_dict(existing_staff)
    new_staff = await staff_repo.grant(
        conn,
        user_id=payload.user_id,
        role="moderator",
        granted_by=staff.user.id,
    )
    after_state = _staff_row_to_audit_dict(new_staff)

    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="staff.grant",
        target_type="user",
        target_id=payload.user_id,
        before=before_state,
        after=after_state,
        reason=None,
    )

    terms_by_user = await staff_repo.list_terms(conn, [new_staff.user_id])
    resp = StaffResponse.model_validate(new_staff)
    resp.terms = [StaffTermResponse.model_validate(t) for t in terms_by_user.get(new_staff.user_id, [])]
    return resp


@router.delete("/staff/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_staff(
    user_id: int,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> None:
    target_staff = await staff_repo.get_staff(conn, user_id)
    if target_staff is None or target_staff.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Staff member not found or already revoked",
        )

    if target_staff.role == "lead":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Lead roles are managed internally",
        )

    before_state = _staff_row_to_audit_dict(target_staff)
    revoked_staff = await staff_repo.revoke(
        conn,
        user_id=user_id,
        revoked_by=staff.user.id,
    )
    after_state = _staff_row_to_audit_dict(revoked_staff)

    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="staff.revoke",
        target_type="user",
        target_id=user_id,
        before=before_state,
        after=after_state,
        reason=None,
    )
