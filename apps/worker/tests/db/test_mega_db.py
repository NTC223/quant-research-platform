from __future__ import annotations

import datetime as dt
import json

import asyncpg
import polars as pl
import pytest

from app.pool.mega_db import (
    read_held_target,
    read_last_cusum,
    read_mega_returns,
    read_stop_params,
    read_target,
    read_weight_asof,
    write_cusum,
    write_mega_day,
    write_mega_tracking,
    write_stop,
    write_stop_params,
    night_decision_time,
    night_build_id,
    write_mega_inputs,
    read_mega_inputs,
)
from app.pool.stops import StopParams


async def _ensure_test_entities(
    conn, alpha_id: int = 98001, status: str = "live"
) -> int:
    await conn.execute(
        """
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES (98000, 'mega_test_user', 'mega@example.com', 'kc_mega')
        ON CONFLICT (id) DO NOTHING
        """
    )
    await conn.execute(
        """
        INSERT INTO research.alpha (id, user_id, name, expression, settings)
        VALUES ($1, 98000, $2, $3, '{}')
        ON CONFLICT (id) DO NOTHING
        """,
        alpha_id,
        f"mega_alpha_test_{alpha_id}",
        f"rank(close) + {alpha_id}",
    )
    if status in ("live", "decommissioned"):
        left_on = None if status == "live" else dt.date.today()
        left_reason = None if status == "live" else json.dumps({"stage": "pool", "rule": "seed"})
        await conn.execute(
            """
            INSERT INTO pool.member (alpha_id, admitted_on, left_on, left_reason)
            VALUES ($1, CURRENT_DATE, $2, $3::jsonb)
            ON CONFLICT (alpha_id) DO UPDATE SET
                left_on = EXCLUDED.left_on,
                left_reason = EXCLUDED.left_reason
            """,
            alpha_id,
            left_on,
            left_reason,
        )
    return alpha_id


async def _seed_tracking_for_cusum(conn, vid: int, d: dt.date) -> None:
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        d,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings) VALUES ($1, $2, '{}'::jsonb) ON CONFLICT DO NOTHING",
        vid, d,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl) VALUES ($1, $2, 0.0) ON CONFLICT DO NOTHING",
        vid, d,
    )


@pytest.mark.asyncio
async def test_write_and_read_mega_day(conn):
    run_date = dt.date(2026, 10, 20)
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        run_date,
    )
    run_row = {
        "method": "kakushadze",
        "filled_zero_days": 1,
    }
    target = {"AAPL": 1500000.0, "MSFT": 2500000.0}

    await write_mega_day(conn, run_date, run_row, target)

    t = await read_target(conn, run_date)
    assert t == pytest.approx(target)

    prev = await read_held_target(conn, dt.date(2026, 10, 21))
    assert prev is not None
    d_prev, tgt = prev
    assert d_prev == run_date
    assert tgt == pytest.approx(target)

    assert await read_held_target(conn, dt.date(2026, 10, 19)) == (None, {})


@pytest.mark.asyncio
async def test_read_held_target_multiple_days(conn):
    d1 = dt.date(2026, 10, 15)
    d2 = dt.date(2026, 10, 18)
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        d1,
    )
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        d2,
    )
    row_base = {
        "method": "equal",
        "filled_zero_days": 0,
    }
    await write_mega_day(conn, d1, row_base, {"AAPL": 100.0})
    await write_mega_day(conn, d2, row_base, {"MSFT": 200.0})

    prev = await read_held_target(conn, dt.date(2026, 10, 19))
    assert prev is not None
    assert prev[0] == d2
    assert prev[1] == pytest.approx({"AAPL": 0.0, "MSFT": 200.0})

    prev_mid = await read_held_target(conn, dt.date(2026, 10, 17))
    assert prev_mid is not None
    assert prev_mid[0] == d1
    assert prev_mid[1] == pytest.approx({"AAPL": 100.0})


@pytest.mark.asyncio
async def test_write_mega_tracking_and_read_mega_returns(conn):
    d1 = dt.date(2026, 10, 15)
    d2 = dt.date(2026, 10, 16)
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        d1,
    )
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        d2,
    )
    row1 = {
        "daily_pnl": 50000.0,
    }
    row2 = {
        "daily_pnl": -25000.0,
    }
    await write_mega_tracking(conn, d1, row1)
    await write_mega_tracking(conn, d2, row2)

    df = await read_mega_returns(conn, d1, d2)
    assert isinstance(df, pl.DataFrame)
    assert df.schema == {"date": pl.Date, "r": pl.Float64}
    assert df["date"].to_list() == [d1, d2]
    assert df["r"].to_list() == pytest.approx([0.005, -0.0025])

    empty_df = await read_mega_returns(conn, dt.date(2025, 1, 1), dt.date(2025, 1, 2))
    assert isinstance(empty_df, pl.DataFrame)
    assert empty_df.schema == {"date": pl.Date, "r": pl.Float64}
    assert len(empty_df) == 0


@pytest.mark.asyncio
async def test_stop_params_round_trip(conn):
    vid = await _ensure_test_entities(conn, alpha_id=98001)
    p = StopParams(
        mu=0.0012,
        sigma=0.015,
        tuw_alpha=12.5,
        beta=0.75,
        mu0=0.0009,
        sigma0=0.012,
        delta=0.075,
        h=4.2,
        use_residual=True,
    )
    admitted = dt.date(2026, 9, 1)
    await write_stop_params(conn, vid, p, admitted)

    loaded = await read_stop_params(conn, [vid, 999999])
    assert vid in loaded
    assert 999999 not in loaded
    lp = loaded[vid]
    assert lp.mu == pytest.approx(p.mu)
    assert lp.sigma == pytest.approx(p.sigma)
    assert lp.tuw_alpha == pytest.approx(p.tuw_alpha)
    assert lp.beta == pytest.approx(p.beta)
    assert lp.mu0 == pytest.approx(p.mu0)
    assert lp.sigma0 == pytest.approx(p.sigma0)
    assert lp.delta == pytest.approx(p.delta)
    assert lp.h == pytest.approx(p.h)
    assert lp.use_residual is True


@pytest.mark.asyncio
async def test_cusum_round_trip(conn):
    vid = await _ensure_test_entities(conn, alpha_id=98002)
    d1 = dt.date(2026, 10, 10)
    d2 = dt.date(2026, 10, 12)
    d3 = dt.date(2026, 10, 15)
    await _seed_tracking_for_cusum(conn, vid, d1)
    await _seed_tracking_for_cusum(conn, vid, d2)
    await _seed_tracking_for_cusum(conn, vid, d3)

    await write_cusum(conn, vid, d1, 1.1)
    await write_cusum(conn, vid, d2, 2.3)
    await write_cusum(conn, vid, d3, 3.5)

    res = await read_last_cusum(conn, [vid], before=dt.date(2026, 10, 16))
    assert res == pytest.approx({vid: 3.5})

    res_mid = await read_last_cusum(conn, [vid], before=dt.date(2026, 10, 15))
    assert res_mid == pytest.approx({vid: 2.3})

    res_early = await read_last_cusum(conn, [vid], before=dt.date(2026, 10, 10))
    assert res_early == {}


@pytest.mark.asyncio
async def test_write_stop(conn):
    vid = await _ensure_test_entities(conn, alpha_id=98003, status="live")

    await write_stop(conn, vid, "itu_w", {"itu_w": 14.5, "threshold": 12.0})

    row = await conn.fetchrow(
        "SELECT ast.state AS status, m.left_on, m.left_reason FROM pool.member m JOIN research.alpha_state ast ON ast.alpha_id = m.alpha_id WHERE m.alpha_id = $1",
        vid,
    )
    assert row["status"] == "decommissioned"
    first_left_on = row["left_on"]
    assert first_left_on is not None
    reason = json.loads(row["left_reason"]) if isinstance(row["left_reason"], str) else row["left_reason"]
    assert reason["stage"] == "pool"
    assert reason["rule"] == "itu_w"
    assert reason["itu_w"] == pytest.approx(14.5)

    typeof_retire = await conn.fetchval(
        "SELECT jsonb_typeof(left_reason) FROM pool.member WHERE alpha_id = $1", vid
    )
    assert typeof_retire == "object"

    await write_stop(conn, vid, "cusum", {"s": 9.9})
    row2 = await conn.fetchrow(
        "SELECT ast.state AS status, m.left_on, m.left_reason FROM pool.member m JOIN research.alpha_state ast ON ast.alpha_id = m.alpha_id WHERE m.alpha_id = $1",
        vid,
    )
    assert row2["status"] == "decommissioned"
    assert row2["left_on"] == first_left_on
    reason2 = json.loads(row2["left_reason"]) if isinstance(row2["left_reason"], str) else row2["left_reason"]
    assert reason2["rule"] == "itu_w"


@pytest.mark.asyncio
async def test_leave_reason_keeps_pool_stage(conn):
    vid = await _ensure_test_entities(conn, alpha_id=98009, status="live")
    detail = {"failed_stage": "is", "check": "is_gate", "value": 0.1, "threshold": 0.5}
    await write_stop(conn, vid, "is_gate_recheck", detail)

    row = await conn.fetchrow(
        "SELECT left_reason->>'stage' AS stage, left_reason->>'failed_stage' AS failed_stage, left_reason->>'rule' AS rule FROM pool.member WHERE alpha_id = $1",
        vid,
    )
    assert row["stage"] == "pool"
    assert row["failed_stage"] == "is"
    assert row["rule"] == "is_gate_recheck"


@pytest.mark.asyncio
async def test_read_weight_asof(conn):
    vid = await _ensure_test_entities(conn, alpha_id=98004)
    d1 = dt.date(2026, 10, 10)
    d2 = dt.date(2026, 10, 12)
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        d1,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, weight) VALUES ($1, $2, '{}'::jsonb, 0.04)",
        vid, d1,
    )
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        d2,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, weight) VALUES ($1, $2, '{}'::jsonb, 0.06)",
        vid, d2,
    )

    w_early = await read_weight_asof(conn, vid, dt.date(2026, 10, 9))
    assert w_early is None

    w_mid = await read_weight_asof(conn, vid, dt.date(2026, 10, 11))
    assert w_mid == pytest.approx(0.04)

    w_late = await read_weight_asof(conn, vid, dt.date(2026, 10, 12))
    assert w_late == pytest.approx(0.06)


@pytest.mark.asyncio
async def test_rerun_same_day_idempotent(conn):
    run_date = dt.date(2026, 10, 20)
    vid = await _ensure_test_entities(conn, alpha_id=98005)

    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        run_date,
    )

    run_row1 = {
        "method": "kakushadze",
        "filled_zero_days": 0,
    }
    await write_mega_day(conn, run_date, run_row1, {"AAPL": 100.0, "MSFT": 200.0})
    run_row2 = {
        "method": "kakushadze",
        "filled_zero_days": 0,
    }
    await write_mega_day(conn, run_date, run_row2, {"AAPL": 150.0, "NVDA": 300.0})
    tgt = await read_target(conn, run_date)
    assert set(tgt.keys()) == {"AAPL", "NVDA"}
    assert tgt["AAPL"] == pytest.approx(150.0)

    await write_mega_tracking(conn, run_date, {"daily_pnl": 10.0})
    await write_mega_tracking(conn, run_date, {"daily_pnl": 20.0})
    df = await read_mega_returns(conn, run_date, run_date)
    assert len(df) == 1
    assert df["r"][0] == pytest.approx(2e-6)

    p1 = StopParams(0.001, 0.01, 10.0, 0.5, 0.001, 0.01, 0.1, 3.0, False)
    p2 = StopParams(0.002, 0.02, 20.0, 0.6, 0.002, 0.02, 0.2, 4.0, True)
    await write_stop_params(conn, vid, p1, dt.date(2026, 9, 1))
    await write_stop_params(conn, vid, p2, dt.date(2026, 9, 1))
    sp = await read_stop_params(conn, [vid])
    assert sp[vid].mu == pytest.approx(0.002)
    assert sp[vid].use_residual is True

    await _seed_tracking_for_cusum(conn, vid, run_date)
    await write_cusum(conn, vid, run_date, 1.5)
    await write_cusum(conn, vid, run_date, 2.8)
    last_c = await read_last_cusum(conn, [vid], before=dt.date(2026, 10, 21))
    assert last_c == pytest.approx({vid: 2.8})


@pytest.mark.asyncio
async def test_challenge_daily_unique(conn):
    user_id = 98000
    await conn.execute(
        """
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES ($1, 'ch_test_user', 'ch@example.com', 'kc_ch')
        ON CONFLICT (id) DO NOTHING
        """,
        user_id,
    )
    et_date = dt.date(2026, 10, 20)

    await conn.execute(
        """
        INSERT INTO community.challenge_points (
            user_id, et_date, points_raw, formula_version
        ) VALUES ($1, $2, 10.5, 'p3-v2')
        """,
        user_id,
        et_date,
    )

    with pytest.raises(asyncpg.UniqueViolationError):
        async with conn.transaction():
            await conn.execute(
                """
                INSERT INTO community.challenge_points (
                    user_id, et_date, points_raw, formula_version
                ) VALUES ($1, $2, 5.0, 'p3-v1')
                """,
                user_id,
                et_date,
            )

    await conn.execute(
        """
        INSERT INTO community.challenge_points (
            user_id, et_date, points_raw, formula_version
        ) VALUES ($1, $2, 20.0, 'p3-v2')
        ON CONFLICT (user_id, et_date) DO NOTHING
        """,
        user_id,
        et_date,
    )
    val = await conn.fetchval(
        "SELECT points_raw FROM community.challenge_points WHERE user_id = $1 AND et_date = $2",
        user_id,
        et_date,
    )
    assert float(val) == 10.5


@pytest.mark.asyncio
async def test_mega_inputs_roundtrip_and_rerun_uses_them(conn):
    trade_date = dt.date(2026, 11, 20)
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        trade_date,
    )
    await conn.execute(
        "INSERT INTO pool.mega_alpha_run (trade_date, method, filled_zero_days) VALUES ($1, 'test', 0) ON CONFLICT DO NOTHING",
        trade_date,
    )
    aid1 = await _ensure_test_entities(conn, alpha_id=98101)
    aid2 = await _ensure_test_entities(conn, alpha_id=98102)

    rid1 = await conn.fetchval(
        """
        INSERT INTO alpha_runs (alpha_id, trigger_type, status)
        VALUES ($1, 'os_validation', 'success')
        RETURNING id
        """,
        aid1,
    )

    inputs = {aid1: rid1, aid2: None}
    await write_mega_inputs(conn, trade_date, inputs)

    read_back = await read_mega_inputs(conn, trade_date)
    assert read_back == inputs

    inputs_updated = {aid1: rid1}
    await write_mega_inputs(conn, trade_date, inputs_updated)
    assert await read_mega_inputs(conn, trade_date) == inputs_updated


@pytest.mark.asyncio
async def test_write_stop_params_keeps_history(conn):
    aid = await _ensure_test_entities(conn, alpha_id=98201)
    p1 = StopParams(
        mu=0.01,
        sigma=0.02,
        tuw_alpha=5.0,
        beta=0.0,
        mu0=0.01,
        sigma0=0.02,
        delta=0.5,
        h=2.5,
        use_residual=False,
    )
    admitted = dt.date(2026, 11, 1)

    await write_stop_params(conn, aid, p1, admitted)

    m1 = await conn.fetchrow("SELECT mu, h, frozen_at FROM pool.member WHERE alpha_id = $1", aid)
    assert m1["mu"] == pytest.approx(0.01)
    frozen_1 = m1["frozen_at"]

    hist_count_0 = await conn.fetchval(
        "SELECT count(*) FROM pool.stop_param_history WHERE alpha_id = $1", aid
    )
    assert hist_count_0 == 0

    p2 = StopParams(
        mu=0.03,
        sigma=0.04,
        tuw_alpha=6.0,
        beta=0.5,
        mu0=0.03,
        sigma0=0.04,
        delta=0.75,
        h=3.0,
        use_residual=True,
    )
    await write_stop_params(conn, aid, p2, admitted)

    m2 = await conn.fetchrow("SELECT mu, h, use_residual, frozen_at FROM pool.member WHERE alpha_id = $1", aid)
    assert m2["mu"] == pytest.approx(0.03)
    assert m2["use_residual"] is True

    h_rows = await conn.fetch(
        "SELECT mu, h, use_residual, frozen_at FROM pool.stop_param_history WHERE alpha_id = $1", aid
    )
    assert len(h_rows) == 1
    assert h_rows[0]["mu"] == pytest.approx(0.01)
    assert h_rows[0]["use_residual"] is False
    assert h_rows[0]["frozen_at"] == frozen_1


@pytest.mark.asyncio
async def test_night_decision_time_none_for_open_night(conn):
    session_d = dt.date(2026, 11, 21)
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'open') ON CONFLICT DO NOTHING",
        session_d,
    )

    assert await night_decision_time(conn, session_d) is None
    assert await night_build_id(conn, session_d) is None

    await conn.execute(
        """
        INSERT INTO pool.night_run (session_d, run_no, kind, build_id, created_at)
        VALUES ($1, 1, 'partial', 'build_partial', now())
        """,
        session_d,
    )
    assert await night_decision_time(conn, session_d) is None
    assert await night_build_id(conn, session_d) is None

    t1 = dt.datetime(2026, 11, 21, 14, 0, tzinfo=dt.timezone.utc)
    await conn.execute(
        """
        INSERT INTO pool.night_run (session_d, run_no, kind, build_id, created_at)
        VALUES ($1, 2, 'finalize', 'build_fin_1', $2)
        """,
        session_d,
        t1,
    )
    assert await night_decision_time(conn, session_d) == t1
    assert await night_build_id(conn, session_d) == "build_fin_1"

    t2 = dt.datetime(2026, 11, 21, 15, 0, tzinfo=dt.timezone.utc)
    await conn.execute(
        """
        INSERT INTO pool.night_run (session_d, run_no, kind, build_id, created_at)
        VALUES ($1, 3, 'finalize', 'build_fin_2', $2)
        """,
        session_d,
        t2,
    )
    assert await night_decision_time(conn, session_d) == t2
    assert await night_build_id(conn, session_d) == "build_fin_2"

