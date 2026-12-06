from __future__ import annotations

import datetime as dt
import json
from zoneinfo import ZoneInfo
import numpy as np
import polars as pl
import pytest

from app.db.writer import upsert_os_run
from app.pool.mega_db import read_stop_params
from app.services.correlation import CorrDecision
from app.services.submission import admit_stage3, run_submission
from app.services.universe_registry import pool_spec

pytestmark = pytest.mark.asyncio


def _make_calendar_returns(
    start: dt.date, days: int, daily_vals: list[float]
) -> dict:
    dates = []
    values = []
    cur = start
    idx = 0
    while len(dates) < days:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
            values.append(daily_vals[idx % len(daily_vals)])
            idx += 1
        cur += dt.timedelta(days=1)
    return {"dates": dates, "values": values}


async def _seed_user_and_alpha(
    conn, vid: int, *, name: str = "alpha", status: str = "live"
) -> int:
    uid = 99000 + (vid % 1000)
    aid = vid
    await conn.execute(
        """
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES ($1, $2, $3, $4)
        ON CONFLICT (id) DO NOTHING
        """,
        uid,
        f"user_{vid}",
        f"u_{uid}@test.com",
        f"kc_{vid}",
    )
    await conn.execute(
        """
        INSERT INTO research.alpha (id, user_id, name, expression, settings)
        VALUES ($1, $2, $3, $4, '{}')
        ON CONFLICT (id) DO NOTHING
        """,
        aid,
        uid,
        f"{name}_{vid}",
        f"rank(close) + {aid}",
    )
    if status in ("live", "decommissioned"):
        left_on = dt.date.today() if status == "decommissioned" else None
        await conn.execute(
            """
            INSERT INTO pool.member (alpha_id, admitted_on, frozen_at, left_on)
            VALUES ($1, CURRENT_DATE, now(), $2)
            ON CONFLICT (alpha_id) DO UPDATE SET left_on = $2
            """,
            aid,
            left_on,
        )
    return vid


async def _seed_os_run(
    conn,
    vid: int,
    *,
    os_start: dt.date,
    os_end: dt.date,
    daily_returns: dict,
    sharpe: float = 1.5,
) -> int:
    rid = await conn.fetchval(
        """
        INSERT INTO research.alpha_runs (
            alpha_id, anchor_date, trigger_type, status, data_build_id
        ) VALUES ($1, $2, 'os_validation', 'success', 'BUILD_TEST')
        RETURNING id
        """,
        vid,
        os_end,
    )
    await conn.execute(
        """
        INSERT INTO research.run_result (
            run_id, sharpe, returns, daily_returns
        ) VALUES ($1, $2, 0.10, $3::jsonb)
        ON CONFLICT (run_id) DO UPDATE SET daily_returns = EXCLUDED.daily_returns
        """,
        rid,
        sharpe,
        json.dumps(daily_returns),
    )
    return rid


async def _seed_alpha_tracking(
    conn, vid: int, tracking_date: dt.date, weight: float
) -> None:
    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
        VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
        ON CONFLICT (session_d) DO NOTHING
        """,
        tracking_date,
    )
    await conn.execute(
        """
        INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, weight, created_at)
        VALUES ($1, $2, '{}', $3, now())
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET weight = EXCLUDED.weight
        """,
        vid,
        tracking_date,
        weight,
    )


async def test_marginal_gate_skipped_small_pool(conn):
    os_start = dt.date(2025, 1, 2)
    os_end = dt.date(2025, 6, 30)

    for i in range(1, 4):
        vid = 91000 + i
        await _seed_user_and_alpha(conn, vid, status="live")
        ret = _make_calendar_returns(os_start, 125, [1000.0, 1500.0, 800.0])
        await _seed_os_run(conn, vid, os_start=os_start, os_end=os_end, daily_returns=ret)
        await _seed_alpha_tracking(conn, vid, dt.date(2026, 1, 2), 0.33)

    cand_vid = 91099
    await _seed_user_and_alpha(conn, cand_vid, status="os_testing")
    cand_ret = _make_calendar_returns(os_start, 125, [1000.0, 1500.0, 800.0])
    await _seed_os_run(conn, cand_vid, os_start=os_start, os_end=os_end, daily_returns=cand_ret)

    async def _mock_recheck(delta_ids):
        return CorrDecision(passed=True, max_corr=0.1, correlated=[])

    outcome = await admit_stage3(
        conn,
        alpha_id=cand_vid,
        snapshot_ids=[91001, 91002, 91003],
        recheck=_mock_recheck,
        candidate_sharpe_os=1.5,
    )

    assert outcome.admitted is True
    assert outcome.against is None
    assert outcome.marginal_check is None


async def test_marginal_gate_rejects_pure_copy_of_pool(conn):
    os_start = dt.date(2025, 1, 2)
    os_end = dt.date(2025, 12, 31)
    days = 250

    np.random.seed(42)
    pool_vids = [92000 + i for i in range(1, 11)]
    pool_returns = []
    for vid in pool_vids:
        await _seed_user_and_alpha(conn, vid, status="live")
        vals = (np.random.randn(days) * 500.0 + 2000.0).tolist()
        pool_returns.append(vals)
        ret_dict = _make_calendar_returns(os_start, days, vals)
        await _seed_os_run(conn, vid, os_start=os_start, os_end=os_end, daily_returns=ret_dict)
        await _seed_alpha_tracking(conn, vid, dt.date(2026, 1, 2), 0.1)

    pool_avg = np.mean(pool_returns, axis=0) - 50.0
    cand_vid = 92099
    await _seed_user_and_alpha(conn, cand_vid, status="os_testing")
    cand_ret = _make_calendar_returns(os_start, days, pool_avg.tolist())
    await _seed_os_run(conn, cand_vid, os_start=os_start, os_end=os_end, daily_returns=cand_ret)

    async def _mock_recheck(delta_ids):
        return CorrDecision(passed=True, max_corr=0.65, correlated=[])

    outcome = await admit_stage3(
        conn,
        alpha_id=cand_vid,
        snapshot_ids=pool_vids,
        recheck=_mock_recheck,
        candidate_sharpe_os=1.2,
    )

    assert outcome.admitted is False
    assert outcome.against is None
    assert outcome.reason == "MARGINAL_CONTRIBUTION"
    assert outcome.marginal_check is not None
    assert outcome.marginal_check["status"] == "fail"
    assert outcome.marginal_check["value"] < 0.95


async def test_marginal_gate_uses_p_minus_c_when_replacing(conn):
    os_start = dt.date(2025, 1, 2)
    os_end = dt.date(2025, 12, 31)
    days = 250

    np.random.seed(123)
    retained_vids = [93000 + i for i in range(1, 11)]
    loser_vid = 93090

    for vid in retained_vids:
        await _seed_user_and_alpha(conn, vid, status="live")
        vals = (np.random.randn(days) * 500.0 + 1000.0).tolist()
        ret_dict = _make_calendar_returns(os_start, days, vals)
        await _seed_os_run(conn, vid, os_start=os_start, os_end=os_end, daily_returns=ret_dict)
        await _seed_alpha_tracking(conn, vid, dt.date(2026, 1, 2), 0.09)

    await _seed_user_and_alpha(conn, loser_vid, status="live")
    loser_vals = (np.random.randn(days) * 500.0 + 800.0).tolist()
    loser_ret = _make_calendar_returns(os_start, days, loser_vals)
    await _seed_os_run(conn, loser_vid, os_start=os_start, os_end=os_end, daily_returns=loser_ret, sharpe=1.0)
    await _seed_alpha_tracking(conn, loser_vid, dt.date(2026, 1, 2), 0.10)

    cand_vid = 93099
    await _seed_user_and_alpha(conn, cand_vid, status="os_testing")
    cand_vals = (np.random.randn(days) * 500.0 + 5000.0).tolist()
    cand_ret = _make_calendar_returns(os_start, days, cand_vals)
    await _seed_os_run(conn, cand_vid, os_start=os_start, os_end=os_end, daily_returns=cand_ret, sharpe=2.0)

    async def _mock_recheck(delta_ids):
        return CorrDecision(passed=True, max_corr=0.90, correlated=[loser_vid])

    outcome = await admit_stage3(
        conn,
        alpha_id=cand_vid,
        snapshot_ids=retained_vids + [loser_vid],
        recheck=_mock_recheck,
        candidate_sharpe_os=2.0,
    )

    assert outcome.admitted is True
    assert loser_vid in outcome.replaced
    assert outcome.marginal_check is not None
    assert outcome.marginal_check["status"] == "pass"
    assert outcome.marginal_check["value"] >= 0.95

    loser_row = await conn.fetchrow(
        "SELECT m.left_on, m.left_reason AS retire_reason "
        "FROM pool.member m "
        "WHERE m.alpha_id = $1",
        loser_vid,
    )
    assert loser_row["left_on"] is not None
    rr = json.loads(loser_row["retire_reason"]) if isinstance(loser_row["retire_reason"], str) else loser_row["retire_reason"]
    assert rr["rule"] == "duplicate_replaced"
    assert rr["replaced_by"] == cand_vid


async def test_stop_params_written_on_admit(conn):
    os_start = dt.date(2025, 1, 2)
    os_end = dt.date(2025, 12, 31)
    days = 250

    cand_vid = 94099
    await _seed_user_and_alpha(conn, cand_vid, status="os_testing")
    cand_vals = (np.random.randn(days) * 500.0 + 2000.0).tolist()
    cand_ret = _make_calendar_returns(os_start, days, cand_vals)
    await _seed_os_run(conn, cand_vid, os_start=os_start, os_end=os_end, daily_returns=cand_ret, sharpe=1.8)

    async def _mock_recheck(delta_ids):
        return CorrDecision(passed=True, max_corr=0.2, correlated=[])

    outcome = await admit_stage3(
        conn,
        alpha_id=cand_vid,
        snapshot_ids=[],
        recheck=_mock_recheck,
        candidate_sharpe_os=1.8,
    )
    assert outcome.admitted is True

    p_map = await read_stop_params(conn, [cand_vid])
    assert cand_vid in p_map
    p = p_map[cand_vid]
    assert p.mu > 0.0
    assert p.sigma > 0.0

    ps = pool_spec()
    expected_equity = 0.5 * ps.book_size
    expected_r = np.asarray(cand_vals, dtype=float) / expected_equity
    expected_mu = float(np.mean(expected_r))
    expected_sigma = float(np.std(expected_r, ddof=1))
    assert np.isclose(p.mu, expected_mu, rtol=1e-5)
    assert np.isclose(p.sigma, expected_sigma, rtol=1e-5)

    assert p.tuw_alpha > 0.0
    assert p.h > 0.0

    today_et = dt.datetime.now(ZoneInfo("America/New_York")).date()
    admitted_on = await conn.fetchval(
        "SELECT admitted_on FROM pool.member WHERE alpha_id = $1", cand_vid
    )
    assert admitted_on == today_et


async def test_admit_stage3_candidate_os_pnl_with_return_column(conn):
    os_start = dt.date(2025, 1, 2)
    days = 250
    dates = [os_start + dt.timedelta(days=i) for i in range(days)]
    r_vals = (np.random.randn(days) * 0.005 + 0.002).tolist()

    cand_vid = 94100
    await _seed_user_and_alpha(conn, cand_vid, status="os_testing")

    candidate_df = pl.DataFrame({"date": dates, "r": r_vals})

    async def _mock_recheck(delta_ids):
        return CorrDecision(passed=True, max_corr=0.1, correlated=[])

    outcome = await admit_stage3(
        conn,
        alpha_id=cand_vid,
        snapshot_ids=[],
        candidate_os_pnl=candidate_df,
        recheck=_mock_recheck,
        candidate_sharpe_os=1.8,
    )
    assert outcome.admitted is True

    p_map = await read_stop_params(conn, [cand_vid])
    assert cand_vid in p_map
    p = p_map[cand_vid]

    expected_mu = float(np.mean(r_vals))
    expected_sigma = float(np.std(r_vals, ddof=1))
    assert np.isclose(p.mu, expected_mu, rtol=1e-5)
    assert np.isclose(p.sigma, expected_sigma, rtol=1e-5)

