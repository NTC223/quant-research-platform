from __future__ import annotations

import datetime as dt
import json
import pytest

from app.pool.daily import compute_daily_point
from app.pool.persistence import (
    is_pool_target_table_empty,
    pool_job_id,
    read_pool_target,
    write_pool_target,
    write_failure,
    write_success,
)
from app.services.resource_meter import Usage


async def _ensure_night(conn, trade_date: dt.date) -> None:
    session_d = trade_date - dt.timedelta(days=1)
    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state)
        VALUES ($1, $2, 'closed')
        ON CONFLICT (session_d) DO NOTHING
        """,
        session_d,
        trade_date,
    )


async def _ensure_test_entities(conn, alpha_id: int = 99101) -> int:
    await conn.execute(
        """
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES (99100, 'pool_test_user', 'pool_target@example.com', 'kc_target')
        ON CONFLICT (id) DO NOTHING
        """
    )
    await conn.execute(
        f"""
        INSERT INTO research.alpha (id, user_id, name, expression, settings)
        VALUES ($1, 99100, 'pool_target_alpha', 'rank(close) + {alpha_id}', '{{}}')
        ON CONFLICT (id) DO NOTHING
        """,
        alpha_id,
    )
    await conn.execute(
        """
        INSERT INTO pool.member (alpha_id, admitted_on)
        VALUES ($1, CURRENT_DATE)
        ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL, left_reason = NULL
        """,
        alpha_id,
    )
    return alpha_id


@pytest.mark.asyncio
async def test_pnl_uses_stored_targets(conn):
    vid = await _ensure_test_entities(conn, alpha_id=99101)
    d_prev = dt.date(2026, 1, 14)
    d_curr = dt.date(2026, 1, 15)

    await _ensure_night(conn, d_prev)
    await _ensure_night(conn, d_curr)

    holdings_prev = {"A": 0.4, "B": -0.4}
    holdings_curr = {"A": 0.5, "B": -0.5}

    await write_pool_target(conn, vid, d_prev, holdings_prev)
    await write_pool_target(conn, vid, d_curr, holdings_curr)

    typeof_prev = await conn.fetchval(
        "SELECT jsonb_typeof(holdings) FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        vid,
        d_prev,
    )
    typeof_curr = await conn.fetchval(
        "SELECT jsonb_typeof(holdings) FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        vid,
        d_curr,
    )
    assert typeof_prev == "object"
    assert typeof_curr == "object"

    read_prev = await read_pool_target(conn, vid, d_prev)
    read_curr = await read_pool_target(conn, vid, d_curr)
    assert read_prev == holdings_prev
    assert read_curr == holdings_curr

    returns_curr = {"A": 0.05, "B": -0.02}
    point = compute_daily_point(
        weights_today=read_curr,
        weights_yesterday=read_prev,
        returns_today=returns_curr,
    )
    assert point.daily_pnl == pytest.approx(0.028)


@pytest.mark.asyncio
async def test_single_zero_init_row(conn):
    vid = await _ensure_test_entities(conn, alpha_id=99102)
    d1 = dt.date(2026, 1, 15)
    d2 = dt.date(2026, 1, 16)
    d3 = dt.date(2026, 1, 17)

    await _ensure_night(conn, dt.date(2026, 1, 14))
    await _ensure_night(conn, d1)
    await _ensure_night(conn, d2)
    await _ensure_night(conn, d3)

    target_d1 = {"A": 0.6, "B": -0.6}
    await write_pool_target(conn, vid, d1, target_d1)

    target_prev = await read_pool_target(conn, vid, dt.date(2026, 1, 14))
    assert target_prev is None
    target_today = await read_pool_target(conn, vid, d1)
    assert target_today == target_d1

    point_d1 = compute_daily_point(target_today, target_prev, {"A": 0.02, "B": 0.01})
    assert point_d1.daily_pnl == 0.0

    target_d2 = {"A": 0.7, "B": -0.7}
    await write_success(
        conn, vid, d1, point_d1, 0.0, 0.0, Usage(5.0, 1.0, None), None,
        target_holdings=target_d2, target_date=d2, data_build_id="b1",
    )

    typeof_d2 = await conn.fetchval(
        "SELECT jsonb_typeof(holdings) FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        vid,
        d2,
    )
    assert typeof_d2 == "object"

    target_d2_read = await read_pool_target(conn, vid, d2)
    assert target_d2_read == target_d2
    target_d1_read = await read_pool_target(conn, vid, d1)
    assert target_d1_read == target_d1

    point_d2 = compute_daily_point(target_d2_read, target_d1_read, {"A": 0.03, "B": -0.01})
    assert point_d2.daily_pnl == pytest.approx(0.024)

    await write_success(
        conn, vid, d2, point_d2, 0.0, 0.024, Usage(5.0, 1.0, None), None,
        target_holdings={"A": 0.8, "B": -0.8}, target_date=d3, data_build_id="b2",
    )

    rows = await conn.fetch(
        "SELECT daily_pnl FROM pool.alpha_tracking WHERE alpha_id = $1 ORDER BY trade_date",
        vid,
    )
    assert len(rows) == 2
    assert float(rows[0]["daily_pnl"]) == 0.0
    assert float(rows[1]["daily_pnl"]) == pytest.approx(0.024)


@pytest.mark.asyncio
async def test_current_holdings_updates_without_tracking_row(conn):
    vid = await _ensure_test_entities(conn, alpha_id=99105)
    d = dt.date(2026, 1, 15)
    await _ensure_night(conn, d)
    await conn.execute("DELETE FROM pool.alpha_tracking WHERE alpha_id = $1", vid)
    await conn.execute("DELETE FROM pool.alpha_target WHERE alpha_id = $1", vid)

    cnt = await conn.fetchval("SELECT COUNT(*) FROM pool.alpha_tracking WHERE alpha_id = $1", vid)
    assert cnt == 0

    new_holdings = {"AAPL": 0.6, "MSFT": -0.4}
    await write_pool_target(conn, vid, d, new_holdings)

    from app.db.target import latest_holdings
    cur_h = await latest_holdings(conn, vid)
    assert cur_h == new_holdings

    typeof = await conn.fetchval(
        "SELECT jsonb_typeof(holdings) FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        vid,
        d,
    )
    assert typeof == "object"


@pytest.mark.asyncio
async def test_first_night_multiple_alphas_and_second_night(conn):
    vid1 = await _ensure_test_entities(conn, alpha_id=99106)
    vid2 = await _ensure_test_entities(conn, alpha_id=99107)

    d1 = dt.date(2026, 1, 15)
    d2 = dt.date(2026, 1, 16)
    d3 = dt.date(2026, 1, 17)

    await _ensure_night(conn, d1)
    await _ensure_night(conn, d2)
    await _ensure_night(conn, d3)

    await conn.execute("DELETE FROM pool.alpha_tracking WHERE alpha_id IN ($1, $2)", vid1, vid2)
    await conn.execute("DELETE FROM pool.alpha_target WHERE alpha_id IN ($1, $2)", vid1, vid2)

    is_first_night = await is_pool_target_table_empty(conn)
    if not is_first_night:
        await conn.execute("DELETE FROM pool.alpha_cusum")
        await conn.execute("DELETE FROM pool.alpha_tracking")
        await conn.execute("DELETE FROM pool.alpha_target")
        is_first_night = await is_pool_target_table_empty(conn)
    assert is_first_night is True

    weights_calc_d1_a1 = {"A": 0.5, "B": -0.5}
    target_d1_a1 = await read_pool_target(conn, vid1, d1)
    assert target_d1_a1 is None
    point_d1_a1 = compute_daily_point(weights_calc_d1_a1, None, {"A": 0.01, "B": 0.02})
    assert point_d1_a1.daily_pnl == 0.0

    target_d2_a1 = {"A": 0.55, "B": -0.45}
    await write_success(
        conn, vid1, d1, point_d1_a1, 0.0, 0.0, Usage(5.0, 1.0, None), None,
        target_holdings=target_d2_a1, target_date=d2, data_build_id="b1",
        fallback_target_holdings=weights_calc_d1_a1,
    )

    assert await is_pool_target_table_empty(conn) is False

    weights_calc_d1_a2 = {"C": 0.6, "D": -0.6}
    target_d1_a2 = await read_pool_target(conn, vid2, d1)
    assert target_d1_a2 is None
    assert is_first_night is True

    point_d1_a2 = compute_daily_point(weights_calc_d1_a2, None, {"C": 0.02, "D": -0.01})
    assert point_d1_a2.daily_pnl == 0.0

    target_d2_a2 = {"C": 0.65, "D": -0.35}
    await write_success(
        conn, vid2, d1, point_d1_a2, 0.0, 0.0, Usage(5.0, 1.0, None), None,
        target_holdings=target_d2_a2, target_date=d2, data_build_id="b1",
        fallback_target_holdings=weights_calc_d1_a2,
    )

    t1_rows = await conn.fetch("SELECT daily_pnl FROM pool.alpha_tracking WHERE alpha_id = $1 AND trade_date = $2", vid1, d1)
    t2_rows = await conn.fetch("SELECT daily_pnl FROM pool.alpha_tracking WHERE alpha_id = $1 AND trade_date = $2", vid2, d1)
    assert len(t1_rows) == 1 and float(t1_rows[0]["daily_pnl"]) == 0.0
    assert len(t2_rows) == 1 and float(t2_rows[0]["daily_pnl"]) == 0.0

    is_first_night_d2 = await is_pool_target_table_empty(conn)
    assert is_first_night_d2 is False

    t_d2_a1 = await read_pool_target(conn, vid1, d2)
    t_d1_a1 = await read_pool_target(conn, vid1, d1)
    assert t_d2_a1 == target_d2_a1
    assert t_d1_a1 == weights_calc_d1_a1

    point_d2_a1 = compute_daily_point(t_d2_a1, t_d1_a1, {"A": 0.04, "B": -0.02})
    assert point_d2_a1.daily_pnl == pytest.approx(0.03)

    target_d3_a1 = {"A": 0.5, "B": -0.5}
    await write_success(
        conn, vid1, d2, point_d2_a1, 0.0, 0.03, Usage(5.0, 1.0, None), None,
        target_holdings=target_d3_a1, target_date=d3, data_build_id="b2",
    )

    t_d2_a2 = await read_pool_target(conn, vid2, d2)
    t_d1_a2 = await read_pool_target(conn, vid2, d1)
    assert t_d2_a2 == target_d2_a2
    assert t_d1_a2 == weights_calc_d1_a2

    point_d2_a2 = compute_daily_point(t_d2_a2, t_d1_a2, {"C": -0.01, "D": 0.03})
    assert point_d2_a2.daily_pnl == pytest.approx(-0.024)

    target_d3_a2 = {"C": 0.7, "D": -0.3}
    await write_success(
        conn, vid2, d2, point_d2_a2, 0.0, -0.024, Usage(5.0, 1.0, None), None,
        target_holdings=target_d3_a2, target_date=d3, data_build_id="b2",
    )

    t1_all = await conn.fetch("SELECT daily_pnl FROM pool.alpha_tracking WHERE alpha_id = $1 ORDER BY trade_date", vid1)
    t2_all = await conn.fetch("SELECT daily_pnl FROM pool.alpha_tracking WHERE alpha_id = $1 ORDER BY trade_date", vid2)
    assert len(t1_all) == 2
    assert float(t1_all[0]["daily_pnl"]) == 0.0
    assert float(t1_all[1]["daily_pnl"]) == pytest.approx(0.03)
    assert len(t2_all) == 2
    assert float(t2_all[0]["daily_pnl"]) == 0.0
    assert float(t2_all[1]["daily_pnl"]) == pytest.approx(-0.024)


@pytest.mark.asyncio
async def test_pool_rerun_same_day_one_health_row(conn):
    vid = await _ensure_test_entities(conn, alpha_id=99111)
    d = dt.date(2026, 5, 4)
    await _ensure_night(conn, d)
    await write_failure(conn, vid, d, "boom", Usage(1.0, 2.0, None))
    await write_success(
        conn, vid, d, compute_daily_point({"A": 0.5}, None, {"A": 0.01}), 0.0, 0.0,
        Usage(3.0, 4.0, None), None, fallback_target_holdings={"A": 0.5},
    )
    rows = await conn.fetch(
        """
        SELECT h.outcome, h.ram_usage_mb, h.worker_id, h.cpu_seconds
          FROM research.alpha_health h
          JOIN research.alpha_runs r ON r.id = h.run_id
         WHERE r.alpha_id = $1 AND r.job_id = $2
        """,
        vid, pool_job_id(vid, d),
    )
    assert len(rows) == 1
    assert rows[0]["outcome"] == "success"
    assert rows[0]["ram_usage_mb"] is None
    assert rows[0]["worker_id"] is not None
    assert float(rows[0]["cpu_seconds"]) == 3.0


@pytest.mark.asyncio
async def test_health_failure_does_not_break_pool_result(conn, monkeypatch):
    import app.pool.persistence as persistence

    async def broken(c, run_id, usage, outcome, worker_id):
        await c.execute("SELECT * FROM bang_khong_ton_tai_health")

    monkeypatch.setattr(persistence, "upsert_health", broken)
    vid = await _ensure_test_entities(conn, alpha_id=99112)
    d = dt.date(2026, 5, 5)
    await _ensure_night(conn, d)
    await write_success(
        conn, vid, d, compute_daily_point({"A": 0.5}, None, {"A": 0.01}), 0.0, 0.0,
        Usage(1.0, 1.0, None), None, fallback_target_holdings={"A": 0.5},
    )
    status = await conn.fetchval(
        "SELECT status FROM research.alpha_runs WHERE alpha_id = $1 AND job_id = $2",
        vid, persistence.pool_job_id(vid, d),
    )
    assert status == "success"
    assert await conn.fetchval(
        "SELECT count(*) FROM pool.alpha_tracking WHERE alpha_id = $1 AND trade_date = $2", vid, d
    ) == 1
    assert await conn.fetchval("SELECT 1") == 1
