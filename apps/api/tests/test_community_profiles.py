import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_get_user_profile_returns_stats(authed_client: AsyncClient):
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic_slug = f"{topics[0]['id']}-{topics[0]['slug']}"
    post = (await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Ho so cua toi", "body": "noi dung"},
    )).json()
    post_slug = f"{post['id']}-{post['slug']}"
    await authed_client.post(f"/api/v1/community/posts/{post_slug}/comments", json={"body": "binh luan"})

    resp = await authed_client.get("/api/v1/community/users/authedfixtureuser")
    assert resp.status_code == 200
    body = resp.json()
    assert body["username"] == "authedfixtureuser"
    assert body["post_count"] == 1
    assert body["comment_count"] == 1
    assert body["vote_count"] == 0
    assert body["last_activity_at"] is not None


@pytest.mark.asyncio
async def test_get_user_profile_404_for_unknown_username(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/users/khong-ton-tai-abc")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_get_user_activity_lists_own_post_and_comment(authed_client: AsyncClient):
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic_slug = f"{topics[0]['id']}-{topics[0]['slug']}"
    post = (await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Hoat dong", "body": "noi dung hai"},
    )).json()
    post_slug = f"{post['id']}-{post['slug']}"
    await authed_client.post(f"/api/v1/community/posts/{post_slug}/comments", json={"body": "binh luan hai"})

    resp = await authed_client.get("/api/v1/community/users/authedfixtureuser/activity")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    kinds = {item["kind"] for item in body["items"]}
    assert kinds == {"post", "comment"}


@pytest.mark.asyncio
async def test_get_user_activity_page_beyond_total_returns_empty(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/users/authedfixtureuser/activity?page=5&size=20")
    assert resp.status_code == 200
    assert resp.json()["items"] == []


@pytest.mark.asyncio
async def test_get_user_posts_and_comments_scoped_to_author(authed_client: AsyncClient):
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic_slug = f"{topics[0]['id']}-{topics[0]['slug']}"
    post = (await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Rieng cua toi", "body": "x"},
    )).json()
    post_slug = f"{post['id']}-{post['slug']}"
    await authed_client.post(f"/api/v1/community/posts/{post_slug}/comments", json={"body": "c"})

    posts_resp = await authed_client.get("/api/v1/community/users/authedfixtureuser/posts")
    assert posts_resp.json()["total"] == 1
    assert posts_resp.json()["items"][0]["slug"] == post["slug"]

    comments_resp = await authed_client.get("/api/v1/community/users/authedfixtureuser/comments")
    assert comments_resp.json()["total"] == 1


async def _post_and_comment(authed_client: AsyncClient, title: str):
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic_slug = f"{topics[0]['id']}-{topics[0]['slug']}"
    post = (await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts", json={"title": title, "body": "noi dung"},
    )).json()
    await authed_client.post(
        f"/api/v1/community/posts/{post['id']}-{post['slug']}/comments", json={"body": "binh luan"},
    )


@pytest.mark.asyncio
async def test_get_user_activity_kind_filter_and_total(authed_client: AsyncClient):
    await _post_and_comment(authed_client, "Loc kind")
    base = "/api/v1/community/users/authedfixtureuser/activity"

    only_posts = (await authed_client.get(f"{base}?kind=post")).json()
    only_comments = (await authed_client.get(f"{base}?kind=comment")).json()
    assert [i["kind"] for i in only_posts["items"]] == ["post"] and only_posts["total"] == 1
    assert [i["kind"] for i in only_comments["items"]] == ["comment"] and only_comments["total"] == 1
    assert (await authed_client.get(base)).json()["total"] == 2


@pytest.mark.asyncio
async def test_get_user_activity_rejects_unknown_kind_or_sort(authed_client: AsyncClient):
    base = "/api/v1/community/users/authedfixtureuser/activity"
    assert (await authed_client.get(f"{base}?kind=article")).status_code == 422
    assert (await authed_client.get(f"{base}?sort=id%3B+drop+table+users")).status_code == 422


@pytest.mark.asyncio
async def test_get_user_activity_accepts_each_sort(authed_client: AsyncClient):
    await _post_and_comment(authed_client, "Sap xep")
    base = "/api/v1/community/users/authedfixtureuser/activity"
    for sort in ("recent", "newest", "votes", "comments"):
        resp = await authed_client.get(f"{base}?kind=post&sort={sort}")
        assert resp.status_code == 200, sort
        assert resp.json()["items"][0]["post_comment_count"] == 1


@pytest.mark.asyncio
async def test_get_user_activity_shows_staff_removal_to_the_author(authed_client: AsyncClient, conn):
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic_slug = f"{topics[0]['id']}-{topics[0]['slug']}"
    post = (await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts", json={"title": "Bi go", "body": "noi dung bi go"},
    )).json()
    await conn.execute(
        "update posts set deleted_at = now(), deletion_reason = 'spam', deletion_note = 'qc' "
        "where id = $1",
        post["id"],
    )
    body = (await authed_client.get("/api/v1/community/users/authedfixtureuser/activity?kind=post")).json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["item_id"] == post["id"]
    assert item["removal"] == {"reason": "spam", "label": item["removal"]["label"], "note": "qc"}
    assert item["removal"]["label"]
    assert item["body_excerpt"] == ""
