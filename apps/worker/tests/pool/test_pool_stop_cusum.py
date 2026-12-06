from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pytest

from app.pool.mega_cli import run_pool_stop
from app.pool.mega_db import write_stop_params
from app.pool.stops import StopParams, cusum_step, residual
import os
import pytest_asyncio
from app.db.pool import SEARCH_PATH, create_pool

TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test")
DSN = f"postgresql://alpha:alpha_password@localhost:5432/{TEST_DB}"


@pytest_asyncio.fixture
async def conn():
    pool = await create_pool(DSN, SEARCH_PATH)
    async with pool.acquire() as c:
        tx = c.transaction()
        await tx.start()
        try:
            yield c
        finally:
            await tx.rollback()
    await pool.close()


async def _create_test_member(
    conn,
    alpha_id: int,
    *,
    beta: float = 0.5,
    use_residual: bool = True,
    delta: float = 0.5,
    h: float = 10.0,
    mu0: float = 0.01,
    sigma0: float = 0.02,
    admitted_on: dt.date = dt.date(2026, 11, 1),
) -> int:
    await conn.execute(
        """
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES ($1, $2, $3, $4)
        ON CONFLICT (id) DO NOTHING
        """,
        alpha_id + 10000,
        f"u_cusum_{alpha_id}",
        f"u_cusum_{alpha_id}@example.com",
        f"kc_{alpha_id}",
    )
    await conn.execute(
        """
        INSERT INTO research.alpha (id, user_id, name, expression, settings)
        VALUES ($1, $2, $3, $4, '{}')
        ON CONFLICT (id) DO NOTHING
        """,
        alpha_id,
        alpha_id + 10000,
        f"alpha_cusum_{alpha_id}",
        f"rank(close) + {alpha_id}",
    )
    await conn.execute(
        """
        INSERT INTO pool.member (alpha_id, admitted_on, left_on, left_reason)
        VALUES ($1, $2, NULL, NULL)
        ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL, left_reason = NULL
        """,
        alpha_id,
        admitted_on,
    )
    params = StopParams(
        mu=mu0,
        sigma=sigma0,
        tuw_alpha=5.0,
        beta=beta,
        mu0=mu0,
        sigma0=sigma0,
        delta=delta,
        h=h,
        use_residual=use_residual,
    )
    await write_stop_params(conn, alpha_id, params, admitted_on)
    return alpha_id


async def _seed_day(
    conn,
    aid: int,
    d: dt.date,
    *,
    daily_pnl: float,
    mega_pnl: float | None = None,
    weight: float = 0.1,
) -> None:
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        d,
    )
    await conn.execute(
        """
        INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, weight)
        VALUES ($1, $2, '{}'::jsonb, $3)
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET weight = EXCLUDED.weight
        """,
        aid,
        d,
        weight,
    )
    await conn.execute(
        """
        INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
        VALUES ($1, $2, $3)
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
        """,
        aid,
        d,
        daily_pnl,
    )
    if mega_pnl is not None:
        await conn.execute(
            """
            INSERT INTO pool.mega_alpha_tracking (trade_date, daily_pnl)
            VALUES ($1, $2)
            ON CONFLICT (trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
            """,
            d,
            mega_pnl,
        )


@pytest.mark.asyncio
async def test_missing_mega_day_defers_not_zero(conn):
    aid = await _create_test_member(conn, 97001, beta=0.5, use_residual=True)
    d0 = dt.date(2026, 11, 1)
    d1 = dt.date(2026, 11, 2)
    d2 = dt.date(2026, 11, 3)
    d3 = dt.date(2026, 11, 4)

    await _seed_day(conn, aid, d0, daily_pnl=0.0, mega_pnl=0.0)
    await _seed_day(conn, aid, d1, daily_pnl=100.0, mega_pnl=500.0)
    await _seed_day(conn, aid, d2, daily_pnl=200.0, mega_pnl=None)
    await _seed_day(conn, aid, d3, daily_pnl=300.0, mega_pnl=500.0)

    res = await run_pool_stop(conn, d3, "build_test")

    c_rows = await conn.fetch(
        "SELECT trade_date, s FROM pool.alpha_cusum WHERE alpha_id = $1 ORDER BY trade_date ASC",
        aid,
    )
    assert len(c_rows) == 1
    assert c_rows[0]["trade_date"] == d1
    assert c_rows[0]["s"] is not None


@pytest.mark.asyncio
async def test_late_mega_row_recomputes(conn):
    aid = await _create_test_member(conn, 97002, beta=0.5, use_residual=True)
    d0 = dt.date(2026, 11, 1)
    d1 = dt.date(2026, 11, 2)
    d2 = dt.date(2026, 11, 3)
    d3 = dt.date(2026, 11, 4)

    await _seed_day(conn, aid, d0, daily_pnl=0.0, mega_pnl=0.0)
    await _seed_day(conn, aid, d1, daily_pnl=100.0, mega_pnl=500.0)
    await _seed_day(conn, aid, d2, daily_pnl=200.0, mega_pnl=None)
    await _seed_day(conn, aid, d3, daily_pnl=300.0, mega_pnl=600.0)

    await run_pool_stop(conn, d3, "build_test")
    c_1 = await conn.fetch("SELECT trade_date FROM pool.alpha_cusum WHERE alpha_id = $1", aid)
    assert len(c_1) == 1

    await conn.execute(
        "INSERT INTO pool.mega_alpha_tracking (trade_date, daily_pnl) VALUES ($1, $2)",
        d2,
        400.0,
    )

    await run_pool_stop(conn, d3, "build_test")
    c_rows = await conn.fetch(
        "SELECT trade_date, s FROM pool.alpha_cusum WHERE alpha_id = $1 ORDER BY trade_date ASC",
        aid,
    )
    assert len(c_rows) == 3
    assert [r["trade_date"] for r in c_rows] == [d1, d2, d3]


@pytest.mark.asyncio
async def test_late_tracking_row_recomputes(conn):
    aid = await _create_test_member(conn, 97003, beta=0.0, use_residual=False)
    d0 = dt.date(2026, 11, 1)
    d1 = dt.date(2026, 11, 2)
    d2 = dt.date(2026, 11, 3)
    d3 = dt.date(2026, 11, 4)

    await _seed_day(conn, aid, d0, daily_pnl=0.0)
    await _seed_day(conn, aid, d1, daily_pnl=100.0)
    await _seed_day(conn, aid, d3, daily_pnl=300.0)

    await run_pool_stop(conn, d3, "build_test")
    c_1 = await conn.fetch(
        "SELECT trade_date, s FROM pool.alpha_cusum WHERE alpha_id = $1 ORDER BY trade_date ASC", aid
    )
    assert [r["trade_date"] for r in c_1] == [d1, d3]
    s_d3_jump = float(c_1[1]["s"])

    await _seed_day(conn, aid, d2, daily_pnl=200.0)

    await run_pool_stop(conn, d3, "build_test")
    c_2 = await conn.fetch(
        "SELECT trade_date, s FROM pool.alpha_cusum WHERE alpha_id = $1 ORDER BY trade_date ASC", aid
    )
    assert [r["trade_date"] for r in c_2] == [d1, d2, d3]
    assert c_2[1]["trade_date"] == d2
    assert float(c_2[2]["s"]) != s_d3_jump


@pytest.mark.asyncio
async def test_result_independent_of_arrival_order(conn):
    aid_in_order = await _create_test_member(conn, 97004, beta=0.0, use_residual=False)
    aid_out_of_order = await _create_test_member(conn, 97005, beta=0.0, use_residual=False)

    d0 = dt.date(2026, 11, 1)
    d1 = dt.date(2026, 11, 2)
    d2 = dt.date(2026, 11, 3)
    d3 = dt.date(2026, 11, 4)

    await _seed_day(conn, aid_in_order, d0, daily_pnl=0.0)
    await _seed_day(conn, aid_in_order, d1, daily_pnl=100.0)
    await _seed_day(conn, aid_in_order, d2, daily_pnl=200.0)
    await _seed_day(conn, aid_in_order, d3, daily_pnl=300.0)
    await run_pool_stop(conn, d3, "build_test")

    await _seed_day(conn, aid_out_of_order, d0, daily_pnl=0.0)
    await _seed_day(conn, aid_out_of_order, d1, daily_pnl=100.0)
    await _seed_day(conn, aid_out_of_order, d3, daily_pnl=300.0)
    await run_pool_stop(conn, d3, "build_test")

    await _seed_day(conn, aid_out_of_order, d2, daily_pnl=200.0)
    await run_pool_stop(conn, d3, "build_test")

    rows1 = await conn.fetch(
        "SELECT trade_date, s FROM pool.alpha_cusum WHERE alpha_id = $1 ORDER BY trade_date ASC",
        aid_in_order,
    )
    rows2 = await conn.fetch(
        "SELECT trade_date, s FROM pool.alpha_cusum WHERE alpha_id = $1 ORDER BY trade_date ASC",
        aid_out_of_order,
    )

    assert len(rows1) == len(rows2) == 3
    for r1, r2 in zip(rows1, rows2):
        assert r1["trade_date"] == r2["trade_date"]
        assert pytest.approx(float(r1["s"]), rel=1e-6) == float(r2["s"])


@pytest.mark.asyncio
async def test_beta_zero_unaffected_by_missing_mega(conn):
    aid = await _create_test_member(conn, 97006, beta=0.0, use_residual=False)
    d0 = dt.date(2026, 11, 1)
    d1 = dt.date(2026, 11, 2)
    d2 = dt.date(2026, 11, 3)

    await _seed_day(conn, aid, d0, daily_pnl=0.0)
    await _seed_day(conn, aid, d1, daily_pnl=100.0, mega_pnl=None)
    await _seed_day(conn, aid, d2, daily_pnl=200.0, mega_pnl=None)

    await run_pool_stop(conn, d2, "build_test")

    c_rows = await conn.fetch(
        "SELECT trade_date, s FROM pool.alpha_cusum WHERE alpha_id = $1 ORDER BY trade_date ASC",
        aid,
    )
    assert len(c_rows) == 2
    assert [r["trade_date"] for r in c_rows] == [d1, d2]
