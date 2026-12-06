from datetime import date
import uuid

import pytest
import pytest_asyncio

from app.db import run_result as repo
from app.db import self_correlation as self_corr_repo


@pytest_asyncio.fixture
async def a_run(conn):
    from app.db import alpha as alpha_repo
    from app.db import runs as runs_repo
    from app.db import users as users_repo

    u = await users_repo.create_user(
        conn, email="run@e.com", username="run"
    )
    a, _ = await alpha_repo.create_or_get_alpha(
        conn, user_id=u.id, name="run-alpha", tags=[],
        expression="close", settings={},
    )
    return await runs_repo.create_run(
        conn, alpha_id=a.id, universe="SP500",
        backtest_start_date=date(2020, 1, 1), backtest_end_date=date(2020, 12, 31),
        settings={},
    )


@pytest.mark.asyncio
async def test_numeric_columns_come_back_as_float_not_decimal(conn, a_run):
    await repo.upsert(
        conn, run_id=a_run.id,
        row={"sharpe": 1.25},
    )
    res = await repo.get_by_run(conn, a_run.id)
    assert res is not None
    assert isinstance(res.sharpe, float)
    assert res.sharpe == 1.25


@pytest.mark.asyncio
async def test_jsonb_columns_come_back_as_objects(conn, a_run):
    await repo.upsert(
        conn, run_id=a_run.id,
        row={"is_gate": [{"name": "Sharpe", "status": "PASS"}]},
    )
    res = await repo.get_by_run(conn, a_run.id)
    assert res is not None
    assert res.is_gate[0]["name"] == "Sharpe"


@pytest.mark.asyncio
async def test_upsert_is_idempotent_per_run(conn, a_run):
    await repo.upsert(conn, run_id=a_run.id, row={"sharpe": 1.0})
    await repo.upsert(conn, run_id=a_run.id, row={"sharpe": 2.0})
    count = await conn.fetchval(
        "select count(*) from research.run_result where run_id = $1", a_run.id
    )
    assert count == 1
    assert (await repo.get_by_run(conn, a_run.id)).sharpe == 2.0


@pytest.mark.asyncio
async def test_latest_metrics_connected_to_alpha(conn, a_run):
    from app.db import alpha as alpha_repo
    from app.db import runs as runs_repo

    alpha_id = a_run.alpha_id

    alpha_before = await alpha_repo.get_alpha(conn, alpha_id)
    assert alpha_before.metrics is None

    await repo.upsert(
        conn, run_id=a_run.id,
        row={"sharpe": 1.5, "returns": 0.25, "mdd": 0.1},
    )

    alpha_after = await alpha_repo.get_alpha(conn, alpha_id)
    assert alpha_after.metrics is not None
    assert alpha_after.metrics.sharpe == 1.5
    assert alpha_after.metrics.returns == 0.25
    assert alpha_after.metrics.max_drawdown == 0.1

    run2 = await runs_repo.create_run(
        conn, alpha_id=alpha_id, universe="SP500",
        backtest_start_date=date(2020, 1, 1), backtest_end_date=date(2020, 12, 31),
        settings={},
    )
    await repo.upsert(
        conn, run_id=run2.id,
        row={"sharpe": 2.5, "returns": 0.35, "mdd": 0.05},
    )

    alpha_v2 = await alpha_repo.get_alpha(conn, alpha_id)
    assert alpha_v2.metrics.sharpe == 2.5


@pytest.mark.asyncio
async def test_upsert_rejects_unknown_column(conn, a_run):
    with pytest.raises(ValueError, match="cột không nằm trong whitelist"):
        await repo.upsert(
            conn, run_id=a_run.id,
            row={"unknown_col": 123},
        )


@pytest.mark.asyncio
async def test_self_corr_history_kept(conn, a_run):
    req1 = uuid.uuid4()
    req2 = uuid.uuid4()

    id1 = await self_corr_repo.record(
        conn, run_id=a_run.id, request_id=req1, max_corr=0.45, min_corr=-0.2,
        against_alpha_id=None, correlated_alphas=[], passed=True, error=None,
    )
    await conn.execute(
        "UPDATE research.self_correlation_check SET checked_at = NOW() - INTERVAL '10 seconds' WHERE id = $1",
        id1,
    )

    id2 = await self_corr_repo.record(
        conn, run_id=a_run.id, request_id=req2, max_corr=0.85, min_corr=0.1,
        against_alpha_id=None, correlated_alphas=[], passed=False, error="too correlated",
    )

    count = await conn.fetchval(
        "SELECT count(*) FROM research.self_correlation_check WHERE run_id = $1",
        a_run.id,
    )
    assert count == 2

    latest_rec = await self_corr_repo.latest(conn, a_run.id)
    assert latest_rec is not None
    assert latest_rec.id == id2
    assert latest_rec.request_id == req2
    assert latest_rec.passed is False
    assert latest_rec.max_corr == 0.85
    assert latest_rec.error == "too correlated"
