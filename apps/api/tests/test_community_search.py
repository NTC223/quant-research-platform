import pytest
from httpx import AsyncClient


async def _make_post(authed_client: AsyncClient, *, title: str, body: str = "noi dung test") -> dict:
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic_slug = f"{topics[0]['id']}-{topics[0]['slug']}"
    resp = await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": title, "body": body},
    )
    assert resp.status_code == 201
    return resp.json()


@pytest.mark.asyncio
async def test_search_finds_matching_faq_article_by_title(authed_client: AsyncClient):
    categories = (await authed_client.get("/api/v1/community/faq/categories")).json()["items"]
    category = next(c for c in categories if c["slug"] == "wq-challenge-country")
    category_slug = f"{category['id']}-{category['slug']}"
    category_detail = (await authed_client.get(f"/api/v1/community/faq/categories/{category_slug}")).json()
    expected_article_id = next(
        a["id"] for a in category_detail["articles"] if a["slug"] == "what-is-challenge-country-leaderboard"
    )

    resp = await authed_client.get("/api/v1/community/search", params={"q": "Challenge-Country Leaderboard"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["type_counts"]["articles"] >= 1
    found = next(i for i in body["items"] if i["result_type"] == "article")
    assert found["slug"] == "what-is-challenge-country-leaderboard"
    assert found["breadcrumb"] == "WorldQuant BRAIN > FAQ > WQ Challenge Country"
    assert found["href"] == f"/community/faq/articles/{expected_article_id}-what-is-challenge-country-leaderboard"


@pytest.mark.asyncio
async def test_search_finds_matching_faq_article_by_body_text(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/search", params={"q": "top-ranked users are selected"})
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert any(i["slug"] == "what-is-challenge-country-leaderboard" for i in items)


@pytest.mark.asyncio
async def test_search_finds_matching_community_post_and_breaks_down_by_topic(authed_client: AsyncClient):
    unique_marker = "zzsearchmarkerzz"
    post = await _make_post(authed_client, title=f"Hello {unique_marker}", body="post body")
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]

    resp = await authed_client.get("/api/v1/community/search", params={"q": unique_marker})
    assert resp.status_code == 200
    body = resp.json()
    assert body["type_counts"]["community"] == 1
    assert body["type_counts"]["articles"] == 0
    assert body["type_counts"]["all"] == 1
    assert len(body["topic_counts"]) == 1
    assert body["topic_counts"][0]["topic_id"] == topics[0]["id"]
    assert body["topic_counts"][0]["count"] == 1
    found = next(i for i in body["items"] if i["result_type"] == "post")
    assert found["id"] == post["id"]
    assert found["breadcrumb"] == f"WorldQuant BRAIN > Community > {topics[0]['name']}"
    assert found["href"] == f"/community/posts/{post['id']}-{post['slug']}"


@pytest.mark.asyncio
async def test_search_type_articles_excludes_community_posts(authed_client: AsyncClient):
    unique_marker = "zzarticlesonlyzz"
    await _make_post(authed_client, title=f"Post about {unique_marker}")

    resp = await authed_client.get(
        "/api/v1/community/search", params={"q": unique_marker, "type": "articles"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["items"] == []
    assert body["total"] == 0


@pytest.mark.asyncio
async def test_search_type_community_excludes_faq_articles(authed_client: AsyncClient):
    resp = await authed_client.get(
        "/api/v1/community/search", params={"q": "Challenge-Country Leaderboard", "type": "community"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert all(i["result_type"] != "article" for i in body["items"])


@pytest.mark.asyncio
async def test_search_topic_id_filter_narrows_community_results(authed_client: AsyncClient):
    unique_marker = "zztopicfilterzz"
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    other_topic_slug = f"{topics[1]['id']}-{topics[1]['slug']}"
    await authed_client.post(
        f"/api/v1/community/topics/{other_topic_slug}/posts",
        json={"title": f"Post {unique_marker}", "body": "body"},
    )

    resp = await authed_client.get(
        "/api/v1/community/search",
        params={"q": unique_marker, "type": "community", "topic_id": topics[0]["id"]},
    )
    assert resp.status_code == 200
    assert resp.json()["items"] == []


@pytest.mark.asyncio
async def test_search_topic_id_ignored_when_type_is_articles(authed_client: AsyncClient):
    resp = await authed_client.get(
        "/api/v1/community/search",
        params={"q": "Challenge-Country Leaderboard", "type": "articles", "topic_id": 999999},
    )
    assert resp.status_code == 200
    assert resp.json()["total"] >= 1


@pytest.mark.asyncio
async def test_search_excludes_soft_deleted_posts(authed_client: AsyncClient):
    unique_marker = "zzdeletedpostzz"
    post = await _make_post(authed_client, title=f"To be deleted {unique_marker}")
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    del_resp = await authed_client.delete(f"/api/v1/community/posts/{post['id']}-{post['slug']}")
    assert del_resp.status_code == 204

    resp = await authed_client.get("/api/v1/community/search", params={"q": unique_marker})
    assert resp.status_code == 200
    assert resp.json()["items"] == []
    assert resp.json()["type_counts"]["community"] == 0


@pytest.mark.asyncio
async def test_search_empty_result_set_has_correct_shape(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/search", params={"q": "zzznonexistentqueryzzz"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["items"] == []
    assert body["total"] == 0
    assert body["pages"] == 1
    assert body["topic_counts"] == []


@pytest.mark.asyncio
async def test_search_rejects_empty_query(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/search", params={"q": ""})
    assert resp.status_code == 422
