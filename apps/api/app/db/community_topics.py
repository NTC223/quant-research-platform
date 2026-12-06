from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

_COLUMNS = (
    "t.id, t.slug, t.name, t.description, t.sort_order, t.hidden_at, t.created_at, t.updated_at, "
    "(select count(*)::int from posts p where p.topic_id = t.id and p.deleted_at is null) as post_count"
)
_UPDATABLE = frozenset({"slug", "name", "description", "sort_order"})


@dataclass(slots=True)
class TopicRow:
    id: int
    slug: str
    name: str
    description: str | None
    sort_order: int
    hidden_at: datetime | None
    post_count: int
    created_at: datetime
    updated_at: datetime


async def list_topics(conn, *, include_hidden: bool = False) -> list[TopicRow]:
    where_sql = "" if include_hidden else "where t.hidden_at is null "
    recs = await conn.fetch(
        f"select {_COLUMNS} from topics t {where_sql}order by t.sort_order asc, t.id asc"
    )
    return [TopicRow(**dict(r)) for r in recs]


async def get_topic(conn, topic_id: int, *, include_hidden: bool = False) -> TopicRow | None:
    hidden_sql = "" if include_hidden else " and t.hidden_at is null"
    rec = await conn.fetchrow(
        f"select {_COLUMNS} from topics t where t.id = $1{hidden_sql}", topic_id
    )
    return TopicRow(**dict(rec)) if rec else None


async def get_topic_by_slug(conn, slug: str) -> TopicRow | None:
    rec = await conn.fetchrow(
        f"select {_COLUMNS} from topics t where t.slug = $1", slug
    )
    return TopicRow(**dict(rec)) if rec else None


async def create_topic(
    conn,
    *,
    slug: str,
    name: str,
    description: str | None = None,
    sort_order: int = 0,
) -> TopicRow:
    rec = await conn.fetchrow(
        "insert into topics (slug, name, description, sort_order) "
        "values ($1, $2, $3, $4) returning id",
        slug,
        name,
        description,
        sort_order,
    )
    created = await get_topic(conn, rec["id"])
    assert created is not None
    return created


async def update_topic(conn, topic_id: int, changes: dict) -> TopicRow | None:
    if not changes:
        return await get_topic(conn, topic_id, include_hidden=True)

    unknown = set(changes) - _UPDATABLE
    if unknown:
        raise ValueError(f"cột không nằm trong whitelist: {sorted(unknown)}")

    cols = sorted(changes)
    sets_sql = ", ".join(f"{c} = ${i}" for i, c in enumerate(cols, start=1))
    values = [changes[c] for c in cols]
    id_param_idx = len(cols) + 1
    await conn.execute(
        f"update topics set {sets_sql}, updated_at = now() "
        f"where id = ${id_param_idx}",
        *values,
        topic_id,
    )
    return await get_topic(conn, topic_id, include_hidden=True)


async def set_topic_hidden(conn, topic_id: int, hidden: bool) -> TopicRow | None:
    await conn.execute(
        "update topics set hidden_at = case when $2::bool then coalesce(hidden_at, now()) else null end where id = $1",
        topic_id, hidden,
    )
    return await get_topic(conn, topic_id, include_hidden=True)


async def delete_topic_cascade(conn, topic_id: int) -> dict[str, int]:
    async with conn.transaction():
        await conn.execute(
            "delete from comment_votes where comment_id in ("
            "  select c.id from comments c join posts p on c.post_id = p.id where p.topic_id = $1"
            ")",
            topic_id,
        )
        await conn.execute(
            "delete from post_votes where post_id in ("
            "  select id from posts where topic_id = $1"
            ")",
            topic_id,
        )
        deleted_comments = await conn.fetchval(
            "with deleted as ("
            "  delete from comments where post_id in (select id from posts where topic_id = $1) returning id"
            ") select count(*)::int from deleted",
            topic_id,
        ) or 0
        deleted_posts = await conn.fetchval(
            "with deleted as ("
            "  delete from posts where topic_id = $1 returning id"
            ") select count(*)::int from deleted",
            topic_id,
        ) or 0
        await conn.execute("delete from topics where id = $1", topic_id)
        return {"posts": int(deleted_posts), "comments": int(deleted_comments)}
