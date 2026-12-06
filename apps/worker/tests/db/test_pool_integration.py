from __future__ import annotations

import datetime as dt
import json
import pytest

from app.pool.mega_cli import run_mega_alpha
from app.pool.mega_db import (
    previous_trade_date,
    read_held_target,
    write_mega_day,
)
from app.pool.night_db import close_night, open_night, record_skipped_alphas
from app.services.universe_registry import pool_spec

pytestmark = pytest.mark.asyncio


async def _ensure_member(conn, alpha_id: int) -> int:
    await conn.execute(
        "INSERT INTO users (id, username, email, keycloak_id) VALUES (98500, 'pool_int_u', 'p_int@e.com', 'kc_p_int') ON CONFLICT (id) DO NOTHING"
    )
    await conn.execute(
        "INSERT INTO research.alpha (id, user_id, name, expression, settings) VALUES ($1, 98500, $2, $3, '{\"universe\": \"STUB5\"}') ON CONFLICT (id) DO NOTHING",
        alpha_id,
        f"alpha_{alpha_id}",
        f"close + {alpha_id}",
    )
    await conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on) VALUES ($1, CURRENT_DATE) ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL",
        alpha_id,
    )
    return alpha_id


async def _create_os_run_with_pnl(
    conn, alpha_id: int, dates: list[dt.date], pnls: list[float]
) -> int:
    await conn.execute(
        "UPDATE research.alpha SET settings = jsonb_build_object('universe', 'STUB5') WHERE id = $1",
        alpha_id,
    )
    run_id = await conn.fetchval(
        """
        INSERT INTO alpha_runs (
            alpha_id, trigger_type, status,
            anchor_date, created_at
        )
        VALUES ($1, 'os_validation', 'success', $2, NOW())
        RETURNING id
        """,
        alpha_id,
        dates[-1],
    )
    daily_returns_json = json.dumps({
        "dates": [d.isoformat() for d in dates],
        "values": pnls,
    })
    await conn.execute(
        """
        INSERT INTO research.run_result (
            run_id, sharpe, daily_returns
        )
        VALUES ($1, 1.5, $2::jsonb)
        """,
        run_id,
        daily_returns_json,
    )
    return run_id


async def test_held_night_between_normal_nights(conn):
    d1_s, d1_t = dt.date(2026, 11, 10), dt.date(2026, 11, 11)
    d2_s, d2_t = dt.date(2026, 11, 11), dt.date(2026, 11, 12)
    d3_s, d3_t = dt.date(2026, 11, 12), dt.date(2026, 11, 13)

    await conn.execute("INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $2, 'closed', false)", d1_s, d1_t)
    target_a = {"AAPL": 1000.0, "MSFT": 2000.0}
    await write_mega_day(conn, d1_t, {"method": "equal", "filled_zero_days": 0}, target_a)

    await conn.execute("INSERT INTO pool.night (session_d, trade_date, state, held, held_reason) VALUES ($1, $2, 'closed', true, 'missing_price')", d2_s, d2_t)

    eff_d2, held_target_d2 = await read_held_target(conn, d2_t)
    assert eff_d2 == d1_t
    assert held_target_d2 == pytest.approx(target_a)

    prev_d2 = await previous_trade_date(conn, d2_t)
    assert prev_d2 == d1_t
    _, prev_target_d2 = await read_held_target(conn, prev_d2)
    orders_d2 = {
        sec: held_target_d2.get(sec, 0.0) - prev_target_d2.get(sec, 0.0)
        for sec in set(held_target_d2) | set(prev_target_d2)
    }
    assert all(abs(o) < 1e-6 for o in orders_d2.values())

    await conn.execute("INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $2, 'closed', false)", d3_s, d3_t)
    target_b = {"AAPL": 1500.0, "GOOG": 500.0}
    await write_mega_day(conn, d3_t, {"method": "equal", "filled_zero_days": 0}, target_b)

    prev_d3 = await previous_trade_date(conn, d3_t)
    assert prev_d3 == d2_t
    eff_prev_d3, prev_target_d3 = await read_held_target(conn, prev_d3)
    assert eff_prev_d3 == d1_t
    assert prev_target_d3 == pytest.approx(target_a)

    orders_d3 = {
        sec: target_b.get(sec, 0.0) - prev_target_d3.get(sec, 0.0)
        for sec in set(target_b) | set(prev_target_d3)
    }
    assert orders_d3["AAPL"] == pytest.approx(500.0)
    assert orders_d3["MSFT"] == pytest.approx(-2000.0)
    assert orders_d3["GOOG"] == pytest.approx(500.0)


async def test_empty_basket_is_empty_not_older(conn):
    d1_s, d1_t = dt.date(2026, 11, 14), dt.date(2026, 11, 15)
    d2_s, d2_t = dt.date(2026, 11, 15), dt.date(2026, 11, 16)

    await conn.execute("INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $2, 'closed', false)", d1_s, d1_t)
    await write_mega_day(conn, d1_t, {"method": "equal", "filled_zero_days": 0}, {"AAPL": 1000.0})

    await conn.execute("INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $2, 'closed', false)", d2_s, d2_t)
    await write_mega_day(conn, d2_t, {"method": "empty", "filled_zero_days": 0}, {})

    held_d, held_target = await read_held_target(conn, d2_t)
    assert held_d == d2_t
    active_holdings = {k: v for k, v in held_target.items() if abs(v) > 1e-6}
    assert active_holdings == {}


async def test_no_copied_rows_on_held(conn):
    d_s = dt.date(2026, 11, 17)
    d_t = dt.date(2026, 11, 18)

    await _ensure_member(conn, 301)
    await open_night(conn, d_s, d_t, alpha_ids=[301])
    await close_night(conn, d_s, held=True, held_reason="missing_data")

    cnt_target = await conn.fetchval("SELECT count(*) FROM pool.mega_alpha_target WHERE trade_date = $1", d_t)
    cnt_run = await conn.fetchval("SELECT count(*) FROM pool.mega_alpha_run WHERE trade_date = $1", d_t)
    assert cnt_target == 0
    assert cnt_run == 0


async def test_new_alpha_first_day_weight_stored(conn):
    d_s = dt.date(2026, 11, 19)
    d_t = dt.date(2026, 11, 20)
    aid = 401

    await _ensure_member(conn, aid)
    os_dates = [d_s - dt.timedelta(days=20 - i) for i in range(20)]
    os_pnls = [10_000.0 + (i % 3) * 5_000.0 for i in range(20)]
    await _create_os_run_with_pnl(conn, aid, os_dates, os_pnls)

    await open_night(conn, d_s, d_t, alpha_ids=[aid])
    await conn.execute(
        """
        INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
        VALUES ($1, $2, '{"AAPL": 0.5, "MSFT": -0.5}'::jsonb, now())
        """,
        aid,
        d_t,
    )

    res = await run_mega_alpha(conn, d_t, "b_test_first_day", trading_days=os_dates)
    assert res["method"] in ("single", "equal", "optimization", "sample_cov", "shrinkage")

    stored_weight = await conn.fetchval(
        "SELECT weight FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        aid,
        d_t,
    )
    assert stored_weight is not None
    assert float(stored_weight) == pytest.approx(1.0)


async def test_weights_only_over_night_alphas_with_holdings(conn):
    d_s = dt.date(2026, 11, 21)
    d_t = dt.date(2026, 11, 22)

    alpha_ids = [500 + i for i in range(15)]
    for aid in alpha_ids:
        await _ensure_member(conn, aid)

    night_aid = alpha_ids[0]
    os_dates = [d_s - dt.timedelta(days=20 - i) for i in range(20)]
    os_pnls = [10_000.0 + (i % 3) * 5_000.0 for i in range(20)]
    await _create_os_run_with_pnl(conn, night_aid, os_dates, os_pnls)

    await open_night(conn, d_s, d_t, alpha_ids=[night_aid])
    await conn.execute(
        """
        INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
        VALUES ($1, $2, '{"S1": 0.1, "S2": -0.1, "S3": 0.1, "S4": -0.1, "S5": 0.1, "S6": -0.1, "S7": 0.1, "S8": -0.1, "S9": 0.1, "S10": -0.1}'::jsonb, now())
        """,
        night_aid,
        d_t,
    )

    await run_mega_alpha(conn, d_t, "b_test_holdings", trading_days=os_dates)

    w_night = await conn.fetchval(
        "SELECT weight FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        night_aid,
        d_t,
    )
    assert w_night is not None
    assert float(w_night) == pytest.approx(1.0)

    book_size = pool_spec().book_size
    rows = await conn.fetch("SELECT target_dollar FROM pool.mega_alpha_target WHERE trade_date = $1", d_t)
    total_dollar = sum(abs(float(r["target_dollar"])) for r in rows)
    assert total_dollar >= 0.9 * book_size


async def test_skipped_ram_alpha_keeps_holdings_in_mega(conn):
    d_s = dt.date(2026, 11, 23)
    d_t = dt.date(2026, 11, 24)

    a1, a2 = 601, 602
    await _ensure_member(conn, a1)
    await _ensure_member(conn, a2)

    os_dates = [d_s - dt.timedelta(days=20 - i) for i in range(20)]
    os_pnls = [10_000.0 + (i % 3) * 5_000.0 for i in range(20)]
    await _create_os_run_with_pnl(conn, a1, os_dates, os_pnls)
    await _create_os_run_with_pnl(conn, a2, os_dates, os_pnls)

    await open_night(conn, d_s, d_t, alpha_ids=[a1, a2])
    await record_skipped_alphas(conn, d_s, {a2: 5.0})

    await conn.execute(
        """
        INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
        VALUES ($1, $3, '{"AAPL": 1.0}'::jsonb, now()),
               ($2, $3, '{"MSFT": 1.0}'::jsonb, now())
        """,
        a1,
        a2,
        d_t,
    )

    await run_mega_alpha(conn, d_t, "b_test_skipped", trading_days=os_dates)

    w1 = await conn.fetchval(
        "SELECT weight FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        a1,
        d_t,
    )
    w2 = await conn.fetchval(
        "SELECT weight FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        a2,
        d_t,
    )
    assert w1 is not None and w2 is not None
    assert abs(float(w1)) + abs(float(w2)) == pytest.approx(1.0)
