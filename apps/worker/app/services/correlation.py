from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import polars as pl
from dateutil.relativedelta import relativedelta

from app.services.is_window import is_window_bounds


@dataclass(frozen=True)
class PairCorr:
    rho: float | None
    overlap_days: int
    skipped: bool


@dataclass(frozen=True)
class CorrDecision:
    passed: bool
    max_corr: float | None = None
    against: int | None = None
    correlated: list[int] = field(default_factory=list)
    skipped: list[tuple[int, int]] = field(default_factory=list)


def _clip(s: pl.DataFrame, window: tuple[dt.date, dt.date]) -> pl.DataFrame:
    start, end = window
    return s.filter((pl.col("date") >= start) & (pl.col("date") <= end))


def pairwise_corr(
    a: pl.DataFrame,
    b: pl.DataFrame,
    window: tuple[dt.date, dt.date],
    min_overlap_days: int,
) -> PairCorr:
    joined = _clip(a, window).join(_clip(b, window), on="date", how="inner", suffix="_b")
    n = joined.height
    if n < min_overlap_days:
        return PairCorr(rho=None, overlap_days=n, skipped=True)
    rho = joined.select(pl.corr("pnl", "pnl_b")).item()
    if rho is None or rho != rho:
        return PairCorr(rho=None, overlap_days=n, skipped=True)
    return PairCorr(rho=float(rho), overlap_days=n, skipped=False)


def self_corr_window(anchor_date: dt.date, years: int) -> tuple[dt.date, dt.date]:
    is_end = is_window_bounds(anchor_date)[1]
    return is_end - relativedelta(years=years), is_end


def decide_correlation(
    candidate_pnl: pl.DataFrame,
    candidate_sharpe: float,
    pool: list[tuple[int, pl.DataFrame, float]],
    window: tuple[dt.date, dt.date],
    thresholds: dict,
) -> CorrDecision:
    threshold = thresholds["corr_threshold"]
    margin = thresholds["corr_sharpe_margin"]
    min_overlap = thresholds["min_overlap_days"]

    correlated: list[tuple[int, float, float]] = []
    skipped: list[tuple[int, int]] = []
    max_corr: float | None = None

    for alpha_id, other_pnl, other_sharpe in pool:
        r = pairwise_corr(candidate_pnl, other_pnl, window, min_overlap)
        if r.skipped:
            skipped.append((alpha_id, r.overlap_days))
            continue
        if max_corr is None or r.rho > max_corr:
            max_corr = r.rho
        if r.rho >= threshold:
            correlated.append((alpha_id, r.rho, other_sharpe))

    if not correlated:
        return CorrDecision(passed=True, max_corr=max_corr, correlated=[], skipped=skipped)

    blocker_id, _, blocker_sharpe = max(correlated, key=lambda t: t[2])
    passed = candidate_sharpe >= margin * blocker_sharpe
    return CorrDecision(
        passed=passed,
        max_corr=max_corr,
        against=None if passed else blocker_id,
        correlated=[v for v, _, _ in correlated],
        skipped=skipped,
    )


DEFAULT_MIN_OVERLAP_DAYS = 252


@dataclass(frozen=True)
class SelfCorrResult:
    passed: bool
    max_corr: float | None = None
    min_corr: float | None = None
    against_alpha_id: int | None = None
    correlated: list[tuple[int, float]] = field(default_factory=list)
    all_rhos: list[tuple[int, float]] = field(default_factory=list)
    skipped: list[tuple[int, int]] = field(default_factory=list)


def evaluate_self_correlation(
    candidate_pnl: pl.DataFrame,
    candidate_sharpe: float,
    pool: list[tuple[int, pl.DataFrame, float]],
    window: tuple[dt.date, dt.date],
    thresholds: dict,
) -> SelfCorrResult:
    threshold = thresholds["corr_threshold"]
    margin = thresholds["corr_sharpe_margin"]
    min_overlap = thresholds["min_overlap_days"]

    all_rhos: list[tuple[int, float]] = []
    correlated: list[tuple[int, float]] = []
    skipped: list[tuple[int, int]] = []
    correlated_sharpe: dict[int, float] = {}

    for alpha_id, other_pnl, other_sharpe in pool:
        r = pairwise_corr(candidate_pnl, other_pnl, window, min_overlap)
        if r.skipped:
            skipped.append((alpha_id, r.overlap_days))
            continue
        all_rhos.append((alpha_id, r.rho))
        if r.rho >= threshold:
            correlated.append((alpha_id, r.rho))
            correlated_sharpe[alpha_id] = other_sharpe

    max_corr = max((rho for _, rho in all_rhos), default=None)
    min_corr = min((rho for _, rho in all_rhos), default=None)

    if not correlated:
        return SelfCorrResult(
            passed=True, max_corr=max_corr, min_corr=min_corr,
            correlated=correlated, all_rhos=all_rhos, skipped=skipped,
        )

    blocker_id, _ = max(correlated, key=lambda t: correlated_sharpe[t[0]])
    blocker_sharpe = correlated_sharpe[blocker_id]
    passed = candidate_sharpe >= margin * blocker_sharpe
    return SelfCorrResult(
        passed=passed, max_corr=max_corr, min_corr=min_corr,
        against_alpha_id=None if passed else blocker_id,
        correlated=correlated, all_rhos=all_rhos, skipped=skipped,
    )

