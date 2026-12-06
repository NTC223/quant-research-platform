import datetime as dt
import json
import os
import uuid
import pytest
import pytest_asyncio

from app.db.pnl import load_self_correlation_pool
from app.db.pool import SEARCH_PATH, create_pool

TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test")
DSN = f"postgresql://alpha:alpha_password@localhost:5432/{TEST_DB}"
WINDOW = (dt.date(2020, 1, 1), dt.date(2024, 1, 1))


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


async def _create_user(conn, username: str) -> int:
    return await conn.fetchval(
        """
        INSERT INTO users (email, username)
        VALUES ($1, $2)
        RETURNING id
        """,
        f"{username}@example.com",
        username,
    )


async def _create_alpha(conn, user_id: int, name: str) -> int:
    return await conn.fetchval(
        """
        INSERT INTO research.alpha (user_id, name, expression, settings)
        VALUES ($1, $2, 'rank(close) + ' || $2, '{}')
        RETURNING id
        """,
        user_id,
        name,
    )


async def _create_run(
    conn,
    alpha_id: int,
    trigger_type: str = "manual",
    universe: str = "TOP1000",
) -> int:
    if universe:
        await conn.execute(
            "UPDATE research.alpha SET settings = jsonb_set(COALESCE(settings, '{}'::jsonb), '{universe}', to_jsonb($2::text)) WHERE id = $1",
            alpha_id, universe,
        )
    return await conn.fetchval(
        """
        INSERT INTO alpha_runs (
            alpha_id, trigger_type, status
        )
        VALUES ($1, $2, 'success')
        RETURNING id
        """,
        alpha_id,
        trigger_type,
    )


async def _create_backtest_info(
    conn,
    run_id: int,
    alpha_id: int,
    dates: list[str],
    values: list[float],
    sharpe: float = 1.5,
    returns: float = 0.1,
    turnover: float = 0.2,
    fitness: float = 1.0,
    margin: float = 0.001,
) -> int:
    daily_returns_json = json.dumps({"dates": dates, "values": values})
    return await conn.fetchval(
        """
        INSERT INTO research.run_result (
            run_id, sharpe, returns, turnover, fitness, margin, daily_returns
        )
        VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb)
        RETURNING run_id
        """,
        run_id,
        sharpe,
        returns,
        turnover,
        fitness,
        margin,
        daily_returns_json,
    )


async def _submit_alpha(conn, alpha_id: int, run_id: int) -> None:
    await conn.execute(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, updated_at
        ) VALUES ($1, now(), $2, $3, 'is', now())
        """,
        alpha_id,
        uuid.uuid4(),
        run_id,
    )


@pytest.mark.asyncio
async def test_pool_reads_pinned_run_not_newer_rerun(conn):
    user_id = await _create_user(conn, "u_pinned_test")
    alpha_1 = await _create_alpha(conn, user_id, "alpha_submitted")

    r1 = await _create_run(conn, alpha_1, trigger_type="manual", universe="TOP1000")
    await _create_backtest_info(
        conn, r1, alpha_1,
        dates=["2021-01-04", "2021-01-05"], values=[100.0, 200.0],
        sharpe=1.5,
    )
    await _submit_alpha(conn, alpha_1, r1)

    r2 = await _create_run(conn, alpha_1, trigger_type="manual", universe="TOP1000")
    await _create_backtest_info(
        conn, r2, alpha_1,
        dates=["2021-01-04", "2021-01-05"], values=[300.0, 400.0],
        sharpe=2.5,
    )

    r3 = await _create_run(conn, alpha_1, trigger_type="os_validation", universe="TOP1000")
    await _create_backtest_info(
        conn, r3, alpha_1,
        dates=["2021-01-04", "2021-01-05"], values=[500.0, 600.0],
        sharpe=3.5,
    )

    alpha_cand = await _create_alpha(conn, user_id, "alpha_candidate")

    pool = await load_self_correlation_pool(
        conn, user_id=user_id, exclude_alpha_id=alpha_cand, window=WINDOW,
    )

    assert len(pool) == 1
    assert pool[0]["alpha_id"] == alpha_1
    assert pool[0]["alpha_name"] == "alpha_submitted"
    assert pool[0]["universe"] == "TOP1000"
    assert pool[0]["sharpe"] == 1.5
    assert pool[0]["pnl"]["pnl"].to_list() == [100.0, 200.0]


@pytest.mark.asyncio
async def test_pool_excludes_unsubmitted_and_other_users(conn):
    user_1 = await _create_user(conn, "u1_pool")
    user_2 = await _create_user(conn, "u2_pool")

    alpha_sub1 = await _create_alpha(conn, user_1, "alpha_sub1")
    r_sub1 = await _create_run(conn, alpha_sub1, trigger_type="manual", universe="TOP1000")
    await _create_backtest_info(
        conn, r_sub1, alpha_sub1,
        dates=["2021-01-04"], values=[10.0], sharpe=1.2,
    )
    await _submit_alpha(conn, alpha_sub1, r_sub1)

    alpha_unsub = await _create_alpha(conn, user_1, "alpha_unsub")
    r_unsub = await _create_run(conn, alpha_unsub, trigger_type="manual", universe="TOP1000")
    await _create_backtest_info(
        conn, r_unsub, alpha_unsub,
        dates=["2021-01-04"], values=[20.0], sharpe=1.8,
    )

    alpha_u2 = await _create_alpha(conn, user_2, "alpha_u2")
    r_u2 = await _create_run(conn, alpha_u2, trigger_type="manual", universe="TOP1000")
    await _create_backtest_info(
        conn, r_u2, alpha_u2,
        dates=["2021-01-04"], values=[30.0], sharpe=2.0,
    )
    await _submit_alpha(conn, alpha_u2, r_u2)

    alpha_cand = await _create_alpha(conn, user_1, "alpha_candidate")

    pool = await load_self_correlation_pool(
        conn, user_id=user_1, exclude_alpha_id=alpha_cand, window=WINDOW,
    )

    assert len(pool) == 1
    assert pool[0]["alpha_id"] == alpha_sub1
    assert pool[0]["alpha_name"] == "alpha_sub1"
