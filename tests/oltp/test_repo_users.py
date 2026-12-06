import pytest

from app.db import users as repo


@pytest.mark.asyncio
async def test_create_returns_row_with_server_generated_id(conn):
    row = await repo.create_user(
        conn, email="a@example.com", username="a"
    )
    assert row.id > 0
    assert row.created_at is not None


@pytest.mark.asyncio
async def test_lookup_by_username_and_email(conn):
    await repo.create_user(
        conn, email="b@example.com", username="b"
    )
    assert (await repo.get_user_by_username(conn, "b")).email == "b@example.com"
    assert (await repo.get_user_by_email(conn, "b@example.com")).username == "b"
    assert await repo.get_user_by_username(conn, "khong-co") is None


@pytest.mark.asyncio
async def test_partial_update_touches_only_given_fields(conn):
    row = await repo.create_user(
        conn, email="c@example.com", username="c"
    )
    updated = await repo.update_user(conn, row.id, {"email_verified": True})
    assert updated.email_verified is True
    assert updated.email == "c@example.com"
    assert updated.username == "c"


@pytest.mark.asyncio
async def test_update_with_empty_changes_is_a_noop(conn):
    row = await repo.create_user(
        conn, email="d@example.com", username="d"
    )
    assert (await repo.update_user(conn, row.id, {})).username == "d"


@pytest.mark.asyncio
async def test_update_rejects_column_outside_whitelist(conn):
    row = await repo.create_user(
        conn, email="e@example.com", username="e"
    )
    with pytest.raises(ValueError):
        await repo.update_user(conn, row.id, {"invalid_field": True, "id": 999})
