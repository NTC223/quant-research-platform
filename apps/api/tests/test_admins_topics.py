import pytest
from httpx import AsyncClient

from app.db import web_staff_audit as audit_repo


@pytest.mark.asyncio
async def test_moderator_can_list_but_not_write(staff_client):
    client_normal, _ = await staff_client("normal_user", None)
    res = await client_normal.get("/api/v1/admins/topics")
    assert res.status_code == 403
    assert res.json()["detail"] == "Not a community staff member"

    client_mod, _ = await staff_client("mod_user", "moderator")
    res_list = await client_mod.get("/api/v1/admins/topics")
    assert res_list.status_code == 200
    items = res_list.json()["items"]
    assert len(items) > 0
    assert "sort_order" in items[0]

    res_post = await client_mod.post(
        "/api/v1/admins/topics",
        json={"name": "Topic Forbidden", "description": "test"},
    )
    assert res_post.status_code == 403
    assert res_post.json()["detail"] == "Lead role required"

    res_patch = await client_mod.patch(
        f"/api/v1/admins/topics/{items[0]['id']}",
        json={"name": "Renamed"},
    )
    assert res_patch.status_code == 403
    assert res_patch.json()["detail"] == "Lead role required"

    res_del = await client_mod.delete(f"/api/v1/admins/topics/{items[0]['id']}")
    assert res_del.status_code == 403
    assert res_del.json()["detail"] == "Lead role required"


@pytest.mark.asyncio
async def test_lead_creates_topic_with_auto_slug(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_user", "lead")

    res = await client_lead.post(
        "/api/v1/admins/topics",
        json={
            "name": "Alpha Clinic",
            "description": "Thảo luận về alpha clinic",
            "sort_order": 0,
        },
    )
    assert res.status_code == 201
    data = res.json()
    assert data["name"] == "Alpha Clinic"
    assert data["slug"] == "alpha-clinic"
    assert data["description"] == "Thảo luận về alpha clinic"
    assert data["sort_order"] == 0
    assert data["post_count"] == 0
    topic_id = data["id"]

    entries = await audit_repo.list_entries(conn, actor_user_id=lead_id)
    create_entry = next((e for e in entries if e.action == "topic.create" and e.target_id == topic_id), None)
    assert create_entry is not None
    assert create_entry.actor_kind == "staff"
    assert create_entry.target_type == "topic"
    assert create_entry.before is None
    assert create_entry.after is not None
    assert create_entry.after["slug"] == "alpha-clinic"
    assert create_entry.after["name"] == "Alpha Clinic"


@pytest.mark.asyncio
async def test_duplicate_slug_conflicts(staff_client):
    client_lead, _ = await staff_client("lead_dup", "lead")

    res1 = await client_lead.post(
        "/api/v1/admins/topics",
        json={"name": "First Topic", "slug": "custom-slug"},
    )
    assert res1.status_code == 201

    res2 = await client_lead.post(
        "/api/v1/admins/topics",
        json={"name": "Second Topic", "slug": "custom-slug"},
    )
    assert res2.status_code == 409
    assert res2.json()["detail"] == "Slug already in use"

    res3 = await client_lead.post(
        "/api/v1/admins/topics",
        json={"name": "Third Topic", "slug": "third-slug"},
    )
    assert res3.status_code == 201
    topic3_id = res3.json()["id"]

    res_patch = await client_lead.patch(
        f"/api/v1/admins/topics/{topic3_id}",
        json={"slug": "custom-slug"},
    )
    assert res_patch.status_code == 409
    assert res_patch.json()["detail"] == "Slug already in use"


@pytest.mark.asyncio
async def test_invalid_slug_422(staff_client):
    client_lead, _ = await staff_client("lead_slug_val", "lead")

    invalid_slugs = [
        "Alpha Clinic",
        "slug_with_underscores",
        "-leading-dash",
        "trailing-dash-",
        "double--dash",
        "",
    ]

    for bad_slug in invalid_slugs:
        res = await client_lead.post(
            "/api/v1/admins/topics",
            json={"name": "Bad Slug Topic", "slug": bad_slug},
        )
        assert res.status_code == 422, f"Expected 422 for slug '{bad_slug}', got {res.status_code}"

    res_ok = await client_lead.post(
        "/api/v1/admins/topics",
        json={"name": "Valid Topic", "slug": "valid-slug"},
    )
    assert res_ok.status_code == 201
    valid_id = res_ok.json()["id"]

    res_bad_patch = await client_lead.patch(
        f"/api/v1/admins/topics/{valid_id}",
        json={"slug": "INVALID SLUG"},
    )
    assert res_bad_patch.status_code == 422


@pytest.mark.asyncio
async def test_update_and_reorder(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_reorder", "lead")

    res_a = await client_lead.post(
        "/api/v1/admins/topics",
        json={"name": "Reorder Topic A", "slug": "reorder-topic-a", "sort_order": 100},
    )
    assert res_a.status_code == 201
    topic_a = res_a.json()

    res_b = await client_lead.post(
        "/api/v1/admins/topics",
        json={"name": "Reorder Topic B", "slug": "reorder-topic-b", "sort_order": 200},
    )
    assert res_b.status_code == 201
    topic_b = res_b.json()

    res_patch = await client_lead.patch(
        f"/api/v1/admins/topics/{topic_b['id']}",
        json={"sort_order": 50, "name": "Reorder Topic B Renamed"},
    )
    assert res_patch.status_code == 200
    patched_b = res_patch.json()
    assert patched_b["sort_order"] == 50
    assert patched_b["name"] == "Reorder Topic B Renamed"

    entries = await audit_repo.list_entries(conn, actor_user_id=lead_id)
    update_entry = next((e for e in entries if e.action == "topic.update" and e.target_id == topic_b["id"]), None)
    assert update_entry is not None
    assert update_entry.before["sort_order"] == 200
    assert update_entry.after["sort_order"] == 50
    assert update_entry.after["name"] == "Reorder Topic B Renamed"

    res_public = await client_lead.get("/api/v1/community/topics")
    assert res_public.status_code == 200
    public_items = res_public.json()["items"]
    ids = [t["id"] for t in public_items]
    assert ids.index(topic_b["id"]) < ids.index(topic_a["id"])

    res_admin = await client_lead.get("/api/v1/admins/topics")
    assert res_admin.status_code == 200
    admin_items = res_admin.json()["items"]
    admin_ids = [t["id"] for t in admin_items]
    assert admin_ids.index(topic_b["id"]) < admin_ids.index(topic_a["id"])


@pytest.mark.asyncio
async def test_delete_empty_topic(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_del", "lead")

    res = await client_lead.post(
        "/api/v1/admins/topics",
        json={"name": "Disposable Topic", "slug": "disposable-topic", "description": "To be deleted"},
    )
    assert res.status_code == 201
    topic_id = res.json()["id"]

    res_del = await client_lead.delete(f"/api/v1/admins/topics/{topic_id}")
    assert res_del.status_code == 204

    res_list = await client_lead.get("/api/v1/admins/topics")
    ids = [t["id"] for t in res_list.json()["items"]]
    assert topic_id not in ids

    entries = await audit_repo.list_entries(conn, actor_user_id=lead_id)
    del_entry = next((e for e in entries if e.action == "topic.delete" and e.target_id == topic_id), None)
    assert del_entry is not None
    assert del_entry.target_type == "topic"
    assert del_entry.target_id == topic_id
    assert del_entry.before is not None
    assert del_entry.before["name"] == "Disposable Topic"
    assert del_entry.before["slug"] == "disposable-topic"
    assert del_entry.after is None

    res_del_again = await client_lead.delete(f"/api/v1/admins/topics/{topic_id}")
    assert res_del_again.status_code == 404


@pytest.mark.asyncio
async def test_delete_topic_cascade_with_posts_comments_votes(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_del_cascade", "lead")
    client_mod, mod_id = await staff_client("mod_del_cascade", "moderator")
    client_user, author_id = await staff_client("author_del_cascade", None)

    res_topic_a = await client_lead.post(
        "/api/v1/admins/topics",
        json={"name": "Topic To Delete", "slug": "topic-to-delete"},
    )
    assert res_topic_a.status_code == 201
    topic_a_id = res_topic_a.json()["id"]

    res_topic_b = await client_lead.post(
        "/api/v1/admins/topics",
        json={"name": "Topic Other", "slug": "topic-other"},
    )
    assert res_topic_b.status_code == 201
    topic_b_id = res_topic_b.json()["id"]

    post1_id = await conn.fetchval(
        "INSERT INTO posts (topic_id, author_id, title, slug, body) "
        "VALUES ($1, $2, 'Post 1', 'post-1', 'Body 1') RETURNING id",
        topic_a_id, author_id,
    )
    post2_id = await conn.fetchval(
        "INSERT INTO posts (topic_id, author_id, title, slug, body, deleted_at, deleted_by, deletion_reason) "
        "VALUES ($1, $2, 'Post 2 (removed)', 'post-2', 'Body 2', now(), $3, 'spam') RETURNING id",
        topic_a_id, author_id, mod_id,
    )

    comm1_id = await conn.fetchval(
        "INSERT INTO comments (post_id, author_id, body) VALUES ($1, $2, 'Comment 1') RETURNING id",
        post1_id, author_id,
    )
    comm2_id = await conn.fetchval(
        "INSERT INTO comments (post_id, author_id, body) VALUES ($1, $2, 'Comment 2') RETURNING id",
        post2_id, author_id,
    )

    await conn.execute("INSERT INTO post_votes (post_id, user_id) VALUES ($1, $2)", post1_id, author_id)
    await conn.execute("INSERT INTO comment_votes (comment_id, user_id) VALUES ($1, $2)", comm1_id, author_id)

    post_b_id = await conn.fetchval(
        "INSERT INTO posts (topic_id, author_id, title, slug, body) "
        "VALUES ($1, $2, 'Post Other', 'post-other', 'Body Other') RETURNING id",
        topic_b_id, author_id,
    )
    comm_b_id = await conn.fetchval(
        "INSERT INTO comments (post_id, author_id, body) VALUES ($1, $2, 'Comment Other') RETURNING id",
        post_b_id, author_id,
    )
    await conn.execute("INSERT INTO post_votes (post_id, user_id) VALUES ($1, $2)", post_b_id, author_id)
    await conn.execute("INSERT INTO comment_votes (comment_id, user_id) VALUES ($1, $2)", comm_b_id, author_id)

    res_mod_del = await client_mod.delete(f"/api/v1/admins/topics/{topic_a_id}")
    assert res_mod_del.status_code == 403

    res_del = await client_lead.delete(f"/api/v1/admins/topics/{topic_a_id}")
    assert res_del.status_code == 204

    assert await conn.fetchval("SELECT count(*) FROM topics WHERE id = $1", topic_a_id) == 0
    assert await conn.fetchval("SELECT count(*) FROM posts WHERE topic_id = $1", topic_a_id) == 0
    assert await conn.fetchval("SELECT count(*) FROM comments WHERE post_id in ($1, $2)", post1_id, post2_id) == 0
    assert await conn.fetchval("SELECT count(*) FROM post_votes WHERE post_id in ($1, $2)", post1_id, post2_id) == 0
    assert await conn.fetchval("SELECT count(*) FROM comment_votes WHERE comment_id in ($1, $2)", comm1_id, comm2_id) == 0

    assert await conn.fetchval("SELECT count(*) FROM topics WHERE id = $1", topic_b_id) == 1
    assert await conn.fetchval("SELECT count(*) FROM posts WHERE id = $1", post_b_id) == 1
    assert await conn.fetchval("SELECT count(*) FROM comments WHERE id = $1", comm_b_id) == 1
    assert await conn.fetchval("SELECT count(*) FROM post_votes WHERE post_id = $1", post_b_id) == 1
    assert await conn.fetchval("SELECT count(*) FROM comment_votes WHERE comment_id = $1", comm_b_id) == 1

    entries = await audit_repo.list_entries(conn, actor_user_id=lead_id)
    del_entry = next((e for e in entries if e.action == "topic.delete" and e.target_id == topic_a_id), None)
    assert del_entry is not None
    assert del_entry.target_type == "topic"
    assert del_entry.target_id == topic_a_id
    assert del_entry.before is not None
    assert del_entry.before["deleted_posts"] == 2
    assert del_entry.before["deleted_comments"] == 2
    assert del_entry.after is None

    res_del_again = await client_lead.delete(f"/api/v1/admins/topics/{topic_a_id}")
    assert res_del_again.status_code == 404


@pytest.mark.asyncio
async def test_patch_topic_reject_explicit_null_name_or_slug(staff_client):
    client_lead, _ = await staff_client("lead_null_patch", "lead")

    res_topic = await client_lead.post(
        "/api/v1/admins/topics",
        json={"name": "Topic Null Test", "slug": "topic-null-test"},
    )
    assert res_topic.status_code == 201
    topic_id = res_topic.json()["id"]

    res_null_name = await client_lead.patch(
        f"/api/v1/admins/topics/{topic_id}",
        json={"name": None},
    )
    assert res_null_name.status_code == 422

    res_null_slug = await client_lead.patch(
        f"/api/v1/admins/topics/{topic_id}",
        json={"slug": None},
    )
    assert res_null_slug.status_code == 422


@pytest.mark.asyncio
async def test_hide_topic_removes_it_from_community_but_not_from_admin(staff_client, conn):
    from app.db import community_posts as posts_repo
    from app.db import community_topics as topics_repo

    lead, lead_id = await staff_client("lead_hide", "lead")
    mod, _ = await staff_client("mod_hide", "moderator")
    user, user_id = await staff_client("user_hide", None)
    topic = await topics_repo.create_topic(conn, slug="hide-me-xyz", name="Hide Me XYZ", sort_order=9990)
    post = await posts_repo.create_post(conn, topic_id=topic.id, author_id=user_id,
                                        title="Secret zebra post", body="zebra zebra")

    async def public_topic_ids():
        return [t["id"] for t in (await user.get("/api/v1/community/topics")).json()["items"]]

    assert topic.id in await public_topic_ids()
    assert (await mod.post(f"/api/v1/admins/topics/{topic.id}/hide")).status_code == 403

    r = await lead.post(f"/api/v1/admins/topics/{topic.id}/hide")
    assert r.status_code == 200 and r.json()["hidden_at"] is not None

    assert topic.id not in await public_topic_ids()
    assert (await user.get(f"/api/v1/community/topics/{topic.id}-hide-me/posts")).status_code == 404
    assert (await user.get(f"/api/v1/community/posts/{post.id}-x")).status_code == 404
    all_ids = [p["id"] for p in (await user.get("/api/v1/community/posts", params={"size": 100})).json()["items"]]
    assert post.id not in all_ids
    assert (await user.post(f"/api/v1/community/topics/{topic.id}-hide-me/posts",
                            json={"title": "t", "body": "b"})).status_code == 404

    items = {t["id"]: t for t in (await mod.get("/api/v1/admins/topics")).json()["items"]}
    assert items[topic.id]["hidden_at"] is not None
    admin_posts = (await mod.get(f"/api/v1/admins/topics/{topic.id}/posts")).json()["items"]
    assert [p["id"] for p in admin_posts] == [post.id]

    assert (await lead.post(f"/api/v1/admins/topics/{topic.id}/unhide")).json()["hidden_at"] is None
    assert topic.id in await public_topic_ids()
    assert (await user.get(f"/api/v1/community/posts/{post.id}-x")).status_code == 200

    actions = [e.action for e in await audit_repo.list_entries(conn, actor_user_id=lead_id)]
    assert "topic.hide" in actions and "topic.unhide" in actions
