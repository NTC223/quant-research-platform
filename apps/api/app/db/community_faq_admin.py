from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re

import asyncpg

from app.db.community_faq import ArticleRow

_CATEGORY_UPDATABLE = frozenset({"name", "slug", "description", "parent_id", "sort_order"})
_ARTICLE_UPDATABLE = frozenset(
    {"category_id", "slug", "title", "body", "author_label", "read_minutes", "is_promoted", "sort_order"}
)

_CATEGORY_COLUMNS = "id, slug, name, description, parent_id, sort_order, article_count, child_count"
_ARTICLE_COLUMNS = (
    "id, category_id, slug, title, body, author_label, helpful_count, "
    "total_feedback_count, read_minutes, published_at, is_promoted, sort_order"
)
_ARTICLE_SUMMARY_COLUMNS = "id, category_id, slug, title, is_promoted, sort_order, updated_at"


def slugify(text: str, default: str = "item") -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return slug or default


@dataclass(slots=True)
class AdminCategoryRow:
    id: int
    slug: str
    name: str
    description: str | None
    parent_id: int | None
    sort_order: int
    article_count: int
    child_count: int


@dataclass(slots=True)
class AdminArticleSummary:
    id: int
    category_id: int
    slug: str
    title: str
    is_promoted: bool
    sort_order: int
    updated_at: datetime


async def list_all_categories(conn: asyncpg.Connection) -> list[AdminCategoryRow]:
    recs = await conn.fetch(
        """
        select
            c.id, c.slug, c.name, c.description, c.parent_id, c.sort_order,
            (select count(*) from help_articles a where a.category_id = c.id) as article_count,
            (select count(*) from help_categories ch where ch.parent_id = c.id) as child_count
        from help_categories c
        order by c.sort_order asc, c.id asc
        """
    )
    return [AdminCategoryRow(**dict(r)) for r in recs]


async def get_category(conn: asyncpg.Connection, category_id: int) -> AdminCategoryRow | None:
    rec = await conn.fetchrow(
        """
        select
            c.id, c.slug, c.name, c.description, c.parent_id, c.sort_order,
            (select count(*) from help_articles a where a.category_id = c.id) as article_count,
            (select count(*) from help_categories ch where ch.parent_id = c.id) as child_count
        from help_categories c
        where c.id = $1
        """,
        category_id,
    )
    return AdminCategoryRow(**dict(rec)) if rec else None


async def get_category_by_slug(conn: asyncpg.Connection, slug: str) -> AdminCategoryRow | None:
    rec = await conn.fetchrow(
        """
        select
            c.id, c.slug, c.name, c.description, c.parent_id, c.sort_order,
            (select count(*) from help_articles a where a.category_id = c.id) as article_count,
            (select count(*) from help_categories ch where ch.parent_id = c.id) as child_count
        from help_categories c
        where c.slug = $1
        """,
        slug,
    )
    return AdminCategoryRow(**dict(rec)) if rec else None


async def check_category_cycle(
    conn: asyncpg.Connection, category_id: int, new_parent_id: int
) -> bool:
    if category_id == new_parent_id:
        return True
    row = await conn.fetchrow(
        """
        with recursive ancestors as (
            select id, parent_id from help_categories where id = $1
            union all
            select c.id, c.parent_id from help_categories c
            join ancestors a on a.parent_id = c.id
        )
        select 1 from ancestors where id = $2
        """,
        new_parent_id,
        category_id,
    )
    return row is not None


async def create_category(
    conn: asyncpg.Connection,
    *,
    slug: str,
    name: str,
    description: str | None = None,
    parent_id: int | None = None,
    sort_order: int = 0,
) -> AdminCategoryRow:
    rec = await conn.fetchrow(
        """
        insert into help_categories (slug, name, description, parent_id, sort_order)
        values ($1, $2, $3, $4, $5)
        returning id
        """,
        slug,
        name,
        description,
        parent_id,
        sort_order,
    )
    cat = await get_category(conn, rec["id"])
    assert cat is not None
    return cat


async def update_category(
    conn: asyncpg.Connection, category_id: int, changes: dict
) -> AdminCategoryRow | None:
    if not changes:
        return await get_category(conn, category_id)

    unknown = set(changes) - _CATEGORY_UPDATABLE
    if unknown:
        raise ValueError(f"cột không nằm trong whitelist: {sorted(unknown)}")

    cols = sorted(changes)
    sets_sql = ", ".join(f"{c} = ${i}" for i, c in enumerate(cols, start=1))
    id_param_idx = len(cols) + 1
    values = [changes[c] for c in cols]

    await conn.execute(
        f"update help_categories set {sets_sql}, updated_at = now() where id = ${id_param_idx}",
        *values,
        category_id,
    )
    return await get_category(conn, category_id)


async def delete_category(conn: asyncpg.Connection, category_id: int) -> None:
    await conn.execute("delete from help_categories where id = $1", category_id)


async def list_articles(
    conn: asyncpg.Connection, *, category_id: int | None = None
) -> list[AdminArticleSummary]:
    recs = await conn.fetch(
        f"""
        select {_ARTICLE_SUMMARY_COLUMNS}
        from help_articles
        where ($1::bigint is null or category_id = $1)
        order by sort_order asc, id asc
        """,
        category_id,
    )
    return [AdminArticleSummary(**dict(r)) for r in recs]


async def get_article(conn: asyncpg.Connection, article_id: int) -> ArticleRow | None:
    rec = await conn.fetchrow(
        f"select {_ARTICLE_COLUMNS} from help_articles where id = $1",
        article_id,
    )
    return ArticleRow(**dict(rec)) if rec else None


async def get_article_by_category_and_slug(
    conn: asyncpg.Connection, category_id: int, slug: str
) -> ArticleRow | None:
    rec = await conn.fetchrow(
        f"select {_ARTICLE_COLUMNS} from help_articles where category_id = $1 and slug = $2",
        category_id,
        slug,
    )
    return ArticleRow(**dict(rec)) if rec else None


async def create_article(
    conn: asyncpg.Connection,
    *,
    category_id: int,
    slug: str,
    title: str,
    body: str,
    author_label: str,
    read_minutes: int = 1,
    is_promoted: bool = False,
    sort_order: int = 0,
) -> ArticleRow:
    rec = await conn.fetchrow(
        f"""
        insert into help_articles (
            category_id, slug, title, body, author_label, helpful_count,
            total_feedback_count, read_minutes, published_at, is_promoted, sort_order
        )
        values ($1, $2, $3, $4, $5, 0, 0, $6, now(), $7, $8)
        returning {_ARTICLE_COLUMNS}
        """,
        category_id,
        slug,
        title,
        body,
        author_label,
        read_minutes,
        is_promoted,
        sort_order,
    )
    return ArticleRow(**dict(rec))


async def update_article(
    conn: asyncpg.Connection, article_id: int, changes: dict
) -> ArticleRow | None:
    if not changes:
        return await get_article(conn, article_id)

    unknown = set(changes) - _ARTICLE_UPDATABLE
    if unknown:
        raise ValueError(f"cột không nằm trong whitelist: {sorted(unknown)}")

    cols = sorted(changes)
    sets_sql = ", ".join(f"{c} = ${i}" for i, c in enumerate(cols, start=1))
    id_param_idx = len(cols) + 1
    values = [changes[c] for c in cols]

    rec = await conn.fetchrow(
        f"""
        update help_articles
        set {sets_sql}, updated_at = now()
        where id = ${id_param_idx}
        returning {_ARTICLE_COLUMNS}
        """,
        *values,
        article_id,
    )
    return ArticleRow(**dict(rec)) if rec else None


async def delete_article(conn: asyncpg.Connection, article_id: int) -> None:
    await conn.execute("delete from help_articles where id = $1", article_id)
