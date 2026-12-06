import pytest

from app.cli import web_staff as cli
from app.db import users as users_repo
from app.db import web_staff as staff_repo
from app.db import web_staff_audit as audit_repo


async def _user(conn, name: str):
    return await users_repo.create_user(
        conn, email=f"{name}@example.com", username=name,
    )


@pytest.mark.asyncio
async def test_cli_grant_lead_and_revoke_lead(conn):
    u = await _user(conn, "u_cli_lead")

    rc = await cli.run(conn, ["grant-lead", u.username])
    assert rc == 0
    assert await staff_repo.get_active_role(conn, u.id) == "lead"

    entries = await audit_repo.list_entries(conn, action="staff.grant")
    cli_entries = [e for e in entries if e.target_type == "user" and e.target_id == u.id]
    assert len(cli_entries) == 1
    assert cli_entries[0].actor_kind == "cli"
    assert cli_entries[0].actor_user_id is None
    assert cli_entries[0].after == {"role": "lead"}

    rc = await cli.run(conn, ["revoke-lead", u.username])
    assert rc == 0
    assert await staff_repo.get_active_role(conn, u.id) is None

    entries_revoke = await audit_repo.list_entries(conn, action="staff.revoke")
    cli_revoke_entries = [e for e in entries_revoke if e.target_type == "user" and e.target_id == u.id]
    assert len(cli_revoke_entries) == 1
    assert cli_revoke_entries[0].actor_kind == "cli"
    assert cli_revoke_entries[0].actor_user_id is None


@pytest.mark.asyncio
async def test_cli_grant_lead_nonexistent_user(conn):
    rc = await cli.run(conn, ["grant-lead", "khong_ton_tai_999999"])
    assert rc == 1


@pytest.mark.asyncio
async def test_cli_revoke_lead_not_staff(conn):
    u = await _user(conn, "u_cli_nostaff")
    rc = await cli.run(conn, ["revoke-lead", u.username])
    assert rc == 1


@pytest.mark.asyncio
async def test_cli_revoke_lead_when_moderator(conn, capsys):
    u = await _user(conn, "u_cli_mod")
    await staff_repo.grant(conn, user_id=u.id, role="moderator", granted_by=None)

    rc = await cli.run(conn, ["revoke-lead", u.username])
    assert rc != 0
    captured = capsys.readouterr()
    assert "not a lead" in captured.err

    assert await staff_repo.get_active_role(conn, u.id) == "moderator"

    entries_revoke = await audit_repo.list_entries(conn, action="staff.revoke")
    cli_revoke_entries = [e for e in entries_revoke if e.target_type == "user" and e.target_id == u.id]
    assert len(cli_revoke_entries) == 0


@pytest.mark.asyncio
async def test_cli_list(conn, capsys):
    u = await _user(conn, "u_cli_listed")
    await cli.run(conn, ["grant-lead", u.username])

    rc = await cli.run(conn, ["list"])
    assert rc == 0
    captured = capsys.readouterr()
    assert u.username in captured.out


@pytest.mark.asyncio
async def test_cli_invalid_command(conn):
    assert await cli.run(conn, []) != 0
    assert await cli.run(conn, ["unknown-cmd"]) != 0
    assert await cli.run(conn, ["grant-lead"]) != 0


@pytest.mark.asyncio
async def test_cli_grant_lead_to_active_moderator(conn):
    u = await _user(conn, "u_cli_mod_to_lead")
    await staff_repo.grant(conn, user_id=u.id, role="moderator", granted_by=None)

    rc = await cli.run(conn, ["grant-lead", u.username])
    assert rc == 0
    assert await staff_repo.get_active_role(conn, u.id) == "lead"

    terms = (await staff_repo.list_terms(conn, [u.id]))[u.id]
    assert len(terms) == 2
    assert terms[0].role == "lead"
    assert terms[0].revoked_at is None
    assert terms[1].role == "moderator"
    assert terms[1].revoked_at is not None

    entries = await audit_repo.list_entries(conn, action="staff.grant")
    cli_entries = [e for e in entries if e.target_type == "user" and e.target_id == u.id]
    assert len(cli_entries) == 1
    assert cli_entries[0].actor_kind == "cli"
    assert cli_entries[0].before == {"role": "moderator"}
    assert cli_entries[0].after == {"role": "lead"}


@pytest.mark.asyncio
async def test_cli_grant_lead_when_already_active_lead(conn, capsys):
    u = await _user(conn, "u_cli_already_lead")
    rc1 = await cli.run(conn, ["grant-lead", u.username])
    assert rc1 == 0

    rc2 = await cli.run(conn, ["grant-lead", u.username])
    assert rc2 == 1
    captured = capsys.readouterr()
    assert f"Error: user '{u.username}' is already an active lead" in captured.err
    assert await staff_repo.get_active_role(conn, u.id) == "lead"
