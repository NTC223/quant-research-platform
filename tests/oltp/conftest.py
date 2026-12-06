import os
import subprocess

import pytest
import pytest_asyncio

TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test")
DSN = f"postgresql://alpha:alpha_password@localhost:5432/{TEST_DB}"


@pytest.fixture(scope="session", autouse=True)
def research_test_db():
    subprocess.run(["./scripts/ddl_check.sh", TEST_DB], check=True)


@pytest_asyncio.fixture
async def conn():
    from app.db.pool import SEARCH_PATH, create_pool

    pool = await create_pool(DSN, SEARCH_PATH)
    async with pool.acquire() as c:
        tx = c.transaction()
        await tx.start()
        try:
            yield c
        finally:
            await tx.rollback()
    await pool.close()


@pytest_asyncio.fixture
async def seeded_alpha(conn):
    import datetime as dt
    from app.db import alpha as alpha_repo
    from app.db import run_result as bi_repo
    from app.db import runs as runs_repo
    from app.db import users as users_repo

    u = await users_repo.create_user(
        conn, email="seeded@e.com", username="seeded_user"
    )
    a, _ = await alpha_repo.create_or_get_alpha(
        conn, user_id=u.id, name="seeded-alpha", tags=[],
        expression="close", settings={"universe": "STUB5"},
    )
    await conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on, frozen_at, left_on) VALUES ($1, CURRENT_DATE, now(), NULL) ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL",
        a.id,
    )

    run_manual = await runs_repo.create_run(
        conn, alpha_id=a.id, universe="STUB5",
        backtest_start_date=dt.date(2020, 1, 1), backtest_end_date=dt.date(2020, 12, 31),
        settings={}, trigger_type="manual",
    )
    await bi_repo.upsert_result(
        conn, run_id=run_manual.id, alpha_id=a.id,
        row={"sharpe": 0.0375, "is_gate": [{"name": "Sharpe", "status": "PASS"}]},
    )

    run_os = await runs_repo.create_run(
        conn, alpha_id=a.id, universe="STUB5",
        backtest_start_date=dt.date(2021, 1, 1), backtest_end_date=dt.date(2021, 12, 31),
        settings={}, trigger_type="os_validation",
    )
    await bi_repo.upsert_result(
        conn, run_id=run_os.id, alpha_id=a.id,
        row={"sharpe": -1.0069, "is_gate": [{"name": "Sharpe", "status": "PASS"}]},
    )

    return a.id


@pytest_asyncio.fixture
async def seeded_live_alpha(conn, seeded_alpha):
    await conn.execute(
        "UPDATE research.alpha_runs SET status='success'"
        " WHERE alpha_id=$1 AND trigger_type='os_validation'",
        seeded_alpha,
    )
    return seeded_alpha


