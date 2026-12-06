import datetime as dt
import uuid
import pytest

from app.db import member as member_repo
from app.db import target as target_repo


@pytest.fixture
def db_conn(conn):
    return conn


async def _make_test_alpha(conn, name: str = "alpha_test") -> int:
    u_id = await conn.fetchval(
        "INSERT INTO auth.users (email, username, keycloak_id) "
        "VALUES ($1, $2, $3) RETURNING id",
        f"{name}_{uuid.uuid4().hex[:6]}@example.com",
        f"user_{uuid.uuid4().hex[:6]}",
        str(uuid.uuid4()),
    )
    return await conn.fetchval(
        "INSERT INTO research.alpha (user_id, name, expression, settings) "
        "VALUES ($1, $2, 'close', '{\"universe\": \"TOP3000\"}'::jsonb) RETURNING id",
        u_id,
        name,
    )


@pytest.mark.asyncio
async def test_pool_columns_exist(db_conn):
    pool_member_cols = await db_conn.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_schema='pool' AND table_name='member'"
    )
    present_member = {r["column_name"] for r in pool_member_cols}
    expected_member = {"alpha_id", "left_on", "left_reason", "admitted_on", "frozen_at"}
    assert expected_member.issubset(present_member), f"pool.member thiếu: {expected_member - present_member}"

    sub_cols = await db_conn.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_schema='research' AND table_name='alpha_submission'"
    )
    present_sub = {r["column_name"] for r in sub_cols}
    assert "last_error" in present_sub

    target_cols = await db_conn.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_schema='pool' AND table_name='alpha_target'"
    )
    present_target = {r["column_name"] for r in target_cols}
    assert "weight" in present_target


@pytest.mark.asyncio
async def test_alpha_legacy_state_table_must_not_exist(db_conn):
    count = await db_conn.fetchval(
        "SELECT count(*) FROM information_schema.tables WHERE table_name='alpha_legacy_state'"
    )
    assert count == 0, "alpha_legacy_state phải bị xoá"


@pytest.mark.asyncio
async def test_cpu_usage_pct_widened(db_conn):
    row = await db_conn.fetchrow(
        "SELECT numeric_precision, numeric_scale FROM information_schema.columns "
        "WHERE table_schema='research' AND table_name='alpha_health' AND column_name='cpu_usage_pct'"
    )
    assert (row["numeric_precision"], row["numeric_scale"]) == (7, 2)


@pytest.mark.asyncio
async def test_live_is_member_without_left_on(db_conn):
    aid = await _make_test_alpha(db_conn, "a_live_mem")
    await db_conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on, frozen_at) VALUES ($1, CURRENT_DATE, now())",
        aid,
    )
    live_ids = await member_repo.live_alpha_ids(db_conn)
    assert aid in live_ids

    left = await member_repo.leave(
        db_conn, aid, on=dt.date.today(), reason={"stage": "pool", "rule": "test_rule"}
    )
    assert left is True
    live_ids_after = await member_repo.live_alpha_ids(db_conn)
    assert aid not in live_ids_after


@pytest.mark.asyncio
async def test_leave_sets_left_on_once(db_conn):
    aid = await _make_test_alpha(db_conn, "a_leave_once")
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 10)
    await db_conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on, frozen_at) VALUES ($1, '2026-01-01', now())",
        aid,
    )

    res1 = await member_repo.leave(db_conn, aid, on=d1, reason={"stage": "pool", "rule": "stop_1"})
    assert res1 is True

    row = await db_conn.fetchrow("SELECT left_on, left_reason FROM pool.member WHERE alpha_id = $1", aid)
    assert row["left_on"] == d1
    assert row["left_reason"] == {"stage": "pool", "rule": "stop_1"}

    res2 = await member_repo.leave(db_conn, aid, on=d2, reason={"stage": "pool", "rule": "stop_2"})
    assert res2 is False

    row_after = await db_conn.fetchrow("SELECT left_on, left_reason FROM pool.member WHERE alpha_id = $1", aid)
    assert row_after["left_on"] == d1
    assert row_after["left_reason"] == {"stage": "pool", "rule": "stop_1"}


@pytest.mark.asyncio
async def test_live_asof(db_conn):
    aid = await _make_test_alpha(db_conn, "a_asof")
    d_admit = dt.date(2026, 1, 3)
    d_leave = dt.date(2026, 1, 5)
    await db_conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on, frozen_at, left_on, left_reason) "
        "VALUES ($1, $2, now(), $3, '{\"stage\": \"pool\"}'::jsonb)",
        aid,
        d_admit,
        d_leave,
    )

    ids_d2 = await member_repo.live_alpha_ids(db_conn, on=dt.date(2026, 1, 2))
    assert aid not in ids_d2, "Ngày 02 chưa vào pool"

    ids_d3 = await member_repo.live_alpha_ids(db_conn, on=dt.date(2026, 1, 3))
    assert aid in ids_d3, "Ngày 03 đã vào pool"

    ids_d4 = await member_repo.live_alpha_ids(db_conn, on=dt.date(2026, 1, 4))
    assert aid in ids_d4, "Ngày 04 vẫn đang trong pool"

    ids_d5 = await member_repo.live_alpha_ids(db_conn, on=dt.date(2026, 1, 5))
    assert aid not in ids_d5, "Ngày 05 đã rút khỏi pool"


@pytest.mark.asyncio
async def test_leave_default_on_et(db_conn):
    aid = await _make_test_alpha(db_conn, "a_leave_no_on")
    await db_conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on, frozen_at) VALUES ($1, (now() AT TIME ZONE 'America/New_York')::date, now())",
        aid,
    )
    left = await member_repo.leave(db_conn, aid, reason={"stage": "pool", "rule": "default_on"})
    assert left is True

    row = await db_conn.fetchrow("SELECT left_on, left_reason FROM pool.member WHERE alpha_id = $1", aid)
    ny_today = await db_conn.fetchval("SELECT (now() AT TIME ZONE 'America/New_York')::date")
    assert row["left_on"] == ny_today
    assert row["left_reason"] == {"stage": "pool", "rule": "default_on"}


@pytest.mark.asyncio
async def test_target_repo_latest_holdings(db_conn):
    aid = await _make_test_alpha(db_conn, "a_target_test")
    await db_conn.execute("INSERT INTO pool.member (alpha_id, admitted_on) VALUES ($1, CURRENT_DATE) ON CONFLICT DO NOTHING", aid)
    h0 = await target_repo.latest_holdings(db_conn, aid)
    assert h0 == {}

    await db_conn.execute("INSERT INTO pool.night (session_d, trade_date, state) VALUES ('2025-12-31', '2026-01-01', 'closed') ON CONFLICT DO NOTHING")
    await db_conn.execute("INSERT INTO pool.night (session_d, trade_date, state) VALUES ('2026-01-01', '2026-01-02', 'closed') ON CONFLICT DO NOTHING")
    await db_conn.execute(
        "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at) "
        "VALUES ($1, '2026-01-01', '{\"AAPL\": 0.4, \"MSFT\": 0.6}'::jsonb, now())",
        aid,
    )
    await db_conn.execute(
        "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at) "
        "VALUES ($1, '2026-01-02', '{\"AAPL\": 0.7, \"NVDA\": 0.3}'::jsonb, now())",
        aid,
    )

    h = await target_repo.latest_holdings(db_conn, aid)
    assert h == {"AAPL": 0.7, "NVDA": 0.3}
