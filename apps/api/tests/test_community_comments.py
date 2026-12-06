import pytest
from httpx import AsyncClient


async def _post_slug(authed_client: AsyncClient, topic_idx: int = 0) -> str:
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic = topics[topic_idx]
    topic_slug = f"{topic['id']}-{topic['slug']}"
    post = (await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Bài có comment", "body": "b"},
    )).json()
    return f"{post['id']}-{post['slug']}"


@pytest.mark.asyncio
async def test_create_and_list_comments(authed_client: AsyncClient):
    post_slug = await _post_slug(authed_client)
    create_resp = await authed_client.post(
        f"/api/v1/community/posts/{post_slug}/comments", json={"body": "@someone trả lời"},
    )
    assert create_resp.status_code == 201
    assert create_resp.json()["body"] == "@someone trả lời"

    list_resp = await authed_client.get(f"/api/v1/community/posts/{post_slug}/comments")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1


@pytest.mark.asyncio
async def test_update_and_delete_own_comment(authed_client: AsyncClient):
    post_slug = await _post_slug(authed_client, topic_idx=1)
    comment = (await authed_client.post(
        f"/api/v1/community/posts/{post_slug}/comments", json={"body": "cũ"},
    )).json()

    upd = await authed_client.patch(
        f"/api/v1/community/comments/{comment['id']}", json={"body": "mới"},
    )
    assert upd.status_code == 200 and upd.json()["body"] == "mới"

    delete_resp = await authed_client.delete(f"/api/v1/community/comments/{comment['id']}")
    assert delete_resp.status_code == 204

    list_resp = await authed_client.get(f"/api/v1/community/posts/{post_slug}/comments")
    assert list_resp.json()["total"] == 0


@pytest.mark.asyncio
async def test_delete_comment_forbidden_for_non_owner(authed_client: AsyncClient):
    import sys
    from pathlib import Path
    if str(Path(__file__).parent) not in sys.path:
        sys.path.insert(0, str(Path(__file__).parent))
    from conftest import make_test_token

    post_slug = await _post_slug(authed_client)
    comment = (await authed_client.post(
        f"/api/v1/community/posts/{post_slug}/comments", json={"body": "của tôi"},
    )).json()

    other_token = make_test_token(sub="other-sub-2", email="other2@example.com", username="otheruser2")
    authed_client.headers["Authorization"] = f"Bearer {other_token}"
    resp = await authed_client.delete(f"/api/v1/community/comments/{comment['id']}")
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_update_comment_returns_404_when_repo_update_returns_none(authed_client: AsyncClient, monkeypatch):
    post_slug = await _post_slug(authed_client)
    comment = (await authed_client.post(
        f"/api/v1/community/posts/{post_slug}/comments", json={"body": "cũ"},
    )).json()

    from app.db import community_comments as comments_repo
    async def fake_update_comment(*args, **kwargs):
        return None
    monkeypatch.setattr(comments_repo, "update_comment", fake_update_comment)

    resp = await authed_client.patch(f"/api/v1/community/comments/{comment['id']}", json={"body": "mới"})
    assert resp.status_code == 404
