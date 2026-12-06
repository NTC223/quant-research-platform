import pytest

from app.db import community_topics as repo


@pytest.mark.asyncio
async def test_list_topics_returns_seeded_topics_in_sort_order(conn):
    topics = await repo.list_topics(conn)
    slugs = [t.slug for t in topics]
    assert slugs == [
        "general-discussion",
        "vietnam-users-forum",
        "alpha-ideas-strategy-discussion",
        "brain-tips",
        "getting-started-with-research",
        "research-papers-for-users",
        "global-research-webinars",
        "quant-chess-football",
    ]
    assert all(t.post_count == 0 for t in topics)


@pytest.mark.asyncio
async def test_get_topic_by_id(conn):
    topics = await repo.list_topics(conn)
    first = topics[0]
    fetched = await repo.get_topic(conn, first.id)
    assert fetched is not None
    assert fetched.slug == first.slug


@pytest.mark.asyncio
async def test_get_topic_missing_returns_none(conn):
    assert await repo.get_topic(conn, 999_999) is None
