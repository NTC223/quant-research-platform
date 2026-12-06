from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

_COLUMNS = (
    "p.id, p.topic_id, p.author_id, u.username as author_username, p.title, p.slug, "
    "p.body, "
    "(select count(*)::int from comments c where c.post_id = p.id and c.deleted_at is null) as comment_count, "
    "(select count(*)::int from post_votes pv_cnt where pv_cnt.post_id = p.id) as vote_count, "
    "p.created_at, p.updated_at, "
    "greatest(p.created_at, (select max(c.created_at) from comments c where c.post_id = p.id)) as last_activity_at, "
    "p.pin_order"
)

_COLUMNS_WITH_REMOVAL = (
    "p.id, p.topic_id, p.author_id, u.username as author_username, p.title, p.slug, "
    "case when p.deletion_reason is not null then '' else p.body end as body, "
    "(select count(*)::int from comments c where c.post_id = p.id and c.deleted_at is null) as comment_count, "
    "(select count(*)::int from post_votes pv_cnt where pv_cnt.post_id = p.id) as vote_count, "
    "p.created_at, p.updated_at, "
    "greatest(p.created_at, (select max(c.created_at) from comments c where c.post_id = p.id)) as last_activity_at, "
    "p.pin_order, "
    "p.deletion_reason as removal_reason, p.deletion_note as removal_note"
)

_SORTABLE = {
    "newest": "p.created_at",
    "activity": "last_activity_at",
    "votes": "vote_count",
    "comments": "comment_count",
}

_UPDATABLE = frozenset({"title", "body"})


def slugify(title: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", title).strip("-").lower()
    return slug or "post"


@dataclass(slots=True)
class PostRow:
    id: int
    topic_id: int
    author_id: int
    author_username: str
    title: str
    slug: str
    body: str
    comment_count: int
    vote_count: int
    created_at: datetime
    updated_at: datetime
    last_activity_at: datetime
    pin_order: int | None = None
    voted_by_me: bool = False
    removal_reason: str | None = None
    removal_note: str | None = None


def _row(rec) -> PostRow:
    d = dict(rec)
    voted = d.pop("voted_by_me", False)
    return PostRow(voted_by_me=voted, **d)


async def get_post(conn, post_id: int, viewer_id: int) -> PostRow | None:
    rec = await conn.fetchrow(
        f"select {_COLUMNS}, (pv.user_id is not null) as voted_by_me "
        "from posts p "
        "join users u on u.id = p.author_id "
        "left join post_votes pv on pv.post_id = p.id and pv.user_id = $2 "
        "where p.id = $1 and p.deleted_at is null "
        "and p.topic_id not in (select id from topics where hidden_at is not null)",
        post_id, viewer_id,
    )
    return _row(rec) if rec else None


async def get_post_for_reader(conn, post_id: int, viewer_id: int) -> PostRow | None:
    rec = await conn.fetchrow(
        f"select {_COLUMNS_WITH_REMOVAL}, (pv.user_id is not null) as voted_by_me "
        "from posts p "
        "join users u on u.id = p.author_id "
        "left join post_votes pv on pv.post_id = p.id and pv.user_id = $2 "
        "where p.id = $1 and (p.deleted_at is null or (p.deletion_reason is not null and p.author_id = $2)) "
        "and p.topic_id not in (select id from topics where hidden_at is not null)",
        post_id, viewer_id,
    )
    return _row(rec) if rec else None


async def list_posts(conn, *, viewer_id: int, topic_id: int | None = None,
                     sort: str = "newest", order: str = "desc",
                     skip: int = 0, limit: int = 20, include_hidden: bool = False) -> list[PostRow]:
    if sort not in _SORTABLE:
        raise ValueError(f"sort không nằm trong whitelist: {sort}")
    direction = "asc" if order == "asc" else "desc"
    sort_col = _SORTABLE[sort]
    recs = await conn.fetch(
        f"select {_COLUMNS}, (pv.user_id is not null) as voted_by_me "
        "from posts p "
        "join users u on u.id = p.author_id "
        "left join post_votes pv on pv.post_id = p.id and pv.user_id = $1 "
        "where ($2::int is null or p.topic_id = $2) and p.deleted_at is null "
        "and ($5::bool or p.topic_id not in (select id from topics where hidden_at is not null)) "
        f"order by {'p.pin_order asc nulls last, ' if topic_id is not None else ''}{sort_col} {direction}, p.id desc "
        "offset $3 limit $4",
        viewer_id, topic_id, skip, limit, include_hidden,
    )
    return [_row(r) for r in recs]


async def count_posts(conn, *, topic_id: int | None = None, include_hidden: bool = False) -> int:
    return await conn.fetchval(
        "select count(*) from posts "
        "where ($1::int is null or topic_id = $1) and deleted_at is null "
        "and ($2::bool or topic_id not in (select id from topics where hidden_at is not null))",
        topic_id, include_hidden,
    )


async def create_post(conn, *, topic_id: int, author_id: int, title: str, body: str) -> PostRow:
    slug = slugify(title)
    rec = await conn.fetchrow(
        "insert into posts (topic_id, author_id, title, slug, body) "
        "values ($1, $2, $3, $4, $5) returning id",
        topic_id, author_id, title, slug, body,
    )
    created = await get_post(conn, rec["id"], author_id)
    assert created is not None
    return created


async def update_post(conn, post_id: int, viewer_id: int, changes: dict) -> PostRow | None:
    unknown = set(changes) - _UPDATABLE
    if unknown:
        raise ValueError(f"cột không nằm trong whitelist: {sorted(unknown)}")
    if not changes:
        return await get_post(conn, post_id, viewer_id)
    if "title" in changes:
        changes = {**changes, "slug": slugify(changes["title"])}
    cols = sorted(changes)
    params = [changes[c] for c in cols]
    sets = ", ".join(f"{c} = ${i}" for i, c in enumerate(cols, start=1))
    id_idx = len(params) + 1
    by_idx = len(params) + 2
    await conn.execute(
        f"update posts set {sets}, updated_at = now(), updated_by = ${by_idx} "
        f"where id = ${id_idx}",
        *params, post_id, viewer_id,
    )
    return await get_post(conn, post_id, viewer_id)


async def delete_post(conn, post_id: int, deleted_by: int) -> None:
    await conn.execute(
        "update posts set deleted_at = now(), deleted_by = $2, deletion_reason = null, deletion_note = null, "
        "pin_order = null "
        "where id = $1 and deleted_at is null",
        post_id,
        deleted_by,
    )


async def touch_last_activity(conn, post_id: int) -> None:
    pass


async def bump_comment_count(conn, post_id: int, delta: int) -> None:
    pass


async def bump_vote_count(conn, post_id: int, delta: int) -> None:
    pass


async def list_posts_by_author(conn, *, author_id: int, viewer_id: int,
                               skip: int = 0, limit: int = 20) -> list[PostRow]:
    recs = await conn.fetch(
        f"select {_COLUMNS_WITH_REMOVAL}, (pv.user_id is not null) as voted_by_me "
        "from posts p "
        "join users u on u.id = p.author_id "
        "left join post_votes pv on pv.post_id = p.id and pv.user_id = $1 "
        "where p.author_id = $2 and (p.deleted_at is null or ($1 = $2 and p.deletion_reason is not null)) "
        "and p.topic_id not in (select id from topics where hidden_at is not null) "
        "order by p.created_at desc, p.id desc "
        "offset $3 limit $4",
        viewer_id, author_id, skip, limit,
    )
    return [_row(r) for r in recs]


async def count_posts_by_author(conn, *, author_id: int, viewer_id: int | None = None) -> int:
    return await conn.fetchval(
        "select count(*) from posts "
        "where author_id = $1 and (deleted_at is null or ($2::bigint is not null and $2 = $1 and deletion_reason is not null)) "
        "and topic_id not in (select id from topics where hidden_at is not null)",
        author_id, viewer_id,
    )

