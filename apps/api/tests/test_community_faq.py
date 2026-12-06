import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_list_categories_returns_seeded_category_with_article_count(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/faq/categories")
    assert resp.status_code == 200
    items = resp.json()["items"]
    found = next((c for c in items if c["slug"] == "wq-challenge-country"), None)
    assert found is not None
    assert found["article_count"] == 7


@pytest.mark.asyncio
async def test_get_category_returns_its_7_articles(authed_client: AsyncClient):
    categories = (await authed_client.get("/api/v1/community/faq/categories")).json()["items"]
    category = next(c for c in categories if c["slug"] == "wq-challenge-country")
    category_slug = f"{category['id']}-{category['slug']}"

    resp = await authed_client.get(f"/api/v1/community/faq/categories/{category_slug}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "WQ Challenge Country"
    assert len(body["articles"]) == 7


@pytest.mark.asyncio
async def test_get_category_404_for_unknown_id(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/faq/categories/999999-khong-ton-tai")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_get_category_404_for_slug_without_leading_digit(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/faq/categories/khong-co-so")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_get_article_returns_real_content_and_related_articles(authed_client: AsyncClient):
    categories = (await authed_client.get("/api/v1/community/faq/categories")).json()["items"]
    category = next(c for c in categories if c["slug"] == "wq-challenge-country")
    category_slug = f"{category['id']}-{category['slug']}"
    category_detail = (await authed_client.get(f"/api/v1/community/faq/categories/{category_slug}")).json()
    article_summary = next(a for a in category_detail["articles"] if a["slug"] == "what-is-challenge-country-leaderboard")
    article_slug = f"{article_summary['id']}-{article_summary['slug']}"

    resp = await authed_client.get(f"/api/v1/community/faq/articles/{article_slug}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["title"] == "What is Challenge-Country Leaderboard?"
    assert "Stage 2 of the WQ Challenge" in body["body"]
    assert body["helpful_count"] == 45
    assert body["total_feedback_count"] == 45
    assert body["category"]["slug"] == "wq-challenge-country"
    assert len(body["related_articles"]) == 5
    assert all(r["slug"] != "what-is-challenge-country-leaderboard" for r in body["related_articles"])


@pytest.mark.asyncio
async def test_get_article_404_for_unknown_id(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/faq/articles/999999-khong-ton-tai")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_promoted_articles_returns_only_flagged_article(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/faq/promoted-articles")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["slug"] == "what-is-challenge-country-leaderboard"
    assert items[0]["category_slug"] == "wq-challenge-country"


@pytest.mark.asyncio
async def test_site_activity_includes_posts_from_other_users(authed_client: AsyncClient):
    topics = (await authed_client.get("/api/v1/community/topics")).json()["items"]
    topic_slug = f"{topics[0]['id']}-{topics[0]['slug']}"
    await authed_client.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Bai cho site activity", "body": "noi dung"},
    )

    resp = await authed_client.get("/api/v1/community/activity")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert any(item["post_title"] == "Bai cho site activity" for item in items)


@pytest.mark.asyncio
async def test_list_categories_returns_seeded_categories_in_order(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/community/faq/categories")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert [c["slug"] for c in items] == [
        "wq-challenge-country",
        "general-faqs",
        "research-faqs",
        "getting-started-for-users",
    ]

