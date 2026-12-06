from __future__ import annotations

import datetime as dt
import json
import numpy as np
import pytest
from scipy.stats import norm

from app.pool.stops import StopParams, tuw_limit
from app.services.universe_registry import pool_spec

try:
    from app.pool.mega_cli import (
        run_mega_pnl,
        run_pool_stop,
        run_mega_alpha,
    )
except ImportError:
    run_mega_pnl = None
    run_pool_stop = None
    run_mega_alpha = None


async def _setup_12_fake_alphas(
    conn, base_id: int = 98100, n: int = 12
) -> list[int]:
    await conn.execute(
        """
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES (98000, 'mega_fixture_user', 'fixture@example.com', 'kc_fixture')
        ON CONFLICT (id) DO NOTHING
        """
    )
    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
        VALUES ('2020-01-01'::date, '2020-01-01'::date, 'closed', false, '{}', '{}', false, now())
        ON CONFLICT (session_d) DO NOTHING
        """
    )
    vids = []
    for i in range(1, n + 1):
        vid = base_id + i
        vids.append(vid)
        await conn.execute(
            f"""
            INSERT INTO research.alpha (id, user_id, name, expression, settings)
            VALUES ($1, 98000, $2, 'rank(close) + {vid}', '{{}}')
            ON CONFLICT (id) DO NOTHING
            """,
            vid,
            f"fixture_alpha_{vid}",
        )
        holdings = {
            f"SEC_{i}": 500_000.0,
            f"SEC_{i + 12}": -300_000.0,
        }
        await conn.execute(
            """
            INSERT INTO pool.member (alpha_id, admitted_on)
            VALUES ($1, CURRENT_DATE)
            ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL, left_reason = NULL
            """,
            vid,
        )
        await conn.execute(
            """
            INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
            VALUES ($1, '2020-01-01'::date, $2::jsonb, now())
            ON CONFLICT (alpha_id, trade_date) DO UPDATE SET holdings = EXCLUDED.holdings
            """,
            vid,
            json.dumps(holdings),
        )
    return vids


@pytest.mark.asyncio
async def test_mega_pnl_first_target_not_zero_by_none(conn):
    assert run_mega_pnl is not None, "run_mega_pnl must be implemented"

    d_prev = dt.date(2026, 10, 19)

    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
        VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
        ON CONFLICT (session_d) DO NOTHING
        """,
        d_prev,
    )

    target_d_prev = {"AAPL": 1_000_000.0, "MSFT": 2_000_000.0}

    from app.pool.mega_db import write_mega_day
    await write_mega_day(
        conn,
        d_prev,
        {
            "method": "single",
            "filled_zero_days": 0,
        },
        target_d_prev,
    )

    returns_today = {"AAPL": 0.01, "MSFT": -0.02}
    exec_today = {"AAPL": 0.005, "MSFT": 0.002}

    recorded = await run_mega_pnl(
        conn, d_prev, "b1", returns_today=returns_today, exec_today=exec_today
    )
    assert recorded is True

    row = await conn.fetchrow(
        "SELECT daily_pnl FROM pool.mega_alpha_tracking WHERE trade_date = $1",
        d_prev,
    )
    assert row is not None
    assert row["daily_pnl"] == pytest.approx(9000.0)
    assert row["daily_pnl"] > 0.0


@pytest.mark.asyncio
async def test_mega_pnl_uses_previous_target(conn):
    assert run_mega_pnl is not None, "run_mega_pnl must be implemented"

    d1 = dt.date(2026, 10, 17)
    d2 = dt.date(2026, 10, 19)

    for d in (d1, d2):
        await conn.execute(
            """
            INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
            VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
            ON CONFLICT (session_d) DO NOTHING
            """,
            d,
        )

    from app.pool.mega_db import write_mega_day
    await write_mega_day(
        conn,
        d1,
        {"method": "single", "filled_zero_days": 0},
        {"AAPL": 1_000_000.0},
    )
    await write_mega_day(
        conn,
        d2,
        {"method": "single", "filled_zero_days": 0},
        {"AAPL": 1_500_000.0},
    )

    returns_today = {"AAPL": 0.02}
    exec_today = {"AAPL": 0.01}

    recorded = await run_mega_pnl(
        conn, d2, "b3", returns_today=returns_today, exec_today=exec_today
    )
    assert recorded is True

    row = await conn.fetchrow(
        "SELECT daily_pnl FROM pool.mega_alpha_tracking WHERE trade_date = $1",
        d2,
    )
    assert row is not None
    assert row["daily_pnl"] == pytest.approx(25_000.0)


@pytest.mark.asyncio
async def test_ituw_computed_on_read_not_stopped(conn):
    assert run_pool_stop is not None, "run_pool_stop must be implemented"

    vids = await _setup_12_fake_alphas(conn, base_id=98200, n=1)
    vid = vids[0]

    spec = pool_spec()
    z_alpha = float(norm.ppf(spec.significance))
    mu = 0.002
    sigma = 0.01
    tuw = tuw_limit(mu, sigma, z_alpha)

    from app.pool.mega_db import write_stop_params
    p = StopParams(
        mu=mu,
        sigma=sigma,
        tuw_alpha=tuw,
        beta=0.0,
        mu0=mu,
        sigma0=sigma,
        delta=mu / sigma,
        h=10.0,
        use_residual=False,
    )
    await write_stop_params(conn, vid, p, dt.date(2026, 10, 10))

    dates = [
        dt.date(2026, 10, 10),
        dt.date(2026, 10, 11),
        dt.date(2026, 10, 12),
    ]
    for d in dates:
        await conn.execute(
            """
            INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
            VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
            ON CONFLICT (session_d) DO NOTHING
            """,
            d,
        )
        await conn.execute(
            """
            INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
            VALUES ($1, $2, '{}', now())
            ON CONFLICT (alpha_id, trade_date) DO NOTHING
            """,
            vid,
            d,
        )

    await conn.execute(
        """
        INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
        VALUES ($1, $2, 0.0)
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
        """,
        vid,
        dates[0],
    )

    await conn.execute(
        """
        INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
        VALUES ($1, $2, -1000000.0),
               ($1, $3, -1000000.0)
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
        """,
        vid,
        dates[1],
        dates[2],
    )

    res = await run_pool_stop(conn, dt.date(2026, 10, 12), "b1")
    assert vid not in res.get("stopped", [])

    left_on = await conn.fetchval(
        "SELECT left_on FROM pool.member WHERE alpha_id = $1",
        vid,
    )
    assert left_on is None

    from app.pool.stops import implied_tuw
    ituw_d1 = implied_tuw(-0.10, 1, mu)
    ituw_d2 = implied_tuw(-0.20, 2, mu)
    assert ituw_d1 == pytest.approx(2601.0)
    assert ituw_d2 == pytest.approx(5202.0)

    rows = await conn.fetch(
        "SELECT trade_date, s FROM pool.alpha_cusum WHERE alpha_id = $1 ORDER BY trade_date ASC",
        vid,
    )
    assert len(rows) == 2


@pytest.mark.asyncio
async def test_ituw_null_when_cumulative_nonnegative(conn):
    assert run_pool_stop is not None, "run_pool_stop must be implemented"

    vids = await _setup_12_fake_alphas(conn, base_id=98250, n=1)
    vid = vids[0]

    spec = pool_spec()
    z_alpha = float(norm.ppf(spec.significance))
    mu = 0.002
    sigma = 0.01
    tuw = tuw_limit(mu, sigma, z_alpha)

    from app.pool.mega_db import write_stop_params
    p = StopParams(
        mu=mu,
        sigma=sigma,
        tuw_alpha=tuw,
        beta=0.0,
        mu0=mu,
        sigma0=sigma,
        delta=mu / sigma,
        h=10.0,
        use_residual=False,
    )
    await write_stop_params(conn, vid, p, dt.date(2026, 10, 10))

    dates = [
        dt.date(2026, 10, 10),
        dt.date(2026, 10, 11),
        dt.date(2026, 10, 12),
    ]
    for d in dates:
        await conn.execute(
            """
            INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
            VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
            ON CONFLICT (session_d) DO NOTHING
            """,
            d,
        )
        await conn.execute(
            """
            INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
            VALUES ($1, $2, '{}', now())
            ON CONFLICT (alpha_id, trade_date) DO NOTHING
            """,
            vid,
            d,
        )

    await conn.execute(
        """
        INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
        VALUES ($1, $2, 0.0)
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
        """,
        vid,
        dates[0],
    )

    await conn.execute(
        """
        INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
        VALUES ($1, $2, 100000.0),
               ($1, $3, 100000.0)
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
        """,
        vid,
        dates[1],
        dates[2],
    )

    res = await run_pool_stop(conn, dt.date(2026, 10, 12), "b1")
    assert vid not in res.get("stopped", [])

    rows = await conn.fetch(
        "SELECT trade_date, s FROM pool.alpha_cusum WHERE alpha_id = $1 ORDER BY trade_date ASC",
        vid,
    )
    assert len(rows) == 2


@pytest.mark.asyncio
async def test_cusum_skips_first_day_and_missing_days(conn):
    assert run_pool_stop is not None, "run_pool_stop must be implemented"

    vids = await _setup_12_fake_alphas(conn, base_id=98300, n=1)
    vid = vids[0]

    spec = pool_spec()
    z_alpha = float(norm.ppf(spec.significance))
    p = StopParams(
        mu=0.005,
        sigma=0.01,
        tuw_alpha=100.0,
        beta=0.0,
        mu0=0.005,
        sigma0=0.01,
        delta=0.5,
        h=15.0,
        use_residual=False,
    )
    from app.pool.mega_db import write_stop_params
    await write_stop_params(conn, vid, p, dt.date(2026, 10, 1))

    d1 = dt.date(2026, 10, 1)
    d3 = dt.date(2026, 10, 3)
    for d in (d1, d3):
        await conn.execute(
            """
            INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
            VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
            ON CONFLICT (session_d) DO NOTHING
            """,
            d,
        )
        await conn.execute(
            """
            INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
            VALUES ($1, $2, '{}', now())
            ON CONFLICT (alpha_id, trade_date) DO NOTHING
            """,
            vid,
            d,
        )

    await conn.execute(
        "INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl) VALUES ($1, $2, 0.0) ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl",
        vid,
        d1,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl) VALUES ($1, $2, 50000.0) ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl",
        vid,
        d3,
    )

    await run_pool_stop(conn, dt.date(2026, 10, 3), "b1")

    cusum_rows = await conn.fetch(
        "SELECT trade_date, s FROM pool.alpha_cusum WHERE alpha_id = $1 ORDER BY trade_date ASC",
        vid,
    )
    assert len(cusum_rows) == 1
    assert cusum_rows[0]["trade_date"] == dt.date(2026, 10, 3)


@pytest.mark.asyncio
async def test_duplicate_keeps_higher_sharpe_tie_lower_id(conn):
    assert run_pool_stop is not None, "run_pool_stop must be implemented"

    vids = await _setup_12_fake_alphas(conn, base_id=98400, n=4)
    v1, v2, v3, v4 = vids[:4]

    eval_date = dt.date(2026, 10, 20)
    base_date = eval_date - dt.timedelta(days=75)

    from app.pool.mega_db import write_stop_params
    p_safe = StopParams(
        mu=0.01, sigma=0.01, tuw_alpha=1000.0, beta=0.0, mu0=0.01, sigma0=0.01, delta=1.0, h=100.0, use_residual=False
    )
    for v in [v1, v2, v3, v4]:
        await write_stop_params(conn, v, p_safe, base_date)

    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
        VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
        ON CONFLICT (session_d) DO NOTHING
        """,
        base_date,
    )
    for v in [v1, v2, v3, v4]:
        await conn.execute(
            """
            INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
            VALUES ($1, $2, '{}', now())
            ON CONFLICT (alpha_id, trade_date) DO NOTHING
            """,
            v,
            base_date,
        )
        await conn.execute(
            "INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl) VALUES ($1, $2, 0.0) ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl",
            v,
            base_date,
        )

    for step in range(1, 71):
        cur_d = base_date + dt.timedelta(days=step)
        await conn.execute(
            """
            INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
            VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
            ON CONFLICT (session_d) DO NOTHING
            """,
            cur_d,
        )
        for v in [v1, v2, v3, v4]:
            await conn.execute(
                """
                INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
                VALUES ($1, $2, '{}', now())
                ON CONFLICT (alpha_id, trade_date) DO NOTHING
                """,
                v,
                cur_d,
            )

        pnl1 = 20_000.0 + 1000.0 * np.sin(step)
        pnl2 = 5_000.0 + 1000.0 * np.sin(step)
        pnl3 = 10_000.0 + 500.0 * np.cos(step)
        pnl4 = pnl3

        await conn.execute(
            """
            INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
            VALUES ($1, $5, $2), ($3, $5, $4), ($6, $5, $7), ($8, $5, $9)
            ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
            """,
            v1, pnl1, v2, pnl2, cur_d, v3, pnl3, v4, pnl4,
        )

    await run_pool_stop(conn, eval_date, "b1")

    st1 = await conn.fetchval("SELECT left_on FROM pool.member WHERE alpha_id = $1", v1)
    st2 = await conn.fetchval("SELECT left_on FROM pool.member WHERE alpha_id = $1", v2)
    st3 = await conn.fetchval("SELECT left_on FROM pool.member WHERE alpha_id = $1", v3)
    st4 = await conn.fetchval("SELECT left_on FROM pool.member WHERE alpha_id = $1", v4)

    assert st1 is None
    assert st2 is not None

    assert st3 is None
    assert st4 is not None


@pytest.mark.asyncio
async def test_weights_sum_abs_one_and_bound_respected(conn):
    assert run_mega_alpha is not None, "run_mega_alpha must be implemented"

    vids = await _setup_12_fake_alphas(conn, base_id=98500, n=12)
    eval_date = dt.date(2026, 10, 20)
    base_date = eval_date - dt.timedelta(days=11)

    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
        VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
        ON CONFLICT (session_d) DO NOTHING
        """,
        eval_date,
    )

    for i, vid in enumerate(vids, start=1):
        await conn.execute(
            """
            INSERT INTO pool.night_alpha (session_d, alpha_id)
            VALUES ($1, $2)
            ON CONFLICT (session_d, alpha_id) DO NOTHING
            """,
            eval_date,
            vid,
        )
        holdings = {
            f"SEC_{i}": 500_000.0,
            f"SEC_{i + 12}": -300_000.0,
        }
        await conn.execute(
            """
            INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
            VALUES ($1, $2, $3::jsonb, now())
            ON CONFLICT (alpha_id, trade_date) DO UPDATE SET holdings = EXCLUDED.holdings
            """,
            vid,
            eval_date,
            json.dumps(holdings),
        )

    for step in range(1, 11):
        cur_d = base_date + dt.timedelta(days=step)
        await conn.execute(
            """
            INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
            VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
            ON CONFLICT (session_d) DO NOTHING
            """,
            cur_d,
        )
        for i, vid in enumerate(vids):
            await conn.execute(
                """
                INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
                VALUES ($1, $2, '{}', now())
                ON CONFLICT (alpha_id, trade_date) DO NOTHING
                """,
                vid,
                cur_d,
            )
            pnl = 10_000.0 * (i + 1) + 200.0 * step
            await conn.execute(
                """
                INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
                VALUES ($1, $2, $3)
                ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
                """,
                vid,
                cur_d,
                pnl,
            )

    await run_mega_alpha(conn, eval_date, "b1")

    weights_rows = await conn.fetch(
        "SELECT weight FROM pool.alpha_target WHERE trade_date = $1 AND alpha_id = ANY($2)",
        eval_date,
        vids,
    )
    weights = [float(r["weight"]) for r in weights_rows if r["weight"] is not None]
    assert sum(abs(w) for w in weights) == pytest.approx(1.0, abs=1e-5)

    from app.pool.mega_db import read_target
    target = await read_target(conn, eval_date)
    gross = sum(abs(v) for v in target.values())
    assert gross > 0.0
    for sym, val in target.items():
        assert abs(val) <= 0.10 * gross + 1e-4


@pytest.mark.asyncio
async def test_rerun_same_day_idempotent(conn):
    assert run_mega_pnl is not None
    assert run_pool_stop is not None
    assert run_mega_alpha is not None

    vids = await _setup_12_fake_alphas(conn, base_id=98600, n=5)
    eval_date = dt.date(2026, 10, 20)
    prev_date = eval_date - dt.timedelta(days=1)

    for d in (prev_date, eval_date):
        await conn.execute(
            """
            INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
            VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
            ON CONFLICT (session_d) DO NOTHING
            """,
            d,
        )

    for vid in vids:
        await conn.execute(
            """
            INSERT INTO pool.night_alpha (session_d, alpha_id)
            VALUES ($1, $2)
            ON CONFLICT (session_d, alpha_id) DO NOTHING
            """,
            eval_date,
            vid,
        )
        await conn.execute(
            """
            INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
            VALUES ($1, $2, '{"SEC_1": 100000.0}', now())
            ON CONFLICT (alpha_id, trade_date) DO NOTHING
            """,
            vid,
            eval_date,
        )

    from app.pool.mega_db import write_mega_day
    await write_mega_day(
        conn,
        prev_date,
        {"method": "single", "filled_zero_days": 0},
        {"SEC_1": 1_000_000.0},
    )

    for vid in vids:
        await conn.execute(
            """
            INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
            VALUES ($1, $2, '{}', now())
            ON CONFLICT (alpha_id, trade_date) DO NOTHING
            """,
            vid,
            prev_date,
        )
        await conn.execute(
            """
            INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
            VALUES ($1, $2, 10000.0)
            ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
            """,
            vid,
            prev_date,
        )

    await run_mega_pnl(conn, eval_date, "b1", returns_today={"SEC_1": 0.01}, exec_today={"SEC_1": 0.005})
    await run_pool_stop(conn, eval_date, "b1")
    await run_mega_alpha(conn, eval_date, "b1")

    run1 = await conn.fetchrow("SELECT * FROM pool.mega_alpha_run WHERE trade_date = $1", eval_date)
    trk1 = await conn.fetchrow("SELECT * FROM pool.mega_alpha_tracking WHERE trade_date = $1", eval_date)
    tgt1 = await conn.fetch("SELECT * FROM pool.mega_alpha_target WHERE trade_date = $1 ORDER BY security_id", eval_date)

    await run_mega_pnl(conn, eval_date, "b1", returns_today={"SEC_1": 0.01}, exec_today={"SEC_1": 0.005})
    await run_pool_stop(conn, eval_date, "b1")
    await run_mega_alpha(conn, eval_date, "b1")

    run2 = await conn.fetchrow("SELECT * FROM pool.mega_alpha_run WHERE trade_date = $1", eval_date)
    trk2 = await conn.fetchrow("SELECT * FROM pool.mega_alpha_tracking WHERE trade_date = $1", eval_date)
    tgt2 = await conn.fetch("SELECT * FROM pool.mega_alpha_target WHERE trade_date = $1 ORDER BY security_id", eval_date)

    assert run1["method"] == run2["method"]
    assert trk1["daily_pnl"] == trk2["daily_pnl"]
    assert len(tgt1) == len(tgt2)
    for r1, r2 in zip(tgt1, tgt2):
        assert r1["security_id"] == r2["security_id"]
        assert r1["target_dollar"] == r2["target_dollar"]


@pytest.mark.asyncio
async def test_stop_backfills_params_for_old_alpha(conn):
    vids = await _setup_12_fake_alphas(conn, base_id=98700, n=1)
    vid = vids[0]
    eval_date = dt.date(2026, 10, 20)

    run_id = 98701
    await conn.execute(
        """
        INSERT INTO research.alpha_runs (id, alpha_id, trigger_type, status, anchor_date, created_at)
        VALUES ($1, $2, 'os_validation', 'success', '2026-09-30'::date, $3)
        ON CONFLICT (id) DO NOTHING
        """,
        run_id,
        vid,
        dt.datetime(2026, 10, 1, tzinfo=dt.timezone.utc),
    )
    dates = [str(dt.date(2026, 9, 1) + dt.timedelta(days=i)) for i in range(30)]
    values = [50000.0] * 30
    pnl_json = json.dumps({"dates": dates, "values": values})
    await conn.execute(
        """
        INSERT INTO research.run_result (run_id, daily_returns)
        VALUES ($1, $2::jsonb)
        ON CONFLICT (run_id) DO UPDATE SET daily_returns = EXCLUDED.daily_returns
        """,
        run_id,
        pnl_json,
    )

    from app.pool.mega_db import read_stop_params
    params_before = await read_stop_params(conn, [vid])
    assert vid not in params_before

    await run_pool_stop(conn, eval_date, "b1")

    params_after = await read_stop_params(conn, [vid])
    assert vid in params_after
    p = params_after[vid]
    assert p.mu > 0


@pytest.mark.asyncio
async def test_stop_backfill_passes_pool_return(conn, monkeypatch):
    import dataclasses
    import app.pool.mega_cli as mega_cli_mod

    vids = await _setup_12_fake_alphas(conn, base_id=98800, n=3)
    vid = vids[0]
    eval_date = dt.date(2026, 10, 20)
    run_id = 98801
    await conn.execute(
        """
        INSERT INTO research.alpha_runs (id, alpha_id, trigger_type, status, anchor_date, created_at)
        VALUES ($1, $2, 'os_validation', 'success', '2026-09-30'::date, $3)
        ON CONFLICT (id) DO NOTHING
        """,
        run_id,
        vid,
        dt.datetime(2026, 10, 1, tzinfo=dt.timezone.utc),
    )
    dates = [str(dt.date(2026, 9, 1) + dt.timedelta(days=i)) for i in range(30)]
    values = [50000.0 + 1000.0 * (i % 3) for i in range(30)]
    await conn.execute(
        """
        INSERT INTO research.run_result (run_id, daily_returns)
        VALUES ($1, $2::jsonb)
        ON CONFLICT (run_id) DO UPDATE SET daily_returns = EXCLUDED.daily_returns
        """,
        run_id,
        json.dumps({"dates": dates, "values": values}),
    )

    real_spec = mega_cli_mod.pool_spec()
    monkeypatch.setattr(mega_cli_mod, "pool_spec", lambda: dataclasses.replace(real_spec, marginal_gate_min_n=2))

    pool_calls = []

    async def fake_pool_return_series(conn_, pool_ids, dates_, window, *, equity, asof=None):
        pool_calls.append(sorted(pool_ids))
        return np.full(len(dates_), 0.0005) + 0.0001 * np.arange(len(dates_)) % 3

    freeze_calls = []
    real_freeze = mega_cli_mod.freeze_stop_params

    def spy_freeze(r_os, r_p_os, **kw):
        freeze_calls.append((r_p_os, kw["n_pool"]))
        return real_freeze(r_os, r_p_os, **kw)

    monkeypatch.setattr(mega_cli_mod, "pool_return_series", fake_pool_return_series)
    monkeypatch.setattr(mega_cli_mod, "freeze_stop_params", spy_freeze)

    await run_pool_stop(conn, eval_date, "b1")

    assert len(pool_calls) == 1
    assert set(vids[1:]) <= set(pool_calls[0]) and vid not in pool_calls[0]
    assert len(freeze_calls) == 1
    r_p_os, n_pool = freeze_calls[0]
    assert r_p_os is not None and len(r_p_os) == 30
    assert n_pool == len(pool_calls[0])


async def _seed_mega_night(conn, vids: list[int], eval_date: dt.date, *, target_today: set[int]) -> list[dt.date]:
    days = [eval_date - dt.timedelta(days=10 - k) for k in range(11)]
    for d in days:
        await conn.execute(
            """
            INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
            VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
            ON CONFLICT (session_d) DO NOTHING
            """,
            d,
        )
    for i, vid in enumerate(vids, start=1):
        await conn.execute(
            "INSERT INTO pool.night_alpha (session_d, alpha_id) VALUES ($1, $2) ON CONFLICT DO NOTHING", eval_date, vid,
        )
        for k, d in enumerate(days[:-1]):
            await conn.execute(
                """
                INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl) VALUES ($1, $2, $3)
                ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
                """,
                vid, d, 10_000.0 * i + 700.0 * ((k * i) % 5),
            )
        if vid in target_today:
            await conn.execute(
                """
                INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at) VALUES ($1, $2, $3::jsonb, now())
                ON CONFLICT (alpha_id, trade_date) DO UPDATE SET holdings = EXCLUDED.holdings
                """,
                vid, eval_date, json.dumps({f"TODAY_{vid}": 400_000.0, f"SHORT_{vid}": -400_000.0}),
            )
    return days


@pytest.mark.asyncio
async def test_stopped_alpha_excluded_from_mega(conn):
    vids = await _setup_12_fake_alphas(conn, base_id=98700, n=3)
    eval_date = dt.date(2026, 10, 27)
    days = await _seed_mega_night(conn, vids, eval_date, target_today=set(vids))
    stopped = vids[0]
    await conn.execute(
        "UPDATE pool.member SET left_on = $2, left_reason = $3::jsonb WHERE alpha_id = $1",
        stopped, eval_date, json.dumps({"rule": "cusum"}),
    )

    await run_mega_alpha(conn, eval_date, "b1", trading_days=days)

    w = {r["alpha_id"]: r["weight"] for r in await conn.fetch(
        "SELECT alpha_id, weight FROM pool.alpha_target WHERE trade_date = $1 AND alpha_id = ANY($2)", eval_date, vids)}
    assert w[stopped] is None
    assert all(w[v] is not None for v in vids[1:])
    from app.pool.mega_db import read_target
    assert f"TODAY_{stopped}" not in await read_target(conn, eval_date)


@pytest.mark.asyncio
async def test_oversized_alpha_keeps_last_holdings(conn):
    vids = await _setup_12_fake_alphas(conn, base_id=98800, n=3)
    eval_date = dt.date(2026, 10, 28)
    big = vids[0]
    days = await _seed_mega_night(conn, vids, eval_date, target_today=set(vids[1:]))
    await conn.execute(
        "UPDATE pool.night_alpha SET skipped_est_ram_gb = 9.9 WHERE session_d = $1 AND alpha_id = $2", eval_date, big,
    )
    await conn.execute(
        """
        INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at) VALUES ($1, $2, $3::jsonb, now())
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET holdings = EXCLUDED.holdings
        """,
        big, eval_date - dt.timedelta(days=3), json.dumps({"OLD_BIG": 600_000.0, "OLD_BIG_S": -600_000.0}),
    )

    result = await run_mega_alpha(conn, eval_date, "b1", trading_days=days)

    assert result["n_alphas"] == 3
    from app.pool.mega_db import read_target
    target = await read_target(conn, eval_date)
    assert "OLD_BIG" in target and target["OLD_BIG"] > 0.0
    row = await conn.fetchrow(
        "SELECT weight, holdings FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2", big, eval_date,
    )
    assert row is not None and row["weight"] is not None
    held = row["holdings"] if isinstance(row["holdings"], dict) else json.loads(row["holdings"])
    assert held == {"OLD_BIG": 600_000.0, "OLD_BIG_S": -600_000.0}


async def _seed_cusum_trigger(conn, base_id: int) -> tuple[int, dt.date]:
    vid = (await _setup_12_fake_alphas(conn, base_id=base_id, n=1))[0]
    p = StopParams(mu=0.005, sigma=0.01, tuw_alpha=100.0, beta=0.0, mu0=0.005, sigma0=0.01,
                   delta=0.5, h=0.5, use_residual=False)
    from app.pool.mega_db import write_stop_params
    await write_stop_params(conn, vid, p, dt.date(2026, 9, 30))
    d1, d3 = dt.date(2026, 10, 1), dt.date(2026, 10, 3)
    for d in (d1, d3):
        await conn.execute(
            """
            INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
            VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
            ON CONFLICT (session_d) DO NOTHING
            """,
            d,
        )
        await conn.execute(
            "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at) VALUES ($1, $2, '{}', now()) "
            "ON CONFLICT (alpha_id, trade_date) DO NOTHING",
            vid, d,
        )
    for d, pnl in ((d1, 0.0), (d3, -500_000.0)):
        await conn.execute(
            "INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl) VALUES ($1, $2, $3) "
            "ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl",
            vid, d, pnl,
        )
    return vid, d3


@pytest.mark.asyncio
async def test_cusum_stop_left_on_is_rule_day(conn):
    vid, d3 = await _seed_cusum_trigger(conn, base_id=98900)
    out = await run_pool_stop(conn, d3, "b1")
    assert vid in out["stopped"]
    row = await conn.fetchrow("SELECT left_on, admitted_on FROM pool.member WHERE alpha_id = $1", vid)
    assert row["left_on"] == d3


@pytest.mark.asyncio
async def test_rerun_same_day_no_double_stop(conn):
    vid, d3 = await _seed_cusum_trigger(conn, base_id=98950)
    await run_pool_stop(conn, d3, "b1")
    first = await conn.fetchrow("SELECT left_on, left_reason FROM pool.member WHERE alpha_id = $1", vid)
    out = await run_pool_stop(conn, d3, "b1")
    assert vid not in out["stopped"]
    again = await conn.fetchrow("SELECT left_on, left_reason FROM pool.member WHERE alpha_id = $1", vid)
    assert again["left_on"] == d3
    assert again["left_reason"] == first["left_reason"]


@pytest.mark.asyncio
async def test_rerun_past_day_before_left_on_computes_cusum_and_keeps_left_on(conn):
    vid, d3 = await _seed_cusum_trigger(conn, base_id=98970)
    out1 = await run_pool_stop(conn, d3, "b1")
    assert vid in out1["stopped"]
    first = await conn.fetchrow("SELECT left_on, left_reason FROM pool.member WHERE alpha_id = $1", vid)
    assert first["left_on"] == d3

    d2 = dt.date(2026, 10, 2)
    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
        VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
        ON CONFLICT (session_d) DO NOTHING
        """,
        d2,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at) VALUES ($1, $2, '{}', now()) "
        "ON CONFLICT (alpha_id, trade_date) DO NOTHING",
        vid, d2,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl) VALUES ($1, $2, 1000.0) "
        "ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl",
        vid, d2,
    )

    out2 = await run_pool_stop(conn, d2, "b1")
    assert vid not in out2["stopped"]

    cusum_d2 = await conn.fetchval(
        "SELECT s FROM pool.alpha_cusum WHERE alpha_id = $1 AND trade_date = $2",
        vid, d2,
    )
    assert cusum_d2 is not None

    row_after = await conn.fetchrow("SELECT left_on, left_reason FROM pool.member WHERE alpha_id = $1", vid)
    assert row_after["left_on"] == d3
    assert row_after["left_reason"] == first["left_reason"]
