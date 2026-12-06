import pytest

from app.db import community_search as repo


async def _topic(conn, slug="search-test-topic", name="Search Test Topic"):
    rec = await conn.fetchrow(
        "insert into topics (slug, name, sort_order) values ($1, $2, 1) returning id",
        slug, name,
    )
    return rec["id"]


async def _user(conn, username="search_tester"):
    rec = await conn.fetchrow(
        "insert into users (username, email) values ($1, $2) returning id",
        username, f"{username}@example.com",
    )
    return rec["id"]


async def _post(conn, topic_id, author_id, *, title, body="noi dung", slug="search-test-post", deleted=False):
    rec = await conn.fetchrow(
        "insert into posts (topic_id, author_id, title, slug, body, deleted_at) "
        "values ($1, $2, $3, $4, $5, case when $6 then now() else null end) returning id, slug",
        topic_id, author_id, title, slug, body, deleted,
    )
    return rec["id"], rec["slug"]


@pytest.mark.asyncio
async def test_count_articles_matching_matches_title_and_body(conn):
    cat_id = (await conn.fetchrow(
        "insert into help_categories (slug, name, sort_order) values ('rc-test', 'RC Test', 1) returning id"
    ))["id"]
    await conn.execute(
        "insert into help_articles (category_id, slug, title, body, author_label, read_minutes, published_at) "
        "values ($1, 'a1', 'Zzmarker Title', 'body text', 'TESTER', 1, now())",
        cat_id,
    )
    assert await repo.count_articles_matching(conn, "Zzmarker") == 1
    assert await repo.count_articles_matching(conn, "body text") == 1
    assert await repo.count_articles_matching(conn, "no-such-term") == 0


@pytest.mark.asyncio
async def test_count_posts_matching_excludes_soft_deleted(conn):
    topic_id = await _topic(conn)
    author_id = await _user(conn)
    await _post(conn, topic_id, author_id, title="Zzlivepost", slug="live")
    await _post(conn, topic_id, author_id, title="Zzlivepost deleted", slug="dead", deleted=True)

    assert await repo.count_posts_matching(conn, "Zzlivepost", topic_id=None) == 1


@pytest.mark.asyncio
async def test_count_posts_matching_topic_id_filter(conn):
    topic_a = await _topic(conn, slug="topic-a", name="Topic A")
    topic_b = await _topic(conn, slug="topic-b", name="Topic B")
    author_id = await _user(conn)
    await _post(conn, topic_a, author_id, title="Zzscoped", slug="a1")
    await _post(conn, topic_b, author_id, title="Zzscoped", slug="b1")

    assert await repo.count_posts_matching(conn, "Zzscoped", topic_id=topic_a) == 1
    assert await repo.count_posts_matching(conn, "Zzscoped", topic_id=None) == 2


@pytest.mark.asyncio
async def test_topic_match_counts_only_includes_topics_with_matches(conn):
    topic_a = await _topic(conn, slug="topic-c", name="Topic C")
    topic_b = await _topic(conn, slug="topic-d", name="Topic D")
    author_id = await _user(conn)
    await _post(conn, topic_a, author_id, title="Zzcounted", slug="c1")

    counts = await repo.topic_match_counts(conn, "Zzcounted")
    assert [c["topic_id"] for c in counts] == [topic_a]
    assert topic_b not in [c["topic_id"] for c in counts]


@pytest.mark.asyncio
async def test_search_combined_orders_newest_first_across_both_sources(conn):
    cat_id = (await conn.fetchrow(
        "insert into help_categories (slug, name, sort_order) values ('rc-test2', 'RC Test 2', 1) returning id"
    ))["id"]
    await conn.execute(
        "insert into help_articles (category_id, slug, title, body, author_label, read_minutes, published_at) "
        "values ($1, 'old-article', 'Zzorder old article', 'body', 'TESTER', 1, now() - interval '10 days')",
        cat_id,
    )
    topic_id = await _topic(conn, slug="topic-e", name="Topic E")
    author_id = await _user(conn, username="search_tester2")
    await _post(conn, topic_id, author_id, title="Zzorder new post", slug="new-post")

    rows = await repo.search_combined(conn, "Zzorder", type_filter="all", topic_id=None, skip=0, limit=10)
    assert [r.result_type for r in rows] == ["post", "article"]


@pytest.mark.asyncio
async def test_search_combined_snippet_truncates_long_body(conn):
    cat_id = (await conn.fetchrow(
        "insert into help_categories (slug, name, sort_order) values ('rc-test3', 'RC Test 3', 1) returning id"
    ))["id"]
    long_body = "Zzlongbody " + ("x" * 300)
    await conn.execute(
        "insert into help_articles (category_id, slug, title, body, author_label, read_minutes, published_at) "
        "values ($1, 'long-article', 'Zzlongbody title', $2, 'TESTER', 1, now())",
        cat_id, long_body,
    )
    rows = await repo.search_combined(conn, "Zzlongbody", type_filter="articles", topic_id=None, skip=0, limit=10)
    assert len(rows) == 1
    assert len(rows[0].snippet) == 201
    assert rows[0].snippet.endswith("…")
