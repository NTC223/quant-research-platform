from __future__ import annotations

import datetime as dt
import math
from typing import TYPE_CHECKING, Any, Sequence

import polars as pl

from app.db.pnl import load_trial_family, load_trial_returns
from app.services.annualization import TRADING_DAYS_PER_YEAR
from app.services.correlation import CorrDecision, decide_correlation
from app.services.universe_registry import PoolSpec, UniverseSpec, pool_spec as _get_default_pool_spec
from app.services.validation_checks import Check, check

if TYPE_CHECKING:
    import numpy as np


def score_corr(
    *,
    name: str,
    stage: int,
    candidate_pnl: pl.DataFrame,
    candidate_sharpe: float,
    pool: list[tuple[int, pl.DataFrame, float]],
    window: tuple[dt.date, dt.date],
    universe: UniverseSpec,
) -> tuple[Check, CorrDecision]:
    thresholds = {
        "corr_threshold": universe.corr_threshold,
        "corr_sharpe_margin": universe.corr_sharpe_margin,
        "min_overlap_days": 60,
    }

    decision = decide_correlation(candidate_pnl, candidate_sharpe, pool, window, thresholds)

    detail: dict[str, Any] = {
        "against": decision.against,
        "thresholds_used": thresholds,
    }
    if stage == 3:
        detail["correlated"] = decision.correlated

    c = check(
        stage=stage,
        name=name,
        status="pass" if decision.passed else "fail",
        value=decision.max_corr,
        threshold=universe.corr_threshold,
        detail=detail,
    )
    return c, decision


async def score_stage2(
    conn,
    *,
    alpha_id: int,
    user_id: int,
    is_df: pl.DataFrame,
    os_df: pl.DataFrame,
    is_window: tuple[dt.date, dt.date],
    os_window: tuple[dt.date, dt.date],
    submitted_at: dt.datetime,
    sharpe_os: float,
    pool_spec: PoolSpec | None = None,
    is_run_id: int | None = None,
    excluded_unfinished: list[int] | None = None,
) -> tuple[list[Check], float]:
    if sharpe_os is None or not isinstance(sharpe_os, (float, int)):
        raise TypeError(f"sharpe_os must be a non-None float, got {sharpe_os!r}")
    sharpe_os = float(sharpe_os)
    ps = pool_spec if pool_spec is not None else _get_default_pool_spec()
    import numpy as np

    from app.pool.onc import (
        ONC_N_INIT,
        ONC_SEED,
        ONC_VERSION,
        cluster_stats,
        onc_clusters,
    )
    from app.pool.sharpe_stats import (
        daily_moments,
        expected_max_sharpe,
        psr,
    )

    is_start_date, is_end_date = is_window
    os_start_date, os_end_date = os_window

    if isinstance(os_start_date, str):
        os_start_date = dt.date.fromisoformat(os_start_date)
    if isinstance(os_end_date, str):
        os_end_date = dt.date.fromisoformat(os_end_date)
    if isinstance(is_start_date, str):
        is_start_date = dt.date.fromisoformat(is_start_date)
    if isinstance(is_end_date, str):
        is_end_date = dt.date.fromisoformat(is_end_date)

    if os_start_date.year != is_end_date.year + 1:
        raise ValueError(
            f"Frozen window invariant violated: os_start_date year ({os_start_date.year}) "
            f"!= is_end_date year + 1 ({is_end_date.year + 1})"
        )

    is_returns = (
        is_df["pnl"].to_numpy().astype(float)
        if not is_df.is_empty()
        else np.array([], dtype=float)
    )
    os_returns = (
        os_df["pnl"].to_numpy().astype(float)
        if not os_df.is_empty()
        else np.array([], dtype=float)
    )

    is_moments = daily_moments(is_returns)
    if is_moments is not None:
        sr = float(is_moments.sr)
        t = int(is_moments.n)
        skew = float(is_moments.skew)
        kurt = float(is_moments.kurt)
    else:
        t = len(is_returns)
        sr = 0.0
        skew = 0.0
        kurt = 3.0

    trials = await load_trial_family(
        conn,
        user_id,
        submitted_at,
        is_start_date=is_start_date,
        is_end_date=is_end_date,
        own_is_run_id=is_run_id,
    )
    m_trials = len(trials)
    trial_run_ids = [rid for rid, _ in trials]

    if m_trials <= 1:
        k_clusters = m_trials
        cluster_sizes = [1] * m_trials
        v = 0.0
        sr0 = 0.0
    else:
        daily_sharpes = [trial_sr / math.sqrt(TRADING_DAYS_PER_YEAR) for _, trial_sr in trials]
        fallback_v = float(np.var(daily_sharpes, ddof=1))
        if math.isnan(fallback_v) or not math.isfinite(fallback_v) or fallback_v < 0.0:
            fallback_v = 0.0

        run_ids = [rid for rid, _ in trials]
        trial_returns_df = await load_trial_returns(conn, run_ids)

        if trial_returns_df.is_empty():
            k_clusters = m_trials
            cluster_sizes = [1] * m_trials
            v = fallback_v
        else:
            pivoted = trial_returns_df.pivot(index="date", on="run_id", values="pnl")
            common_df = pivoted.drop_nulls().sort("date")
            pnl_cols = sorted([c for c in pivoted.columns if c != "date"], key=int)

            if len(common_df) < 2 or len(pnl_cols) < 2:
                k_clusters = m_trials
                cluster_sizes = [1] * m_trials
                v = fallback_v
            else:
                valid_cols = []
                for c in pnl_cols:
                    col_vals = common_df[c].to_numpy().astype(float)
                    col_std = np.std(col_vals, ddof=1)
                    if not np.isnan(col_std) and col_std > 0.0:
                        valid_cols.append(c)

                if len(valid_cols) < 2:
                    k_clusters = m_trials
                    cluster_sizes = [1] * m_trials
                    v = fallback_v
                else:
                    cols_matrix = common_df.select(valid_cols).to_numpy().astype(float)
                    corr = np.corrcoef(cols_matrix.T)
                    clusters = onc_clusters(corr)
                    st = cluster_stats(cols_matrix, clusters)
                    k_clusters = st.k
                    cluster_sizes = st.cluster_sizes
                    v = st.v

        sr0 = 0.0 if k_clusters <= 1 else expected_max_sharpe(v, k_clusters)
        if math.isnan(sr0) or not math.isfinite(sr0):
            sr0 = 0.0

    if is_moments is None:
        dsr = 0.0
    else:
        dsr = psr(sr, sr0, t, skew, kurt)
    if math.isnan(dsr) or not math.isfinite(dsr):
        dsr = 0.0

    dsr_threshold = 1.0 - ps.significance
    dsr_check = check(
        stage=2,
        name="DSR",
        status="pass" if dsr >= dsr_threshold else "fail",
        value=dsr,
        threshold=dsr_threshold,
        detail={
            "sr": float(sr),
            "sr0": float(sr0),
            "t": int(t),
            "skew": float(skew),
            "kurt": float(kurt),
            "m_trials": int(m_trials),
            "v": float(v),
            "k_clusters": int(k_clusters),
            "cluster_sizes": [int(x) for x in cluster_sizes],
            "onc_version": ONC_VERSION,
            "seed": ONC_SEED,
            "n_init": ONC_N_INIT,
            "trial_run_ids": [int(x) for x in trial_run_ids],
            "excluded_unfinished_run_ids": [int(x) for x in (excluded_unfinished or [])],
        },
    )
    t_os = len(os_returns)
    os_moments = daily_moments(os_returns)
    if t_os < 2:
        psr_os = 0.0
    elif os_moments is None:
        psr_os = 0.5
    else:
        psr_os = psr(
            float(os_moments.sr),
            0.0,
            int(os_moments.n),
            float(os_moments.skew),
            float(os_moments.kurt),
        )
    if math.isnan(psr_os) or not math.isfinite(psr_os):
        psr_os = 0.0

    os_alive_confidence = float(ps.os_alive_confidence)
    os_sharpe_check = check(
        stage=2,
        name="OS_SHARPE_POSITIVE",
        status="pass" if psr_os > os_alive_confidence else "fail",
        value=psr_os,
        threshold=os_alive_confidence,
        detail={
            "sharpe_os": float(sharpe_os),
            "t_os": int(t_os),
        },
    )
    checks = [dsr_check, os_sharpe_check]
    return checks, sharpe_os


def score_marginal(
    *,
    r_cand: Sequence[float] | np.ndarray | None,
    r_p: Sequence[float] | np.ndarray | None,
    n_pool: int,
    min_n: int,
    significance: float,
) -> Check | None:
    if n_pool < min_n or r_cand is None or r_p is None:
        return None
    if hasattr(r_cand, "is_empty") and r_cand.is_empty():
        return None
    if len(r_cand) == 0:
        return None
    if hasattr(r_p, "is_empty") and r_p.is_empty():
        return None
    if len(r_p) == 0:
        return None

    import numpy as np

    from app.pool.mega import marginal_psr

    r_cand_arr = np.asarray(r_cand, dtype=float)
    r_p_arr = np.asarray(r_p, dtype=float)
    marginal_psr_val = float(marginal_psr(r_cand_arr, r_p_arr))
    marginal_threshold = 1.0 - significance
    gate_passed = marginal_psr_val >= marginal_threshold
    return check(
        stage=3,
        name="MARGINAL_CONTRIBUTION",
        status="pass" if gate_passed else "fail",
        value=marginal_psr_val,
        threshold=marginal_threshold,
        detail={
            "n_pool": n_pool,
            "psr": marginal_psr_val,
        },
    )
