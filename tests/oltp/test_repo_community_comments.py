import pytest

from app.db import community_comments as repo
from app.db import community_posts as posts_repo
from app.db import community_topics as topics_repo
from app.db import users as users_repo


async def _user(conn, name):
    return await users_repo.create_user(
        conn, email=f"{name}@example.com", username=name,
    )


async def _post(conn, author):
    topics = await topics_repo.list_topics(conn)
    return await posts_repo.create_post(
        conn, topic_id=topics[0].id, author_id=author.id, title="Bài test", body="nội dung"
    )


@pytest.mark.asyncio
async def test_create_comment_bumps_post_comment_count_and_last_activity(conn):
    author = await _user(conn, "post_author")
    commenter = await _user(conn, "commenter1")
    post = await _post(conn, author)
    before = post.last_activity_at

    comment = await repo.create_comment(conn, post_id=post.id, author_id=commenter.id, body="hay quá")
    assert comment.author_username == "commenter1"
    assert comment.vote_count == 0
    assert comment.voted_by_me is False

    updated_post = await posts_repo.get_post(conn, post.id, author.id)
    assert updated_post.comment_count == 1
    assert updated_post.last_activity_at >= before


@pytest.mark.asyncio
async def test_list_comments_sorted_by_date_asc(conn):
    author = await _user(conn, "post_author2")
    c1 = await _user(conn, "commenter2")
    post = await _post(conn, author)
    first = await repo.create_comment(conn, post_id=post.id, author_id=c1.id, body="đầu tiên")
    second = await repo.create_comment(conn, post_id=post.id, author_id=c1.id, body="thứ hai")

    items = await repo.list_comments(conn, post_id=post.id, viewer_id=c1.id, sort="date", order="asc")
    assert [c.id for c in items] == [first.id, second.id]


@pytest.mark.asyncio
async def test_update_comment_sets_updated_by(conn):
    author = await _user(conn, "post_author3")
    commenter = await _user(conn, "commenter3")
    post = await _post(conn, author)
    comment = await repo.create_comment(conn, post_id=post.id, author_id=commenter.id, body="cũ")

    updated = await repo.update_comment(conn, comment.id, commenter.id, "mới")
    assert updated.body == "mới"
    row = await conn.fetchrow("select updated_by from comments where id = $1", comment.id)
    assert row["updated_by"] == commenter.id


@pytest.mark.asyncio
async def test_delete_comment_soft_deletes_and_decrements_post_count(conn):
    author = await _user(conn, "post_author4")
    commenter = await _user(conn, "commenter4")
    post = await _post(conn, author)
    comment = await repo.create_comment(conn, post_id=post.id, author_id=commenter.id, body="xoá tôi")

    await repo.delete_comment(conn, comment.id, deleted_by=commenter.id)

    assert await repo.get_comment(conn, comment.id, commenter.id) is None
    updated_post = await posts_repo.get_post(conn, post.id, author.id)
    assert updated_post.comment_count == 0
