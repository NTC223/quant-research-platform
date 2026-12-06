from __future__ import annotations

import datetime as dt
from unittest.mock import AsyncMock
import numpy as np
import polars as pl
import pytest

from app.services.correlation import CorrDecision
from app.services.pipeline_checks import score_corr, score_marginal, score_stage2
from app.services.universe_registry import get_universe, pool_spec


def _make_pnl_df(start: dt.date, values: list[float]) -> pl.DataFrame:
    dates: list[dt.date] = []
    cur = start
    while len(dates) < len(values):
        if cur.weekday() < 5:
            dates.append(cur)
        cur += dt.timedelta(days=1)
    return pl.DataFrame({"date": dates, "pnl": values})


def test_score_corr_basic_pass():
    u = get_universe("TOP3000")
    start = dt.date(2024, 1, 1)
    end = dt.date(2024, 6, 30)
    window = (start, end)

    n = 100
    np.random.seed(42)
    pnl_cand = _make_pnl_df(start, np.random.randn(n).tolist())
    pnl_other = _make_pnl_df(start, np.random.randn(n).tolist())

    pool = [(101, pnl_other, 1.2)]
    chk, decision = score_corr(
        name="POOL_CORRELATION_IS",
        stage=1,
        candidate_pnl=pnl_cand,
        candidate_sharpe=1.5,
        pool=pool,
        window=window,
        universe=u,
    )

    assert decision.passed is True
    assert decision.against is None
    assert decision.correlated == []
    assert chk["status"] == "pass"
    assert chk["name"] == "POOL_CORRELATION_IS"
    assert chk["stage"] == 1
    assert chk["threshold"] == u.corr_threshold
    assert "against" in chk["detail"]
    assert "thresholds_used" in chk["detail"]


def test_score_corr_sharpe_escape_route():
    u = get_universe("TOP3000")
    start = dt.date(2024, 1, 1)
    end = dt.date(2024, 6, 30)
    window = (start, end)

    n = 100
    vals = [100.0 + i for i in range(n)]
    pnl_cand = _make_pnl_df(start, vals)
    pnl_other = _make_pnl_df(start, vals)

    pool = [(202, pnl_other, 1.0)]
    chk, decision = score_corr(
        name="POOL_CORRELATION_OS",
        stage=3,
        candidate_pnl=pnl_cand,
        candidate_sharpe=2.5,
        pool=pool,
        window=window,
        universe=u,
    )

    assert decision.passed is True
    assert decision.against is None
    assert 202 in decision.correlated
    assert len(decision.correlated) > 0
    assert chk["status"] == "pass"
    assert chk["name"] == "POOL_CORRELATION_OS"
    assert chk["stage"] == 3
    assert chk["detail"]["correlated"] == [202]


def test_score_corr_fails_when_sharpe_not_higher():
    u = get_universe("TOP3000")
    start = dt.date(2024, 1, 1)
    end = dt.date(2024, 6, 30)
    window = (start, end)

    n = 100
    vals = [100.0 + i for i in range(n)]
    pnl_cand = _make_pnl_df(start, vals)
    pnl_other = _make_pnl_df(start, vals)

    pool = [(303, pnl_other, 2.0)]
    chk, decision = score_corr(
        name="POOL_CORRELATION_IS",
        stage=1,
        candidate_pnl=pnl_cand,
        candidate_sharpe=1.0,
        pool=pool,
        window=window,
        universe=u,
    )

    assert decision.passed is False
    assert decision.against == 303
    assert chk["status"] == "fail"
    assert chk["value"] == pytest.approx(1.0)


def test_score_marginal_hand_calculated_pass_near_threshold():
    r_cand = np.array([0.0062, 0.0027, 0.0057, -0.0013, 0.0082, 0.0052, 0.0057, 0.0022, 0.0057, 0.0032], dtype=float)
    r_p = np.array([0.005, 0.008, 0.006, -0.002, 0.007, 0.009, 0.004, 0.005, 0.006, 0.005], dtype=float)

    chk = score_marginal(
        r_cand=r_cand,
        r_p=r_p,
        n_pool=12,
        min_n=10,
        significance=0.05,
    )

    assert chk is not None
    assert chk["stage"] == 3
    assert chk["name"] == "MARGINAL_CONTRIBUTION"
    assert chk["threshold"] == 0.95
    assert chk["value"] == pytest.approx(0.95844274, abs=1e-6)
    assert chk["status"] == "pass"
    assert chk["detail"]["n_pool"] == 12
    assert chk["detail"]["psr"] == pytest.approx(0.95844274, abs=1e-6)


def test_score_marginal_hand_calculated_fail_near_threshold():
    r_cand = np.array([0.0061, 0.0026, 0.0056, -0.0014, 0.0081, 0.0051, 0.0056, 0.0021, 0.0056, 0.0031], dtype=float)
    r_p = np.array([0.005, 0.008, 0.006, -0.002, 0.007, 0.009, 0.004, 0.005, 0.006, 0.005], dtype=float)

    chk = score_marginal(
        r_cand=r_cand,
        r_p=r_p,
        n_pool=12,
        min_n=10,
        significance=0.05,
    )

    assert chk is not None
    assert chk["stage"] == 3
    assert chk["name"] == "MARGINAL_CONTRIBUTION"
    assert chk["threshold"] == 0.95
    assert chk["value"] == pytest.approx(0.94545985, abs=1e-6)
    assert chk["status"] == "fail"
    assert chk["detail"]["n_pool"] == 12
    assert chk["detail"]["psr"] == pytest.approx(0.94545985, abs=1e-6)


def test_score_marginal_returns_none_conditions():
    r_cand = np.array([0.01, 0.02, 0.03])
    r_p = np.array([0.005, 0.01, 0.015])

    assert score_marginal(r_cand=r_cand, r_p=r_p, n_pool=9, min_n=10, significance=0.05) is None

    assert score_marginal(r_cand=r_cand, r_p=None, n_pool=15, min_n=10, significance=0.05) is None

    assert score_marginal(r_cand=None, r_p=r_p, n_pool=15, min_n=10, significance=0.05) is None
    assert score_marginal(r_cand=[], r_p=r_p, n_pool=15, min_n=10, significance=0.05) is None
    assert score_marginal(r_cand=np.array([]), r_p=r_p, n_pool=15, min_n=10, significance=0.05) is None

    assert score_marginal(r_cand=r_cand, r_p=[], n_pool=15, min_n=10, significance=0.05) is None


@pytest.mark.asyncio
async def test_score_stage2_frozen_window_invariant():
    conn = AsyncMock()
    is_df = pl.DataFrame({"date": [dt.date(2024, 1, 2)], "pnl": [100.0]})
    os_df = pl.DataFrame({"date": [dt.date(2024, 1, 3)], "pnl": [100.0]})

    with pytest.raises(ValueError, match="Frozen window invariant violated"):
        await score_stage2(
            conn,
            alpha_id=1,
            user_id=1,
            is_df=is_df,
            os_df=os_df,
            is_window=(dt.date(2024, 1, 1), dt.date(2024, 12, 31)),
            os_window=(dt.date(2024, 1, 1), dt.date(2024, 12, 31)),
            submitted_at=dt.datetime.now(dt.timezone.utc),
            sharpe_os=1.0,
        )


@pytest.mark.asyncio
async def test_score_stage2_requires_sharpe_os():
    conn = AsyncMock()
    is_df = pl.DataFrame({"date": [dt.date(2024, 1, 2)], "pnl": [100.0]})
    os_df = pl.DataFrame({"date": [dt.date(2025, 1, 2)], "pnl": [100.0]})

    with pytest.raises(TypeError):
        await score_stage2(  # type: ignore[call-arg]
            conn,
            alpha_id=1,
            user_id=1,
            is_df=is_df,
            os_df=os_df,
            is_window=(dt.date(2024, 1, 1), dt.date(2024, 12, 31)),
            os_window=(dt.date(2025, 1, 1), dt.date(2025, 12, 31)),
            submitted_at=dt.datetime.now(dt.timezone.utc),
        )

    with pytest.raises(TypeError, match="sharpe_os must be a non-None float"):
        await score_stage2(
            conn,
            alpha_id=1,
            user_id=1,
            is_df=is_df,
            os_df=os_df,
            is_window=(dt.date(2024, 1, 1), dt.date(2024, 12, 31)),
            os_window=(dt.date(2025, 1, 1), dt.date(2025, 12, 31)),
            submitted_at=dt.datetime.now(dt.timezone.utc),
            sharpe_os=None,  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_score_stage2_uses_passed_sharpe_os_ignoring_db(monkeypatch):
    conn = AsyncMock()
    conn.fetchval.return_value = 999.0

    async def _mock_trials(*args, **kwargs):
        return [(1, 1.8)]

    import app.services.pipeline_checks as pc_mod
    monkeypatch.setattr(pc_mod, "load_trial_family", _mock_trials)

    start_is = dt.date(2024, 1, 1)
    end_is = dt.date(2024, 12, 31)
    start_os = dt.date(2025, 1, 1)
    end_os = dt.date(2025, 12, 31)

    is_df = _make_pnl_df(start_is, [10.0, 12.0, 11.0, 13.0, 12.0, 14.0, 11.0, 15.0, 13.0, 14.0])
    os_df = _make_pnl_df(start_os, [5.0, 6.0, 7.0, 6.0, 8.0, 7.0, 9.0, 8.0, 10.0, 9.0])

    checks, ret_sharpe_os = await score_stage2(
        conn,
        alpha_id=42,
        user_id=7,
        is_df=is_df,
        os_df=os_df,
        is_window=(start_is, end_is),
        os_window=(start_os, end_os),
        submitted_at=dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc),
        sharpe_os=1.234,
    )

    assert ret_sharpe_os == 1.234
    os_pos_chk = next(c for c in checks if c["name"] == "OS_SHARPE_POSITIVE")
    assert os_pos_chk["detail"]["sharpe_os"] == 1.234


@pytest.mark.asyncio
async def test_score_stage2_hand_calculated_pass_cases(monkeypatch):
    conn = AsyncMock()

    async def _mock_trials(*args, **kwargs):
        return [(1, 1.8)]

    import app.services.pipeline_checks as pc_mod
    monkeypatch.setattr(pc_mod, "load_trial_family", _mock_trials)

    start_is = dt.date(2024, 1, 1)
    end_is = dt.date(2024, 12, 31)
    start_os = dt.date(2025, 1, 1)
    end_os = dt.date(2025, 12, 31)

    is_pnl = [-1.15, -0.15, 0.85, 1.85, 2.85, -0.15, 0.85, 1.85, -1.15, 2.85]

    os_pnl = [-1.95, -0.95, 0.05, 1.05, 2.05, -0.95, 0.05, 1.05, -1.95, 2.05]

    is_df = _make_pnl_df(start_is, is_pnl)
    os_df = _make_pnl_df(start_os, os_pnl)

    checks, sharpe_os = await score_stage2(
        conn,
        alpha_id=42,
        user_id=7,
        is_df=is_df,
        os_df=os_df,
        is_window=(start_is, end_is),
        os_window=(start_os, end_os),
        submitted_at=dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc),
        sharpe_os=1.5,
    )

    assert sharpe_os == 1.5
    dsr_chk = next(c for c in checks if c["name"] == "DSR")
    os_pos_chk = next(c for c in checks if c["name"] == "OS_SHARPE_POSITIVE")

    assert dsr_chk["stage"] == 2
    assert dsr_chk["threshold"] == 0.95
    assert dsr_chk["value"] == pytest.approx(0.95193491, abs=1e-6)
    assert dsr_chk["status"] == "pass"
    assert dsr_chk["detail"]["m_trials"] == 1
    assert dsr_chk["detail"]["k_clusters"] == 1

    assert os_pos_chk["stage"] == 2
    assert os_pos_chk["threshold"] == 0.50
    assert os_pos_chk["value"] == pytest.approx(0.54007122, abs=1e-6)
    assert os_pos_chk["status"] == "pass"
    assert os_pos_chk["detail"]["sharpe_os"] == 1.5
    assert os_pos_chk["detail"]["t_os"] == len(os_pnl)


@pytest.mark.asyncio
async def test_score_stage2_hand_calculated_fail_cases(monkeypatch):
    conn = AsyncMock()

    async def _mock_trials(*args, **kwargs):
        return [(1, 1.8)]

    import app.services.pipeline_checks as pc_mod
    monkeypatch.setattr(pc_mod, "load_trial_family", _mock_trials)

    start_is = dt.date(2024, 1, 1)
    end_is = dt.date(2024, 12, 31)
    start_os = dt.date(2025, 1, 1)
    end_os = dt.date(2025, 12, 31)

    is_pnl = [-1.18, -0.18, 0.82, 1.82, 2.82, -0.18, 0.82, 1.82, -1.18, 2.82]

    os_pnl = [-2.05, -1.05, -0.05, 0.95, 1.95, -1.05, -0.05, 0.95, -2.05, 1.95]

    is_df = _make_pnl_df(start_is, is_pnl)
    os_df = _make_pnl_df(start_os, os_pnl)

    checks, sharpe_os = await score_stage2(
        conn,
        alpha_id=42,
        user_id=7,
        is_df=is_df,
        os_df=os_df,
        is_window=(start_is, end_is),
        os_window=(start_os, end_os),
        submitted_at=dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc),
        sharpe_os=-0.2,
    )

    assert sharpe_os == -0.2
    dsr_chk = next(c for c in checks if c["name"] == "DSR")
    os_pos_chk = next(c for c in checks if c["name"] == "OS_SHARPE_POSITIVE")

    assert dsr_chk["stage"] == 2
    assert dsr_chk["threshold"] == 0.95
    assert dsr_chk["value"] == pytest.approx(0.94610314, abs=1e-6)
    assert dsr_chk["status"] == "fail"

    assert os_pos_chk["stage"] == 2
    assert os_pos_chk["threshold"] == 0.50
    assert os_pos_chk["value"] == pytest.approx(0.45992878, abs=1e-6)
    assert os_pos_chk["status"] == "fail"


@pytest.mark.asyncio
async def test_score_stage2_os_sharpe_exact_boundary(monkeypatch):
    conn = AsyncMock()

    async def _mock_trials(*args, **kwargs):
        return [(1, 1.8)]

    import app.services.pipeline_checks as pc_mod
    monkeypatch.setattr(pc_mod, "load_trial_family", _mock_trials)

    start_is = dt.date(2024, 1, 1)
    end_is = dt.date(2024, 12, 31)
    start_os = dt.date(2025, 1, 1)
    end_os = dt.date(2025, 12, 31)

    is_df = _make_pnl_df(start_is, [10.0, 12.0, 11.0, 13.0, 12.0, 14.0, 11.0, 15.0, 13.0, 14.0])
    os_pnl = [-2.0, -1.0, 0.0, 1.0, 2.0, -1.0, 0.0, 1.0, -2.0, 2.0]
    os_df = _make_pnl_df(start_os, os_pnl)

    checks, _ = await score_stage2(
        conn,
        alpha_id=42,
        user_id=7,
        is_df=is_df,
        os_df=os_df,
        is_window=(start_is, end_is),
        os_window=(start_os, end_os),
        submitted_at=dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc),
        sharpe_os=0.0,
    )

    os_pos_chk = next(c for c in checks if c["name"] == "OS_SHARPE_POSITIVE")
    assert os_pos_chk["threshold"] == 0.50
    assert os_pos_chk["value"] == pytest.approx(0.50000000, abs=1e-6)
    assert os_pos_chk["status"] == "fail"


@pytest.mark.asyncio
async def test_score_stage2_records_trial_run_ids_and_excluded(monkeypatch):
    conn = AsyncMock()
    captured_kwargs = {}

    async def _mock_trials(*args, **kwargs):
        captured_kwargs.update(kwargs)
        return [(101, 1.5), (102, 1.8)]

    import app.services.pipeline_checks as pc_mod
    monkeypatch.setattr(pc_mod, "load_trial_family", _mock_trials)

    start_is = dt.date(2024, 1, 1)
    end_is = dt.date(2024, 12, 31)
    start_os = dt.date(2025, 1, 1)
    end_os = dt.date(2025, 12, 31)

    is_df = _make_pnl_df(start_is, [10.0 + i for i in range(10)])
    os_df = _make_pnl_df(start_os, [5.0 + i for i in range(10)])

    checks, _ = await score_stage2(
        conn,
        alpha_id=42,
        user_id=7,
        is_df=is_df,
        os_df=os_df,
        is_window=(start_is, end_is),
        os_window=(start_os, end_os),
        submitted_at=dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc),
        sharpe_os=1.2,
        is_run_id=999,
        excluded_unfinished=[888, 777],
    )

    assert captured_kwargs.get("own_is_run_id") == 999
    dsr_chk = next(c for c in checks if c["name"] == "DSR")
    assert dsr_chk["detail"]["trial_run_ids"] == [101, 102]
    assert dsr_chk["detail"]["excluded_unfinished_run_ids"] == [888, 777]

