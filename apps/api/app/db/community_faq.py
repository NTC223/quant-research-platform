from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

_CATEGORY_COLUMNS = "id, slug, name, description, sort_order, parent_id"
_ARTICLE_COLUMNS = (
    "id, category_id, slug, title, body, author_label, helpful_count, "
    "total_feedback_count, read_minutes, published_at, is_promoted, sort_order"
)


@dataclass(slots=True)
class CategoryRow:
    id: int
    slug: str
    name: str
    description: str | None
    sort_order: int
    parent_id: int | None


@dataclass(slots=True)
class CategoryWithCount:
    id: int
    slug: str
    name: str
    description: str | None
    sort_order: int
    article_count: int


@dataclass(slots=True)
class ArticleRow:
    id: int
    category_id: int
    slug: str
    title: str
    body: str
    author_label: str
    helpful_count: int
    total_feedback_count: int
    read_minutes: int
    published_at: datetime
    is_promoted: bool
    sort_order: int


@dataclass(slots=True)
class ArticleSummaryRow:
    id: int
    slug: str
    title: str


async def list_categories(conn) -> list[CategoryWithCount]:
    recs = await conn.fetch(
        "select c.id, c.slug, c.name, c.description, c.sort_order, "
        "(select count(*) from help_articles a join help_categories s on s.id = a.category_id "
        "where s.id = c.id or s.parent_id = c.id) as article_count "
        "from help_categories c where c.parent_id is null order by c.sort_order asc, c.id asc"
    )
    return [CategoryWithCount(**dict(r)) for r in recs]


async def get_category_by_slug(conn, category_id: int) -> CategoryRow | None:
    rec = await conn.fetchrow(
        f"select {_CATEGORY_COLUMNS} from help_categories where id = $1", category_id
    )
    return CategoryRow(**dict(rec)) if rec else None


async def list_child_categories(conn, parent_id: int) -> list[CategoryRow]:
    recs = await conn.fetch(
        f"select {_CATEGORY_COLUMNS} from help_categories where parent_id = $1 "
        "order by sort_order asc, id asc",
        parent_id,
    )
    return [CategoryRow(**dict(r)) for r in recs]


async def list_articles_by_category(conn, category_id: int) -> list[ArticleSummaryRow]:
    recs = await conn.fetch(
        "select id, slug, title from help_articles where category_id = $1 "
        "order by sort_order asc, id asc",
        category_id,
    )
    return [ArticleSummaryRow(**dict(r)) for r in recs]


async def get_article(conn, article_id: int) -> ArticleRow | None:
    rec = await conn.fetchrow(
        f"select {_ARTICLE_COLUMNS} from help_articles where id = $1", article_id
    )
    return ArticleRow(**dict(rec)) if rec else None


async def list_related_articles(
    conn, category_id: int, exclude_article_id: int, *, limit: int = 5
) -> list[ArticleSummaryRow]:
    recs = await conn.fetch(
        "select id, slug, title from help_articles "
        "where category_id = $1 and id != $2 "
        "order by sort_order asc, id asc limit $3",
        category_id, exclude_article_id, limit,
    )
    return [ArticleSummaryRow(**dict(r)) for r in recs]


async def list_promoted_articles(conn) -> list[dict]:
    recs = await conn.fetch(
        "select a.id, a.slug, a.title, c.slug as category_slug "
        "from help_articles a join help_categories c on c.id = a.category_id "
        "where a.is_promoted order by a.sort_order asc, a.id asc"
    )
    return [dict(r) for r in recs]
