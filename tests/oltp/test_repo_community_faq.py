import pytest

from app.db import community_faq as repo


async def _category(conn, slug="test-cat", name="Test Category"):
    rec = await conn.fetchrow(
        "insert into help_categories (slug, name, sort_order) values ($1, $2, 1) returning id",
        slug, name,
    )
    return rec["id"]


async def _article(conn, category_id, slug="test-article", title="Test Article", is_promoted=False, sort_order=1):
    rec = await conn.fetchrow(
        "insert into help_articles "
        "(category_id, slug, title, body, author_label, helpful_count, total_feedback_count, "
        " read_minutes, published_at, is_promoted, sort_order) "
        "values ($1, $2, $3, 'noi dung test', 'TESTER1', 5, 5, 1, now(), $4, $5) returning id",
        category_id, slug, title, is_promoted, sort_order,
    )
    return rec["id"]


@pytest.mark.asyncio
async def test_list_categories_includes_article_count(conn):
    cat_id = await _category(conn)
    await _article(conn, cat_id, slug="a1", sort_order=1)
    await _article(conn, cat_id, slug="a2", sort_order=2)

    categories = await repo.list_categories(conn)
    found = next(c for c in categories if c.id == cat_id)
    assert found.article_count == 2


@pytest.mark.asyncio
async def test_list_categories_zero_articles_does_not_crash(conn):
    cat_id = await _category(conn, slug="empty-cat", name="Empty Category")

    categories = await repo.list_categories(conn)
    found = next(c for c in categories if c.id == cat_id)
    assert found.article_count == 0


@pytest.mark.asyncio
async def test_get_category_by_slug_returns_none_for_unknown_id(conn):
    assert await repo.get_category_by_slug(conn, 999999) is None


@pytest.mark.asyncio
async def test_list_articles_by_category_orders_by_sort_order(conn):
    cat_id = await _category(conn)
    await _article(conn, cat_id, slug="second", title="Second", sort_order=2)
    await _article(conn, cat_id, slug="first", title="First", sort_order=1)

    articles = await repo.list_articles_by_category(conn, cat_id)
    assert [a.title for a in articles] == ["First", "Second"]


@pytest.mark.asyncio
async def test_get_article_returns_none_for_unknown_id(conn):
    assert await repo.get_article(conn, 999999) is None


@pytest.mark.asyncio
async def test_list_related_articles_excludes_self_and_limits_to_5(conn):
    cat_id = await _category(conn)
    self_id = await _article(conn, cat_id, slug="self", sort_order=1)
    for i in range(2, 8):
        await _article(conn, cat_id, slug=f"other-{i}", sort_order=i)

    related = await repo.list_related_articles(conn, cat_id, self_id)
    assert len(related) == 5
    assert all(r.id != self_id for r in related)


@pytest.mark.asyncio
async def test_list_promoted_articles_only_returns_flagged_ones(conn):
    cat_id = await _category(conn)
    promoted_id = await _article(conn, cat_id, slug="promoted", is_promoted=True, sort_order=1)
    await _article(conn, cat_id, slug="not-promoted", is_promoted=False, sort_order=2)

    promoted = await repo.list_promoted_articles(conn)
    promoted_ids = [p["id"] for p in promoted]
    assert promoted_id in promoted_ids
    found = next(p for p in promoted if p["id"] == promoted_id)
    assert found["category_slug"] == "test-cat"
    assert not any(p["category_slug"] == "test-cat" and p["id"] != promoted_id for p in promoted)
