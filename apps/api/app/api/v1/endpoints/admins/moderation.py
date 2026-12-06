from __future__ import annotations

from datetime import datetime
from typing import Literal

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.v1.endpoints.admins.deps import StaffContext, require_web_staff
from app.db import community_moderation as mod_repo
from app.db import web_staff_audit as audit_repo
from app.db.pool import get_conn
from app.schemas.admins_moderation import (
    REMOVAL_REASON_LABELS,
    RemovalReason,
    PinRequest,
    QueueItemResponse,
    QueueResponse,
    RemovalReasonItem,
    RemovalRequest,
    RemovedItemResponse,
    RemovedListResponse,
)

router = APIRouter()


@router.get("/reasons", response_model=list[RemovalReasonItem])
async def list_removal_reasons(
    staff: StaffContext = Depends(require_web_staff("moderator")),
) -> list[RemovalReasonItem]:
    return [
        RemovalReasonItem(value=code, label=label)
        for code, label in REMOVAL_REASON_LABELS.items()
    ]


@router.get("/queue", response_model=QueueResponse)
async def get_moderation_queue(
    kind: Literal["all", "post", "comment"] = Query("all"),
    topic_id: int | None = Query(None),
    since: datetime | None = Query(None),
    until: datetime | None = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> QueueResponse:
    skip = (page - 1) * size
    items = await mod_repo.list_queue(
        conn,
        kind=kind,
        topic_id=topic_id,
        since=since,
        until=until,
        skip=skip,
        limit=size,
    )
    total = await mod_repo.count_queue(
        conn,
        kind=kind,
        topic_id=topic_id,
        since=since,
        until=until,
    )
    pages = (total + size - 1) // size if total > 0 else 1
    return QueueResponse(
        items=[QueueItemResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/removed", response_model=RemovedListResponse)
async def get_removed_list(
    kind: Literal["all", "post", "comment"] = Query("all"),
    reason: RemovalReason | None = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> RemovedListResponse:
    skip = (page - 1) * size
    items = await mod_repo.list_removed(conn, kind=kind, reason=reason, skip=skip, limit=size)
    total = await mod_repo.count_removed(conn, kind=kind, reason=reason)
    pages = (total + size - 1) // size if total > 0 else 1
    return RemovedListResponse(
        items=[RemovedItemResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.post(
    "/posts/{post_id}/remove",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_post_endpoint(
    post_id: int,
    payload: RemovalRequest,
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> None:
    try:
        snapshot = await mod_repo.remove_post(
            conn,
            post_id,
            by=staff.user.id,
            reason=payload.reason,
            note=payload.note,
        )
    except mod_repo.NotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except mod_repo.Conflict as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="post.remove",
        target_type="post",
        target_id=post_id,
        before=snapshot,
        after={
            "deleted_by": staff.user.id,
            "deletion_reason": payload.reason,
            "deletion_note": payload.note,
        },
        reason=payload.reason,
    )


@router.post(
    "/comments/{comment_id}/remove",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_comment_endpoint(
    comment_id: int,
    payload: RemovalRequest,
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> None:
    try:
        snapshot = await mod_repo.remove_comment(
            conn,
            comment_id,
            by=staff.user.id,
            reason=payload.reason,
            note=payload.note,
        )
    except mod_repo.NotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except mod_repo.Conflict as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="comment.remove",
        target_type="comment",
        target_id=comment_id,
        before=snapshot,
        after={
            "deleted_by": staff.user.id,
            "deletion_reason": payload.reason,
            "deletion_note": payload.note,
        },
        reason=payload.reason,
    )


@router.post(
    "/posts/{post_id}/restore",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def restore_post_endpoint(
    post_id: int,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> None:
    try:
        snapshot = await mod_repo.restore_post(conn, post_id)
    except mod_repo.NotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except mod_repo.Conflict as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="post.restore",
        target_type="post",
        target_id=post_id,
        before=snapshot,
        after={
            "deleted_at": None,
            "deleted_by": None,
            "deletion_reason": None,
            "deletion_note": None,
        },
    )


@router.post(
    "/comments/{comment_id}/restore",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def restore_comment_endpoint(
    comment_id: int,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> None:
    try:
        snapshot = await mod_repo.restore_comment(conn, comment_id)
    except mod_repo.NotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except mod_repo.Conflict as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="comment.restore",
        target_type="comment",
        target_id=comment_id,
        before=snapshot,
        after={
            "deleted_at": None,
            "deleted_by": None,
            "deletion_reason": None,
            "deletion_note": None,
        },
    )


@router.put(
    "/posts/{post_id}/pin",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def pin_post_endpoint(
    post_id: int,
    payload: PinRequest,
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> None:
    try:
        async with conn.transaction():
            result = await mod_repo.set_post_pin(conn, post_id, payload.position)
            if result["before"] != result["after"] or result["displaced"]:
                await audit_repo.record(
                    conn,
                    actor_user_id=staff.user.id,
                    actor_kind="staff",
                    action="post.pin" if payload.position else "post.unpin",
                    target_type="post",
                    target_id=post_id,
                    before={"pin_order": result["before"]},
                    after={
                        "pin_order": result["after"],
                        "topic_id": result["topic_id"],
                        "displaced": result["displaced"],
                    },
                )
    except mod_repo.NotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except mod_repo.Conflict as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
