import pytest

from app.db import community_comments as comments_repo
from app.db import community_posts as posts_repo
from app.db import community_topics as topics_repo
from app.db import community_votes as repo
from app.db import users as users_repo


async def _user(conn, name):
    return await users_repo.create_user(
        conn, email=f"{name}@example.com", username=name,
    )


async def _post(conn, author):
    topics = await topics_repo.list_topics(conn)
    return await posts_repo.create_post(
        conn, topic_id=topics[0].id, author_id=author.id, title="Bài vote", body="nội dung"
    )


@pytest.mark.asyncio
async def test_vote_post_increments_count_once(conn):
    author = await _user(conn, "vp_author")
    voter = await _user(conn, "vp_voter")
    post = await _post(conn, author)

    first = await repo.vote_post(conn, post.id, voter.id)
    second = await repo.vote_post(conn, post.id, voter.id)
    assert first is True
    assert second is False

    updated = await posts_repo.get_post(conn, post.id, voter.id)
    assert updated.vote_count == 1
    assert updated.voted_by_me is True


@pytest.mark.asyncio
async def test_unvote_post_decrements_count(conn):
    author = await _user(conn, "uvp_author")
    voter = await _user(conn, "uvp_voter")
    post = await _post(conn, author)
    await repo.vote_post(conn, post.id, voter.id)

    removed = await repo.unvote_post(conn, post.id, voter.id)
    removed_again = await repo.unvote_post(conn, post.id, voter.id)
    assert removed is True
    assert removed_again is False

    updated = await posts_repo.get_post(conn, post.id, voter.id)
    assert updated.vote_count == 0
    assert updated.voted_by_me is False


@pytest.mark.asyncio
async def test_vote_and_unvote_comment(conn):
    author = await _user(conn, "vc_author")
    voter = await _user(conn, "vc_voter")
    post = await _post(conn, author)
    comment = await comments_repo.create_comment(conn, post_id=post.id, author_id=author.id, body="c")

    assert await repo.vote_comment(conn, comment.id, voter.id) is True
    fetched = await comments_repo.get_comment(conn, comment.id, voter.id)
    assert fetched.vote_count == 1 and fetched.voted_by_me is True

    assert await repo.unvote_comment(conn, comment.id, voter.id) is True
    fetched2 = await comments_repo.get_comment(conn, comment.id, voter.id)
    assert fetched2.vote_count == 0 and fetched2.voted_by_me is False
