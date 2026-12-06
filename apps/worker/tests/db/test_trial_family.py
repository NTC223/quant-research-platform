import datetime as dt
import json
import os
import uuid
import pytest
import pytest_asyncio

from app.db.pool import SEARCH_PATH, create_pool
from app.db.pnl import load_trial_family, pending_trial_runs
from app.services.pipeline_checks import score_stage2
from app.services.stage2 import StageDeferred, run_stage2
from app.services.universe_registry import get_universe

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


def _make_weekdays(start: dt.date, count: int) -> list[dt.date]:
    days: list[dt.date] = []
    curr = start
    while len(days) < count:
        if curr.weekday() < 5:
            days.append(curr)
        curr += dt.timedelta(days=1)
    return days


class FakeBacktestService:
    def __init__(
        self,
        conn,
        *,
        dates: list[dt.date],
        pnl: list[float],
        sharpe: float = 1.8,
        returns: float = 0.2,
        anchor_date: dt.date | None = None,
        os_start_date: dt.date = dt.date(2025, 1, 2),
        os_end_date: dt.date = dt.date(2025, 12, 31),
    ):
        self.conn = conn
        self.dates = dates
        self.pnl = pnl
        self.sharpe = sharpe
        self.returns = returns
        self.anchor_date = anchor_date or os_end_date
        self.os_start_date = os_start_date
        self.os_end_date = os_end_date
        self.called = False

    async def execute_os(
        self, run_id: int, artifact: dict, settings: dict, build_id: str, progress_callback=None,
        meter=None,
    ) -> dict:
        self.called = True
        payload = {
            "dates": [d.isoformat() for d in self.dates],
            "values": self.pnl,
        }
        await self.conn.execute(
            """
            UPDATE alpha_runs
            SET anchor_date = $2
            WHERE id = $1
            """,
            run_id,
            self.os_end_date,
        )
        await self.conn.execute(
            """
            INSERT INTO research.run_result (run_id, daily_returns, sharpe, returns)
            VALUES ($1, $2::jsonb, $3, $4)
            ON CONFLICT (run_id) DO UPDATE SET daily_returns = $2::jsonb, sharpe = $3, returns = $4
            """,
            run_id,
            json.dumps(payload),
            self.sharpe,
            self.returns,
        )
        await self.conn.execute(
            "UPDATE alpha_runs SET status = 'success', updated_at = now() WHERE id = $1",
            run_id,
        )
        return {
            "sharpe": self.sharpe,
            "returns": self.returns,
            "anchor_date": self.anchor_date,
            "os_start_date": self.os_start_date,
            "os_end_date": self.os_end_date,
            "trading_days": self.dates,
        }


async def _setup_alpha_fixture(
    conn,
    *,
    is_dates: list[dt.date],
    is_returns: list[float],
    is_sharpe: float = 1.5,
    user_id: int | None = None,
    trigger_type: str = "manual",
) -> tuple[int, int, int]:
    if user_id is None:
        user_id = await conn.fetchval(
            "INSERT INTO users (email, username, keycloak_id) "
            "VALUES ($1, $2, $3) RETURNING id",
            f"user_{uuid.uuid4().hex[:8]}@example.com",
            f"user_{uuid.uuid4().hex[:8]}",
            str(uuid.uuid4()),
        )
    artifact = {
        "dsl_version": "v1",
        "operator_registry_version": "v1",
        "dependencies": {"fields": ["close"]},
        "dag": {"outputs": {"alpha": "n1"}, "nodes": {}},
    }
    wrapped = {"artifact": artifact, "is_valid": True}
    alpha_id = await conn.fetchval(
        "INSERT INTO research.alpha (user_id, name, expression, compiled_artifact, settings) "
        "VALUES ($1, 'alpha-dsr-test', 'rank(close)', $2, '{}') RETURNING id",
        user_id,
        json.dumps(wrapped),
    )
    is_start_date = is_dates[0]
    is_end_date = is_dates[-1]
    anchor_date = dt.date(is_end_date.year + 3, is_end_date.month, min(is_end_date.day, 28))
    is_run_id = await conn.fetchval(
        "INSERT INTO alpha_runs (alpha_id, trigger_type, status, job_id, anchor_date, data_build_id) "
        "VALUES ($1, $2, 'success', $3, $4, 'BUILD_IS_2024') RETURNING id",
        alpha_id,
        trigger_type,
        str(uuid.uuid4()),
        anchor_date,
    )
    await conn.execute(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, updated_at
        ) VALUES ($1, now(), gen_random_uuid(), $2, 'os', now())
        """,
        alpha_id,
        is_run_id,
    )
    is_payload = {
        "dates": [d.isoformat() for d in is_dates],
        "values": is_returns,
    }
    await conn.execute(
        """
        INSERT INTO research.run_result (run_id, daily_returns, sharpe, returns)
        VALUES ($1, $2::jsonb, $3, $4)
        ON CONFLICT (run_id) DO UPDATE SET daily_returns = $2::jsonb, sharpe = $3, returns = $4
        """,
        is_run_id,
        json.dumps(is_payload),
        is_sharpe,
        0.25,
    )
    return user_id, alpha_id, is_run_id


@pytest.mark.asyncio
async def test_pending_manual_run_defers_scoring(conn):
    is_dates = _make_weekdays(dt.date(2024, 1, 2), 250)
    is_pnl = [10.0 + (i % 5) for i in range(250)]
    os_dates = _make_weekdays(dt.date(2025, 1, 2), 100)
    os_pnl = [5.0 + (i % 3) for i in range(100)]

    user_id, alpha_id, is_run_id = await _setup_alpha_fixture(
        conn, is_dates=is_dates, is_returns=is_pnl, is_sharpe=1.6
    )

    sub_row = await conn.fetchrow(
        "SELECT id, submitted_at, os_deferred_since FROM research.alpha_submission WHERE alpha_id = $1",
        alpha_id,
    )
    assert sub_row["os_deferred_since"] is None
    submitted_at = sub_row["submitted_at"]

    anchor_date = dt.date(is_dates[-1].year + 3, is_dates[-1].month, min(is_dates[-1].day, 28))
    pending_run_id = await conn.fetchval(
        """
        INSERT INTO alpha_runs (alpha_id, trigger_type, status, job_id, created_at)
        VALUES ($1, 'manual', 'running', $2, $3)
        RETURNING id
        """,
        alpha_id,
        str(uuid.uuid4()),
        submitted_at - dt.timedelta(minutes=2),
    )

    pending = await pending_trial_runs(conn, user_id, submitted_at, anchor_date.year)
    assert pending == [pending_run_id]

    svc = FakeBacktestService(conn, dates=os_dates, pnl=os_pnl)
    u = get_universe("TOP3000")

    with pytest.raises(StageDeferred) as exc_info:
        await run_stage2(
            conn,
            svc,
            alpha_id=alpha_id,
            job_id=str(uuid.uuid4()),
            is_run_id=is_run_id,
            settings={"universe": "TOP3000"},
            universe=u,
        )

    assert exc_info.value.retry_after_s > 0
    assert svc.called is False

    updated_sub = await conn.fetchrow(
        "SELECT os_deferred_since FROM research.alpha_submission WHERE id = $1",
        sub_row["id"],
    )
    assert updated_sub["os_deferred_since"] is not None


@pytest.mark.asyncio
async def test_rescore_after_run_finishes_same_m_and_dsr(conn):
    is_dates = _make_weekdays(dt.date(2024, 1, 2), 250)
    is_pnl = [10.0 + (i % 5) for i in range(250)]
    os_dates = _make_weekdays(dt.date(2025, 1, 2), 100)
    os_pnl = [5.0 + (i % 3) for i in range(100)]

    user_id, alpha_id, is_run_id = await _setup_alpha_fixture(
        conn, is_dates=is_dates, is_returns=is_pnl, is_sharpe=1.6
    )

    sub_row = await conn.fetchrow(
        "SELECT id, submitted_at FROM research.alpha_submission WHERE alpha_id = $1",
        alpha_id,
    )
    submitted_at = sub_row["submitted_at"]

    anchor_date = dt.date(is_dates[-1].year + 3, is_dates[-1].month, min(is_dates[-1].day, 28))
    pending_run_id = await conn.fetchval(
        """
        INSERT INTO alpha_runs (alpha_id, trigger_type, status, job_id, created_at)
        VALUES ($1, 'manual', 'running', $2, $3)
        RETURNING id
        """,
        alpha_id,
        str(uuid.uuid4()),
        submitted_at - dt.timedelta(minutes=2),
    )

    svc = FakeBacktestService(conn, dates=os_dates, pnl=os_pnl)
    u = get_universe("TOP3000")

    with pytest.raises(StageDeferred):
        await run_stage2(
            conn,
            svc,
            alpha_id=alpha_id,
            job_id=str(uuid.uuid4()),
            is_run_id=is_run_id,
            settings={"universe": "TOP3000"},
            universe=u,
        )

    await conn.execute(
        """
        UPDATE alpha_runs SET status = 'success', anchor_date = $2, updated_at = now() WHERE id = $1
        """,
        pending_run_id,
        anchor_date,
    )
    ret_payload = {
        "dates": [d.isoformat() for d in is_dates],
        "values": [8.0 + (i % 4) for i in range(250)],
    }
    await conn.execute(
        """
        INSERT INTO research.run_result (run_id, daily_returns, sharpe, returns)
        VALUES ($1, $2::jsonb, $3, $4)
        ON CONFLICT (run_id) DO UPDATE SET daily_returns = $2::jsonb, sharpe = $3, returns = $4
        """,
        pending_run_id,
        json.dumps(ret_payload),
        1.4,
        0.18,
    )

    svc2 = FakeBacktestService(conn, dates=os_dates, pnl=os_pnl)
    res1 = await run_stage2(
        conn,
        svc2,
        alpha_id=alpha_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000"},
        universe=u,
    )
    dsr_chk1 = next(c for c in res1.checks if c["name"] == "DSR")
    m1 = dsr_chk1["detail"]["m_trials"]
    dsr1 = dsr_chk1["value"]
    trials1 = dsr_chk1["detail"]["trial_run_ids"]

    sub_after = await conn.fetchrow(
        "SELECT os_deferred_since FROM research.alpha_submission WHERE id = $1",
        sub_row["id"],
    )
    assert sub_after["os_deferred_since"] is None

    svc3 = FakeBacktestService(conn, dates=os_dates, pnl=os_pnl)
    res2 = await run_stage2(
        conn,
        svc3,
        alpha_id=alpha_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000"},
        universe=u,
    )
    dsr_chk2 = next(c for c in res2.checks if c["name"] == "DSR")
    m2 = dsr_chk2["detail"]["m_trials"]
    dsr2 = dsr_chk2["value"]
    trials2 = dsr_chk2["detail"]["trial_run_ids"]

    assert m1 == m2
    assert dsr1 == dsr2
    assert trials1 == trials2
    assert pending_run_id in trials1
    assert is_run_id in trials1


@pytest.mark.asyncio
async def test_timeout_scores_and_records_excluded(conn):
    is_dates = _make_weekdays(dt.date(2024, 1, 2), 250)
    is_pnl = [10.0 + (i % 5) for i in range(250)]
    os_dates = _make_weekdays(dt.date(2025, 1, 2), 100)
    os_pnl = [5.0 + (i % 3) for i in range(100)]

    user_id, alpha_id, is_run_id = await _setup_alpha_fixture(
        conn, is_dates=is_dates, is_returns=is_pnl, is_sharpe=1.6
    )

    sub_row = await conn.fetchrow(
        "SELECT id, submitted_at FROM research.alpha_submission WHERE alpha_id = $1",
        alpha_id,
    )
    submitted_at = sub_row["submitted_at"]

    await conn.execute(
        "UPDATE research.alpha_submission SET os_deferred_since = now() - INTERVAL '31 minutes' WHERE id = $1",
        sub_row["id"],
    )

    anchor_date = dt.date(is_dates[-1].year + 3, is_dates[-1].month, min(is_dates[-1].day, 28))
    stuck_run_id = await conn.fetchval(
        """
        INSERT INTO alpha_runs (alpha_id, trigger_type, status, job_id, created_at)
        VALUES ($1, 'manual', 'running', $2, $3)
        RETURNING id
        """,
        alpha_id,
        str(uuid.uuid4()),
        submitted_at - dt.timedelta(minutes=5),
    )

    svc = FakeBacktestService(conn, dates=os_dates, pnl=os_pnl)
    u = get_universe("TOP3000")

    res = await run_stage2(
        conn,
        svc,
        alpha_id=alpha_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000"},
        universe=u,
    )
    assert svc.called is True
    dsr_chk = next(c for c in res.checks if c["name"] == "DSR")
    assert dsr_chk["detail"]["excluded_unfinished_run_ids"] == [stuck_run_id]
    assert stuck_run_id not in dsr_chk["detail"]["trial_run_ids"]
    assert is_run_id in dsr_chk["detail"]["trial_run_ids"]

    sub_after = await conn.fetchrow(
        "SELECT os_deferred_since FROM research.alpha_submission WHERE id = $1",
        sub_row["id"],
    )
    assert sub_after["os_deferred_since"] is None, "Quá hạn 30 phút phải đặt os_deferred_since = NULL (M1)"


@pytest.mark.asyncio
async def test_no_pending_scores_immediately(conn):
    is_dates = _make_weekdays(dt.date(2024, 1, 2), 250)
    is_pnl = [10.0 + (i % 5) for i in range(250)]
    os_dates = _make_weekdays(dt.date(2025, 1, 2), 100)
    os_pnl = [5.0 + (i % 3) for i in range(100)]

    user_id, alpha_id, is_run_id = await _setup_alpha_fixture(
        conn, is_dates=is_dates, is_returns=is_pnl, is_sharpe=1.6
    )

    svc = FakeBacktestService(conn, dates=os_dates, pnl=os_pnl)
    u = get_universe("TOP3000")

    res = await run_stage2(
        conn,
        svc,
        alpha_id=alpha_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000"},
        universe=u,
    )
    assert svc.called is True
    dsr_chk = next(c for c in res.checks if c["name"] == "DSR")
    assert dsr_chk["detail"]["excluded_unfinished_run_ids"] == []
    assert dsr_chk["detail"]["trial_run_ids"] == [is_run_id]


@pytest.mark.asyncio
async def test_own_rule_resim_run_in_family(conn):
    is_dates = _make_weekdays(dt.date(2024, 1, 2), 250)
    is_pnl = [10.0 + (i % 5) for i in range(250)]
    os_dates = _make_weekdays(dt.date(2025, 1, 2), 100)
    os_pnl = [5.0 + (i % 3) for i in range(100)]

    user_id, alpha_id, is_run_id = await _setup_alpha_fixture(
        conn, is_dates=is_dates, is_returns=is_pnl, is_sharpe=1.6, trigger_type="rule_resim"
    )

    sub_row = await conn.fetchrow(
        "SELECT submitted_at FROM research.alpha_submission WHERE alpha_id = $1",
        alpha_id,
    )
    submitted_at = sub_row["submitted_at"]

    family_without_own = await load_trial_family(
        conn, user_id, submitted_at, anchor_date=dt.date(2023, 12, 31)
    )
    assert is_run_id not in [rid for rid, _ in family_without_own]

    family_with_own = await load_trial_family(
        conn, user_id, submitted_at, anchor_date=dt.date(2023, 12, 31), own_is_run_id=is_run_id
    )
    assert is_run_id in [rid for rid, _ in family_with_own]

    svc = FakeBacktestService(conn, dates=os_dates, pnl=os_pnl)
    u = get_universe("TOP3000")

    res = await run_stage2(
        conn,
        svc,
        alpha_id=alpha_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000"},
        universe=u,
    )
    dsr_chk = next(c for c in res.checks if c["name"] == "DSR")
    assert is_run_id in dsr_chk["detail"]["trial_run_ids"]
