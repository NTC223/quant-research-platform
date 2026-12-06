from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

_COLUMNS = (
    "c.id, c.post_id, c.author_id, u.username as author_username, c.body, "
    "(select count(*)::int from comment_votes cv_cnt where cv_cnt.comment_id = c.id) as vote_count, "
    "c.created_at, c.updated_at"
)

_COLUMNS_WITH_REMOVAL = (
    "c.id, c.post_id, c.author_id, u.username as author_username, "
    "case when c.deletion_reason is not null then '' else c.body end as body, "
    "(select count(*)::int from comment_votes cv_cnt where cv_cnt.comment_id = c.id) as vote_count, "
    "c.created_at, c.updated_at, "
    "c.deletion_reason as removal_reason, c.deletion_note as removal_note"
)

_SORTABLE = {"date": "c.created_at", "votes": "vote_count"}


@dataclass(slots=True)
class CommentRow:
    id: int
    post_id: int
    author_id: int
    author_username: str
    body: str
    vote_count: int
    created_at: datetime
    updated_at: datetime
    voted_by_me: bool = False
    removal_reason: str | None = None
    removal_note: str | None = None


def _row(rec) -> CommentRow:
    d = dict(rec)
    voted = d.pop("voted_by_me", False)
    return CommentRow(voted_by_me=voted, **d)


async def get_comment(conn, comment_id: int, viewer_id: int) -> CommentRow | None:
    rec = await conn.fetchrow(
        f"select {_COLUMNS}, (cv.user_id is not null) as voted_by_me "
        "from comments c "
        "join users u on u.id = c.author_id "
        "left join comment_votes cv on cv.comment_id = c.id and cv.user_id = $2 "
        "where c.id = $1 and c.deleted_at is null",
        comment_id, viewer_id,
    )
    return _row(rec) if rec else None


async def list_comments(conn, *, post_id: int, viewer_id: int,
                        sort: str = "date", order: str = "asc",
                        skip: int = 0, limit: int = 20) -> list[CommentRow]:
    if sort not in _SORTABLE:
        raise ValueError(f"sort không nằm trong whitelist: {sort}")
    direction = "asc" if order == "asc" else "desc"
    sort_col = _SORTABLE[sort]
    recs = await conn.fetch(
        f"select {_COLUMNS_WITH_REMOVAL}, (cv.user_id is not null) as voted_by_me "
        "from comments c "
        "join users u on u.id = c.author_id "
        "left join comment_votes cv on cv.comment_id = c.id and cv.user_id = $1 "
        "where c.post_id = $2 and (c.deleted_at is null or (c.deletion_reason is not null and c.author_id = $1)) "
        f"order by {sort_col} {direction}, c.id asc "
        "offset $3 limit $4",
        viewer_id, post_id, skip, limit,
    )
    return [_row(r) for r in recs]


async def count_comments(conn, *, post_id: int) -> int:
    return await conn.fetchval(
        "select count(*) from comments where post_id = $1 and deleted_at is null",
        post_id,
    )


async def create_comment(conn, *, post_id: int, author_id: int, body: str) -> CommentRow:
    rec = await conn.fetchrow(
        "insert into comments (post_id, author_id, body) "
        "values ($1, $2, $3) returning id",
        post_id, author_id, body,
    )
    created = await get_comment(conn, rec["id"], author_id)
    assert created is not None
    return created


async def update_comment(conn, comment_id: int, viewer_id: int, body: str) -> CommentRow | None:
    await conn.execute(
        "update comments set body = $2, updated_at = now(), updated_by = $3 "
        "where id = $1",
        comment_id, body, viewer_id,
    )
    return await get_comment(conn, comment_id, viewer_id)


async def delete_comment(conn, comment_id: int, deleted_by: int) -> None:
    await conn.execute(
        "update comments set deleted_at = now(), deleted_by = $2, deletion_reason = null, deletion_note = null "
        "where id = $1 and deleted_at is null",
        comment_id,
        deleted_by,
    )


async def list_comments_by_author(conn, *, author_id: int, viewer_id: int,
                                  skip: int = 0, limit: int = 20) -> list[CommentRow]:
    recs = await conn.fetch(
        f"select {_COLUMNS_WITH_REMOVAL}, (cv.user_id is not null) as voted_by_me "
        "from comments c "
        "join users u on u.id = c.author_id "
        "join posts p on p.id = c.post_id "
        "left join comment_votes cv on cv.comment_id = c.id and cv.user_id = $1 "
        "where c.author_id = $2 and p.deleted_at is null and (c.deleted_at is null or ($1 = $2 and c.deletion_reason is not null)) "
        "and p.topic_id not in (select id from topics where hidden_at is not null) "
        "order by c.created_at desc, c.id desc "
        "offset $3 limit $4",
        viewer_id, author_id, skip, limit,
    )
    return [_row(r) for r in recs]


async def count_comments_by_author(conn, *, author_id: int, viewer_id: int | None = None) -> int:
    return await conn.fetchval(
        "select count(*) from comments c join posts p on p.id = c.post_id "
        "where c.author_id = $1 and p.deleted_at is null and (c.deleted_at is null or ($2::bigint is not null and $2 = $1 and c.deletion_reason is not null)) "
        "and p.topic_id not in (select id from topics where hidden_at is not null)",
        author_id, viewer_id,
    )


