from datetime import datetime, timezone

import pytest
from httpx import AsyncClient

from app.db import community_comments as comments_repo
from app.db import community_posts as posts_repo
from app.db import community_topics as topics_repo
from app.db import web_staff_audit as audit_repo


async def _create_test_post(conn, author_id: int, title: str = "Test post") -> posts_repo.PostRow:
    topics = await topics_repo.list_topics(conn)
    topic_id = topics[0].id
    return await posts_repo.create_post(
        conn,
        topic_id=topic_id,
        author_id=author_id,
        title=title,
        body="Nội dung bài viết để kiểm thử audit và overview",
    )


@pytest.mark.asyncio
async def test_normal_user_cannot_access_audit_or_overview(staff_client):
    client_normal, _ = await staff_client("normal_user", None)

    res_audit = await client_normal.get("/api/v1/admins/audit")
    assert res_audit.status_code == 403

    res_overview = await client_normal.get("/api/v1/admins/overview")
    assert res_overview.status_code == 403


@pytest.mark.asyncio
async def test_moderator_sees_only_own_audit(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_audit_1", "lead")
    client_mod, mod_id = await staff_client("mod_audit_1", "moderator")
    _, author_id = await staff_client("author_audit_1", None)

    post1 = await _create_test_post(conn, author_id, "Post for lead remove")
    post2 = await _create_test_post(conn, author_id, "Post for mod remove")

    res_rm_lead = await client_lead.post(
        f"/api/v1/admins/moderation/posts/{post1.id}/remove",
        json={"reason": "spam"},
    )
    assert res_rm_lead.status_code == 204

    res_rm_mod = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post2.id}/remove",
        json={"reason": "off_topic"},
    )
    assert res_rm_mod.status_code == 204

    res_mod_audit = await client_mod.get("/api/v1/admins/audit")
    assert res_mod_audit.status_code == 200
    mod_data = res_mod_audit.json()
    assert mod_data["total"] >= 1
    assert all(item["actor_user_id"] == mod_id for item in mod_data["items"])
    assert any(item["target_id"] == post2.id for item in mod_data["items"])
    assert not any(item["target_id"] == post1.id for item in mod_data["items"])

    res_mod_spoof = await client_mod.get(f"/api/v1/admins/audit?actor_user_id={lead_id}")
    assert res_mod_spoof.status_code == 200
    spoof_data = res_mod_spoof.json()
    assert all(item["actor_user_id"] == mod_id for item in spoof_data["items"])
    assert not any(item["actor_user_id"] == lead_id for item in spoof_data["items"])

    res_lead_audit = await client_lead.get("/api/v1/admins/audit")
    assert res_lead_audit.status_code == 200
    lead_data = res_lead_audit.json()
    lead_targets = [item["target_id"] for item in lead_data["items"]]
    assert post1.id in lead_targets
    assert post2.id in lead_targets


@pytest.mark.asyncio
async def test_lead_filters_by_action(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_audit_2", "lead")
    _, author_id = await staff_client("author_audit_2", None)

    post = await _create_test_post(conn, author_id, "Post for action filter")

    await client_lead.post(
        f"/api/v1/admins/moderation/posts/{post.id}/remove",
        json={"reason": "spam"},
    )
    await client_lead.post(f"/api/v1/admins/moderation/posts/{post.id}/restore")

    res_filter = await client_lead.get("/api/v1/admins/audit?action=post.restore")
    assert res_filter.status_code == 200
    data = res_filter.json()
    assert data["total"] >= 1
    assert all(item["action"] == "post.restore" for item in data["items"])
    assert any(item["target_id"] == post.id for item in data["items"])


@pytest.mark.asyncio
async def test_audit_pagination_and_structure(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_audit_page", "lead")
    _, author_id = await staff_client("author_audit_page", None)

    for i in range(3):
        p = await _create_test_post(conn, author_id, f"Post page {i}")
        await client_lead.post(
            f"/api/v1/admins/moderation/posts/{p.id}/remove",
            json={"reason": "spam"},
        )

    res = await client_lead.get("/api/v1/admins/audit?page=1&size=2")
    assert res.status_code == 200
    data = res.json()
    assert data["page"] == 1
    assert data["size"] == 2
    assert len(data["items"]) == 2
    assert data["total"] >= 3
    assert data["pages"] >= 2
    item0 = data["items"][0]
    assert "id" in item0
    assert "actor_user_id" in item0
    assert "actor_username" in item0
    assert "actor_kind" in item0
    assert "action" in item0
    assert "target_type" in item0
    assert "target_id" in item0
    assert "before" in item0
    assert "after" in item0
    assert "reason" in item0
    assert "created_at" in item0


@pytest.mark.asyncio
async def test_overview_counts(staff_client, conn):
    client_mod, mod_id = await staff_client("mod_ov_1", "moderator")
    _, author_id = await staff_client("author_ov_1", None)

    p1 = await _create_test_post(conn, author_id, "Overview post 1")
    p2 = await _create_test_post(conn, author_id, "Overview post 2")
    c1 = await comments_repo.create_comment(
        conn, post_id=p1.id, author_id=author_id, body="Overview comment 1"
    )

    res_rm = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{p1.id}/remove",
        json={"reason": "spam"},
    )
    assert res_rm.status_code == 204

    res_ov = await client_mod.get("/api/v1/admins/overview")
    assert res_ov.status_code == 200
    ov = res_ov.json()

    assert ov["posts_24h"] >= 2
    assert ov["comments_24h"] >= 1
    assert ov["posts_7d"] >= 2
    assert ov["comments_7d"] >= 1
    assert ov["removed_7d"] >= 1

    assert len(ov["latest_posts"]) <= 5 and len(ov["latest_comments"]) <= 5
    assert all(i["kind"] == "post" for i in ov["latest_posts"])
    assert all(i["kind"] == "comment" for i in ov["latest_comments"])
    queue_ids = [item["id"] for item in ov["latest_posts"]]
    assert p2.id in queue_ids
    assert p1.id not in queue_ids


@pytest.mark.asyncio
async def test_overview_audit_empty_for_moderator(staff_client, conn):
    client_lead, _ = await staff_client("lead_ov_audit", "lead")
    client_mod, _ = await staff_client("mod_ov_audit", "moderator")
    _, author_id = await staff_client("author_ov_audit", None)

    p = await _create_test_post(conn, author_id, "Post for audit check")
    await client_lead.post(
        f"/api/v1/admins/moderation/posts/{p.id}/remove",
        json={"reason": "spam"},
    )

    res_mod = await client_mod.get("/api/v1/admins/overview")
    assert res_mod.status_code == 200
    assert res_mod.json()["latest_audit"] == []

    res_lead = await client_lead.get("/api/v1/admins/overview")
    assert res_lead.status_code == 200
    latest_audit = res_lead.json()["latest_audit"]
    assert len(latest_audit) >= 1
    assert len(latest_audit) <= 5
    assert all("action" in a and "created_at" in a for a in latest_audit)


@pytest.mark.asyncio
async def test_audit_filter_since_until_with_timezone(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_audit_time", "lead")
    _, author_id = await staff_client("author_audit_time", None)

    post = await _create_test_post(conn, author_id, "Post for audit time filter")

    rec1 = await audit_repo.record(
        conn,
        actor_user_id=lead_id,
        actor_kind="staff",
        action="test.time.1",
        target_type="post",
        target_id=post.id,
    )
    await conn.execute("UPDATE web_staff_audit SET created_at = '2026-10-30 01:00:00+00' WHERE id = $1", rec1)

    rec2 = await audit_repo.record(
        conn,
        actor_user_id=lead_id,
        actor_kind="staff",
        action="test.time.2",
        target_type="post",
        target_id=post.id,
    )
    await conn.execute("UPDATE web_staff_audit SET created_at = '2026-10-30 05:00:00+00' WHERE id = $1", rec2)

    rec3 = await audit_repo.record(
        conn,
        actor_user_id=lead_id,
        actor_kind="staff",
        action="test.time.3",
        target_type="post",
        target_id=post.id,
    )
    await conn.execute("UPDATE web_staff_audit SET created_at = '2026-10-30 09:00:00+00' WHERE id = $1", rec3)

    res = await client_lead.get(
        "/api/v1/admins/audit",
        params={
            "since": "2026-10-30T03:00:00+00:00",
            "until": "2026-10-30T07:00:00+00:00",
            "actor_user_id": lead_id,
        },
    )
    assert res.status_code == 200
    data = res.json()
    item_ids = [item["id"] for item in data["items"]]
    assert rec2 in item_ids
    assert rec1 not in item_ids
    assert rec3 not in item_ids
    assert data["total"] == 1


@pytest.mark.asyncio
async def test_overview_stats_permissions_shape_and_counts(staff_client, conn):
    from app.db import community_posts as posts_repo
    from app.db import community_topics as topics_repo

    lead, _ = await staff_client("lead_stats", "lead")
    mod, mod_id = await staff_client("mod_stats", "moderator")
    plain, user_id = await staff_client("plain_stats", None)
    assert (await plain.get("/api/v1/admins/overview/stats")).status_code == 403
    assert (await mod.get("/api/v1/admins/overview/stats", params={"days": 5})).status_code == 422
    assert (await mod.get("/api/v1/admins/overview/stats", params={"days": 90})).status_code == 422
    one = (await mod.get("/api/v1/admins/overview/stats", params={"days": 1})).json()
    assert one["days"] == 1 and len(one["series"]) == 1

    topic = await topics_repo.create_topic(conn, slug="stats-topic-q", name="Stats Topic Q", sort_order=9991)
    hidden = await topics_repo.create_topic(conn, slug="stats-hidden-q", name="Stats Hidden Q", sort_order=9992)
    await posts_repo.create_post(conn, topic_id=topic.id, author_id=user_id, title="a", body="b")
    gone = await posts_repo.create_post(conn, topic_id=topic.id, author_id=user_id, title="c", body="d")
    await posts_repo.create_post(conn, topic_id=hidden.id, author_id=user_id, title="e", body="f")
    await topics_repo.set_topic_hidden(conn, hidden.id, True)
    assert (await mod.post(f"/api/v1/admins/moderation/posts/{gone.id}/remove", json={"reason": "spam"})).status_code == 204

    for client in (mod, lead):
        r = await client.get("/api/v1/admins/overview/stats", params={"days": 7})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["days"] == 7 and len(d["series"]) == 7
        assert d["current"]["posts"] >= 3 and d["current"]["removed"] >= 1
        assert d["current"]["posts"] == sum(x["posts"] for x in d["series"])
        reasons = {x["reason"]: x for x in d["removed_by_reason"]}
        assert reasons["spam"]["label"] == "Spam" and reasons["spam"]["count"] >= 1
        names = [t["name"] for t in d["top_topics"]]
        assert "Stats Topic Q" in names and "Stats Hidden Q" not in names
        assert "mod_stats" not in r.text and "lead_stats" not in r.text
    assert (await lead.get("/api/v1/admins/overview/stats")).json()["days"] == 30


def test_make_buckets_rules():
    from datetime import date

    from app.db.admins_overview import make_buckets

    assert len(make_buckets(date(2026, 11, 9), date(2026, 11, 15), "day")) == 7
    w4 = make_buckets(date(2026, 11, 1), date(2026, 11, 30), "week4")
    assert [(a.day, b.day) for a, b in w4] == [(1, 7), (8, 14), (15, 21), (22, 30)]
    assert [(a.day, b.day) for a, b in make_buckets(date(2026, 12, 1), date(2026, 12, 31), "week4")][-1] == (22, 31)
    assert len(make_buckets(date(2026, 1, 1), date(2026, 12, 31), "month")) == 12
    m = make_buckets(date(2026, 1, 20), date(2026, 3, 10), "month")
    assert [(a, b) for a, b in m] == [
        (date(2026, 1, 20), date(2026, 1, 31)),
        (date(2026, 2, 1), date(2026, 2, 28)),
        (date(2026, 3, 1), date(2026, 3, 10)),
    ]
    y = make_buckets(date(2025, 6, 1), date(2027, 2, 1), "year")
    assert [(a.year, b.year) for a, b in y] == [(2025, 2025), (2026, 2026), (2027, 2027)]
    wk = make_buckets(date(2026, 11, 1), date(2026, 11, 20), "week")
    assert [(a.day, b.day) for a, b in wk] == [(1, 7), (8, 14), (15, 20)]


@pytest.mark.asyncio
async def test_overview_activity_endpoint(staff_client, conn):
    from app.db import community_posts as posts_repo
    from app.db import community_topics as topics_repo

    mod, _ = await staff_client("mod_act", "moderator")
    plain, user_id = await staff_client("plain_act", None)
    topic = await topics_repo.create_topic(conn, slug="act-topic-q", name="Act Topic Q", sort_order=9993)
    await posts_repo.create_post(conn, topic_id=topic.id, author_id=user_id, title="a", body="b")

    url = "/api/v1/admins/overview/activity"
    today = (await conn.fetchval("select (now() at time zone 'Asia/Ho_Chi_Minh')::date")).isoformat()
    assert (await plain.get(url, params={"from": today, "to": today})).status_code == 403
    assert (await mod.get(url, params={"from": today, "to": today, "bucket": "hour"})).status_code == 422
    assert (await mod.get(url, params={"from": "2026-02-01", "to": "2026-01-01"})).status_code == 422
    assert (await mod.get(url, params={"from": "2000-01-01", "to": "2026-01-01", "bucket": "day"})).status_code == 422

    r = await mod.get(url, params={"from": "2020-01-01", "to": today, "bucket": "year"})
    assert r.status_code == 200
    items = r.json()["items"]
    assert items[0]["start"] == "2020-01-01" and items[-1]["end"] == today
    assert sum(i["posts"] for i in items) >= 1
    total = await conn.fetchval("select count(*) from posts where created_at >= '2020-01-01'")
    assert sum(i["posts"] for i in items) == total


@pytest.mark.asyncio
async def test_audit_filters_actor_status_and_role(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_filt_stat", "lead")
    client_mod, mod_id = await staff_client("mod_filt_stat", "moderator")
    _, author_id = await staff_client("author_filt_stat", None)

    await conn.execute(
        "update web_staff set granted_at = now() - interval '1 hour' where user_id in ($1, $2)",
        mod_id, lead_id,
    )

    post1 = await _create_test_post(conn, author_id, "Post 1 for audit status test")
    post2 = await _create_test_post(conn, author_id, "Post 2 for audit status test")

    res = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post1.id}/remove",
        json={"reason": "spam"},
    )
    assert res.status_code == 204

    res = await client_lead.post(
        f"/api/v1/admins/moderation/posts/{post2.id}/remove",
        json={"reason": "off_topic"},
    )
    assert res.status_code == 204

    res = await client_lead.delete(f"/api/v1/admins/staff/{mod_id}")
    assert res.status_code == 204

    res_former = await client_lead.get("/api/v1/admins/audit?actor_status=former")
    assert res_former.status_code == 200
    items_former = res_former.json()["items"]
    mod_actions = [it for it in items_former if it["actor_user_id"] == mod_id]
    assert len(mod_actions) >= 1
    assert any(it["target_id"] == post1.id for it in mod_actions)
    assert not any(it["actor_user_id"] == lead_id for it in items_former)
    post1_act = next(it for it in mod_actions if it["target_id"] == post1.id)
    assert post1_act["actor_role_at_time"] == "moderator"

    res_current = await client_lead.get("/api/v1/admins/audit?actor_status=current")
    assert res_current.status_code == 200
    items_current = res_current.json()["items"]
    assert all(it["actor_user_id"] != mod_id for it in items_current)
    assert any(it["actor_user_id"] == lead_id for it in items_current)

    res_role_mod = await client_lead.get("/api/v1/admins/audit?actor_role=moderator")
    assert res_role_mod.status_code == 200
    items_role_mod = res_role_mod.json()["items"]
    assert all(it["actor_role_at_time"] == "moderator" for it in items_role_mod)
    assert any(it["target_id"] == post1.id for it in items_role_mod)
    assert not any(it["target_id"] == post2.id for it in items_role_mod)

    res_role_lead = await client_lead.get("/api/v1/admins/audit?actor_role=lead")
    assert res_role_lead.status_code == 200
    items_role_lead = res_role_lead.json()["items"]
    assert all(it["actor_role_at_time"] == "lead" for it in items_role_lead)
    assert any(it["target_id"] == post2.id for it in items_role_lead)


@pytest.mark.asyncio
async def test_moderator_filters_still_scoped_to_self(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_scoped_check", "lead")
    client_mod, mod_id = await staff_client("mod_scoped_check", "moderator")
    _, author_id = await staff_client("author_scoped_check", None)

    post1 = await _create_test_post(conn, author_id, "Post 1 for scoped check")
    post2 = await _create_test_post(conn, author_id, "Post 2 for scoped check")

    await client_lead.post(
        f"/api/v1/admins/moderation/posts/{post1.id}/remove",
        json={"reason": "spam"},
    )
    await client_mod.post(
        f"/api/v1/admins/moderation/posts/{post2.id}/remove",
        json={"reason": "off_topic"},
    )

    res = await client_mod.get(f"/api/v1/admins/audit?actor_status=former&actor_user_id={lead_id}")
    assert res.status_code == 200
    data = res.json()
    assert data["items"] == []
    assert data["total"] == 0

    await conn.execute("UPDATE web_staff SET granted_at = granted_at - interval '1 hour' WHERE user_id = $1", mod_id)

    res_role = await client_mod.get(f"/api/v1/admins/audit?actor_role=lead&actor_user_id={lead_id}")
    assert res_role.status_code == 200
    assert res_role.json()["items"] == []
    res_role2 = await client_mod.get(f"/api/v1/admins/audit?actor_role=moderator&actor_user_id={lead_id}")
    assert res_role2.status_code == 200
    items_role2 = res_role2.json()["items"]
    assert items_role2 and all(it["actor_user_id"] == mod_id for it in items_role2)

    res2 = await client_mod.get(f"/api/v1/admins/audit?actor_status=current&actor_user_id={lead_id}")
    assert res2.status_code == 200
    data2 = res2.json()
    assert all(it["actor_user_id"] == mod_id for it in data2["items"])
    assert not any(it["actor_user_id"] == lead_id for it in data2["items"])
    assert any(it["target_id"] == post2.id for it in data2["items"])

