import pytest

from app.db import alpha as repo
from app.db import users as users_repo


async def _user(conn, name="owner"):
    return await users_repo.create_user(
        conn, email=f"{name}@example.com", username=name,
    )


def _dummy_compile(alpha_id: int) -> dict:
    return {"is_valid": True, "diagnostics": [], "alpha_id": alpha_id, "artifact": {}}


@pytest.mark.asyncio
async def test_same_user_same_formula_returns_existing(conn):
    u = await _user(conn, "u_dedup_1")
    row1, created1 = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_1",
        tags=["t1"],
        expression="rank(close)",
        settings={},
        compile=_dummy_compile,
    )
    assert created1 is True

    row2, created2 = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_1_renamed",
        tags=["t2"],
        expression="rank(close)",
        settings={"decay": 0},
        compile=_dummy_compile,
    )
    assert created2 is False
    assert row2.id == row1.id
    assert row2.name == "alpha_1"
    assert row2.tags == ["t1"]


@pytest.mark.asyncio
async def test_whitespace_insensitive(conn):
    u = await _user(conn, "u_ws_1")
    row1, created1 = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_ws1",
        tags=[],
        expression="rank(close)",
        settings={},
        compile=_dummy_compile,
    )
    assert created1 is True

    row2, created2 = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_ws2",
        tags=[],
        expression="rank(close)\n",
        settings={},
        compile=_dummy_compile,
    )
    assert created2 is False
    assert row2.id == row1.id

    row3, created3 = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_ws3",
        tags=[],
        expression="rank( close )",
        settings={},
        compile=_dummy_compile,
    )
    assert created3 is True
    assert row3.id != row1.id


@pytest.mark.asyncio
async def test_whitespace_same_alpha(conn):
    u = await _user(conn, "u_ws_2")
    row1, created1 = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_ws4",
        tags=[],
        expression="rank(close) + 1",
        settings={},
        compile=_dummy_compile,
    )
    assert created1 is True

    row2, created2 = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_ws5",
        tags=[],
        expression="  rank(close)   +  1 ",
        settings={},
        compile=_dummy_compile,
    )
    assert created2 is False
    assert row2.id == row1.id

    row3, created3 = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_ws6",
        tags=[],
        expression="rank(close)+1",
        settings={},
        compile=_dummy_compile,
    )
    assert created3 is True
    assert row3.id != row1.id


@pytest.mark.asyncio
async def test_settings_key_order_same_alpha(conn):
    u = await _user(conn, "u_key_order")
    row1, created1 = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_ko1",
        tags=[],
        expression="rank(volume)",
        settings={"delay": 1, "decay": 2},
        compile=_dummy_compile,
    )
    assert created1 is True

    row2, created2 = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_ko2",
        tags=[],
        expression="rank(volume)",
        settings={"decay": 2, "delay": 1},
        compile=_dummy_compile,
    )
    assert created2 is False
    assert row2.id == row1.id


@pytest.mark.asyncio
async def test_tags_roundtrip(conn):
    u = await _user(conn, "u_tags")
    row, created = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_tags",
        tags=["b", "a", "a"],
        expression="rank(open)",
        settings={},
        compile=_dummy_compile,
    )
    assert created is True
    assert row.tags == ["a", "b"]

    fetched = await repo.get_alpha(conn, row.id)
    assert fetched is not None
    assert fetched.tags == ["a", "b"]

    updated = await repo.update_alpha(conn, row.id, tags=[])
    assert updated is not None
    assert updated.tags == []

    tag_count = await conn.fetchval(
        "SELECT count(*) FROM research.alpha_tag WHERE alpha_id = $1", row.id
    )
    assert tag_count == 0


@pytest.mark.asyncio
async def test_different_users_get_different_alphas(conn):
    u1 = await _user(conn, "u_diff_1")
    u2 = await _user(conn, "u_diff_2")

    row1, created1 = await repo.create_or_get_alpha(
        conn,
        user_id=u1.id,
        name="alpha_shared",
        tags=[],
        expression="rank(returns)",
        settings={},
        compile=_dummy_compile,
    )
    assert created1 is True

    row2, created2 = await repo.create_or_get_alpha(
        conn,
        user_id=u2.id,
        name="alpha_shared",
        tags=[],
        expression="rank(returns)",
        settings={},
        compile=_dummy_compile,
    )
    assert created2 is True
    assert row1.id != row2.id


@pytest.mark.asyncio
async def test_different_settings_new_alpha(conn):
    u = await _user(conn, "u_diff_settings")
    row1, created1 = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_s1",
        tags=[],
        expression="rank(high)",
        settings={"decay": 0},
        compile=_dummy_compile,
    )
    assert created1 is True

    row2, created2 = await repo.create_or_get_alpha(
        conn,
        user_id=u.id,
        name="alpha_s2",
        tags=[],
        expression="rank(high)",
        settings={"decay": 5},
        compile=_dummy_compile,
    )
    assert created2 is True
    assert row1.id != row2.id


@pytest.mark.asyncio
async def test_submitted_filter_uses_submitted_at(conn):
    u = await _user(conn, "u_sub_filter")

    row_live, _ = await repo.create_or_get_alpha(
        conn, user_id=u.id, name="legacy_live", expression="close", settings={},
        compile=_dummy_compile,
    )

    row_sub, _ = await repo.create_or_get_alpha(
        conn, user_id=u.id, name="submitted_rejected", expression="open", settings={},
        compile=_dummy_compile,
    )
    run_id = await conn.fetchval(
        "INSERT INTO research.alpha_runs (alpha_id, trigger_type, status) "
        "VALUES ($1, 'manual', 'success') RETURNING id",
        row_sub.id,
    )
    await conn.execute(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, verdict, reason, decided_at, updated_at
        ) VALUES ($1, now(), gen_random_uuid(), $2, 'is', 'rejected', '{"decision": "rejected"}'::jsonb, now(), now())
        """,
        row_sub.id, run_id,
    )

    row_unsub, _ = await repo.create_or_get_alpha(
        conn, user_id=u.id, name="unsubmitted_simulated", expression="high", settings={},
        compile=_dummy_compile,
    )
    await conn.execute(
        "INSERT INTO research.alpha_runs (alpha_id, trigger_type, status) VALUES ($1, 'manual', 'success')",
        row_unsub.id,
    )

    sub_alphas = await repo.list_alphas(conn, user_id=u.id, submitted=True)
    sub_names = {a.name for a in sub_alphas}
    assert "submitted_rejected" in sub_names
    assert "legacy_live" not in sub_names
    assert "unsubmitted_simulated" not in sub_names
    assert await repo.count_alphas(conn, user_id=u.id, submitted=True) == 1

    unsub_alphas = await repo.list_alphas(conn, user_id=u.id, submitted=False)
    unsub_names = {a.name for a in unsub_alphas}
    assert "legacy_live" in unsub_names
    assert "unsubmitted_simulated" in unsub_names
    assert "submitted_rejected" not in unsub_names
    assert await repo.count_alphas(conn, user_id=u.id, submitted=False) == 2

    await conn.execute("UPDATE research.alpha SET updated_at = '2025-01-01' WHERE id = $1", row_live.id)
    await conn.execute("UPDATE research.alpha SET updated_at = '2025-01-02' WHERE id = $1", row_sub.id)
    await conn.execute("UPDATE research.alpha SET updated_at = '2025-01-03' WHERE id = $1", row_unsub.id)
    alphas_by_updated_desc = await repo.list_alphas(conn, user_id=u.id, sort="updated_at", order="desc")
    assert [a.id for a in alphas_by_updated_desc] == [row_unsub.id, row_sub.id, row_live.id]
    alphas_by_updated_asc = await repo.list_alphas(conn, user_id=u.id, sort="updated_at", order="asc")
    assert [a.id for a in alphas_by_updated_asc] == [row_live.id, row_sub.id, row_unsub.id]
