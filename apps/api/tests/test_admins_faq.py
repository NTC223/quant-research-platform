import pytest
from httpx import AsyncClient

from app.db import web_staff_audit as audit_repo


@pytest.mark.asyncio
async def test_normal_user_cannot_access_faq_admin(staff_client):
    client_normal, _ = await staff_client("user_normal_faq", None)

    res = await client_normal.get("/api/v1/admins/faq/categories")
    assert res.status_code == 403
    assert res.json()["detail"] == "Not a community staff member"

    res = await client_normal.get("/api/v1/admins/faq/articles")
    assert res.status_code == 403
    assert res.json()["detail"] == "Not a community staff member"


@pytest.mark.asyncio
async def test_moderator_writes_article_but_not_category(staff_client):
    client_mod, _ = await staff_client("mod_faq_user", "moderator")
    client_lead, _ = await staff_client("lead_faq_user", "lead")

    res_cat = await client_lead.post(
        "/api/v1/admins/faq/categories",
        json={"name": "Mod Write Test", "description": "Testing mod permissions"},
    )
    assert res_cat.status_code == 201
    cat_id = res_cat.json()["id"]

    res = await client_mod.get("/api/v1/admins/faq/categories")
    assert res.status_code == 200

    res = await client_mod.post(
        "/api/v1/admins/faq/categories",
        json={"name": "Mod Category Fail"},
    )
    assert res.status_code == 403
    assert res.json()["detail"] == "Lead role required"

    res = await client_mod.patch(
        f"/api/v1/admins/faq/categories/{cat_id}",
        json={"name": "Mod Rename Fail"},
    )
    assert res.status_code == 403
    assert res.json()["detail"] == "Lead role required"

    res = await client_mod.delete(f"/api/v1/admins/faq/categories/{cat_id}")
    assert res.status_code == 403
    assert res.json()["detail"] == "Lead role required"

    res_art = await client_mod.post(
        "/api/v1/admins/faq/articles",
        json={
            "category_id": cat_id,
            "title": "Article by Moderator",
            "body": "Body content here",
        },
    )
    assert res_art.status_code == 201
    art_id = res_art.json()["id"]

    res_patch = await client_mod.patch(
        f"/api/v1/admins/faq/articles/{art_id}",
        json={"title": "Article by Moderator Updated"},
    )
    assert res_patch.status_code == 200
    assert res_patch.json()["title"] == "Article by Moderator Updated"


@pytest.mark.asyncio
async def test_article_default_author_label_and_slug(staff_client):
    client_lead, lead_id = await staff_client("lead_author_slug", "lead")

    res_cat = await client_lead.post(
        "/api/v1/admins/faq/categories",
        json={"name": "Slug and Author Category"},
    )
    assert res_cat.status_code == 201
    cat_id = res_cat.json()["id"]

    res_art = await client_lead.post(
        "/api/v1/admins/faq/articles",
        json={
            "category_id": cat_id,
            "title": "How to Submit Alpha to Brain?!",
            "body": "Step 1: Write python code...",
        },
    )
    assert res_art.status_code == 201
    data = res_art.json()
    assert data["slug"] == "how-to-submit-alpha-to-brain"
    assert data["author_label"] in ("lead_author_slug", "Full lead_author_slug")


@pytest.mark.asyncio
async def test_article_visible_on_public_faq(staff_client):
    client_lead, _ = await staff_client("lead_public_check", "lead")
    client_normal, _ = await staff_client("normal_reader", None)

    res_cat = await client_lead.post(
        "/api/v1/admins/faq/categories",
        json={"name": "Public Visibility Category"},
    )
    cat_id = res_cat.json()["id"]

    res_art = await client_lead.post(
        "/api/v1/admins/faq/articles",
        json={
            "category_id": cat_id,
            "title": "Instant Public Live FAQ",
            "body": "Markdown content available right away.",
        },
    )
    assert res_art.status_code == 201
    art_data = res_art.json()
    art_id = art_data["id"]
    slug = art_data["slug"]

    res_pub = await client_normal.get(f"/api/v1/community/faq/articles/{art_id}-{slug}")
    assert res_pub.status_code == 200
    pub_data = res_pub.json()
    assert pub_data["title"] == "Instant Public Live FAQ"
    assert pub_data["body"] == "Markdown content available right away."


@pytest.mark.asyncio
async def test_moderator_cannot_delete_article(staff_client):
    client_mod, _ = await staff_client("mod_del_art", "moderator")
    client_lead, _ = await staff_client("lead_del_art", "lead")

    res_cat = await client_lead.post(
        "/api/v1/admins/faq/categories",
        json={"name": "Delete Art Cat"},
    )
    cat_id = res_cat.json()["id"]

    res_art = await client_lead.post(
        "/api/v1/admins/faq/articles",
        json={
            "category_id": cat_id,
            "title": "Article To Delete",
            "body": "Content to be deleted",
        },
    )
    art_id = res_art.json()["id"]

    res_mod_del = await client_mod.delete(f"/api/v1/admins/faq/articles/{art_id}")
    assert res_mod_del.status_code == 403
    assert res_mod_del.json()["detail"] == "Lead role required"

    res_lead_del = await client_lead.delete(f"/api/v1/admins/faq/articles/{art_id}")
    assert res_lead_del.status_code == 204

    res_get = await client_lead.get(f"/api/v1/admins/faq/articles/{art_id}")
    assert res_get.status_code == 404


@pytest.mark.asyncio
async def test_category_cycle_rejected(staff_client):
    client_lead, _ = await staff_client("lead_cycle_check", "lead")

    res_bad_parent = await client_lead.post(
        "/api/v1/admins/faq/categories",
        json={"name": "Bad Parent", "parent_id": 999999},
    )
    assert res_bad_parent.status_code == 422

    res_a = await client_lead.post("/api/v1/admins/faq/categories", json={"name": "Cat A"})
    cat_a_id = res_a.json()["id"]

    res_self = await client_lead.patch(
        f"/api/v1/admins/faq/categories/{cat_a_id}",
        json={"parent_id": cat_a_id},
    )
    assert res_self.status_code == 422

    res_b = await client_lead.post(
        "/api/v1/admins/faq/categories",
        json={"name": "Cat B", "parent_id": cat_a_id},
    )
    cat_b_id = res_b.json()["id"]

    res_c = await client_lead.post(
        "/api/v1/admins/faq/categories",
        json={"name": "Cat C", "parent_id": cat_b_id},
    )
    cat_c_id = res_c.json()["id"]

    res_cycle = await client_lead.patch(
        f"/api/v1/admins/faq/categories/{cat_a_id}",
        json={"parent_id": cat_c_id},
    )
    assert res_cycle.status_code == 422


@pytest.mark.asyncio
async def test_delete_category_with_child_conflicts(staff_client):
    client_lead, _ = await staff_client("lead_cat_del_conflicts", "lead")

    res_parent = await client_lead.post("/api/v1/admins/faq/categories", json={"name": "Parent Category"})
    parent_id = res_parent.json()["id"]

    res_child = await client_lead.post(
        "/api/v1/admins/faq/categories",
        json={"name": "Child Category", "parent_id": parent_id},
    )
    child_id = res_child.json()["id"]

    res_del_parent = await client_lead.delete(f"/api/v1/admins/faq/categories/{parent_id}")
    assert res_del_parent.status_code == 409
    assert res_del_parent.json()["detail"] == "Category is not empty"

    res_art = await client_lead.post(
        "/api/v1/admins/faq/articles",
        json={"category_id": child_id, "title": "Child Art", "body": "Child Art Body"},
    )
    art_id = res_art.json()["id"]

    res_del_child = await client_lead.delete(f"/api/v1/admins/faq/categories/{child_id}")
    assert res_del_child.status_code == 409
    assert res_del_child.json()["detail"] == "Category is not empty"

    res_del_art = await client_lead.delete(f"/api/v1/admins/faq/articles/{art_id}")
    assert res_del_art.status_code == 204

    res_del_child2 = await client_lead.delete(f"/api/v1/admins/faq/categories/{child_id}")
    assert res_del_child2.status_code == 204

    res_del_parent2 = await client_lead.delete(f"/api/v1/admins/faq/categories/{parent_id}")
    assert res_del_parent2.status_code == 204


@pytest.mark.asyncio
async def test_delete_article_snapshot_in_audit(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_audit_snap", "lead")

    res_cat = await client_lead.post(
        "/api/v1/admins/faq/categories",
        json={"name": "Audit Snapshot Category"},
    )
    cat_id = res_cat.json()["id"]

    full_body = "# Comprehensive Guide\n\nDetailed markdown steps for audit verification."
    res_art = await client_lead.post(
        "/api/v1/admins/faq/articles",
        json={
            "category_id": cat_id,
            "title": "Article To Audit Delete",
            "body": full_body,
        },
    )
    art_id = res_art.json()["id"]

    res_del = await client_lead.delete(f"/api/v1/admins/faq/articles/{art_id}")
    assert res_del.status_code == 204

    entries = await audit_repo.list_entries(
        conn,
        actor_user_id=lead_id,
        action="faq_article.delete",
    )
    assert len(entries) >= 1
    found = next((e for e in entries if e.target_id == art_id), None)
    assert found is not None
    assert found.target_type == "faq_article"
    assert found.before is not None
    assert found.before["title"] == "Article To Audit Delete"
    assert found.before["body"] == full_body
    assert found.after is None


@pytest.mark.asyncio
async def test_duplicate_slug_conflicts(staff_client):
    client_lead, _ = await staff_client("lead_dup_slugs", "lead")

    res_cat1 = await client_lead.post(
        "/api/v1/admins/faq/categories",
        json={"name": "Cat One", "slug": "unique-cat-slug"},
    )
    assert res_cat1.status_code == 201
    cat1_id = res_cat1.json()["id"]

    res_cat2 = await client_lead.post(
        "/api/v1/admins/faq/categories",
        json={"name": "Cat Two", "slug": "unique-cat-slug"},
    )
    assert res_cat2.status_code == 409
    assert res_cat2.json()["detail"] == "Slug already in use"

    res_art1 = await client_lead.post(
        "/api/v1/admins/faq/articles",
        json={
            "category_id": cat1_id,
            "title": "Article One",
            "slug": "art-slug-same-cat",
            "body": "Body 1",
        },
    )
    assert res_art1.status_code == 201

    res_art2 = await client_lead.post(
        "/api/v1/admins/faq/articles",
        json={
            "category_id": cat1_id,
            "title": "Article Two",
            "slug": "art-slug-same-cat",
            "body": "Body 2",
        },
    )
    assert res_art2.status_code == 409
    assert res_art2.json()["detail"] == "Slug already in use"


@pytest.mark.asyncio
async def test_patch_category_and_article_reject_explicit_null(staff_client):
    client_lead, _ = await staff_client("lead_faq_null", "lead")

    res_cat = await client_lead.post(
        "/api/v1/admins/faq/categories",
        json={"name": "FAQ Null Test", "slug": "faq-null-test"},
    )
    assert res_cat.status_code == 201
    cat_id = res_cat.json()["id"]

    res_art = await client_lead.post(
        "/api/v1/admins/faq/articles",
        json={
            "category_id": cat_id,
            "title": "FAQ Article Null Test",
            "slug": "faq-art-null-test",
            "body": "Sample body",
            "author_label": "Author Test",
        },
    )
    assert res_art.status_code == 201
    art_id = res_art.json()["id"]

    assert (
        await client_lead.patch(f"/api/v1/admins/faq/categories/{cat_id}", json={"name": None})
    ).status_code == 422

    assert (
        await client_lead.patch(f"/api/v1/admins/faq/categories/{cat_id}", json={"slug": None})
    ).status_code == 422

    assert (
        await client_lead.patch(f"/api/v1/admins/faq/articles/{art_id}", json={"title": None})
    ).status_code == 422

    assert (
        await client_lead.patch(f"/api/v1/admins/faq/articles/{art_id}", json={"slug": None})
    ).status_code == 422

    assert (
        await client_lead.patch(f"/api/v1/admins/faq/articles/{art_id}", json={"author_label": None})
    ).status_code == 422
