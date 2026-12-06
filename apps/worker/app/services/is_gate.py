from __future__ import annotations

import datetime as dt
import math
from typing import Any
import polars as pl

from alpha_engine.entity import ENTITY_KEY
from app.services.correlation import SelfCorrResult
from app.services.excluded_periods import drop_excluded_days
from app.services.metrics import Metrics, compute_metrics, daily_traded
from app.services.portfolio import compute_pnl
from app.services.universe_registry import UniverseSpec, get_universe, sub_universe_size


def subuniverse_cutoff(sub_n: int, alpha_n: int, alpha_sharpe: float) -> float:
    if alpha_n <= 0 or sub_n < 0:
        return 0.0
    return 0.75 * math.sqrt(sub_n / alpha_n) * alpha_sharpe


def compute_subuniverse_sharpe(
    weights: pl.DataFrame,
    book_size: float,
    membership: pl.DataFrame,
    sub_mask_col: str,
    is_start: dt.date | None = None,
    exec_col: str | None = None,
) -> float:
    if weights.is_empty() or book_size <= 0.0:
        return 0.0
    for req_col in ("date", ENTITY_KEY, "w", "returns"):
        if req_col not in weights.columns:
            return 0.0
    if not sub_mask_col or sub_mask_col not in membership.columns:
        return 0.0

    cols_to_select = ["date", ENTITY_KEY, "w", "returns"]
    if exec_col is not None and exec_col in weights.columns:
        cols_to_select.append(exec_col)

    df = weights.select(cols_to_select).sort(["date", ENTITY_KEY])
    df = df.join(
        membership.select(["date", ENTITY_KEY, sub_mask_col]),
        on=["date", ENTITY_KEY],
        how="left",
    )
    df = df.with_columns(
        pl.when(pl.col(sub_mask_col).fill_null(False))
        .then(pl.col("w"))
        .otherwise(None)
        .alias("w_sub")
    )

    df = df.with_columns(
        (pl.col("w_sub") - pl.col("w_sub").mean().over("date")).alias("s_neut")
    )

    abs_sum = pl.col("s_neut").abs().sum().over("date")
    df = df.with_columns(
        pl.when(pl.col("s_neut").is_null())
        .then(None)
        .when((abs_sum == 0.0) | abs_sum.is_null())
        .then(0.0)
        .otherwise(pl.col("s_neut") / abs_sum * book_size)
        .alias("w_new")
    )

    df = df.sort([ENTITY_KEY, "date"])
    df = df.with_columns(
        pl.col("w_new").shift(1).over(ENTITY_KEY).alias("w_eff")
    )

    sub_weights_full = df.with_columns(pl.col("w_new").fill_null(0.0).alias("w"))
    actual_exec_col = exec_col if (exec_col is not None and exec_col in sub_weights_full.columns) else None
    pnl_df = compute_pnl(sub_weights_full, returns_col="returns", exec_col=actual_exec_col)

    start_date = is_start if is_start is not None else df.select(pl.col("date").min()).item()
    pnl_df = pnl_df.filter(pl.col("date") >= start_date)
    pnl_df = drop_excluded_days(pnl_df, date_col="date")

    sub_weights = sub_weights_full.filter(pl.col("date") >= start_date)
    sub_weights = drop_excluded_days(sub_weights, date_col="date")

    sub_traded_df = daily_traded(sub_weights_full, start=start_date)
    traded_list = (
        sub_traded_df["traded"].to_list()
        if not sub_traded_df.is_empty() and "traded" in sub_traded_df.columns
        else None
    )

    pnl_list = pnl_df["pnl"].to_list() if not pnl_df.is_empty() and "pnl" in pnl_df.columns else []
    sub_metrics = compute_metrics(
        pnl_list, sub_weights, book_size=book_size, traded=traded_list,
    )
    return sub_metrics.sharpe


def build_self_correlation_check(
    result: SelfCorrResult | None,
    threshold: float,
    margin: float,
    error: str | None = None,
) -> dict:
    if error is not None:
        return {
            "name": "Self-correlation",
            "status": "FAIL",
            "value": None,
            "cutoff": None,
            "message": f"Self-correlation check failed to compute: {error}. Please retry.",
        }
    if result is None:
        return {
            "name": "Self-correlation",
            "status": "PENDING",
            "value": None,
            "cutoff": threshold,
            "message": "Self-correlation check pending.",
        }
    if result.max_corr is None:
        return {
            "name": "Self-correlation",
            "status": "PASS",
            "value": None,
            "cutoff": threshold,
            "message": "No correlated alphas found.",
        }
    if not result.correlated:
        return {
            "name": "Self-correlation",
            "status": "PASS",
            "value": result.max_corr,
            "cutoff": threshold,
            "message": f"Self-correlation of {result.max_corr:.2f} is below cutoff of {threshold}.",
        }
    if result.passed:
        return {
            "name": "Self-correlation",
            "status": "PASS",
            "value": result.max_corr,
            "cutoff": threshold,
            "message": (
                f"Self-correlation of {result.max_corr:.2f} exceeds cutoff of {threshold}, "
                f"but Sharpe is >= {margin}x higher than the correlated alpha."
            ),
        }
    return {
        "name": "Self-correlation",
        "status": "FAIL",
        "value": result.max_corr,
        "cutoff": threshold,
        "message": f"Self-correlation of {result.max_corr:.2f} is above cutoff of {threshold}.",
    }


def evaluate_is_gate(
    metrics: Metrics,
    weights: pl.DataFrame,
    subuniverse_sharpe: float,
    universe: UniverseSpec | None = None,
    trading_days: list[dt.date] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    if universe is None:
        universe = get_universe("TOP3000")
    if trading_days is None:
        trading_days = []

    has_no_positions = (
        weights.is_empty()
        or not {"date", "w"} <= set(weights.columns)
        or bool(weights["w"].fill_null(0.0).abs().max() == 0.0)
    )

    checks: list[dict[str, Any]] = []

    sharpe_cutoff = universe.sharpe_cutoff
    sharpe_pass = metrics.sharpe > sharpe_cutoff
    checks.append({
        "name": "Sharpe",
        "status": "PASS" if sharpe_pass else "FAIL",
        "value": metrics.sharpe,
        "cutoff": sharpe_cutoff,
        "message": f"Sharpe of {metrics.sharpe} is {'above' if sharpe_pass else 'below'} cutoff of {sharpe_cutoff}.",
    })

    if has_no_positions:
        checks.append({
            "name": "Fitness",
            "status": "ERROR",
            "value": None,
            "cutoff": None,
            "message": "Fitness check error.",
        })
    else:
        fitness_cutoff = universe.fitness_cutoff
        fitness_pass = metrics.fitness > fitness_cutoff
        checks.append({
            "name": "Fitness",
            "status": "PASS" if fitness_pass else "FAIL",
            "value": metrics.fitness,
            "cutoff": fitness_cutoff,
            "message": f"Fitness of {metrics.fitness} is {'above' if fitness_pass else 'below'} cutoff of {fitness_cutoff}.",
        })

    to_low_cutoff = universe.turnover_min
    to_low_pass = metrics.turnover > to_low_cutoff
    checks.append({
        "name": "Turnover (lower bound)",
        "status": "PASS" if to_low_pass else "FAIL",
        "value": metrics.turnover,
        "cutoff": to_low_cutoff,
        "message": f"Turnover (lower bound) of {metrics.turnover} is {'above' if to_low_pass else 'below'} cutoff of {to_low_cutoff}.",
    })

    to_high_cutoff = universe.turnover_max
    to_high_pass = metrics.turnover < to_high_cutoff
    checks.append({
        "name": "Turnover (upper bound)",
        "status": "PASS" if to_high_pass else "FAIL",
        "value": metrics.turnover,
        "cutoff": to_high_cutoff,
        "message": f"Turnover (upper bound) of {metrics.turnover} is {'below' if to_high_pass else 'above'} cutoff of {to_high_cutoff}.",
    })

    max_weight_pct = 0.0
    ok_days_ratio = 0.0
    if not weights.is_empty() and {"date", "w"} <= set(weights.columns):
        daily = (
            weights.with_columns(pl.col("w").fill_null(0.0).abs().alias("_abs_w"))
            .group_by("date")
            .agg([
                pl.col("_abs_w").max().alias("_max_w"),
                pl.col("_abs_w").sum().alias("_sum_w"),
                (pl.col("_abs_w") > 0.0).sum().alias("_n_weighted"),
            ])
        )
        if not daily.is_empty():
            ratios = daily.with_columns(
                pl.when(pl.col("_sum_w") > 0.0)
                .then(pl.col("_max_w") / pl.col("_sum_w"))
                .otherwise(0.0)
                .alias("_ratio")
            )
            max_ratio = ratios["_ratio"].max()
            if max_ratio is not None:
                max_weight_pct = float(max_ratio)
            ok_days = int(
                daily.filter(pl.col("_n_weighted") >= universe.min_instruments).height
            )
            weighted_dates = daily.filter(pl.col("_n_weighted") > 0)["date"]
            if weighted_dates.is_empty():
                ok_days_ratio = 0.0
            else:
                first_weighted = weighted_dates.min()
                total_days = sum(1 for d in trading_days if d >= first_weighted)
                ok_days_ratio = (ok_days / total_days) if total_days else 0.0

    max_weight_cutoff = universe.max_weight_cutoff
    max_weight_pass = (
        max_weight_pct < max_weight_cutoff
        and ok_days_ratio >= universe.min_days_ratio
    )
    checks.append({
        "name": "Max weight",
        "status": "PASS" if max_weight_pass else "FAIL",
        "value": {
            "max_weight": max_weight_pct,
            "ok_days_ratio": ok_days_ratio,
            "min_instruments": universe.min_instruments,
        },
        "cutoff": {
            "max_weight": max_weight_cutoff,
            "min_days_ratio": universe.min_days_ratio,
        },
        "message": (
            f"Max weight of {max_weight_pct} is "
            f"{'below' if max_weight_pct < max_weight_cutoff else 'above'} cutoff of {max_weight_cutoff}; "
            f"{ok_days_ratio:.2%} of trading days had at least {universe.min_instruments} weighted instruments."
        ),
    })

    sub_size = sub_universe_size(universe)
    if sub_size is None:
        checks.append({
            "name": "Sub-universe Sharpe",
            "status": "PENDING",
            "value": None,
            "cutoff": None,
            "message": f"Universe {universe.name} has no next liquid basket; sub-universe test not applicable.",
        })
    elif has_no_positions:
        checks.append({
            "name": "Sub-universe Sharpe",
            "status": "ERROR",
            "value": None,
            "cutoff": None,
            "message": "Sub-universe universe Sharpe check error.",
        })
    else:
        sub_cutoff = subuniverse_cutoff(sub_size, universe.size, metrics.sharpe)
        sub_pass = subuniverse_sharpe >= sub_cutoff
        checks.append({
            "name": "Sub-universe Sharpe",
            "status": "PASS" if sub_pass else "FAIL",
            "value": subuniverse_sharpe,
            "cutoff": sub_cutoff,
            "message": f"Sub-universe Sharpe of {subuniverse_sharpe} is {'above' if sub_pass else 'below'} cutoff of {sub_cutoff}.",
        })

    checks.append({
        "name": "Self-correlation",
        "status": "PENDING",
        "value": None,
        "cutoff": None,
        "message": "Not computable in E1 -- requires the full alpha database, deferred to a later phase.",
    })

    is_gate_pass = not any(c["status"] == "FAIL" for c in checks)
    return checks, is_gate_pass
