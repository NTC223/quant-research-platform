from __future__ import annotations

import asyncio
import datetime as dt
import json
from pathlib import Path
import uuid
import pytest

import app
import app.db
import app.services

_worker_app = Path(__file__).resolve().parents[2] / "apps" / "worker" / "app"
if str(_worker_app) not in app.__path__:
    app.__path__.append(str(_worker_app))
for _pkg, _sub in ((app.db, "db"), (app.services, "services")):
    _p = str(_worker_app / _sub)
    if _p not in _pkg.__path__:
        _pkg.__path__.append(_p)

from dataclasses import dataclass, field
from typing import Any
from app.services.correlation import CorrDecision
from app.services import submission as sub_module
from app.services.submission import (
    ADMIT_LOCK_KEY,
    Stage3Outcome,
    admit_stage3,
    run_submission,
)
from app.services.universe_registry import load_registry
from app.services.validation_checks import check

pytestmark = pytest.mark.asyncio


@dataclass(frozen=True)
class MockStage2Result:
    passed: bool
    os_run_id: int
    sharpe_os: float
    sharpe_is: float
    fail: Any = None
    checks: list = field(default_factory=list)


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


async def _create_user(conn, prefix: str = "u") -> int:
    tag = uuid.uuid4().hex[:8]
    return await conn.fetchval(
        "insert into users (username, email, keycloak_id) "
        "values ($1, $2, $3) returning id",
        f"{prefix}_{tag}", f"{prefix}_{tag}@test.io", f"k_{tag}",
    )


async def _seed_alpha_version(
    conn,
    *,
    user_id: int,
    alpha_name: str,
    status: str,
) -> int:
    raw_params = {"artifact": {"dsl_version": "v1", "operator_registry_version": "v1"}}
    aid = await conn.fetchval(
        "insert into research.alpha (user_id, name, expression, compiled_artifact, settings) "
        "values ($1, $2, $3, $4::jsonb, '{\"universe\": \"TOP3000\"}'::jsonb) returning id",
        user_id, alpha_name, f"close_{alpha_name}", json.dumps(raw_params),
    )
    if status in ("live", "decommissioned"):
        left_on = dt.date.today() if status == "decommissioned" else None
        await conn.execute(
            """
            INSERT INTO pool.member (alpha_id, admitted_on, frozen_at, left_on)
            VALUES ($1, current_date, now(), $2)
            ON CONFLICT (alpha_id) DO UPDATE SET left_on = $2
            """,
            aid, left_on,
        )
        dummy_run = await conn.fetchval(
            "insert into alpha_runs (alpha_id, trigger_type, status) values ($1, 'manual', 'success') returning id",
            aid,
        )
        await conn.execute(
            """
            insert into research.alpha_submission (alpha_id, submitted_at, job_id, is_run_id, stage, verdict, updated_at)
            values ($1, now(), gen_random_uuid(), $2, 'pool', 'admitted', now())
            """,
            aid, dummy_run,
        )
    elif status in ("os_testing", "submitted"):
        stage = "os" if status == "os_testing" else "is"
        dummy_run = await conn.fetchval(
            "insert into alpha_runs (alpha_id, trigger_type, status) values ($1, 'manual', 'success') returning id",
            aid,
        )
        await conn.execute(
            """
            insert into research.alpha_submission (alpha_id, submitted_at, job_id, is_run_id, stage, updated_at)
            values ($1, now(), gen_random_uuid(), $2, $3, now())
            """,
            aid, dummy_run, stage,
        )
    return aid


async def _seed_os_run(
    conn,
    *,
    alpha_id: int,
    sharpe: float,
    returns: float,
    daily_returns: dict,
    anchor_date: dt.date = dt.date(2025, 1, 1),
    os_start_date: dt.date = dt.date(2023, 1, 2),
    os_end_date: dt.date = dt.date(2025, 1, 1),
    status: str = "success",
) -> int:
    rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, anchor_date, trigger_type, status, data_build_id) "
        "values ($1, $2, 'os_validation', $3, 'BUILD_TEST') returning id",
        alpha_id, anchor_date, status,
    )
    await conn.execute(
        "insert into research.run_result (run_id, sharpe, returns, daily_returns, is_gate) "
        "values ($1, $2, $3, $4::jsonb, '[{\"name\": \"Sharpe\", \"status\": \"PASS\"}]'::jsonb)",
        rid, sharpe, returns, json.dumps(daily_returns),
    )
    return rid


async def _seed_is_run(
    conn,
    *,
    alpha_id: int,
    sharpe: float,
    daily_returns: dict,
    anchor_date: dt.date = dt.date(2025, 1, 1),
    is_start_date: dt.date = dt.date(2020, 1, 1),
    is_end_date: dt.date = dt.date(2022, 12, 31),
) -> int:
    rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, anchor_date, trigger_type, status, data_build_id) "
        "values ($1, $2, 'manual', 'success', 'BUILD_TEST') returning id",
        alpha_id, anchor_date,
    )
    await conn.execute(
        "insert into research.run_result (run_id, sharpe, daily_returns, is_gate) "
        "values ($1, $2, $3::jsonb, '[{\"name\": \"Sharpe\", \"status\": \"PASS\"}]'::jsonb)",
        rid, sharpe, json.dumps(daily_returns),
    )
    await conn.execute(
        "insert into research.self_correlation_check (run_id, request_id, checked_at, passed) "
        "values ($1, gen_random_uuid(), now(), true)",
        rid,
    )
    await conn.execute(
        """
        UPDATE research.alpha_submission
        SET is_run_id = $2, updated_at = now()
        WHERE id = (
            SELECT id FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1
        )
        """,
        alpha_id, rid,
    )
    return rid


class _FakeStage2BacktestService:
    def __init__(self, sharpe_os: float = 2.0, returns_os: float = 0.15):
        self.sharpe = sharpe_os
        self.returns = returns_os

    async def execute_os(self, run_id, artifact, settings, build_id, progress_callback=None):
        return {
            "sharpe": self.sharpe,
            "returns": self.returns,
            "anchor_date": dt.date(2025, 1, 1),
            "os_start_date": dt.date(2023, 1, 2),
            "os_end_date": dt.date(2025, 1, 1),
            "trading_days": [dt.date(2023, 1, 2) + dt.timedelta(days=i) for i in range(500)],
        }


async def test_escape_pass_decommissions_old_in_same_transaction(conn):
    u1 = await _create_user(conn, "u1")
    u2 = await _create_user(conn, "u2")
    pnl = _make_daily_returns(dt.date(2023, 1, 2), 100)

    vid_a = await _seed_alpha_version(conn, user_id=u1, alpha_name="alpha_a", status="live")
    await _seed_os_run(conn, alpha_id=vid_a, sharpe=1.0, returns=0.05, daily_returns=pnl)

    vid_prime = await _seed_alpha_version(conn, user_id=u2, alpha_name="alpha_prime", status="os_testing")
    await _seed_os_run(conn, alpha_id=vid_prime, sharpe=2.0, returns=0.15, daily_returns=pnl)

    async def _failing_recheck(delta_ids: list[int]) -> CorrDecision:
        raise RuntimeError("simulated error during recheck")

    with pytest.raises(RuntimeError, match="simulated error"):
        await admit_stage3(conn, alpha_id=vid_prime, snapshot_ids=[vid_a], recheck=_failing_recheck)

    status_a = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid_a)
    status_prime = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid_prime)
    assert status_a == "live"
    assert status_prime == "os_testing"

    async def _passing_recheck(delta_ids: list[int]) -> CorrDecision:
        return CorrDecision(passed=True, max_corr=0.95, correlated=[vid_a])

    outcome = await admit_stage3(
        conn,
        alpha_id=vid_prime,
        snapshot_ids=[vid_a],
        recheck=_passing_recheck,
        candidate_sharpe_os=2.0,
    )

    assert outcome.admitted is True
    assert outcome.against is None
    assert vid_a in outcome.replaced

    status_prime = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid_prime)
    assert status_prime == "live"

    row_a = await conn.fetchrow(
        "select ast.state as status, m.left_reason as retire_reason "
        "from pool.member m "
        "join research.alpha_state ast on ast.alpha_id = m.alpha_id "
        "where m.alpha_id = $1",
        vid_a,
    )
    assert row_a["status"] == "decommissioned"

    rr = json.loads(row_a["retire_reason"]) if isinstance(row_a["retire_reason"], str) else row_a["retire_reason"]
    assert rr["rule"] == "duplicate_replaced"
    assert rr["stage"] == "pool"
    assert rr["replaced_by"] == vid_prime
    assert rr["sharpe_winner"] == 2.0
    assert rr["sharpe_loser"] == 1.0


async def test_rejected_when_not_better_on_os(conn, monkeypatch):
    u1 = await _create_user(conn, "u1")
    u2 = await _create_user(conn, "u2")
    pnl = _make_daily_returns(dt.date(2023, 1, 2), 100)

    vid_a = await _seed_alpha_version(conn, user_id=u1, alpha_name="alpha_a_done", status="live")
    await _seed_os_run(conn, alpha_id=vid_a, sharpe=2.0, returns=0.15, daily_returns=pnl)

    vid_prime = await _seed_alpha_version(conn, user_id=u2, alpha_name="alpha_prime_later", status="os_testing")
    is_run_prime = await _seed_is_run(conn, alpha_id=vid_prime, sharpe=1.5, daily_returns=pnl)

    async def _mock_run_stage2(conn, backtest_service, *, alpha_id, job_id, is_run_id, settings, universe):
        os_run_id = await _seed_os_run(
            conn,
            alpha_id=alpha_id,
            sharpe=backtest_service.sharpe,
            returns=backtest_service.returns,
            daily_returns=pnl,
        )
        return MockStage2Result(
            passed=True,
            os_run_id=os_run_id,
            sharpe_os=backtest_service.sharpe,
            sharpe_is=1.5,
            fail=None,
            checks=[
                check(stage=2, name="OS_SURVIVAL", status="pass"),
                check(stage=2, name="OS_SHARPE", status="pass", value=backtest_service.sharpe, threshold=0.5),
            ],
        )

    monkeypatch.setattr(sub_module, "run_stage2", _mock_run_stage2)

    svc = _FakeStage2BacktestService(sharpe_os=1.2, returns_os=0.05)
    job = {"alpha_id": vid_prime, "job_id": str(uuid.uuid4())}

    res = await run_submission(conn, svc, job)

    assert res["decision"] == "rejected"
    assert f"correlated_with:{vid_a}" in res["reason"]

    status_prime = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid_prime)
    assert status_prime == "rejected"

    os_run_id = res["alpha_run_id"]
    vr_raw = await conn.fetchval("select reason from research.alpha_submission where alpha_id = $1 order by id desc limit 1", vid_prime)
    vr = json.loads(vr_raw) if isinstance(vr_raw, str) else vr_raw
    assert vr["stage"] == 3
    assert vr["decision"] == "rejected"
    assert vr["correlation"]["against"] == vid_a


async def test_delta_nonempty_recomputes_on_full_set(conn):
    u1 = await _create_user(conn, "u1")
    u2 = await _create_user(conn, "u2")
    u3 = await _create_user(conn, "u3")

    vid_a = await _seed_alpha_version(conn, user_id=u1, alpha_name="alpha_a_snap", status="live")
    vid_b = await _seed_alpha_version(conn, user_id=u2, alpha_name="alpha_b_intervening", status="live")
    vid_cand = await _seed_alpha_version(conn, user_id=u3, alpha_name="alpha_candidate", status="os_testing")

    seen_deltas = []

    async def _recheck(delta_ids: list[int]) -> CorrDecision:
        seen_deltas.append(list(delta_ids))
        return CorrDecision(passed=False, against=vid_b, correlated=[vid_b])

    outcome = await admit_stage3(
        conn,
        alpha_id=vid_cand,
        snapshot_ids=[vid_a],
        recheck=_recheck,
    )

    assert outcome.admitted is False
    assert outcome.against == vid_b
    assert len(seen_deltas) == 1
    assert vid_b in seen_deltas[0]
    assert vid_a not in seen_deltas[0]

    status_cand = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid_cand)
    assert status_cand == "os_testing"


async def test_pool_member_without_os_run_is_skipped(conn, monkeypatch):
    u1 = await _create_user(conn, "u1")
    u2 = await _create_user(conn, "u2")
    pnl = _make_daily_returns(dt.date(2023, 1, 2), 100)

    vid_broken = await _seed_alpha_version(conn, user_id=u1, alpha_name="alpha_broken_live", status="live")
    await _seed_is_run(conn, alpha_id=vid_broken, sharpe=1.5, daily_returns=pnl)

    vid_cand = await _seed_alpha_version(conn, user_id=u2, alpha_name="alpha_cand_focus5", status="os_testing")
    is_run_cand = await _seed_is_run(conn, alpha_id=vid_cand, sharpe=1.8, daily_returns=pnl)

    async def _mock_run_stage2(conn, backtest_service, *, alpha_id, job_id, is_run_id, settings, universe):
        os_run_id = await _seed_os_run(
            conn,
            alpha_id=alpha_id,
            sharpe=backtest_service.sharpe,
            returns=backtest_service.returns,
            daily_returns=pnl,
        )
        return MockStage2Result(
            passed=True,
            os_run_id=os_run_id,
            sharpe_os=backtest_service.sharpe,
            sharpe_is=1.8,
            fail=None,
            checks=[
                check(stage=2, name="OS_SURVIVAL", status="pass"),
                check(stage=2, name="OS_SHARPE", status="pass", value=backtest_service.sharpe, threshold=0.5),
            ],
        )

    monkeypatch.setattr(sub_module, "run_stage2", _mock_run_stage2)

    svc = _FakeStage2BacktestService(sharpe_os=2.0, returns_os=0.15)
    job = {"alpha_id": vid_cand, "job_id": str(uuid.uuid4())}

    res = await run_submission(conn, svc, job)

    assert res["decision"] == "live"
    status_cand = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid_cand)
    assert status_cand == "live"


async def test_readmit_decommissioned_alpha_via_stage3(conn):
    u1 = await _create_user(conn, "u_readmit")
    pnl = _make_daily_returns(dt.date(2023, 1, 2), 100)

    vid = await _seed_alpha_version(conn, user_id=u1, alpha_name="alpha_readmit", status="decommissioned")
    await conn.execute(
        "UPDATE pool.member SET left_reason = '{\"stage\": \"pool\", \"rule\": \"test_retire\"}'::jsonb WHERE alpha_id = $1",
        vid,
    )
    await _seed_os_run(conn, alpha_id=vid, sharpe=1.2, returns=0.08, daily_returns=pnl)

    row_before = await conn.fetchrow(
        "SELECT ast.state AS status, m.left_on, m.left_reason "
        "FROM pool.member m JOIN research.alpha_state ast ON ast.alpha_id = m.alpha_id "
        "WHERE m.alpha_id = $1",
        vid,
    )
    assert row_before["status"] == "decommissioned"
    assert row_before["left_on"] is not None
    assert row_before["left_reason"] is not None

    dummy_run = await conn.fetchval(
        "INSERT INTO alpha_runs (alpha_id, trigger_type, status) VALUES ($1, 'manual', 'success') RETURNING id",
        vid,
    )
    await conn.execute(
        """
        INSERT INTO research.alpha_submission (alpha_id, submitted_at, job_id, is_run_id, stage, verdict, updated_at)
        VALUES ($1, now(), gen_random_uuid(), $2, 'os_validation', 'testing', now())
        """,
        vid, dummy_run,
    )

    async def _dummy_recheck(delta_ids: list[int]) -> CorrDecision:
        return CorrDecision(passed=True, max_corr=0.1, correlated=[])

    outcome = await admit_stage3(
        conn,
        alpha_id=vid,
        snapshot_ids=[],
        recheck=_dummy_recheck,
        candidate_sharpe_os=1.5,
    )
    assert outcome.admitted is True

    state = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert state == "live"

    row_after = await conn.fetchrow(
        "SELECT left_on, left_reason FROM pool.member WHERE alpha_id = $1",
        vid,
    )
    assert row_after["left_on"] is None
    assert row_after["left_reason"] is None
