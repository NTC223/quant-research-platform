import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_list_topics_returns_seeded_topics(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/topics")
    assert resp.status_code == 200
    slugs = [t["slug"] for t in resp.json()["items"]]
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
async def test_create_and_get_post(authed_client: AsyncClient):
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic = topics[0]
    topic_slug = f"{topic['id']}-{topic['slug']}"

    create_resp = await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Bai Dau Tien", "body": "nội dung test"},
    )
    assert create_resp.status_code == 201
    post = create_resp.json()
    assert post["slug"] == "bai-dau-tien"
    assert post["voted_by_me"] is False

    post_slug = f"{post['id']}-{post['slug']}"
    get_resp = await authed_client.get(f"/api/v1/community/posts/{post_slug}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == post["id"]


@pytest.mark.asyncio
async def test_list_topic_posts_paginates(authed_client: AsyncClient):
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic = topics[1]
    topic_slug = f"{topic['id']}-{topic['slug']}"

    for i in range(3):
        await authed_client.post(
            f"/api/v1/community/topics/{topic_slug}/posts",
            json={"title": f"Post {i}", "body": "b"},
        )

    resp = await authed_client.get(f"/api/v1/community/topics/{topic_slug}/posts?size=2&page=1")
    body = resp.json()
    assert len(body["items"]) == 2
    assert body["total"] >= 3


@pytest.mark.asyncio
async def test_update_post_forbidden_for_non_owner(authed_client: AsyncClient):
    import sys
    from pathlib import Path
    if str(Path(__file__).parent) not in sys.path:
        sys.path.insert(0, str(Path(__file__).parent))
    from conftest import make_test_token

    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic_slug = f"{topics[0]['id']}-{topics[0]['slug']}"
    post = (await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Của tôi", "body": "b"},
    )).json()
    post_slug = f"{post['id']}-{post['slug']}"

    other_token = make_test_token(sub="other-sub", email="other@example.com", username="otheruser")
    authed_client.headers["Authorization"] = f"Bearer {other_token}"
    resp = await authed_client.patch(f"/api/v1/community/posts/{post_slug}", json={"title": "Chiếm quyền"})
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_update_post_with_explicit_null_does_not_500(authed_client: AsyncClient):
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic_slug = f"{topics[0]['id']}-{topics[0]['slug']}"
    post = (await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Tieu de goc", "body": "noi dung goc"},
    )).json()
    post_slug = f"{post['id']}-{post['slug']}"

    resp = await authed_client.patch(f"/api/v1/community/posts/{post_slug}", json={"title": None})
    assert resp.status_code == 200
    assert resp.json()["title"] == "Tieu de goc"


@pytest.mark.asyncio
async def test_get_post_404_for_unknown_slug(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/posts/999999-khong-ton-tai")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_get_post_404_for_slug_without_leading_digits(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/posts/khong-co-so")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_update_post_returns_404_when_repo_update_returns_none(authed_client: AsyncClient, monkeypatch):
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic_slug = f"{topics[0]['id']}-{topics[0]['slug']}"
    post = (await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Test Race Post", "body": "Race body"},
    )).json()
    post_slug = f"{post['id']}-{post['slug']}"

    from app.db import community_posts as posts_repo
    async def fake_update_post(*args, **kwargs):
        return None
    monkeypatch.setattr(posts_repo, "update_post", fake_update_post)

    resp = await authed_client.patch(f"/api/v1/community/posts/{post_slug}", json={"title": "New Title"})
    assert resp.status_code == 404
