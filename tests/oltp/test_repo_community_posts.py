import datetime
import pytest

from app.db import community_comments as comments_repo
from app.db import community_posts as repo
from app.db import community_topics as topics_repo
from app.db import community_votes as votes_repo
from app.db import users as users_repo


async def _user(conn, name):
    return await users_repo.create_user(
        conn, email=f"{name}@example.com", username=name,
    )


async def _topic_id(conn):
    topics = await topics_repo.list_topics(conn)
    return topics[0].id


@pytest.mark.asyncio
async def test_slugify_lowercases_and_strips_punctuation():
    assert repo.slugify("Robust universe Sharpe!!") == "robust-universe-sharpe"
    assert repo.slugify("   ") == "post"


@pytest.mark.asyncio
async def test_create_post_sets_slug_and_bumps_topic_post_count(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "author1")
    post = await repo.create_post(conn, topic_id=topic_id, author_id=u.id,
                                   title="Hello World", body="nội dung")
    assert post.slug == "hello-world"
    assert post.author_username == "author1"
    assert post.comment_count == 0
    assert post.vote_count == 0
    assert post.voted_by_me is False

    topic = await topics_repo.get_topic(conn, topic_id)
    assert topic.post_count == 1


@pytest.mark.asyncio
async def test_list_posts_sorted_by_votes_desc(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "author2")
    voter = await _user(conn, "voter_p2")
    p1 = await repo.create_post(conn, topic_id=topic_id, author_id=u.id, title="A", body="a")
    p2 = await repo.create_post(conn, topic_id=topic_id, author_id=u.id, title="B", body="b")
    await votes_repo.vote_post(conn, p2.id, voter.id)

    items = await repo.list_posts(conn, topic_id=topic_id, viewer_id=u.id, sort="votes", order="desc")
    ids = [p.id for p in items]
    assert ids.index(p2.id) < ids.index(p1.id)


@pytest.mark.asyncio
async def test_update_post_regenerates_slug_and_sets_updated_by(conn):
    topic_id = await _topic_id(conn)
    owner = await _user(conn, "owner1")
    editor = await _user(conn, "editor1")
    post = await repo.create_post(conn, topic_id=topic_id, author_id=owner.id, title="Old", body="x")

    updated = await repo.update_post(conn, post.id, editor.id, {"title": "New Title"})
    assert updated.title == "New Title"
    assert updated.slug == "new-title"

    row = await conn.fetchrow("select updated_by from posts where id = $1", post.id)
    assert row["updated_by"] == editor.id


@pytest.mark.asyncio
async def test_update_post_rejects_unknown_column(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "author3")
    post = await repo.create_post(conn, topic_id=topic_id, author_id=u.id, title="T", body="b")
    with pytest.raises(ValueError):
        await repo.update_post(conn, post.id, u.id, {"author_id": 999})


@pytest.mark.asyncio
async def test_delete_post_soft_deletes_and_decrements_topic_count(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "author4")
    post = await repo.create_post(conn, topic_id=topic_id, author_id=u.id, title="T", body="b")

    await repo.delete_post(conn, post.id, deleted_by=u.id)

    assert await repo.get_post(conn, post.id, u.id) is None
    row = await conn.fetchrow("select deleted_at from posts where id = $1", post.id)
    assert row["deleted_at"] is not None
    topic = await topics_repo.get_topic(conn, topic_id)
    assert topic.post_count == 0


@pytest.mark.asyncio
async def test_voted_by_me_reflects_vote_row(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "voter1")
    post = await repo.create_post(conn, topic_id=topic_id, author_id=u.id, title="T", body="b")
    await conn.execute(
        "insert into post_votes (post_id, user_id) values ($1, $2)", post.id, u.id,
    )
    fetched = await repo.get_post(conn, post.id, u.id)
    assert fetched.voted_by_me is True

    other = await _user(conn, "voter2")
    fetched_other = await repo.get_post(conn, post.id, other.id)
    assert fetched_other.voted_by_me is False


@pytest.mark.asyncio
async def test_counts_computed(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "count_user")
    post = await repo.create_post(conn, topic_id=topic_id, author_id=u.id, title="Post Cnt", body="body")
    c1 = await comments_repo.create_comment(conn, post_id=post.id, author_id=u.id, body="c1")
    c2 = await comments_repo.create_comment(conn, post_id=post.id, author_id=u.id, body="c2")
    await votes_repo.vote_post(conn, post.id, u.id)
    await comments_repo.delete_comment(conn, c1.id, deleted_by=u.id)

    p = await repo.get_post(conn, post.id, u.id)
    assert p is not None
    assert p.comment_count == 1
    assert p.vote_count == 1

    topic = await topics_repo.get_topic(conn, topic_id)
    assert topic is not None
    assert topic.post_count == 1

    await repo.delete_post(conn, post.id, deleted_by=u.id)
    topic_after = await topics_repo.get_topic(conn, topic_id)
    assert topic_after is not None
    assert topic_after.post_count == 0


@pytest.mark.asyncio
async def test_last_activity_is_latest_comment(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "act_user")
    post = await repo.create_post(conn, topic_id=topic_id, author_id=u.id, title="Act", body="body")
    p0 = await repo.get_post(conn, post.id, u.id)
    assert p0.last_activity_at == p0.created_at

    c1 = await comments_repo.create_comment(conn, post_id=post.id, author_id=u.id, body="c1")
    await conn.execute(
        "update comments set created_at = $2 where id = $1",
        c1.id,
        p0.created_at + datetime.timedelta(hours=2),
    )
    p1 = await repo.get_post(conn, post.id, u.id)
    c1_row = await comments_repo.get_comment(conn, c1.id, u.id)
    assert p1.last_activity_at == c1_row.created_at

