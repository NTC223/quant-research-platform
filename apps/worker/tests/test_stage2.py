import datetime as dt
import json
import os
import uuid
import pytest
import pytest_asyncio

from app.db.pool import SEARCH_PATH, create_pool
from app.services.universe_registry import UniverseSpec
from app.services.errors import PinnedBuildMissingError
from app.services.is_window import InsufficientHistoryError
from app.services.stage2 import Stage2Result, StageDeferred, run_stage2

TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test_os_p2t5")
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


import dataclasses
from app.services.universe_registry import UniverseSpec, get_universe


def _make_universe_spec(name: str = "TOP3000", **kw) -> UniverseSpec:
    spec = get_universe(name)
    if kw:
        return dataclasses.replace(spec, **kw)
    return spec


def _make_weekdays(start: dt.date, count: int) -> list[dt.date]:
    days: list[dt.date] = []
    curr = start
    while len(days) < count:
        if curr.weekday() < 5:
            days.append(curr)
        curr += dt.timedelta(days=1)
    return days


async def _seed_alpha_and_is_run(
    conn,
    *,
    status: str = "os_testing",
    is_end_date: dt.date = dt.date(2024, 12, 31),
    sharpe_is: float = 1.5,
    build_id: str = "BUILD_IS_2024",
) -> tuple[int, int]:
    u_key = str(uuid.uuid4())
    u_id = await conn.fetchval(
        "INSERT INTO users (email, username, keycloak_id) "
        "VALUES ($1, $2, $3) RETURNING id",
        f"user_{uuid.uuid4().hex[:8]}@example.com",
        f"user_{uuid.uuid4().hex[:8]}",
        u_key,
    )
    artifact = {
        "dsl_version": "v1",
        "operator_registry_version": "v1",
        "dependencies": {"fields": ["close"]},
        "dag": {"outputs": {"alpha": "n1"}, "nodes": {}},
    }
    parameters = {"artifact": artifact}
    v_id = await conn.fetchval(
        "INSERT INTO research.alpha (user_id, name, expression, compiled_artifact, settings) "
        "VALUES ($1, 'alpha-stage2-test', 'close', $2::jsonb, '{}'::jsonb) RETURNING id",
        u_id,
        json.dumps(parameters),
    )
    anchor_date = dt.date(is_end_date.year + 3, is_end_date.month, min(is_end_date.day, 28))
    is_run_id = await conn.fetchval(
        "INSERT INTO alpha_runs (alpha_id, trigger_type, status, job_id, anchor_date, data_build_id) "
        "VALUES ($1, 'manual', 'success', $2, $3, $4) RETURNING id",
        v_id,
        str(uuid.uuid4()),
        anchor_date,
        build_id,
    )
    sub_stage = "os" if status == "os_testing" else "is"
    await conn.execute(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, updated_at
        ) VALUES ($1, now(), gen_random_uuid(), $2, $3, now())
        """,
        v_id,
        is_run_id,
        sub_stage,
    )
    import numpy as np
    is_days = [d for d in _make_weekdays(dt.date(is_end_date.year, 1, 2), 300) if d <= is_end_date]
    if len(is_days) < 250:
        is_days = _make_weekdays(is_start_date, 250)
    n = len(is_days)
    rng = np.random.default_rng(0)
    if sharpe_is > 0:
        is_values = rng.normal(0.003, 0.01, n).tolist()
    else:
        is_values = rng.normal(0.0005, 0.01, n).tolist()
    await conn.execute(
        "INSERT INTO research.run_result (run_id, sharpe, returns, daily_returns) "
        "VALUES ($1, $2, 0.2, $3::jsonb)",
        is_run_id,
        sharpe_is,
        json.dumps({"dates": [d.isoformat() for d in is_days], "values": is_values}),
    )
    return v_id, is_run_id


class FakeBacktestService:
    def __init__(
        self,
        conn,
        *,
        dates: list[dt.date] | None = None,
        pnl: list[float] | None = None,
        sharpe: float = 1.8,
        returns: float = 0.2,
        anchor_date: dt.date | None = None,
        os_start_date: dt.date = dt.date(2025, 1, 2),
        os_end_date: dt.date = dt.date(2025, 12, 31),
        trading_days: list[dt.date] | None = None,
        exception_to_raise: Exception | None = None,
        usage=None,
    ):
        self.conn = conn
        self.usage = usage
        self.dates = dates or []
        self.pnl = pnl or []
        self.sharpe = sharpe
        self.returns = returns
        self.anchor_date = anchor_date or os_end_date
        self.os_start_date = os_start_date
        self.os_end_date = os_end_date
        self.trading_days = trading_days or self.dates
        self.exception_to_raise = exception_to_raise
        self.calls = 0

    async def execute_os(
        self, run_id: int, artifact: dict, settings: dict, build_id: str, progress_callback=None,
        meter=None,
    ) -> dict:
        self.calls += 1
        if meter is not None and self.usage is not None:
            meter.add(self.usage)
        if self.exception_to_raise:
            raise self.exception_to_raise

        payload = {
            "dates": [d.isoformat() for d in self.dates],
            "values": self.pnl,
        }
        await self.conn.execute(
            "UPDATE alpha_runs SET anchor_date = $2 WHERE id = $1",
            run_id,
            self.os_end_date,
        )
        await self.conn.execute(
            "INSERT INTO research.run_result (run_id, daily_returns, sharpe, returns) "
            "VALUES ($1, $2::jsonb, $3, $4) "
            "ON CONFLICT (run_id) DO UPDATE SET daily_returns = EXCLUDED.daily_returns, sharpe = EXCLUDED.sharpe, returns = EXCLUDED.returns",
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
            "trading_days": self.trading_days,
        }


@pytest.mark.asyncio
async def test_survivor_stays_os_testing_with_success_run(conn):
    v_id, is_run_id = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    trading_days = _make_weekdays(dt.date(2020, 1, 1), 1500)
    os_days = [d for d in trading_days if dt.date(2025, 1, 2) <= d <= dt.date(2025, 12, 31)]
    pnl = [1000.0 + (i % 5) * 10.0 for i in range(len(os_days))]

    svc = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=pnl,
        sharpe=1.8,
        returns=0.25,
        os_start_date=dt.date(2025, 1, 2),
        os_end_date=dt.date(2025, 12, 31),
        trading_days=trading_days,
    )
    universe = _make_universe_spec()

    result = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000", "book_size": 10_000_000.0},
        universe=universe,
    )

    assert result.passed is True
    assert result.fail is None
    assert result.sharpe_os == 1.8
    assert result.sharpe_is == 1.5

    v_row = await conn.fetchrow("SELECT ast.state AS status, sub.reason->'retire_reason' AS retire_reason FROM research.alpha_state ast LEFT JOIN research.alpha_submission sub ON sub.id = ast.last_submission_id WHERE ast.alpha_id = $1", v_id)
    assert v_row["status"] == "os_testing"
    assert v_row["retire_reason"] is None

    run_row = await conn.fetchrow("SELECT status FROM alpha_runs WHERE id = $1", result.os_run_id)
    assert run_row["status"] == "success"


@pytest.mark.asyncio
async def test_dsr_failure_decommissions(conn):
    v_id, is_run_id = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=0.0)

    import numpy as np
    rng = np.random.default_rng(42)
    os_days = _make_weekdays(dt.date(2025, 1, 2), 250)
    pnl = (rng.normal(loc=0.0005, scale=0.01, size=250)).tolist()

    svc = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=pnl,
        sharpe=0.5,
        returns=0.05,
        os_start_date=dt.date(2025, 1, 2),
        os_end_date=os_days[-1],
    )
    universe = _make_universe_spec()

    result = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000", "book_size": 10_000_000.0},
        universe=universe,
    )

    assert result.passed is False
    assert result.fail is None

    sub_row = await conn.fetchrow(
        "SELECT reason->'retire_reason' AS retire_reason, updated_at FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1",
        v_id,
    )
    assert sub_row["updated_at"] is not None
    reason = json.loads(sub_row["retire_reason"]) if isinstance(sub_row["retire_reason"], str) else sub_row["retire_reason"]
    assert reason["stage"] == "os_testing"
    assert reason["check"] == "DSR"
    assert reason["value"] < 0.95
    assert reason["threshold"] == 0.95


@pytest.mark.asyncio
async def test_os_sharpe_non_positive_decommissions(conn):
    v_id, is_run_id = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    trading_days = _make_weekdays(dt.date(2020, 1, 1), 1500)
    os_days = [d for d in trading_days if dt.date(2025, 1, 2) <= d <= dt.date(2025, 3, 31)]
    pnl = [-100.0] * len(os_days)

    svc = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=pnl,
        sharpe=-0.5,
        returns=-0.05,
        os_start_date=dt.date(2025, 1, 2),
        os_end_date=dt.date(2025, 3, 31),
        trading_days=trading_days,
    )
    universe = _make_universe_spec()

    result = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000", "book_size": 10_000_000.0},
        universe=universe,
    )

    assert result.passed is False
    assert result.fail is None

    sub_row = await conn.fetchrow(
        "SELECT reason->'retire_reason' AS retire_reason, updated_at FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1",
        v_id,
    )
    assert sub_row["updated_at"] is not None
    reason = json.loads(sub_row["retire_reason"]) if isinstance(sub_row["retire_reason"], str) else sub_row["retire_reason"]
    assert reason["stage"] == "os_testing"
    assert reason["check"] == "OS_SHARPE_POSITIVE"
    assert 0.0 <= reason["value"] <= 0.5
    assert reason["threshold"] == 0.5


@pytest.mark.asyncio
async def test_insufficient_history_is_technical_error_not_decommission(conn):
    v_id, is_run_id = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    svc = FakeBacktestService(
        conn,
        exception_to_raise=InsufficientHistoryError("Lịch sử không đủ"),
    )
    universe = _make_universe_spec()

    with pytest.raises(InsufficientHistoryError):
        await run_stage2(
            conn,
            svc,
            alpha_id=v_id,
            job_id=str(uuid.uuid4()),
            is_run_id=is_run_id,
            settings={"universe": "TOP3000", "book_size": 10_000_000.0},
            universe=universe,
        )

    v_row = await conn.fetchrow("SELECT ast.state AS status, sub.reason->'retire_reason' AS retire_reason FROM research.alpha_state ast LEFT JOIN research.alpha_submission sub ON sub.id = ast.last_submission_id WHERE ast.alpha_id = $1", v_id)
    assert v_row["status"] == "os_testing"
    assert v_row["retire_reason"] is None


@pytest.mark.asyncio
async def test_frozen_window_invariant_violation_raises(conn):
    v_id, is_run_id = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    svc = FakeBacktestService(
        conn,
        os_start_date=dt.date(2024, 6, 1),
        os_end_date=dt.date(2025, 12, 31),
    )
    universe = _make_universe_spec()

    with pytest.raises(ValueError, match="Frozen window invariant"):
        await run_stage2(
            conn,
            svc,
            alpha_id=v_id,
            job_id=str(uuid.uuid4()),
            is_run_id=is_run_id,
            settings={"universe": "TOP3000", "book_size": 10_000_000.0},
            universe=universe,
        )

    v_row = await conn.fetchrow("SELECT ast.state AS status, sub.reason->'retire_reason' AS retire_reason FROM research.alpha_state ast LEFT JOIN research.alpha_submission sub ON sub.id = ast.last_submission_id WHERE ast.alpha_id = $1", v_id)
    assert v_row["status"] == "os_testing"
    assert v_row["retire_reason"] is None


@pytest.mark.asyncio
async def test_rerun_with_same_job_id_reuses_os_run_row(conn):
    v_id, is_run_id = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    trading_days = _make_weekdays(dt.date(2020, 1, 1), 1500)
    os_days = [d for d in trading_days if dt.date(2025, 1, 2) <= d <= dt.date(2025, 12, 31)]
    pnl = [1000.0 + (i % 5) * 10.0 for i in range(len(os_days))]

    svc = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=pnl,
        sharpe=1.8,
        returns=0.25,
        os_start_date=dt.date(2025, 1, 2),
        os_end_date=dt.date(2025, 12, 31),
        trading_days=trading_days,
    )
    universe = _make_universe_spec()
    same_job_id = str(uuid.uuid4())

    res1 = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=same_job_id,
        is_run_id=is_run_id,
        settings={"universe": "TOP3000", "book_size": 10_000_000.0},
        universe=universe,
    )
    res2 = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=same_job_id,
        is_run_id=is_run_id,
        settings={"universe": "TOP3000", "book_size": 10_000_000.0},
        universe=universe,
    )

    assert res1.os_run_id == res2.os_run_id
    count = await conn.fetchval(
        "SELECT count(*) FROM alpha_runs WHERE alpha_id = $1 AND trigger_type = 'os_validation'",
        v_id,
    )
    assert count == 1


@pytest.mark.asyncio
async def test_missing_pinned_build_is_technical_error(conn):
    v_id, is_run_id = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    svc = FakeBacktestService(
        conn,
        exception_to_raise=PinnedBuildMissingError("2026-01-01T00-00-00Z"),
    )
    universe = _make_universe_spec()

    with pytest.raises(PinnedBuildMissingError) as exc_info:
        await run_stage2(
            conn,
            svc,
            alpha_id=v_id,
            job_id=str(uuid.uuid4()),
            is_run_id=is_run_id,
            settings={"universe": "TOP3000", "book_size": 10_000_000.0},
            universe=universe,
        )

    assert exc_info.value.build_id == "2026-01-01T00-00-00Z"
    v_row = await conn.fetchrow("SELECT ast.state AS status, sub.reason->'retire_reason' AS retire_reason FROM research.alpha_state ast LEFT JOIN research.alpha_submission sub ON sub.id = ast.last_submission_id WHERE ast.alpha_id = $1", v_id)
    assert v_row["status"] == "os_testing"
    assert v_row["retire_reason"] is None


@pytest.mark.asyncio
async def test_os_check_equivalent_to_positive_sharpe(conn):
    import numpy as np

    trading_days = _make_weekdays(dt.date(2020, 1, 1), 1500)
    os_days = [d for d in trading_days if dt.date(2025, 1, 2) <= d <= dt.date(2025, 12, 31)]
    universe = _make_universe_spec()

    v_id1, is_run_id1 = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    rng = np.random.default_rng(123)
    pnl_pos = (rng.normal(loc=0.001, scale=0.01, size=len(os_days))).tolist()
    svc_pos = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=pnl_pos,
        sharpe=0.5,
        returns=0.05,
        os_start_date=dt.date(2025, 1, 2),
        os_end_date=dt.date(2025, 12, 31),
        trading_days=trading_days,
    )
    res_pos = await run_stage2(
        conn,
        svc_pos,
        alpha_id=v_id1,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id1,
        settings={"universe": "TOP3000"},
        universe=universe,
    )
    assert res_pos.passed is True
    check_pos = next(c for c in res_pos.checks if c["name"] == "OS_SHARPE_POSITIVE")
    assert check_pos["status"] == "pass"
    assert check_pos["value"] > 0.5
    assert check_pos["threshold"] == 0.5
    assert check_pos["detail"]["sharpe_os"] == 0.5
    assert check_pos["detail"]["t_os"] == len(os_days)

    v_id2, is_run_id2 = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    pnl_neg = (rng.normal(loc=-0.001, scale=0.01, size=len(os_days))).tolist()
    svc_neg = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=pnl_neg,
        sharpe=-0.5,
        returns=-0.05,
        os_start_date=dt.date(2025, 1, 2),
        os_end_date=dt.date(2025, 12, 31),
        trading_days=trading_days,
    )
    res_neg = await run_stage2(
        conn,
        svc_neg,
        alpha_id=v_id2,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id2,
        settings={"universe": "TOP3000"},
        universe=universe,
    )
    assert res_neg.passed is False
    check_neg = next(c for c in res_neg.checks if c["name"] == "OS_SHARPE_POSITIVE")
    assert check_neg["status"] == "fail"
    assert 0.0 <= check_neg["value"] <= 0.5
    assert check_neg["threshold"] == 0.5

    v_id3, is_run_id3 = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    pnl_const = [1000.0] * len(os_days)
    svc_const = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=pnl_const,
        sharpe=0.0,
        returns=0.0,
        os_start_date=dt.date(2025, 1, 2),
        os_end_date=dt.date(2025, 12, 31),
        trading_days=trading_days,
    )
    res_const = await run_stage2(
        conn,
        svc_const,
        alpha_id=v_id3,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id3,
        settings={"universe": "TOP3000"},
        universe=universe,
    )
    assert res_const.passed is False
    check_const = next(c for c in res_const.checks if c["name"] == "OS_SHARPE_POSITIVE")
    assert check_const["status"] == "fail"
    assert check_const["value"] == 0.5
    assert check_const["threshold"] == 0.5


@pytest.mark.asyncio
async def test_os_check_respects_config(conn, monkeypatch):
    import numpy as np
    import app.services.stage2 as stage2_mod
    from app.services.universe_registry import pool_spec

    real_spec = pool_spec()
    custom_spec = dataclasses.replace(real_spec, os_alive_confidence=0.8)
    monkeypatch.setattr(stage2_mod, "pool_spec", lambda *args, **kwargs: custom_spec)

    trading_days = _make_weekdays(dt.date(2020, 1, 1), 2000)
    os_days = [d for d in trading_days if dt.date(2025, 1, 2) <= d][:500]
    assert len(os_days) == 500

    v_id, is_run_id = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    rng = np.random.default_rng(42)
    pnl = (rng.normal(loc=0.000189, scale=0.01, size=500)).tolist()

    svc = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=pnl,
        sharpe=0.3,
        returns=0.06,
        os_start_date=os_days[0],
        os_end_date=os_days[-1],
        trading_days=trading_days,
    )
    universe = _make_universe_spec()

    result = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000"},
        universe=universe,
    )

    assert result.passed is False
    os_check = next(c for c in result.checks if c["name"] == "OS_SHARPE_POSITIVE")
    assert os_check["status"] == "fail"
    assert os_check["threshold"] == 0.8
    assert 0.5 < os_check["value"] < 0.8


def test_os_display_metrics_windows():
    import numpy as np
    from app.services.stage2 import os_display_metrics

    rng = np.random.default_rng(42)
    returns = rng.normal(0.001, 0.01, size=130)
    res = os_display_metrics(returns, sharpe_is=1.5, sharpe_os=1.2)

    assert isinstance(res["sharpe_60"], float)
    assert isinstance(res["sharpe_125"], float)
    assert res["sharpe_250"] is None
    assert res["sharpe_500"] is None

    expected_sharpe_60 = -1.5124053376321303
    assert res["sharpe_60"] == pytest.approx(expected_sharpe_60)

    assert res["os_is_ratio"] == pytest.approx(1.2 / 1.5)
    assert res["pre_close_sharpe"] is None
    assert res["pre_close_ratio"] is None


def test_os_display_ratio_none_when_is_zero():
    import numpy as np
    from app.services.stage2 import os_display_metrics

    returns = np.array([0.01] * 100, dtype=float)
    res = os_display_metrics(returns, sharpe_is=0.0, sharpe_os=1.2)
    assert res["os_is_ratio"] is None


def test_os_display_constant_tail_zero():
    import numpy as np
    from app.services.stage2 import os_display_metrics

    returns = np.concatenate([np.arange(40, dtype=float), np.full(60, 2.0)])
    res = os_display_metrics(returns, sharpe_is=1.0, sharpe_os=0.5)
    assert res["sharpe_60"] == 0.0


def _capture_health(monkeypatch):
    from app.services import stage2 as stage2_mod

    calls = []

    async def _rec(run_id, usage, outcome):
        calls.append((run_id, usage, outcome))

    monkeypatch.setattr(stage2_mod, "record_health_safely", _rec)
    return calls


@pytest.mark.asyncio
async def test_stage2_records_os_health_success(conn, monkeypatch):
    from app.services.resource_meter import Usage

    calls = _capture_health(monkeypatch)
    v_id, is_run_id = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    trading_days = _make_weekdays(dt.date(2020, 1, 1), 1500)
    os_days = [d for d in trading_days if dt.date(2025, 1, 2) <= d <= dt.date(2025, 12, 31)]
    pnl = [1000.0 + (i % 5) * 10.0 for i in range(len(os_days))]
    svc = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=pnl,
        sharpe=1.8,
        returns=0.25,
        trading_days=trading_days,
        usage=Usage(1.0, 1.0, 10.0),
    )

    result = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000", "book_size": 10_000_000.0},
        universe=_make_universe_spec(),
    )

    assert calls == [(result.os_run_id, Usage(1.0, 1.0, 10.0), "success")]


@pytest.mark.asyncio
async def test_stage2_records_os_health_on_failure(conn, monkeypatch):
    from app.services.isolated import SimulationTimeoutError
    from app.services.resource_meter import Usage

    calls = _capture_health(monkeypatch)
    v_id, is_run_id = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    job_id = str(uuid.uuid4())
    svc = FakeBacktestService(
        conn,
        exception_to_raise=SimulationTimeoutError("timeout"),
        usage=Usage(1.0, 1.0, 10.0),
    )

    with pytest.raises(SimulationTimeoutError):
        await run_stage2(
            conn,
            svc,
            alpha_id=v_id,
            job_id=job_id,
            is_run_id=is_run_id,
            settings={"universe": "TOP3000", "book_size": 10_000_000.0},
            universe=_make_universe_spec(),
        )

    os_run_id = await conn.fetchval("SELECT id FROM alpha_runs WHERE job_id = $1", job_id)
    assert os_run_id is not None
    assert calls == [(os_run_id, Usage(1.0, 1.0, 10.0), "timeout")]


@pytest.mark.asyncio
async def test_stage2_defers_when_manual_run_pending(conn):
    v_id, is_run_id = await _seed_alpha_and_is_run(conn, is_end_date=dt.date(2024, 12, 31), sharpe_is=1.5)
    user_id = await conn.fetchval("SELECT user_id FROM research.alpha WHERE id = $1", v_id)
    sub_row = await conn.fetchrow("SELECT submitted_at FROM research.alpha_submission WHERE alpha_id = $1", v_id)
    submitted_at = sub_row["submitted_at"]

    pending_run_id = await conn.fetchval(
        """
        INSERT INTO alpha_runs (alpha_id, trigger_type, status, job_id, created_at)
        VALUES ($1, 'manual', 'running', $2, $3)
        RETURNING id
        """,
        v_id,
        str(uuid.uuid4()),
        submitted_at - dt.timedelta(minutes=1),
    )

    job_id = str(uuid.uuid4())
    svc = FakeBacktestService(conn)

    with pytest.raises(StageDeferred) as exc_info:
        await run_stage2(
            conn,
            svc,
            alpha_id=v_id,
            job_id=job_id,
            is_run_id=is_run_id,
            settings={"universe": "TOP3000"},
            universe=_make_universe_spec(),
        )

    assert exc_info.value.retry_after_s > 0
    os_run_id = await conn.fetchval("SELECT id FROM alpha_runs WHERE job_id = $1", job_id)
    assert os_run_id is None

