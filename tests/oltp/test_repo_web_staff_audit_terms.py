from datetime import datetime, timezone
import pytest

from app.db import users as users_repo
from app.db import web_staff as staff_repo
from app.db import web_staff_audit as audit_repo


async def _user(conn, name: str):
    return await users_repo.create_user(
        conn, email=f"{name}@example.com", username=name,
    )


async def _record_audit_at(
    conn,
    *,
    actor_user_id: int | None,
    actor_kind: str = "staff",
    action: str = "test.action",
    target_type: str = "post",
    target_id: int | None = 1,
    created_at: datetime,
) -> int:
    rec_id = await audit_repo.record(
        conn,
        actor_user_id=actor_user_id,
        actor_kind=actor_kind,
        action=action,
        target_type=target_type,
        target_id=target_id,
    )
    await conn.execute(
        "update web_staff_audit set created_at = $1 where id = $2",
        created_at,
        rec_id,
    )
    return rec_id


@pytest.mark.asyncio
async def test_role_at_time_across_terms(conn):
    u = await _user(conn, "u_audit_across_terms")

    await staff_repo.grant(conn, user_id=u.id, role="moderator", granted_by=None)
    t1_granted = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    t1_revoked = datetime(2026, 2, 1, 10, 0, tzinfo=timezone.utc)
    await conn.execute(
        "update web_staff set granted_at = $1, revoked_at = $2 where user_id = $3",
        t1_granted,
        t1_revoked,
        u.id,
    )

    await staff_repo.grant(conn, user_id=u.id, role="lead", granted_by=None)
    t2_granted = datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc)
    await conn.execute(
        "update web_staff set granted_at = $1 where user_id = $2 and revoked_at is null",
        t2_granted,
        u.id,
    )

    id1 = await _record_audit_at(
        conn,
        actor_user_id=u.id,
        action="post.remove",
        created_at=datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc),
    )
    id2 = await _record_audit_at(
        conn,
        actor_user_id=u.id,
        action="post.restore",
        created_at=datetime(2026, 3, 15, 10, 0, tzinfo=timezone.utc),
    )

    entries = await audit_repo.list_entries(conn, actor_user_id=u.id)
    entry_map = {e.id: e for e in entries}

    assert entry_map[id1].actor_role_at_time == "moderator"
    assert entry_map[id2].actor_role_at_time == "lead"


@pytest.mark.asyncio
async def test_role_at_time_gap_is_none(conn):
    u = await _user(conn, "u_audit_gap")

    await staff_repo.grant(conn, user_id=u.id, role="moderator", granted_by=None)
    await conn.execute(
        "update web_staff set granted_at = $1, revoked_at = $2 where user_id = $3",
        datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
        datetime(2026, 2, 1, 10, 0, tzinfo=timezone.utc),
        u.id,
    )

    await staff_repo.grant(conn, user_id=u.id, role="lead", granted_by=None)
    await conn.execute(
        "update web_staff set granted_at = $1 where user_id = $2 and revoked_at is null",
        datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc),
        u.id,
    )

    id_gap = await _record_audit_at(
        conn,
        actor_user_id=u.id,
        action="post.remove",
        created_at=datetime(2026, 2, 15, 10, 0, tzinfo=timezone.utc),
    )

    entries = await audit_repo.list_entries(conn, actor_user_id=u.id)
    entry_gap = next(e for e in entries if e.id == id_gap)
    assert entry_gap.actor_role_at_time is None


@pytest.mark.asyncio
async def test_role_at_time_boundary_half_open(conn):
    u = await _user(conn, "u_audit_boundary")

    t_granted = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    t_revoked = datetime(2026, 2, 1, 10, 0, tzinfo=timezone.utc)

    await staff_repo.grant(conn, user_id=u.id, role="moderator", granted_by=None)
    await conn.execute(
        "update web_staff set granted_at = $1, revoked_at = $2 where user_id = $3",
        t_granted,
        t_revoked,
        u.id,
    )

    id_at_granted = await _record_audit_at(
        conn,
        actor_user_id=u.id,
        action="post.remove",
        created_at=t_granted,
    )
    id_at_revoked = await _record_audit_at(
        conn,
        actor_user_id=u.id,
        action="post.restore",
        created_at=t_revoked,
    )

    entries = await audit_repo.list_entries(conn, actor_user_id=u.id)
    entry_map = {e.id: e for e in entries}

    assert entry_map[id_at_granted].actor_role_at_time == "moderator"
    assert entry_map[id_at_revoked].actor_role_at_time is None


@pytest.mark.asyncio
async def test_cli_rows_excluded_from_status_filters(conn):
    id_cli = await _record_audit_at(
        conn,
        actor_user_id=None,
        actor_kind="cli",
        action="system.cleanup",
        created_at=datetime(2026, 5, 1, 10, 0, tzinfo=timezone.utc),
    )

    all_entries = await audit_repo.list_entries(conn, action="system.cleanup")
    assert any(e.id == id_cli for e in all_entries)
    cli_entry = next(e for e in all_entries if e.id == id_cli)
    assert cli_entry.actor_role_at_time is None

    current_entries = await audit_repo.list_entries(conn, actor_status="current", action="system.cleanup")
    assert not any(e.id == id_cli for e in current_entries)
    assert await audit_repo.count_entries(conn, actor_status="current", action="system.cleanup") == 0

    former_entries = await audit_repo.list_entries(conn, actor_status="former", action="system.cleanup")
    assert not any(e.id == id_cli for e in former_entries)
    assert await audit_repo.count_entries(conn, actor_status="former", action="system.cleanup") == 0


@pytest.mark.asyncio
async def test_filter_current_vs_former(conn):
    u_curr = await _user(conn, "u_status_curr")
    u_form = await _user(conn, "u_status_form")

    await staff_repo.grant(conn, user_id=u_curr.id, role="moderator", granted_by=None)

    await staff_repo.grant(conn, user_id=u_form.id, role="moderator", granted_by=None)
    await staff_repo.revoke(conn, user_id=u_form.id, revoked_by=None)

    action_tag = "test.status_filter"
    id_curr = await _record_audit_at(
        conn,
        actor_user_id=u_curr.id,
        action=action_tag,
        created_at=datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc),
    )
    id_form = await _record_audit_at(
        conn,
        actor_user_id=u_form.id,
        action=action_tag,
        created_at=datetime(2026, 6, 2, 10, 0, tzinfo=timezone.utc),
    )

    entries_curr = await audit_repo.list_entries(conn, actor_status="current", action=action_tag)
    assert [e.id for e in entries_curr] == [id_curr]
    assert await audit_repo.count_entries(conn, actor_status="current", action=action_tag) == 1

    entries_form = await audit_repo.list_entries(conn, actor_status="former", action=action_tag)
    assert [e.id for e in entries_form] == [id_form]
    assert await audit_repo.count_entries(conn, actor_status="former", action=action_tag) == 1


@pytest.mark.asyncio
async def test_filter_actor_role(conn):
    u = await _user(conn, "u_filter_actor_role")

    await staff_repo.grant(conn, user_id=u.id, role="moderator", granted_by=None)
    await conn.execute(
        "update web_staff set granted_at = $1, revoked_at = $2 where user_id = $3",
        datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
        datetime(2026, 2, 1, 10, 0, tzinfo=timezone.utc),
        u.id,
    )

    await staff_repo.grant(conn, user_id=u.id, role="lead", granted_by=None)
    await conn.execute(
        "update web_staff set granted_at = $1 where user_id = $2 and revoked_at is null",
        datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc),
        u.id,
    )

    id_mod = await _record_audit_at(
        conn,
        actor_user_id=u.id,
        action="role_filter.action1",
        created_at=datetime(2026, 1, 10, 10, 0, tzinfo=timezone.utc),
    )
    id_lead = await _record_audit_at(
        conn,
        actor_user_id=u.id,
        action="role_filter.action2",
        created_at=datetime(2026, 3, 10, 10, 0, tzinfo=timezone.utc),
    )

    mod_entries = await audit_repo.list_entries(conn, actor_user_id=u.id, actor_role="moderator")
    assert [e.id for e in mod_entries] == [id_mod]
    assert await audit_repo.count_entries(conn, actor_user_id=u.id, actor_role="moderator") == 1

    lead_entries = await audit_repo.list_entries(conn, actor_user_id=u.id, actor_role="lead")
    assert [e.id for e in lead_entries] == [id_lead]
    assert await audit_repo.count_entries(conn, actor_user_id=u.id, actor_role="lead") == 1
