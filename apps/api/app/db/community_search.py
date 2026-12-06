from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

_BODY_EXCERPT_LIMIT = 200


@dataclass(slots=True)
class SearchItemRow:
    result_type: str
    id: int
    slug: str
    title: str
    snippet: str
    breadcrumb: str
    author_label: str
    created_at: datetime
    href: str


def _snippet(body: str) -> str:
    return body[:_BODY_EXCERPT_LIMIT] + "…" if len(body) > _BODY_EXCERPT_LIMIT else body


def _row_to_item(rec) -> SearchItemRow:
    d = dict(rec)
    body = d.pop("body")
    return SearchItemRow(snippet=_snippet(body), **d)


def _branches(q: str, type_filter: str, topic_id: int | None) -> tuple[list[str], list]:
    like = f"%{q}%"
    values: list = [like]
    branches: list[str] = []

    if type_filter in ("all", "articles"):
        branches.append(
            "select 'article' as result_type, a.id, a.slug, a.title, a.body, "
            "('WorldQuant BRAIN > FAQ > ' || c.name) as breadcrumb, "
            "a.author_label, a.published_at as created_at, "
            "('/community/faq/articles/' || a.id::text || '-' || a.slug) as href "
            "from help_articles a join help_categories c on c.id = a.category_id "
            "where a.title ilike $1 or a.body ilike $1"
        )

    if type_filter in ("all", "community"):
        topic_clause = ""
        if topic_id is not None:
            values.append(topic_id)
            topic_clause = f" and p.topic_id = ${len(values)}"
        branches.append(
            "select 'post' as result_type, p.id, p.slug, p.title, p.body, "
            "('WorldQuant BRAIN > Community > ' || t.name) as breadcrumb, "
            "u.username as author_label, p.created_at as created_at, "
            "('/community/posts/' || p.id::text || '-' || p.slug) as href "
            "from posts p "
            "join topics t on t.id = p.topic_id "
            "join users u on u.id = p.author_id "
            "where p.deleted_at is null and p.topic_id not in (select id from topics where hidden_at is not null) and (p.title ilike $1 or p.body ilike $1)" + topic_clause
        )

    return branches, values


async def count_combined(conn, q: str, *, type_filter: str, topic_id: int | None) -> int:
    branches, values = _branches(q, type_filter, topic_id)
    union_sql = " union all ".join(branches)
    return await conn.fetchval(f"select count(*) from ({union_sql}) combined", *values)


async def search_combined(
    conn, q: str, *, type_filter: str, topic_id: int | None, skip: int, limit: int
) -> list[SearchItemRow]:
    branches, values = _branches(q, type_filter, topic_id)
    union_sql = " union all ".join(branches)
    values = [*values, limit, skip]
    sql = (
        f"select * from ({union_sql}) combined "
        f"order by created_at desc, result_type, id desc limit ${len(values) - 1} offset ${len(values)}"
    )
    recs = await conn.fetch(sql, *values)
    return [_row_to_item(r) for r in recs]


async def count_articles_matching(conn, q: str) -> int:
    return await conn.fetchval(
        "select count(*) from help_articles where title ilike $1 or body ilike $1", f"%{q}%",
    )


async def count_posts_matching(conn, q: str, *, topic_id: int | None) -> int:
    like = f"%{q}%"
    if topic_id is None:
        return await conn.fetchval(
            "select count(*) from posts "
            "where deleted_at is null and topic_id not in (select id from topics where hidden_at is not null) and (title ilike $1 or body ilike $1)", like,
        )
    return await conn.fetchval(
        "select count(*) from posts "
        "where deleted_at is null and topic_id not in (select id from topics where hidden_at is not null) and (title ilike $1 or body ilike $1) and topic_id = $2",
        like, topic_id,
    )


async def topic_match_counts(conn, q: str) -> list[dict]:
    recs = await conn.fetch(
        "select t.id as topic_id, t.slug as topic_slug, t.name, count(p.id) as count "
        "from topics t "
        "join posts p on p.topic_id = t.id and p.deleted_at is null and t.hidden_at is null "
        "and (p.title ilike $1 or p.body ilike $1) "
        "group by t.id, t.slug, t.name "
        "having count(p.id) > 0 "
        "order by count(p.id) desc, t.id asc",
        f"%{q}%",
    )
    return [dict(r) for r in recs]
