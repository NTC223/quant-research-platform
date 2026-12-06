import datetime as dt
import json
import math
import os
import uuid
import numpy as np
import pytest
import pytest_asyncio

from app.db.pool import SEARCH_PATH, create_pool
from app.pool.sharpe_stats import daily_moments, psr
from app.services.stage2 import run_stage2
from app.services.universe_registry import get_universe

TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test_spec1")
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

    async def execute_os(
        self, run_id: int, artifact: dict, settings: dict, build_id: str, progress_callback=None,
        meter=None,
    ) -> dict:
        alpha_id = await self.conn.fetchval(
            "SELECT alpha_id FROM alpha_runs WHERE id = $1", run_id
        )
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
        "VALUES ($1, 'manual', 'success', $2, $3, 'BUILD_IS_2024') RETURNING id",
        alpha_id,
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
        "INSERT INTO research.run_result (run_id, sharpe, returns, daily_returns) "
        "VALUES ($1, $2, 0.2, $3::jsonb)",
        is_run_id,
        is_sharpe,
        json.dumps(is_payload),
    )
    return user_id, alpha_id, is_run_id


@pytest.mark.asyncio
async def test_dsr_pass_and_fail(conn):
    is_days = _make_weekdays(dt.date(2023, 1, 2), 250)
    os_days = _make_weekdays(dt.date(2024, 1, 2), 125)

    rng_pass = np.random.default_rng(42)
    is_pnl_pass = (rng_pass.normal(loc=0.002, scale=0.01, size=250)).tolist()
    os_pnl_pass = (rng_pass.normal(loc=0.002, scale=0.01, size=125)).tolist()

    u_id, v_id_pass, is_run_pass = await _setup_alpha_fixture(
        conn, is_dates=is_days, is_returns=is_pnl_pass
    )
    svc_pass = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=os_pnl_pass,
        sharpe=2.0,
        os_start_date=os_days[0],
        os_end_date=os_days[-1],
    )
    res_pass = await run_stage2(
        conn,
        svc_pass,
        alpha_id=v_id_pass,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_pass,
        settings={"universe": "TOP3000"},
        universe=get_universe("TOP3000"),
    )

    assert res_pass.passed is True
    dsr_check = next(c for c in res_pass.checks if c["name"] == "DSR")
    assert dsr_check["status"] == "pass"
    assert dsr_check["value"] >= 0.95

    rng_fail = np.random.default_rng(42)
    is_pnl_fail = (rng_fail.normal(loc=0.0005, scale=0.01, size=250)).tolist()
    os_pnl_fail = (rng_fail.normal(loc=0.0005, scale=0.01, size=125)).tolist()

    _, v_id_fail, is_run_fail = await _setup_alpha_fixture(
        conn, is_dates=is_days, is_returns=is_pnl_fail
    )
    svc_fail = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=os_pnl_fail,
        sharpe=0.5,
        os_start_date=os_days[0],
        os_end_date=os_days[-1],
    )
    res_fail = await run_stage2(
        conn,
        svc_fail,
        alpha_id=v_id_fail,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_fail,
        settings={"universe": "TOP3000"},
        universe=get_universe("TOP3000"),
    )

    assert res_fail.passed is False
    dsr_check_fail = next(c for c in res_fail.checks if c["name"] == "DSR")
    assert dsr_check_fail["status"] == "fail"
    assert dsr_check_fail["value"] < 0.95


@pytest.mark.asyncio
async def test_first_submit_m_le_1(conn):
    is_days = _make_weekdays(dt.date(2023, 1, 2), 250)
    os_days = _make_weekdays(dt.date(2024, 1, 2), 125)

    rng = np.random.default_rng(42)
    is_pnl = (rng.normal(loc=0.002, scale=0.01, size=250)).tolist()
    os_pnl = (rng.normal(loc=0.002, scale=0.01, size=125)).tolist()

    user_id, v_id, is_run_id = await _setup_alpha_fixture(
        conn, is_dates=is_days, is_returns=is_pnl
    )
    svc = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=os_pnl,
        sharpe=2.0,
        os_start_date=os_days[0],
        os_end_date=os_days[-1],
    )
    res = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000"},
        universe=get_universe("TOP3000"),
    )

    dsr_check = next(c for c in res.checks if c["name"] == "DSR")
    detail = dsr_check["detail"]

    assert detail["m_trials"] <= 1
    assert detail["v"] == 0.0
    assert detail["sr0"] == 0.0
    assert detail["k_clusters"] == 1
    assert detail["cluster_sizes"] == [1]

    expected_psr0 = psr(detail["sr"], 0.0, detail["t"], detail["skew"], detail["kurt"])
    assert dsr_check["value"] == pytest.approx(expected_psr0, abs=1e-9)


@pytest.mark.asyncio
async def test_os_sharpe_must_be_positive(conn):
    is_days = _make_weekdays(dt.date(2023, 1, 2), 250)
    os_days = _make_weekdays(dt.date(2024, 1, 2), 125)

    rng = np.random.default_rng(42)
    is_pnl = (rng.normal(loc=0.01, scale=0.005, size=250)).tolist()
    os_pnl = (rng.normal(loc=-0.005, scale=0.01, size=125)).tolist()

    _, v_id, is_run_id = await _setup_alpha_fixture(
        conn, is_dates=is_days, is_returns=is_pnl
    )
    svc = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=os_pnl,
        sharpe=-1.0,
        os_start_date=os_days[0],
        os_end_date=os_days[-1],
    )
    res = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000"},
        universe=get_universe("TOP3000"),
    )

    assert res.passed is False
    os_check = next(c for c in res.checks if c["name"] == "OS_SHARPE_POSITIVE")
    assert os_check["status"] == "fail"
    assert 0.0 <= os_check["value"] <= 0.5
    assert os_check["threshold"] == 0.5

    sub_row = await conn.fetchrow(
        "SELECT reason->'retire_reason' AS retire_reason FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1",
        v_id,
    )
    rr = json.loads(sub_row["retire_reason"]) if isinstance(sub_row["retire_reason"], str) else sub_row["retire_reason"]
    assert rr["check"] == "OS_SHARPE_POSITIVE"


@pytest.mark.asyncio
async def test_dsr_uses_is_series_only(conn):
    is_days = _make_weekdays(dt.date(2023, 1, 2), 250)
    warmup_days = _make_weekdays(dt.date(2023, 10, 1), 50)
    os_valid_days = _make_weekdays(dt.date(2024, 1, 2), 125)
    all_os_days = warmup_days + os_valid_days

    rng = np.random.default_rng(42)
    is_pnl = (rng.normal(loc=0.002, scale=0.01, size=250)).tolist()
    all_os_pnl = (rng.normal(loc=0.002, scale=0.01, size=len(all_os_days))).tolist()

    _, v_id, is_run_id = await _setup_alpha_fixture(
        conn, is_dates=is_days, is_returns=is_pnl
    )
    svc = FakeBacktestService(
        conn,
        dates=all_os_days,
        pnl=all_os_pnl,
        sharpe=2.0,
        os_start_date=dt.date(2024, 1, 2),
        os_end_date=os_valid_days[-1],
    )
    res = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000"},
        universe=get_universe("TOP3000"),
    )

    dsr_check = next(c for c in res.checks if c["name"] == "DSR")
    assert dsr_check["detail"]["t"] == 250


@pytest.mark.asyncio
async def test_decommission_reason_names_check(conn):
    is_days = _make_weekdays(dt.date(2023, 1, 2), 250)
    os_days = _make_weekdays(dt.date(2024, 1, 2), 125)

    rng_fail = np.random.default_rng(42)
    is_pnl_fail = (rng_fail.normal(loc=0.0005, scale=0.01, size=250)).tolist()
    os_pnl_fail = (rng_fail.normal(loc=0.0005, scale=0.01, size=125)).tolist()

    _, v_id_dsr, is_run_dsr = await _setup_alpha_fixture(
        conn, is_dates=is_days, is_returns=is_pnl_fail
    )
    svc_dsr = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=os_pnl_fail,
        sharpe=0.5,
        os_start_date=os_days[0],
        os_end_date=os_days[-1],
    )
    await run_stage2(
        conn,
        svc_dsr,
        alpha_id=v_id_dsr,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_dsr,
        settings={"universe": "TOP3000"},
        universe=get_universe("TOP3000"),
    )
    sub_row_dsr = await conn.fetchrow("SELECT reason->'retire_reason' AS retire_reason FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1", v_id_dsr)
    rr_dsr = json.loads(sub_row_dsr["retire_reason"]) if isinstance(sub_row_dsr["retire_reason"], str) else sub_row_dsr["retire_reason"]
    assert rr_dsr["stage"] == "os_testing"
    assert rr_dsr["check"] == "DSR"
    assert "sr" in rr_dsr
    assert "sr0" in rr_dsr

    rng_pass = np.random.default_rng(42)
    is_pnl_pass = (rng_pass.normal(loc=0.01, scale=0.005, size=250)).tolist()
    os_pnl_neg = (rng_pass.normal(loc=-0.005, scale=0.01, size=125)).tolist()

    _, v_id_os, is_run_os = await _setup_alpha_fixture(
        conn, is_dates=is_days, is_returns=is_pnl_pass
    )
    svc_os = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=os_pnl_neg,
        sharpe=-0.5,
        os_start_date=os_days[0],
        os_end_date=os_days[-1],
    )
    await run_stage2(
        conn,
        svc_os,
        alpha_id=v_id_os,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_os,
        settings={"universe": "TOP3000"},
        universe=get_universe("TOP3000"),
    )
    sub_row_os = await conn.fetchrow("SELECT reason->'retire_reason' AS retire_reason FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1", v_id_os)
    rr_os = json.loads(sub_row_os["retire_reason"]) if isinstance(sub_row_os["retire_reason"], str) else sub_row_os["retire_reason"]
    assert rr_os["stage"] == "os_testing"
    assert rr_os["check"] == "OS_SHARPE_POSITIVE"


@pytest.mark.asyncio
async def test_dsr_two_ideas_counted_as_two_clusters(conn):
    is_days = _make_weekdays(dt.date(2023, 1, 2), 250)
    os_days = _make_weekdays(dt.date(2024, 1, 2), 125)
    rng = np.random.default_rng(123)

    base_a = rng.normal(0.002, 0.01, 250)
    base_b = rng.normal(-0.001, 0.01, 250)

    pnl_submit = (base_a + rng.normal(0.0, 0.0001, 250)).tolist()
    user_id, v_id, submit_run_id = await _setup_alpha_fixture(
        conn, is_dates=is_days, is_returns=pnl_submit, is_sharpe=1.8
    )

    for _ in range(9):
        pnl_a = (base_a + rng.normal(0.0, 0.0001, 250)).tolist()
        anchor_date = dt.date(is_days[-1].year + 3, is_days[-1].month, min(is_days[-1].day, 28))
        run_id_a = await conn.fetchval(
            "INSERT INTO alpha_runs (alpha_id, trigger_type, status, job_id, anchor_date, data_build_id) "
            "VALUES ($1, 'manual', 'success', $2, $3, 'BUILD_IS_2024') RETURNING id",
            v_id,
            str(uuid.uuid4()),
            anchor_date,
        )
        payload = {"dates": [d.isoformat() for d in is_days], "values": pnl_a}
        await conn.execute(
            "INSERT INTO research.run_result (run_id, sharpe, returns, daily_returns) "
            "VALUES ($1, 1.8, 0.2, $2::jsonb)",
            run_id_a,
            json.dumps(payload),
        )

    for _ in range(5):
        pnl_b = (base_b + rng.normal(0.0, 0.0001, 250)).tolist()
        anchor_date = dt.date(is_days[-1].year + 3, is_days[-1].month, min(is_days[-1].day, 28))
        run_id_b = await conn.fetchval(
            "INSERT INTO alpha_runs (alpha_id, trigger_type, status, job_id, anchor_date, data_build_id) "
            "VALUES ($1, 'manual', 'success', $2, $3, 'BUILD_IS_2024') RETURNING id",
            v_id,
            str(uuid.uuid4()),
            anchor_date,
        )
        payload = {"dates": [d.isoformat() for d in is_days], "values": pnl_b}
        await conn.execute(
            "INSERT INTO research.run_result (run_id, sharpe, returns, daily_returns) "
            "VALUES ($1, -0.5, -0.05, $2::jsonb)",
            run_id_b,
            json.dumps(payload),
        )

    os_pnl = (rng.normal(0.002, 0.01, 125)).tolist()
    svc = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=os_pnl,
        sharpe=2.0,
        os_start_date=os_days[0],
        os_end_date=os_days[-1],
    )
    res = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=str(uuid.uuid4()),
        is_run_id=submit_run_id,
        settings={"universe": "TOP3000"},
        universe=get_universe("TOP3000"),
    )

    dsr_check = next(c for c in res.checks if c["name"] == "DSR")
    assert dsr_check["detail"]["k_clusters"] == 2
    assert dsr_check["detail"]["m_trials"] == 15


@pytest.mark.asyncio
async def test_dsr_single_trial_k1_sr0_zero(conn):
    is_days = _make_weekdays(dt.date(2023, 1, 2), 250)
    os_days = _make_weekdays(dt.date(2024, 1, 2), 125)
    rng = np.random.default_rng(42)
    is_pnl = (rng.normal(0.003, 0.01, 250)).tolist()
    os_pnl = (rng.normal(0.003, 0.01, 125)).tolist()

    user_id, v_id, is_run_id = await _setup_alpha_fixture(
        conn, is_dates=is_days, is_returns=is_pnl, is_sharpe=2.0
    )
    svc = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=os_pnl,
        sharpe=2.0,
        os_start_date=os_days[0],
        os_end_date=os_days[-1],
    )
    res = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000"},
        universe=get_universe("TOP3000"),
    )
    dsr_check = next(c for c in res.checks if c["name"] == "DSR")
    detail = dsr_check["detail"]
    assert detail["m_trials"] == 1
    assert detail["k_clusters"] == 1
    assert detail["sr0"] == 0.0
    assert detail["v"] == 0.0
    assert detail["cluster_sizes"] == [1]


@pytest.mark.asyncio
async def test_dsr_repeated_identical_trials_finite(conn):
    is_days = _make_weekdays(dt.date(2023, 1, 2), 250)
    os_days = _make_weekdays(dt.date(2024, 1, 2), 125)
    rng = np.random.default_rng(99)
    identical_pnl = (rng.normal(0.002, 0.01, 250)).tolist()

    user_id, v_id, is_run_id = await _setup_alpha_fixture(
        conn, is_dates=is_days, is_returns=identical_pnl, is_sharpe=1.5
    )
    anchor_date = dt.date(is_days[-1].year + 3, is_days[-1].month, min(is_days[-1].day, 28))
    for _ in range(3):
        r_id = await conn.fetchval(
            "INSERT INTO alpha_runs (alpha_id, trigger_type, status, job_id, anchor_date, data_build_id) "
            "VALUES ($1, 'manual', 'success', $2, $3, 'BUILD_IS_2024') RETURNING id",
            v_id,
            str(uuid.uuid4()),
            anchor_date,
        )
        payload = {"dates": [d.isoformat() for d in is_days], "values": identical_pnl}
        await conn.execute(
            "INSERT INTO research.run_result (run_id, sharpe, returns, daily_returns) "
            "VALUES ($1, 1.5, 0.2, $2::jsonb)",
            r_id,
            json.dumps(payload),
        )

    svc = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=(rng.normal(0.002, 0.01, 125)).tolist(),
        sharpe=1.8,
        os_start_date=os_days[0],
        os_end_date=os_days[-1],
    )
    res = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000"},
        universe=get_universe("TOP3000"),
    )
    dsr_check = next(c for c in res.checks if c["name"] == "DSR")
    detail = dsr_check["detail"]
    assert detail["m_trials"] == 4
    assert detail["k_clusters"] == 1
    assert detail["cluster_sizes"] == [4]
    for k, val in detail.items():
        if isinstance(val, (int, float)):
            assert math.isfinite(val), f"detail key {k} is not finite: {val}"


@pytest.mark.asyncio
async def test_dsr_detail_keys_exact(conn):
    is_days = _make_weekdays(dt.date(2023, 1, 2), 250)
    os_days = _make_weekdays(dt.date(2024, 1, 2), 125)
    rng = np.random.default_rng(42)
    is_pnl = (rng.normal(0.002, 0.01, 250)).tolist()
    os_pnl = (rng.normal(0.002, 0.01, 125)).tolist()

    user_id, v_id, is_run_id = await _setup_alpha_fixture(
        conn, is_dates=is_days, is_returns=is_pnl
    )
    svc = FakeBacktestService(
        conn,
        dates=os_days,
        pnl=os_pnl,
        sharpe=2.0,
        os_start_date=os_days[0],
        os_end_date=os_days[-1],
    )
    res = await run_stage2(
        conn,
        svc,
        alpha_id=v_id,
        job_id=str(uuid.uuid4()),
        is_run_id=is_run_id,
        settings={"universe": "TOP3000"},
        universe=get_universe("TOP3000"),
    )
    dsr_check = next(c for c in res.checks if c["name"] == "DSR")
    expected_keys = {
        "sr",
        "sr0",
        "t",
        "skew",
        "kurt",
        "m_trials",
        "v",
        "k_clusters",
        "cluster_sizes",
        "onc_version",
        "seed",
        "n_init",
        "trial_run_ids",
        "excluded_unfinished_run_ids",
    }
    assert set(dsr_check["detail"].keys()) == expected_keys
