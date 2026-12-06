import pytest
from httpx import AsyncClient


async def _post_slug(authed_client: AsyncClient) -> str:
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic_slug = f"{topics[0]['id']}-{topics[0]['slug']}"
    post = (await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Bài để vote", "body": "b"},
    )).json()
    return f"{post['id']}-{post['slug']}"


@pytest.mark.asyncio
async def test_vote_and_unvote_post(authed_client: AsyncClient):
    post_slug = await _post_slug(authed_client)

    vote_resp = await authed_client.post(f"/api/v1/community/posts/{post_slug}/vote")
    assert vote_resp.status_code == 200
    assert vote_resp.json() == {"vote_count": 1, "voted_by_me": True}

    unvote_resp = await authed_client.delete(f"/api/v1/community/posts/{post_slug}/vote")
    assert unvote_resp.status_code == 200
    assert unvote_resp.json() == {"vote_count": 0, "voted_by_me": False}


@pytest.mark.asyncio
async def test_vote_and_unvote_comment(authed_client: AsyncClient):
    post_slug = await _post_slug(authed_client)
    comment = (await authed_client.post(
        f"/api/v1/community/posts/{post_slug}/comments", json={"body": "để vote"},
    )).json()

    vote_resp = await authed_client.post(f"/api/v1/community/comments/{comment['id']}/vote")
    assert vote_resp.json() == {"vote_count": 1, "voted_by_me": True}

    unvote_resp = await authed_client.delete(f"/api/v1/community/comments/{comment['id']}/vote")
    assert unvote_resp.json() == {"vote_count": 0, "voted_by_me": False}


@pytest.mark.asyncio
async def test_vote_post_twice_stays_at_one(authed_client: AsyncClient):
    post_slug = await _post_slug(authed_client)
    await authed_client.post(f"/api/v1/community/posts/{post_slug}/vote")
    second = await authed_client.post(f"/api/v1/community/posts/{post_slug}/vote")
    assert second.json()["vote_count"] == 1
