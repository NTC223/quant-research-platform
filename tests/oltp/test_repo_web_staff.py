import asyncio
import pytest

from app.db import users as users_repo
from app.db import web_staff as repo
from app.db import web_staff_audit as audit_repo


async def _user(conn, name: str):
    return await users_repo.create_user(
        conn, email=f"{name}@example.com", username=name,
    )


@pytest.mark.asyncio
async def test_no_row_means_no_role(conn):
    u = await _user(conn, "u_norole")
    assert await repo.get_active_role(conn, u.id) is None
    assert await repo.get_staff(conn, u.id) is None


@pytest.mark.asyncio
async def test_grant_then_revoke(conn):
    granter = await _user(conn, "granter1")
    target = await _user(conn, "target1")

    staff = await repo.grant(conn, user_id=target.id, role="moderator", granted_by=granter.id)
    assert staff.user_id == target.id
    assert staff.username == target.username
    assert staff.role == "moderator"
    assert staff.granted_by == granter.id
    assert staff.granted_by_username == granter.username
    assert staff.revoked_at is None
    assert staff.revoked_by is None

    assert await repo.get_active_role(conn, target.id) == "moderator"

    revoked = await repo.revoke(conn, user_id=target.id, revoked_by=granter.id)
    assert revoked is not None
    assert revoked.user_id == target.id
    assert revoked.revoked_at is not None
    assert revoked.revoked_by == granter.id

    assert await repo.get_active_role(conn, target.id) is None
    current = await repo.get_staff(conn, target.id)
    assert current is not None
    assert current.revoked_at is not None


@pytest.mark.asyncio
async def test_regrant_adds_new_term_keeps_old(conn):
    granter = await _user(conn, "regranter")
    target = await _user(conn, "target2")

    s1 = await repo.grant(conn, user_id=target.id, role="moderator", granted_by=granter.id)
    t1_granted_at = s1.granted_at
    r1 = await repo.revoke(conn, user_id=target.id, revoked_by=granter.id)
    assert r1 is not None
    t1_revoked_at = r1.revoked_at

    await asyncio.sleep(0.01)
    s2 = await repo.grant(conn, user_id=target.id, role="lead", granted_by=None)
    assert s2.role == "lead"
    assert s2.revoked_at is None
    assert s2.revoked_by is None

    assert await repo.get_active_role(conn, target.id) == "lead"

    count = await conn.fetchval(
        "select count(*) from web_staff where user_id = $1", target.id
    )
    assert count == 2

    terms_map = await repo.list_terms(conn, [target.id])
    assert target.id in terms_map
    terms = terms_map[target.id]
    assert len(terms) == 2

    assert terms[0].role == "lead"
    assert terms[0].revoked_at is None
    assert terms[0].granted_by is None

    assert terms[1].role == "moderator"
    assert terms[1].granted_at == t1_granted_at
    assert terms[1].revoked_at == t1_revoked_at
    assert terms[1].granted_by == granter.id
    assert terms[1].granted_by_username == granter.username
    assert terms[1].revoked_by == granter.id
    assert terms[1].revoked_by_username == granter.username


@pytest.mark.asyncio
async def test_grant_active_same_role_raises(conn):
    target = await _user(conn, "target_same_role")
    await repo.grant(conn, user_id=target.id, role="moderator", granted_by=None)

    with pytest.raises(ValueError, match="already active"):
        await repo.grant(conn, user_id=target.id, role="moderator", granted_by=None)


@pytest.mark.asyncio
async def test_grant_other_role_closes_active_term(conn):
    granter = await _user(conn, "granter_other")
    target = await _user(conn, "target_other_role")

    s1 = await repo.grant(conn, user_id=target.id, role="moderator", granted_by=granter.id)
    assert s1.revoked_at is None

    await asyncio.sleep(0.01)
    s2 = await repo.grant(conn, user_id=target.id, role="lead", granted_by=granter.id)
    assert s2.role == "lead"
    assert s2.revoked_at is None

    assert await repo.get_active_role(conn, target.id) == "lead"
    terms = (await repo.list_terms(conn, [target.id]))[target.id]
    assert len(terms) == 2
    assert terms[0].role == "lead"
    assert terms[0].revoked_at is None
    assert terms[1].role == "moderator"
    assert terms[1].revoked_at is not None
    assert terms[1].revoked_by == granter.id
    assert terms[1].revoked_by_username == granter.username


@pytest.mark.asyncio
async def test_list_staff_one_row_per_user_ordered(conn):
    u_lead = await _user(conn, "ord_lead")
    u_mod1 = await _user(conn, "ord_mod1")
    u_mod2 = await _user(conn, "ord_mod2")
    u_rev1 = await _user(conn, "ord_rev1")
    u_rev_lead = await _user(conn, "ord_rev_lead")
    u_rev2 = await _user(conn, "ord_rev2")
    u_multi = await _user(conn, "ord_multi")

    await repo.grant(conn, user_id=u_rev1.id, role="moderator", granted_by=None)
    await asyncio.sleep(0.01)
    await repo.revoke(conn, user_id=u_rev1.id, revoked_by=None)

    await repo.grant(conn, user_id=u_rev_lead.id, role="lead", granted_by=None)
    await asyncio.sleep(0.01)
    await repo.revoke(conn, user_id=u_rev_lead.id, revoked_by=None)
    await asyncio.sleep(0.01)

    await repo.grant(conn, user_id=u_rev2.id, role="moderator", granted_by=None)
    await asyncio.sleep(0.01)
    await repo.revoke(conn, user_id=u_rev2.id, revoked_by=None)

    await repo.grant(conn, user_id=u_mod1.id, role="moderator", granted_by=None)
    await asyncio.sleep(0.01)
    await repo.grant(conn, user_id=u_mod2.id, role="moderator", granted_by=None)
    await asyncio.sleep(0.01)

    await repo.grant(conn, user_id=u_multi.id, role="moderator", granted_by=None)
    await repo.revoke(conn, user_id=u_multi.id, revoked_by=None)
    await asyncio.sleep(0.01)
    await repo.grant(conn, user_id=u_multi.id, role="lead", granted_by=None)
    await asyncio.sleep(0.01)

    await repo.grant(conn, user_id=u_lead.id, role="lead", granted_by=None)

    all_staff = await repo.list_staff(conn)
    test_user_ids = {u_lead.id, u_mod1.id, u_mod2.id, u_rev1.id, u_rev_lead.id, u_rev2.id, u_multi.id}
    matching = [s for s in all_staff if s.user_id in test_user_ids]

    assert len(matching) == 7

    assert [s.user_id for s in matching] == [
        u_lead.id,
        u_multi.id,
        u_mod2.id,
        u_mod1.id,
        u_rev2.id,
        u_rev_lead.id,
        u_rev1.id,
    ]


@pytest.mark.asyncio
async def test_revoke_without_active_row_returns_none(conn):
    u = await _user(conn, "target3")
    assert await repo.revoke(conn, user_id=u.id, revoked_by=None) is None

    await repo.grant(conn, user_id=u.id, role="moderator", granted_by=None)
    assert await repo.revoke(conn, user_id=u.id, revoked_by=None) is not None
    assert await repo.revoke(conn, user_id=u.id, revoked_by=None) is None


@pytest.mark.asyncio
async def test_list_staff_active_first_and_ordered_by_granted_at(conn):
    u1 = await _user(conn, "staff_u1")
    u2 = await _user(conn, "staff_u2")
    u3 = await _user(conn, "staff_u3")

    s1 = await repo.grant(conn, user_id=u1.id, role="moderator", granted_by=None)
    s2 = await repo.grant(conn, user_id=u2.id, role="moderator", granted_by=None)
    await repo.revoke(conn, user_id=u1.id, revoked_by=None)
    s3 = await repo.grant(conn, user_id=u3.id, role="lead", granted_by=None)

    all_staff = await repo.list_staff(conn)
    matching = [s for s in all_staff if s.user_id in (u1.id, u2.id, u3.id)]
    assert len(matching) == 3

    active = [s for s in matching if s.revoked_at is None]
    revoked = [s for s in matching if s.revoked_at is not None]

    assert [s.user_id for s in active] == [u3.id, u2.id]
    assert [s.user_id for s in revoked] == [u1.id]


@pytest.mark.asyncio
async def test_search_candidates_marks_active_role(conn):
    c1 = await _user(conn, "cand_test_one")
    c2 = await _user(conn, "cand_test_two")
    c3 = await _user(conn, "cand_test_inactive")

    await repo.grant(conn, user_id=c1.id, role="moderator", granted_by=None)
    await conn.execute("update users set is_active = false where id = $1", c3.id)

    candidates = await repo.search_candidates(conn, "cand_test")
    c_map = {c.user_id: c for c in candidates}

    assert c1.id in c_map
    assert c_map[c1.id].active_role == "moderator"

    assert c2.id in c_map
    assert c_map[c2.id].active_role is None

    assert c3.id not in c_map


@pytest.mark.asyncio
async def test_record_and_filter_audit(conn):
    a1 = await _user(conn, "actor1")
    a2 = await _user(conn, "actor2")

    id1 = await audit_repo.record(
        conn,
        actor_user_id=a1.id,
        actor_kind="staff",
        action="post.remove",
        target_type="post",
        target_id=10,
        before={"title": "Old post"},
        after={"title": "Old post", "removed": True},
        reason="spam",
    )
    id2 = await audit_repo.record(
        conn,
        actor_user_id=a1.id,
        actor_kind="staff",
        action="post.restore",
        target_type="post",
        target_id=10,
        before=None,
        after=None,
        reason=None,
    )
    id3 = await audit_repo.record(
        conn,
        actor_user_id=a2.id,
        actor_kind="staff",
        action="topic.create",
        target_type="topic",
        target_id=1,
        before=None,
        after={"name": "Alpha Topic"},
        reason=None,
    )

    entries = await audit_repo.list_entries(conn, actor_user_id=a1.id)
    assert len(entries) == 2
    row1 = next(e for e in entries if e.id == id1)
    assert row1.actor_username == a1.username
    assert row1.actor_kind == "staff"
    assert row1.action == "post.remove"
    assert row1.target_type == "post"
    assert row1.target_id == 10
    assert row1.before == {"title": "Old post"}
    assert row1.after == {"title": "Old post", "removed": True}
    assert row1.reason == "spam"

    assert await audit_repo.count_entries(conn, actor_user_id=a1.id) == 2
    assert await audit_repo.count_entries(conn, actor_user_id=a2.id) == 1
    assert await audit_repo.count_entries(conn, action="topic.create") == 1
    assert await audit_repo.count_entries(conn) >= 3
