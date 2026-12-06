import pytest
from httpx import AsyncClient

from app.db import community_comments as comments_repo
from app.db import community_posts as posts_repo
from app.db import community_topics as topics_repo
from app.db import web_staff_audit as audit_repo


async def _create_test_post(conn, author_id: int) -> posts_repo.PostRow:
    topics = await topics_repo.list_topics(conn)
    topic_id = topics[0].id
    return await posts_repo.create_post(
        conn,
        topic_id=topic_id,
        author_id=author_id,
        title="Post for moderation test",
        body="Nội dung kiểm duyệt bài viết",
    )


@pytest.mark.asyncio
async def test_moderator_removes_post_with_reason(staff_client, conn):
    client_mod, mod_id = await staff_client("mod_user_1", "moderator")
    _, author_id = await staff_client("author_1", None)
    post = await _create_test_post(conn, author_id)

    res = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post.id}/remove",
        json={"reason": "spam", "note": "Quảng cáo coin"},
    )
    assert res.status_code == 204

    row = await conn.fetchrow(
        "SELECT deleted_at, deleted_by, deletion_reason, deletion_note FROM posts WHERE id = $1",
        post.id,
    )
    assert row["deleted_at"] is not None
    assert row["deleted_by"] == mod_id
    assert row["deletion_reason"] == "spam"
    assert row["deletion_note"] == "Quảng cáo coin"

    entries = await audit_repo.list_entries(conn, actor_user_id=mod_id, action="post.remove")
    assert len(entries) == 1
    assert entries[0].target_type == "post"
    assert entries[0].target_id == post.id
    assert entries[0].reason == "spam"
    assert entries[0].after["deletion_reason"] == "spam"
    assert entries[0].after["deletion_note"] == "Quảng cáo coin"


@pytest.mark.asyncio
async def test_other_reason_requires_note(staff_client, conn):
    client_mod, _ = await staff_client("mod_user_2", "moderator")
    _, author_id = await staff_client("author_2", None)
    post1 = await _create_test_post(conn, author_id)
    post2 = await _create_test_post(conn, author_id)
    post3 = await _create_test_post(conn, author_id)

    res1 = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post1.id}/remove",
        json={"reason": "other"},
    )
    assert res1.status_code == 422

    res2 = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post2.id}/remove",
        json={"reason": "other", "note": "   "},
    )
    assert res2.status_code == 422

    res3 = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post3.id}/remove",
        json={"reason": "other", "note": "Lý do đặc biệt khác"},
    )
    assert res3.status_code == 204


@pytest.mark.asyncio
async def test_moderator_cannot_restore(staff_client, conn):
    client_mod, mod_id = await staff_client("mod_user_3", "moderator")
    _, author_id = await staff_client("author_3", None)
    post = await _create_test_post(conn, author_id)

    res_rm = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post.id}/remove",
        json={"reason": "spam"},
    )
    assert res_rm.status_code == 204

    res_rst = await client_mod.post(f"/api/v1/admins/moderation/posts/{post.id}/restore")
    assert res_rst.status_code == 403
    assert res_rst.json()["detail"] == "Lead role required"


@pytest.mark.asyncio
async def test_lead_restores(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_user_1", "lead")
    client_mod, _ = await staff_client("mod_user_4", "moderator")
    _, author_id = await staff_client("author_4", None)
    post = await _create_test_post(conn, author_id)

    await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post.id}/remove",
        json={"reason": "spam"},
    )

    res = await client_lead.post(f"/api/v1/admins/moderation/posts/{post.id}/restore")
    assert res.status_code == 204

    row = await conn.fetchrow(
        "SELECT deleted_at, deleted_by, deletion_reason, deletion_note FROM posts WHERE id = $1",
        post.id,
    )
    assert row["deleted_at"] is None
    assert row["deleted_by"] is None
    assert row["deletion_reason"] is None
    assert row["deletion_note"] is None

    entries = await audit_repo.list_entries(conn, actor_user_id=lead_id, action="post.restore")
    assert len(entries) == 1
    assert entries[0].target_type == "post"
    assert entries[0].target_id == post.id


@pytest.mark.asyncio
async def test_regular_user_cannot_use_moderation(staff_client):
    client_normal, _ = await staff_client("normal_mod_user", None)
    res = await client_normal.get("/api/v1/admins/moderation/queue")
    assert res.status_code == 403
    assert res.json()["detail"] == "Not a community staff member"


@pytest.mark.asyncio
async def test_author_self_delete_records_deleted_by(staff_client, conn):
    client_author, author_id = await staff_client("self_delete_author", None)
    post = await _create_test_post(conn, author_id)

    res = await client_author.delete(f"/api/v1/community/posts/{post.id}-{post.slug}")
    assert res.status_code == 204

    row = await conn.fetchrow(
        "SELECT deleted_at, deleted_by, deletion_reason, deletion_note FROM posts WHERE id = $1",
        post.id,
    )
    assert row["deleted_at"] is not None
    assert row["deleted_by"] == author_id
    assert row["deletion_reason"] is None
    assert row["deletion_note"] is None


@pytest.mark.asyncio
async def test_reasons_endpoint(staff_client):
    client_mod, _ = await staff_client("mod_reasons", "moderator")
    res = await client_mod.get("/api/v1/admins/moderation/reasons")
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 6
    values = [item["value"] for item in data]
    assert "spam" in values
    assert "harassment" in values
    assert "inappropriate" in values
    assert "private_info" in values
    assert "off_topic" in values
    assert "other" in values


@pytest.mark.asyncio
async def test_queue_and_removed_endpoints(staff_client, conn):
    client_mod, mod_id = await staff_client("mod_qr", "moderator")
    _, author_id = await staff_client("author_qr", None)
    post = await _create_test_post(conn, author_id)

    res_q = await client_mod.get("/api/v1/admins/moderation/queue?kind=post")
    assert res_q.status_code == 200
    q_data = res_q.json()
    assert any(item["id"] == post.id for item in q_data["items"])

    res_rm_list = await client_mod.get("/api/v1/admins/moderation/removed?kind=post")
    assert res_rm_list.status_code == 200
    assert not any(item["id"] == post.id for item in res_rm_list.json()["items"])

    await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post.id}/remove",
        json={"reason": "spam", "note": "Gỡ test"},
    )

    res_q_after = await client_mod.get("/api/v1/admins/moderation/queue?kind=post")
    assert not any(item["id"] == post.id for item in res_q_after.json()["items"])

    res_rm_after = await client_mod.get("/api/v1/admins/moderation/removed?kind=post")
    assert res_rm_after.status_code == 200
    rm_items = [item for item in res_rm_after.json()["items"] if item["id"] == post.id]
    assert len(rm_items) == 1
    assert rm_items[0]["body"] == "Nội dung kiểm duyệt bài viết"
    assert rm_items[0]["reason"] == "spam"
    assert rm_items[0]["note"] == "Gỡ test"
    assert rm_items[0]["removed_by"] == mod_id


@pytest.mark.asyncio
async def test_comment_moderation_flow(staff_client, conn):
    from app.db import community_comments as comments_repo

    client_lead, lead_id = await staff_client("lead_comm", "lead")
    client_mod, mod_id = await staff_client("mod_comm", "moderator")
    _, author_id = await staff_client("author_comm", None)
    post = await _create_test_post(conn, author_id)
    comment = await comments_repo.create_comment(
        conn, post_id=post.id, author_id=author_id, body="Bình luận thô tục"
    )

    res_rm = await client_mod.post(
        f"/api/v1/admins/moderation/comments/{comment.id}/remove",
        json={"reason": "inappropriate", "note": "Từ ngữ không phù hợp"},
    )
    assert res_rm.status_code == 204

    row = await conn.fetchrow(
        "SELECT deleted_at, deleted_by, deletion_reason, deletion_note FROM comments WHERE id = $1",
        comment.id,
    )
    assert row["deleted_at"] is not None
    assert row["deleted_by"] == mod_id
    assert row["deletion_reason"] == "inappropriate"
    assert row["deletion_note"] == "Từ ngữ không phù hợp"

    res_mod_rst = await client_mod.post(f"/api/v1/admins/moderation/comments/{comment.id}/restore")
    assert res_mod_rst.status_code == 403

    res_lead_rst = await client_lead.post(f"/api/v1/admins/moderation/comments/{comment.id}/restore")
    assert res_lead_rst.status_code == 204

    row_restored = await conn.fetchrow(
        "SELECT deleted_at, deleted_by, deletion_reason FROM comments WHERE id = $1",
        comment.id,
    )
    assert row_restored["deleted_at"] is None
    assert row_restored["deleted_by"] is None
    assert row_restored["deletion_reason"] is None


@pytest.mark.asyncio
async def test_not_found_and_conflict_handling(staff_client, conn):
    client_lead, _ = await staff_client("lead_err", "lead")
    client_mod, _ = await staff_client("mod_err", "moderator")
    _, author_id = await staff_client("author_err", None)
    post = await _create_test_post(conn, author_id)

    res_404_rm = await client_mod.post(
        "/api/v1/admins/moderation/posts/999999/remove",
        json={"reason": "spam"},
    )
    assert res_404_rm.status_code == 404

    res_404_rst = await client_lead.post("/api/v1/admins/moderation/posts/999999/restore")
    assert res_404_rst.status_code == 404

    res_conf_rst = await client_lead.post(f"/api/v1/admins/moderation/posts/{post.id}/restore")
    assert res_conf_rst.status_code == 409

    await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post.id}/remove",
        json={"reason": "spam"},
    )

    res_conf_rm2 = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post.id}/remove",
        json={"reason": "spam"},
    )
    assert res_conf_rm2.status_code == 409


@pytest.mark.asyncio
async def test_restore_comment_parent_post_deleted_returns_409(staff_client, conn):
    client_lead, _ = await staff_client("lead_rst_par_del", "lead")
    client_mod, _ = await staff_client("mod_rst_par_del", "moderator")
    _, author_id = await staff_client("author_rst_par_del", None)

    post = await _create_test_post(conn, author_id)
    comment = await comments_repo.create_comment(
        conn, post_id=post.id, author_id=author_id, body="Bình luận để test restore post cha bị xoá"
    )

    await client_mod.post(
        f"/api/v1/admins/moderation/comments/{comment.id}/remove",
        json={"reason": "spam"},
    )
    await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post.id}/remove",
        json={"reason": "spam"},
    )

    res = await client_lead.post(f"/api/v1/admins/moderation/comments/{comment.id}/restore")
    assert res.status_code == 409
    assert res.json()["detail"] == "Parent post is deleted"


@pytest.mark.asyncio
async def test_pin_swap_replace_unpin_and_ordering(staff_client, conn):
    client_mod, mod_id = await staff_client("mod_pin_1", "moderator")
    _, author_id = await staff_client("author_pin_1", None)
    a, b, c = [await _create_test_post(conn, author_id) for _ in range(3)]
    url = lambda p: f"/api/v1/admins/moderation/posts/{p.id}/pin"

    async def pins():
        rows = await conn.fetch(
            "select id, pin_order from posts where id = any($1) order by id", [a.id, b.id, c.id])
        return {r["id"]: r["pin_order"] for r in rows}

    assert (await client_mod.put(url(a), json={"position": 1})).status_code == 204
    assert (await client_mod.put(url(b), json={"position": 2})).status_code == 204
    assert await pins() == {a.id: 1, b.id: 2, c.id: None}

    assert (await client_mod.put(url(c), json={"position": 1})).status_code == 204
    assert await pins() == {a.id: None, b.id: 2, c.id: 1}

    assert (await client_mod.put(url(b), json={"position": 1})).status_code == 204
    assert await pins() == {a.id: None, b.id: 1, c.id: 2}

    assert (await client_mod.put(url(a), json={"position": 4})).status_code == 422

    listed = await posts_repo.list_posts(conn, viewer_id=author_id, topic_id=a.topic_id, limit=10)
    assert [p.id for p in listed[:2]] == [b.id, c.id] and listed[0].pin_order == 1

    assert (await client_mod.put(url(b), json={"position": None})).status_code == 204
    assert (await pins())[b.id] is None

    assert (await client_mod.post(
        f"/api/v1/admins/moderation/posts/{c.id}/remove", json={"reason": "spam"})).status_code == 204
    assert (await pins())[c.id] is None
    assert (await client_mod.put(url(c), json={"position": 3})).status_code == 409

    actions = [e.action for e in await audit_repo.list_entries(conn, actor_user_id=mod_id)]
    assert actions.count("post.pin") >= 4 and "post.unpin" in actions


@pytest.mark.asyncio
async def test_removed_list_filters_by_reason(staff_client, conn):
    client_mod, _ = await staff_client("mod_reason_1", "moderator")
    _, author_id = await staff_client("author_reason_1", None)
    spam, off = await _create_test_post(conn, author_id), await _create_test_post(conn, author_id)
    await client_mod.post(f"/api/v1/admins/moderation/posts/{spam.id}/remove", json={"reason": "spam"})
    await client_mod.post(f"/api/v1/admins/moderation/posts/{off.id}/remove", json={"reason": "off_topic"})

    r = await client_mod.get("/api/v1/admins/moderation/removed", params={"reason": "spam"})
    ids = [i["id"] for i in r.json()["items"]]
    assert spam.id in ids and off.id not in ids
    assert all(i["reason"] == "spam" for i in r.json()["items"])
    assert r.json()["total"] == len(ids)
    assert (await client_mod.get("/api/v1/admins/moderation/removed", params={"reason": "nope"})).status_code == 422
