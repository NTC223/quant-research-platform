import pytest


@pytest.mark.asyncio
async def test_community_tables_exist_with_expected_columns(conn):
    rows = await conn.fetch(
        "select table_name, column_name from information_schema.columns "
        "where table_schema = 'community' and table_name in ('topics', 'posts', 'comments', 'post_votes', 'comment_votes') "
        "order by table_name, column_name"
    )
    by_table: dict[str, set[str]] = {}
    for r in rows:
        by_table.setdefault(r["table_name"], set()).add(r["column_name"])

    assert by_table["topics"] == {
        "id", "slug", "name", "description", "sort_order",
        "created_at", "updated_at", "hidden_at",
    }
    assert {"id", "topic_id", "author_id", "title", "slug", "body",
            "created_at", "updated_at", "updated_by",
            "deleted_at", "deleted_by", "deletion_reason", "deletion_note", "pin_order"} == by_table["posts"]
    assert {"id", "post_id", "author_id", "body", "created_at", "updated_at",
            "updated_by", "deleted_at", "deleted_by", "deletion_reason", "deletion_note"} == by_table["comments"]
    assert {"post_id", "user_id", "created_at"} == by_table["post_votes"]
    assert {"comment_id", "user_id", "created_at"} == by_table["comment_votes"]


@pytest.mark.asyncio
async def test_seed_topics_present(conn):
    rows = await conn.fetch("select slug from topics order by sort_order")
    slugs = [r["slug"] for r in rows]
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


@pytest.mark.asyncio
async def test_no_counter_columns(conn):
    rows = await conn.fetch(
        """
        select table_schema, table_name, column_name
        from information_schema.columns
        where (table_name in ('community_topics', 'topics') and column_name = 'post_count')
           or (table_name in ('community_posts', 'posts') and column_name in ('comment_count', 'vote_count', 'last_activity_at'))
           or (table_name in ('community_comments', 'comments') and column_name = 'vote_count')
           or (table_name = 'support_requests' and column_name = 'last_activity_at')
        """
    )
    assert rows == [], f"Found counter columns that should be dropped: {rows}"

