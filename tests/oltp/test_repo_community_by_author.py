import pytest

from app.db import community_comments as comments_repo
from app.db import community_posts as posts_repo
from app.db import community_topics as topics_repo
from app.db import users as users_repo


async def _user(conn, name):
    return await users_repo.create_user(
        conn, email=f"{name}@example.com", username=name,
    )


async def _topic_id(conn):
    topics = await topics_repo.list_topics(conn)
    return topics[0].id


@pytest.mark.asyncio
async def test_list_posts_by_author_only_returns_own_posts(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "byauthor1")
    other = await _user(conn, "byauthor1b")
    mine = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Cua toi", body="x")
    await posts_repo.create_post(conn, topic_id=topic_id, author_id=other.id, title="Cua nguoi khac", body="y")

    items = await posts_repo.list_posts_by_author(conn, author_id=author.id, viewer_id=author.id)
    assert [p.id for p in items] == [mine.id]

    total = await posts_repo.count_posts_by_author(conn, author_id=author.id)
    assert total == 1


@pytest.mark.asyncio
async def test_list_comments_by_author_only_returns_own_comments(conn):
    topic_id = await _topic_id(conn)
    post_author = await _user(conn, "byauthor2")
    commenter = await _user(conn, "byauthor2b")
    other_commenter = await _user(conn, "byauthor2c")
    post = await posts_repo.create_post(conn, topic_id=topic_id, author_id=post_author.id, title="Bai", body="x")
    mine = await comments_repo.create_comment(conn, post_id=post.id, author_id=commenter.id, body="cua toi")
    await comments_repo.create_comment(conn, post_id=post.id, author_id=other_commenter.id, body="cua nguoi khac")

    items = await comments_repo.list_comments_by_author(conn, author_id=commenter.id, viewer_id=commenter.id)
    assert [c.id for c in items] == [mine.id]

    total = await comments_repo.count_comments_by_author(conn, author_id=commenter.id)
    assert total == 1


@pytest.mark.asyncio
async def test_list_comments_by_author_excludes_comment_on_deleted_post(conn):
    topic_id = await _topic_id(conn)
    post_author = await _user(conn, "byauthor3")
    commenter = await _user(conn, "byauthor3b")
    post = await posts_repo.create_post(conn, topic_id=topic_id, author_id=post_author.id, title="Se bi xoa", body="x")
    await comments_repo.create_comment(conn, post_id=post.id, author_id=commenter.id, body="binh luan tren bai se bi xoa")

    await posts_repo.delete_post(conn, post.id, deleted_by=post_author.id)

    items = await comments_repo.list_comments_by_author(conn, author_id=commenter.id, viewer_id=commenter.id)
    assert items == []
    total = await comments_repo.count_comments_by_author(conn, author_id=commenter.id)
    assert total == 0

