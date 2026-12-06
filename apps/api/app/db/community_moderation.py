from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.schemas.admins_moderation import RemovalReason


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


@dataclass(slots=True)
class QueueItem:
    kind: Literal["post", "comment"]
    id: int
    post_id: int
    post_title: str
    topic_id: int
    topic_name: str
    author_id: int
    author_username: str
    excerpt: str
    created_at: datetime
    body: str
    pin_order: int | None


@dataclass(slots=True)
class RemovedItem:
    kind: Literal["post", "comment"]
    id: int
    post_id: int
    post_title: str
    topic_id: int
    topic_name: str
    author_id: int
    author_username: str
    excerpt: str
    created_at: datetime
    body: str
    removed_by: int | None
    removed_by_username: str | None
    reason: RemovalReason
    note: str | None
    removed_at: datetime


_QUEUE_POSTS_SQL = """
    select
        'post'::text as kind,
        p.id as id,
        p.id as post_id,
        p.title as post_title,
        p.topic_id as topic_id,
        t.name as topic_name,
        p.author_id as author_id,
        u.username as author_username,
        substring(p.body from 1 for 200) as excerpt,
        p.created_at as created_at,
        p.body as body,
        p.pin_order as pin_order
    from posts p
    join topics t on t.id = p.topic_id
    join users u on u.id = p.author_id
    where p.deleted_at is null
      and ($1::int is null or p.topic_id = $1)
      and ($2::timestamptz is null or p.created_at >= $2)
      and ($3::timestamptz is null or p.created_at <= $3)
"""

_QUEUE_COMMENTS_SQL = """
    select
        'comment'::text as kind,
        c.id as id,
        c.post_id as post_id,
        p.title as post_title,
        p.topic_id as topic_id,
        t.name as topic_name,
        c.author_id as author_id,
        u.username as author_username,
        substring(c.body from 1 for 200) as excerpt,
        c.created_at as created_at,
        c.body as body,
        null::smallint as pin_order
    from comments c
    join posts p on p.id = c.post_id and p.deleted_at is null
    join topics t on t.id = p.topic_id
    join users u on u.id = c.author_id
    where c.deleted_at is null
      and ($1::int is null or p.topic_id = $1)
      and ($2::timestamptz is null or c.created_at >= $2)
      and ($3::timestamptz is null or c.created_at <= $3)
"""

_REMOVED_POSTS_SQL = """
    select
        'post'::text as kind,
        p.id as id,
        p.id as post_id,
        p.title as post_title,
        p.topic_id as topic_id,
        t.name as topic_name,
        p.author_id as author_id,
        u.username as author_username,
        substring(p.body from 1 for 200) as excerpt,
        p.created_at as created_at,
        p.body as body,
        p.deleted_by as removed_by,
        ru.username as removed_by_username,
        p.deletion_reason as reason,
        p.deletion_note as note,
        p.deleted_at as removed_at
    from posts p
    join topics t on t.id = p.topic_id
    join users u on u.id = p.author_id
    left join users ru on ru.id = p.deleted_by
    where p.deletion_reason is not null
"""

_REMOVED_COMMENTS_SQL = """
    select
        'comment'::text as kind,
        c.id as id,
        c.post_id as post_id,
        p.title as post_title,
        p.topic_id as topic_id,
        t.name as topic_name,
        c.author_id as author_id,
        u.username as author_username,
        substring(c.body from 1 for 200) as excerpt,
        c.created_at as created_at,
        c.body as body,
        c.deleted_by as removed_by,
        ru.username as removed_by_username,
        c.deletion_reason as reason,
        c.deletion_note as note,
        c.deleted_at as removed_at
    from comments c
    join posts p on p.id = c.post_id
    join topics t on t.id = p.topic_id
    join users u on u.id = c.author_id
    left join users ru on ru.id = c.deleted_by
    where c.deletion_reason is not null
"""


async def list_queue(
    conn,
    *,
    kind: Literal["all", "post", "comment"] = "all",
    topic_id: int | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    skip: int = 0,
    limit: int = 20,
) -> list[QueueItem]:
    if kind == "post":
        query_sql = f"{_QUEUE_POSTS_SQL} order by created_at desc, id desc offset $4 limit $5"
    elif kind == "comment":
        query_sql = f"{_QUEUE_COMMENTS_SQL} order by created_at desc, id desc offset $4 limit $5"
    else:
        query_sql = (
            f"with q as ({_QUEUE_POSTS_SQL} union all {_QUEUE_COMMENTS_SQL}) "
            "select * from q order by created_at desc, id desc offset $4 limit $5"
        )

    rows = await conn.fetch(query_sql, topic_id, since, until, skip, limit)
    return [QueueItem(**dict(r)) for r in rows]


async def count_queue(
    conn,
    *,
    kind: Literal["all", "post", "comment"] = "all",
    topic_id: int | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> int:
    if kind == "post":
        query_sql = (
            "select count(*) from posts p "
            "where p.deleted_at is null "
            "  and ($1::int is null or p.topic_id = $1) "
            "  and ($2::timestamptz is null or p.created_at >= $2) "
            "  and ($3::timestamptz is null or p.created_at <= $3)"
        )
    elif kind == "comment":
        query_sql = (
            "select count(*) from comments c "
            "join posts p on p.id = c.post_id and p.deleted_at is null "
            "where c.deleted_at is null "
            "  and ($1::int is null or p.topic_id = $1) "
            "  and ($2::timestamptz is null or c.created_at >= $2) "
            "  and ($3::timestamptz is null or c.created_at <= $3)"
        )
    else:
        query_sql = (
            f"with q as ({_QUEUE_POSTS_SQL} union all {_QUEUE_COMMENTS_SQL}) "
            "select count(*) from q"
        )

    return await conn.fetchval(query_sql, topic_id, since, until)


async def list_removed(
    conn,
    *,
    kind: Literal["all", "post", "comment"] = "all",
    reason: RemovalReason | None = None,
    skip: int = 0,
    limit: int = 20,
) -> list[RemovedItem]:
    if kind == "post":
        query_sql = f"{_REMOVED_POSTS_SQL} and ($1::text is null or p.deletion_reason = $1) order by removed_at desc, id desc offset $2 limit $3"
    elif kind == "comment":
        query_sql = f"{_REMOVED_COMMENTS_SQL} and ($1::text is null or c.deletion_reason = $1) order by removed_at desc, id desc offset $2 limit $3"
    else:
        query_sql = (
            f"with q as ({_REMOVED_POSTS_SQL} union all {_REMOVED_COMMENTS_SQL}) "
            "select * from q where ($1::text is null or reason = $1) "
            "order by removed_at desc, id desc offset $2 limit $3"
        )

    rows = await conn.fetch(query_sql, reason, skip, limit)
    return [RemovedItem(**dict(r)) for r in rows]


async def count_removed(
    conn,
    *,
    kind: Literal["all", "post", "comment"] = "all",
    reason: RemovalReason | None = None,
) -> int:
    posts_sql = "select count(*) from posts where deletion_reason is not null and ($1::text is null or deletion_reason = $1)"
    comments_sql = "select count(*) from comments where deletion_reason is not null and ($1::text is null or deletion_reason = $1)"
    if kind == "post":
        return await conn.fetchval(posts_sql, reason)
    if kind == "comment":
        return await conn.fetchval(comments_sql, reason)
    return await conn.fetchval(f"select ({posts_sql}) + ({comments_sql})", reason)


async def remove_post(
    conn,
    post_id: int,
    *,
    by: int,
    reason: RemovalReason,
    note: str | None = None,
) -> dict:
    post = await conn.fetchrow(
        "select id, topic_id, author_id, title, slug, body, created_at, deleted_at "
        "from posts where id = $1",
        post_id,
    )
    if post is None:
        raise NotFound(f"Post {post_id} not found")
    if post["deleted_at"] is not None:
        raise Conflict(f"Post {post_id} already deleted or removed")

    snapshot = {
        "id": post["id"],
        "topic_id": post["topic_id"],
        "author_id": post["author_id"],
        "title": post["title"],
        "slug": post["slug"],
        "body": post["body"],
        "created_at": post["created_at"].isoformat() if post["created_at"] else None,
        "deleted_at": None,
    }

    updated_id = await conn.fetchval(
        "update posts "
        "set deleted_at = now(), deleted_by = $2, deletion_reason = $3, deletion_note = $4, pin_order = null "
        "where id = $1 and deleted_at is null "
        "returning id",
        post_id,
        by,
        reason,
        note,
    )
    if not updated_id:
        raise Conflict(f"Post {post_id} already deleted or removed")

    return snapshot


async def restore_post(conn, post_id: int) -> dict:
    post = await conn.fetchrow(
        "select id, topic_id, author_id, title, slug, body, created_at, deleted_at, "
        "deleted_by, deletion_reason, deletion_note "
        "from posts where id = $1",
        post_id,
    )
    if post is None:
        raise NotFound(f"Post {post_id} not found")
    if post["deleted_at"] is None:
        raise Conflict(f"Post {post_id} is not removed")
    if post["deletion_reason"] is None:
        raise Conflict(f"Post {post_id} was self-deleted and cannot be restored")

    snapshot = {
        "id": post["id"],
        "topic_id": post["topic_id"],
        "author_id": post["author_id"],
        "title": post["title"],
        "deleted_at": post["deleted_at"].isoformat() if post["deleted_at"] else None,
        "deleted_by": post["deleted_by"],
        "deletion_reason": post["deletion_reason"],
        "deletion_note": post["deletion_note"],
    }

    updated_id = await conn.fetchval(
        "update posts "
        "set deleted_at = null, deleted_by = null, deletion_reason = null, deletion_note = null, "
        "    updated_at = now() "
        "where id = $1 and deletion_reason is not null "
        "returning id",
        post_id,
    )
    if not updated_id:
        raise Conflict(f"Post {post_id} is not removed")

    return snapshot


async def remove_comment(
    conn,
    comment_id: int,
    *,
    by: int,
    reason: RemovalReason,
    note: str | None = None,
) -> dict:
    comment = await conn.fetchrow(
        "select id, post_id, author_id, body, created_at, deleted_at "
        "from comments where id = $1",
        comment_id,
    )
    if comment is None:
        raise NotFound(f"Comment {comment_id} not found")
    if comment["deleted_at"] is not None:
        raise Conflict(f"Comment {comment_id} already deleted or removed")

    snapshot = {
        "id": comment["id"],
        "post_id": comment["post_id"],
        "author_id": comment["author_id"],
        "body": comment["body"],
        "created_at": comment["created_at"].isoformat() if comment["created_at"] else None,
        "deleted_at": None,
    }

    updated_id = await conn.fetchval(
        "update comments "
        "set deleted_at = now(), deleted_by = $2, deletion_reason = $3, deletion_note = $4 "
        "where id = $1 and deleted_at is null "
        "returning id",
        comment_id,
        by,
        reason,
        note,
    )
    if not updated_id:
        raise Conflict(f"Comment {comment_id} already deleted or removed")

    return snapshot


async def restore_comment(conn, comment_id: int) -> dict:
    comment = await conn.fetchrow(
        "select id, post_id, author_id, body, created_at, deleted_at, "
        "deleted_by, deletion_reason, deletion_note "
        "from comments where id = $1",
        comment_id,
    )
    if comment is None:
        raise NotFound(f"Comment {comment_id} not found")
    if comment["deleted_at"] is None:
        raise Conflict(f"Comment {comment_id} is not removed")
    if comment["deletion_reason"] is None:
        raise Conflict(f"Comment {comment_id} was self-deleted and cannot be restored")

    parent = await conn.fetchrow(
        "select deleted_at from posts where id = $1",
        comment["post_id"],
    )
    if parent is None or parent["deleted_at"] is not None:
        raise Conflict("Parent post is deleted")

    snapshot = {
        "id": comment["id"],
        "post_id": comment["post_id"],
        "author_id": comment["author_id"],
        "deleted_at": comment["deleted_at"].isoformat() if comment["deleted_at"] else None,
        "deleted_by": comment["deleted_by"],
        "deletion_reason": comment["deletion_reason"],
        "deletion_note": comment["deletion_note"],
    }

    updated_id = await conn.fetchval(
        "update comments "
        "set deleted_at = null, deleted_by = null, deletion_reason = null, deletion_note = null, "
        "    updated_at = now() "
        "where id = $1 and deletion_reason is not null "
        "returning id",
        comment_id,
    )
    if not updated_id:
        raise Conflict(f"Comment {comment_id} is not removed")

    return snapshot


async def set_post_pin(conn, post_id: int, position: int | None) -> dict:
    post = await conn.fetchrow(
        "select id, topic_id, pin_order, deleted_at from posts where id = $1 for update", post_id
    )
    if post is None:
        raise NotFound(f"Post {post_id} not found")
    if post["deleted_at"] is not None:
        raise Conflict(f"Post {post_id} is removed")
    topic_id, current = post["topic_id"], post["pin_order"]
    displaced = None
    if position is None:
        await conn.execute("update posts set pin_order = null where id = $1", post_id)
        return {"topic_id": topic_id, "before": current, "after": None, "displaced": None}
    if position == current:
        return {"topic_id": topic_id, "before": current, "after": current, "displaced": None}

    occupant = await conn.fetchval(
        "select id from posts where topic_id = $1 and pin_order = $2 and deleted_at is null for update",
        topic_id, position,
    )
    await conn.execute("update posts set pin_order = null where id = $1", post_id)
    if occupant is not None:
        displaced = {"id": occupant, "new_position": current}
        await conn.execute("update posts set pin_order = $2 where id = $1", occupant, current)
    await conn.execute("update posts set pin_order = $2 where id = $1", post_id, position)
    return {"topic_id": topic_id, "before": current, "after": position, "displaced": displaced}
