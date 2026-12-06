from __future__ import annotations

import datetime as dt
import json
import os
import uuid
import pytest
import pytest_asyncio

from app.db.pool import SEARCH_PATH, create_pool
from app.services.errors import PinnedBuildMissingError
from app.services.is_window import InsufficientHistoryError
from app.services.submission import run_submission
from app.services.universe_registry import get_universe

TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test_os_p2t6")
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


def _make_daily_returns(start: dt.date, days: int = 100, step: float = 0.001) -> dict:
    dates = []
    values = []
    cur = start
    while len(dates) < days:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
            values.append(step * (len(dates) % 5 + 1))
        cur += dt.timedelta(days=1)
    return {"dates": dates, "values": values}


async def _seed_alpha_version(
    conn,
    *,
    status: str = "submitted",
    universe: str = "TOP3000",
    is_end_date: dt.date = dt.date(2022, 12, 31),
    sharpe_is: float = 1.5,
    build_id: str = "BUILD_TEST_IS",
    last_error: str | None = None,
) -> tuple[int, int]:
    u_id = await conn.fetchval(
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
    settings = {"universe": universe, "book_size": 10_000_000.0}
    compiled_artifact = {"artifact": artifact}
    alpha_id = await conn.fetchval(
        """
        INSERT INTO research.alpha (
            user_id, name, expression, compiled_artifact, settings
        )
        VALUES ($1, 'alpha-test-run-sub', 'close', $2::jsonb, $3::jsonb)
        RETURNING id
        """,
        u_id,
        json.dumps(compiled_artifact),
        json.dumps(settings),
    )
    is_start_date = dt.date(is_end_date.year - 4, 1, 1)
    is_pnl = _make_daily_returns(is_start_date, 100)

    anchor_date = dt.date(is_end_date.year + 3, is_end_date.month, min(is_end_date.day, 28))
    is_run_id = await conn.fetchval(
        "INSERT INTO alpha_runs (alpha_id, trigger_type, status, job_id, anchor_date, data_build_id) "
        "VALUES ($1, 'manual', 'success', $2, $3, $4) RETURNING id",
        alpha_id,
        str(uuid.uuid4()),
        anchor_date,
        build_id,
    )
    sub_job_id = uuid.uuid4()
    if status in ("submitted", "os_testing", "rejected", "live", "decommissioned"):
        stage = "is"
        verdict = None
        if status == "os_testing":
            stage = "os"
        elif status == "rejected":
            verdict = "rejected"
        elif status in ("live", "decommissioned"):
            stage = "pool"
            verdict = "admitted"
            left_on = dt.date.today() if status == "decommissioned" else None
            await conn.execute(
                "INSERT INTO pool.member (alpha_id, admitted_on, frozen_at, left_on) VALUES ($1, CURRENT_DATE, now(), $2) ON CONFLICT (alpha_id) DO UPDATE SET left_on = $2",
                alpha_id,
                left_on,
            )
        await conn.execute(
            """
            INSERT INTO research.alpha_submission (
                alpha_id, job_id, stage, verdict, is_run_id, last_error, submitted_at, decided_at, updated_at
            )
            VALUES ($1, $2, $3, $4::text, $5, $6, now(), CASE WHEN $4::text IS NOT NULL THEN now() ELSE NULL END, now())
            """,
            alpha_id,
            sub_job_id,
            stage,
            verdict,
            is_run_id,
            last_error,
        )
    is_gate = [{"name": "Sharpe", "status": "PASS"}]
    await conn.execute(
        """
        INSERT INTO research.run_result (run_id, sharpe, returns, daily_returns, is_gate)
        VALUES ($1, $2, 0.2, $3::jsonb, $4::jsonb)
        ON CONFLICT (run_id) DO UPDATE SET sharpe = $2, daily_returns = $3::jsonb, is_gate = $4::jsonb
        """,
        is_run_id,
        sharpe_is,
        json.dumps(is_pnl),
        json.dumps(is_gate),
    )
    return alpha_id, is_run_id


class _FakeBacktestService:
    def __init__(
        self,
        conn=None,
        *,
        sharpe_os: float = 2.0,
        returns_os: float = 0.15,
        fail_with: Exception | None = None,
    ):
        self.conn = conn
        self.sharpe = sharpe_os
        self.returns = returns_os
        self.fail_with = fail_with
        self.calls = 0

    async def execute_os(self, run_id, artifact, settings, build_id, progress_callback=None, meter=None):
        self.calls += 1
        if self.fail_with:
            raise self.fail_with

        anchor = dt.date(2025, 1, 1)
        os_start = dt.date(2023, 1, 2)
        os_end = dt.date(2025, 1, 1)
        trading_days = [os_start + dt.timedelta(days=i) for i in range(500)]

        pnl = _make_daily_returns(os_start, 200)
        c = self.conn
        if c is not None:
            await c.execute(
                """
                UPDATE alpha_runs
                SET anchor_date = $2
                WHERE id = $1
                """,
                run_id, os_end,
            )
            await c.execute(
                """
                INSERT INTO research.run_result (run_id, sharpe, returns, daily_returns)
                VALUES ($1, $2, $3, $4::jsonb)
                ON CONFLICT (run_id) DO UPDATE SET sharpe = $2, returns = $3, daily_returns = $4::jsonb
                """,
                run_id, self.sharpe, self.returns, json.dumps(pnl),
            )

        return {
            "sharpe": self.sharpe,
            "returns": self.returns,
            "anchor_date": anchor,
            "os_start_date": os_start,
            "os_end_date": os_end,
            "trading_days": trading_days,
        }


@pytest.mark.asyncio
async def test_full_path_live(conn):
    vid, is_run_id = await _seed_alpha_version(conn, status="submitted", universe="TOP3000")
    svc = _FakeBacktestService(conn=conn, sharpe_os=2.0, returns_os=0.15)
    job = {"alpha_id": vid, "job_id": str(uuid.uuid4())}

    res = await run_submission(conn, svc, job)

    assert res["decision"] == "live"
    assert res["reason"] is None
    assert svc.calls == 1

    status = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert status == "live"

    last_error = await conn.fetchval("SELECT last_error FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1", vid)
    assert last_error is None

    os_run_id = res["alpha_run_id"]
    vr_type = await conn.fetchval(
        "SELECT jsonb_typeof(reason) FROM research.alpha_submission WHERE os_run_id = $1", os_run_id
    )
    assert vr_type == "object"
    vr_raw = await conn.fetchval("SELECT reason FROM research.alpha_submission WHERE os_run_id = $1", os_run_id)
    vr = json.loads(vr_raw) if isinstance(vr_raw, str) else vr_raw
    assert vr["decision"] == "live"
    assert vr["stage"] == 3
    assert "thresholds_used" not in vr
    check_names = [c["name"] for c in vr["checks"]]
    assert "POOL_CORRELATION_IS" in check_names
    assert "DSR" in check_names
    assert "OS_SHARPE_POSITIVE" in check_names
    assert "POOL_CORRELATION_OS" in check_names
    assert "os" in vr
    os_block = vr["os"]
    for expected_key in (
        "sharpe",
        "returns",
        "ref_backtest_info",
        "sharpe_60",
        "sharpe_125",
        "sharpe_250",
        "sharpe_500",
        "os_is_ratio",
        "pre_close_sharpe",
        "pre_close_ratio",
    ):
        assert expected_key in os_block
    assert os_block["pre_close_sharpe"] is None
    assert os_block["pre_close_ratio"] is None


@pytest.mark.asyncio
async def test_resumes_from_os_testing_skips_stage1(conn, monkeypatch):
    vid, is_run_id = await _seed_alpha_version(conn, status="os_testing", universe="TOP3000")
    svc = _FakeBacktestService(conn=conn, sharpe_os=2.0, returns_os=0.15)
    job = {"alpha_id": vid, "job_id": str(uuid.uuid4())}

    stage1_called = False

    async def _fail_if_called(*a, **k):
        nonlocal stage1_called
        stage1_called = True
        raise AssertionError("run_stage1 should not be called when status is os_testing")

    import app.services.submission as sub_mod
    monkeypatch.setattr(sub_mod, "run_stage1", _fail_if_called)

    res = await run_submission(conn, svc, job)

    assert not stage1_called
    assert res["decision"] == "live"
    status = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert status == "live"
    os_run_id = res["alpha_run_id"]
    vr_raw = await conn.fetchval("SELECT reason FROM research.alpha_submission WHERE os_run_id = $1", os_run_id)
    vr = json.loads(vr_raw) if isinstance(vr_raw, str) else vr_raw
    s1_in_vr = [c for c in vr["checks"] if c["stage"] == 1]
    assert len(s1_in_vr) >= 1
    assert s1_in_vr[0]["name"] == "POOL_CORRELATION_IS"


@pytest.mark.asyncio
async def test_technical_error_keeps_status_and_sets_last_error(conn):
    vid1, _ = await _seed_alpha_version(conn, status="os_testing")
    svc_err = _FakeBacktestService(conn=conn, fail_with=InsufficientHistoryError("data not enough"))
    job1 = {"alpha_id": vid1, "job_id": str(uuid.uuid4())}

    res1 = await run_submission(conn, svc_err, job1)

    assert res1["decision"] == "errored"
    status1 = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid1)
    assert status1 == "os_testing"
    last_err1 = await conn.fetchval("SELECT last_error FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1", vid1)
    assert "data not enough" in last_err1
    assert not last_err1.startswith("build_missing:")

    vid2, _ = await _seed_alpha_version(conn, status="os_testing")
    svc_build_err = _FakeBacktestService(conn=conn, fail_with=PinnedBuildMissingError("BUILD_2026_X", "snapshot missing"))
    job2 = {"alpha_id": vid2, "job_id": str(uuid.uuid4())}

    res2 = await run_submission(conn, svc_build_err, job2)

    assert res2["decision"] == "errored"
    status2 = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid2)
    assert status2 == "os_testing"
    last_err2 = await conn.fetchval("SELECT last_error FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1", vid2)
    assert last_err2.startswith("build_missing: BUILD_2026_X:")


@pytest.mark.asyncio
async def test_payload_with_old_settings_and_thresholds_is_ignored(conn):
    vid, is_run_id = await _seed_alpha_version(conn, status="submitted", universe="STUB5")
    svc = _FakeBacktestService(conn=conn, sharpe_os=2.0, returns_os=0.15)

    job = {
        "alpha_id": vid,
        "job_id": str(uuid.uuid4()),
        "settings": {"universe": "INVALID_UNIVERSE_NAME"},
        "thresholds": {"corr_threshold": 0.99999},
    }

    res = await run_submission(conn, svc, job)

    assert res["decision"] == "live"
    os_run_id = res["alpha_run_id"]
    vr_raw = await conn.fetchval("SELECT reason FROM research.alpha_submission WHERE os_run_id = $1", os_run_id)
    vr = json.loads(vr_raw) if isinstance(vr_raw, str) else vr_raw
    assert vr["settings_used"]["universe"] == "STUB5"


@pytest.mark.asyncio
async def test_terminal_status_is_noop(conn):
    for terminal in ("live", "rejected", "decommissioned"):
        vid, is_run_id = await _seed_alpha_version(conn, status=terminal, universe="TOP3000")
        svc = _FakeBacktestService()
        job = {"alpha_id": vid, "job_id": str(uuid.uuid4())}

        res = await run_submission(conn, svc, job)

        assert res["decision"] == terminal
        assert svc.calls == 0
        status_after = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid)
        assert status_after == terminal


@pytest.mark.asyncio
async def test_missing_settings_in_db_raises_technical_error_without_payload_fallback(conn):
    vid, is_run_id = await _seed_alpha_version(conn, status="submitted", universe="STUB5")
    svc = _FakeBacktestService(conn=conn, sharpe_os=2.0, returns_os=0.15)

    await conn.execute("UPDATE research.alpha SET settings = '{}'::jsonb WHERE id = $1", vid)

    job = {
        "alpha_id": vid,
        "job_id": str(uuid.uuid4()),
        "settings": {"universe": "STUB5"},
    }

    res = await run_submission(conn, svc, job)

    assert res["decision"] == "errored"
    assert "no settings resolved in DB" in res["reason"]
    assert svc.calls == 0

    status_after = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert status_after == "submitted"

    last_err = await conn.fetchval("SELECT last_error FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1", vid)
    assert "no settings resolved in DB" in last_err


@pytest.mark.asyncio
async def test_missing_universe_in_db_raises_technical_error_without_payload_fallback(conn):
    vid, is_run_id = await _seed_alpha_version(conn, status="submitted", universe="STUB5")
    svc = _FakeBacktestService(conn=conn, sharpe_os=2.0, returns_os=0.15)

    no_uni = json.dumps({"book_size": 10_000_000.0})
    await conn.execute("UPDATE research.alpha SET settings = $1::jsonb WHERE id = $2", no_uni, vid)

    job = {
        "alpha_id": vid,
        "job_id": str(uuid.uuid4()),
        "settings": {"universe": "TOP3000"},
    }

    res = await run_submission(conn, svc, job)

    assert res["decision"] == "errored"
    assert "no universe in settings" in res["reason"]
    assert svc.calls == 0

    status_after = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert status_after == "submitted"

    last_err = await conn.fetchval("SELECT last_error FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1", vid)
    assert "no universe in settings" in last_err


@pytest.mark.asyncio
async def test_resume_from_os_testing_keeps_stage1_checks(conn):
    vid, is_run_id = await _seed_alpha_version(conn, status="os_testing", universe="TOP3000")
    old_stage1_check = {
        "stage": 1,
        "name": "POOL_CORRELATION_IS",
        "status": "pass",
        "value": 0.42,
        "threshold": 0.7,
        "detail": {"against": None, "thresholds_used": {}},
    }
    old_vr = {
        "decision": "rejected",
        "reason": "trigger_3",
        "stage": 2,
        "checks": [old_stage1_check],
        "correlation": {"max": 0.42, "against": None, "correlated": [], "skipped": False},
        "os": {"sharpe": -0.5, "returns": -0.05, "ref_backtest_info": 123},
    }
    await conn.execute(
        "UPDATE research.alpha_submission SET reason = $1::jsonb WHERE alpha_id = $2",
        json.dumps(old_vr),
        vid,
    )

    svc = _FakeBacktestService(conn=conn, sharpe_os=2.0, returns_os=0.15)
    job = {"alpha_id": vid, "job_id": str(uuid.uuid4())}

    res = await run_submission(conn, svc, job)

    assert res["decision"] == "live"
    os_run_id = res["alpha_run_id"]
    new_vr_raw = await conn.fetchval("SELECT reason FROM research.alpha_submission WHERE os_run_id = $1", os_run_id)
    new_vr = json.loads(new_vr_raw) if isinstance(new_vr_raw, str) else new_vr_raw
    stage1_checks = [c for c in new_vr["checks"] if c["stage"] == 1]
    assert len(stage1_checks) >= 1
    assert stage1_checks[0]["name"] == "POOL_CORRELATION_IS"
    assert stage1_checks[0]["value"] == 0.42


