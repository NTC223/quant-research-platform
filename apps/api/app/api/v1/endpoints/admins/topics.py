from __future__ import annotations

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.v1.endpoints.admins.deps import StaffContext, require_web_staff
from app.db import community_posts as posts_repo
from app.db import community_topics as repo
from app.db import web_staff_audit as audit_repo
from app.db.pool import get_conn
from app.schemas.community import PostListResponse, to_post_response
from app.schemas.admins_topics import (
    AdminTopicListResponse,
    AdminTopicResponse,
    TopicCreate,
    TopicUpdate,
    slugify,
)

router = APIRouter()


def _topic_row_to_audit_dict(row: repo.TopicRow | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row.id,
        "slug": row.slug,
        "name": row.name,
        "description": row.description,
        "sort_order": row.sort_order,
        "hidden_at": row.hidden_at.isoformat() if row.hidden_at else None,
        "post_count": row.post_count,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.get("", response_model=AdminTopicListResponse)
async def list_topics(
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminTopicListResponse:
    rows = await repo.list_topics(conn, include_hidden=True)
    return AdminTopicListResponse(items=[AdminTopicResponse.model_validate(r) for r in rows])


@router.post("", response_model=AdminTopicResponse, status_code=status.HTTP_201_CREATED)
async def create_topic(
    payload: TopicCreate,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminTopicResponse:
    slug = payload.slug or slugify(payload.name)

    existing = await repo.get_topic_by_slug(conn, slug)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Slug already in use",
        )

    try:
        new_topic = await repo.create_topic(
            conn,
            slug=slug,
            name=payload.name,
            description=payload.description,
            sort_order=payload.sort_order,
        )
    except asyncpg.exceptions.UniqueViolationError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Slug already in use",
        )

    after_state = _topic_row_to_audit_dict(new_topic)
    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="topic.create",
        target_type="topic",
        target_id=new_topic.id,
        before=None,
        after=after_state,
        reason=None,
    )

    return AdminTopicResponse.model_validate(new_topic)


@router.patch("/{topic_id}", response_model=AdminTopicResponse)
async def update_topic(
    topic_id: int,
    payload: TopicUpdate,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminTopicResponse:
    existing = await repo.get_topic(conn, topic_id, include_hidden=True)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Topic not found",
        )

    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return AdminTopicResponse.model_validate(existing)

    if "slug" in changes and changes["slug"] != existing.slug:
        slug_conflict = await repo.get_topic_by_slug(conn, changes["slug"])
        if slug_conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Slug already in use",
            )

    before_state = _topic_row_to_audit_dict(existing)

    try:
        updated = await repo.update_topic(conn, topic_id, changes)
    except asyncpg.exceptions.UniqueViolationError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Slug already in use",
        )

    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Topic not found",
        )

    after_state = _topic_row_to_audit_dict(updated)
    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="topic.update",
        target_type="topic",
        target_id=topic_id,
        before=before_state,
        after=after_state,
        reason=None,
    )

    return AdminTopicResponse.model_validate(updated)


@router.delete("/{topic_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_topic(
    topic_id: int,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> None:
    async with conn.transaction():
        existing = await repo.get_topic(conn, topic_id, include_hidden=True)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Topic not found",
            )

        before_state = _topic_row_to_audit_dict(existing)
        counts = await repo.delete_topic_cascade(conn, topic_id)
        before_state["deleted_posts"] = counts["posts"]
        before_state["deleted_comments"] = counts["comments"]

        await audit_repo.record(
            conn,
            actor_user_id=staff.user.id,
            actor_kind="staff",
            action="topic.delete",
            target_type="topic",
            target_id=topic_id,
            before=before_state,
            after=None,
            reason=None,
        )


async def _set_hidden(topic_id: int, hidden: bool, staff: StaffContext, conn: asyncpg.Connection) -> AdminTopicResponse:
    async with conn.transaction():
        existing = await repo.get_topic(conn, topic_id, include_hidden=True)
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
        updated = await repo.set_topic_hidden(conn, topic_id, hidden)
        if (existing.hidden_at is not None) != hidden:
            await audit_repo.record(
                conn,
                actor_user_id=staff.user.id,
                actor_kind="staff",
                action="topic.hide" if hidden else "topic.unhide",
                target_type="topic",
                target_id=topic_id,
                before=_topic_row_to_audit_dict(existing),
                after=_topic_row_to_audit_dict(updated),
                reason=None,
            )
    return AdminTopicResponse.model_validate(updated)


@router.post("/{topic_id}/hide", response_model=AdminTopicResponse)
async def hide_topic(
    topic_id: int,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminTopicResponse:
    return await _set_hidden(topic_id, True, staff, conn)


@router.post("/{topic_id}/unhide", response_model=AdminTopicResponse)
async def unhide_topic(
    topic_id: int,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminTopicResponse:
    return await _set_hidden(topic_id, False, staff, conn)


@router.get("/{topic_id}/posts", response_model=PostListResponse)
async def list_topic_posts_admin(
    topic_id: int,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> PostListResponse:
    if await repo.get_topic(conn, topic_id, include_hidden=True) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
    items = await posts_repo.list_posts(
        conn, viewer_id=staff.user.id, topic_id=topic_id, sort="newest", order="desc",
        skip=(page - 1) * size, limit=size, include_hidden=True,
    )
    total = await posts_repo.count_posts(conn, topic_id=topic_id, include_hidden=True)
    return PostListResponse(
        items=[to_post_response(p) for p in items],
        total=total, page=page, size=size, pages=(total + size - 1) // size if total else 1,
    )
