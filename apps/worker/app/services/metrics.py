from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
import math
from typing import Sequence
import polars as pl

from alpha_engine.entity import ENTITY_KEY
from app.services.annualization import TRADING_DAYS_PER_YEAR


@dataclass(frozen=True)
class Metrics:
    returns: float
    volatility: float
    sharpe: float
    max_drawdown: float
    turnover: float
    fitness: float
    margin: float
    win_rate: float
    long_count: int
    short_count: int


def daily_traded(weights_full: pl.DataFrame, start: dt.date) -> pl.DataFrame:
    from app.services.excluded_periods import drop_excluded_days

    if (
        weights_full.is_empty()
        or not {"date", "w", ENTITY_KEY} <= set(weights_full.columns)
    ):
        return pl.DataFrame(schema={"date": pl.Date, "traded": pl.Float64})

    sorted_weights = weights_full.select(["date", ENTITY_KEY, "w"]).sort([ENTITY_KEY, "date"])
    delta_df = sorted_weights.with_columns(
        (pl.col("w").fill_null(0.0) - pl.col("w").fill_null(0.0).shift(1).over(ENTITY_KEY).fill_null(0.0))
        .abs()
        .alias("abs_delta_w")
    )
    daily_turnover_df = (
        delta_df.group_by("date")
        .agg(pl.col("abs_delta_w").sum().alias("traded"))
        .sort("date")
    )
    filtered = daily_turnover_df.filter(pl.col("date") >= start)
    return drop_excluded_days(filtered, date_col="date").sort("date")


def trim_leading_zero_days(
    pnl_df: pl.DataFrame,
    traded_df: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame | None]:
    if (
        pnl_df.is_empty()
        or "date" not in pnl_df.columns
        or "pnl" not in pnl_df.columns
    ):
        return pnl_df, traded_df

    sorted_pnl = pnl_df.sort("date")
    nonzero_df = sorted_pnl.filter(pl.col("pnl").abs() > 0.0)
    if nonzero_df.is_empty():
        empty_pnl = pnl_df.clear()
        empty_traded = (
            traded_df.clear()
            if traded_df is not None
            else None
        )
        return empty_pnl, empty_traded

    first_date = nonzero_df.select(pl.col("date").min()).item()
    trimmed_pnl = sorted_pnl.filter(pl.col("date") >= first_date)
    trimmed_traded = (
        traded_df.filter(pl.col("date") >= first_date).sort("date")
        if traded_df is not None and "date" in traded_df.columns
        else traded_df
    )
    return trimmed_pnl, trimmed_traded


def compute_metrics(
    pnl: Sequence[float],
    weights: pl.DataFrame,
    book_size: float,
    window: int = TRADING_DAYS_PER_YEAR,
    weights_before: pl.DataFrame | None = None,
    traded: Sequence[float] | None = None,
) -> Metrics:
    pnl_list = [float(x) for x in pnl]
    n = len(pnl_list)

    if n == 0 or book_size <= 0.0:
        return Metrics(
            returns=0.0,
            volatility=0.0,
            sharpe=0.0,
            max_drawdown=0.0,
            turnover=0.0,
            fitness=0.0,
            margin=0.0,
            win_rate=0.0,
            long_count=0,
            short_count=0,
        )

    mean_pnl = sum(pnl_list) / n
    equity_base = 0.5 * book_size
    returns = (mean_pnl * window) / equity_base
    win_rate = sum(1 for x in pnl_list if x > 0) / n

    if n >= 2:
        variance = sum((x - mean_pnl) ** 2 for x in pnl_list) / (n - 1)
        std_pnl = math.sqrt(variance)
    else:
        std_pnl = 0.0

    if std_pnl > 0.0:
        volatility = (std_pnl * math.sqrt(window)) / equity_base
        sharpe = (mean_pnl / std_pnl) * math.sqrt(window)
    else:
        volatility = 0.0
        sharpe = 0.0

    cum_pnl = pnl_list[0]
    running_max = cum_pnl
    max_dd_dollars = 0.0
    for p in pnl_list[1:]:
        cum_pnl += p
        if cum_pnl > running_max:
            running_max = cum_pnl
        dd = cum_pnl - running_max
        if dd < max_dd_dollars:
            max_dd_dollars = dd
    max_drawdown = max_dd_dollars / equity_base

    turnover = 0.0
    margin = 0.0

    if traded is not None:
        traded_list = [float(x) for x in traded]
        if len(traded_list) > 0:
            mean_daily_volume = sum(traded_list) / len(traded_list)
            turnover = mean_daily_volume / book_size
            total_traded_volume = sum(traded_list)
            if total_traded_volume > 0.0:
                margin = sum(pnl_list) / total_traded_volume
    elif not weights.is_empty() and "date" in weights.columns and "w" in weights.columns and ENTITY_KEY in weights.columns:
        dates = weights.select("date").unique().sort("date")["date"].to_list()
        if len(dates) > 0:
            if weights_before is not None and not weights_before.is_empty():
                target_cols = ["date", ENTITY_KEY, "w"]
                w_subset = weights.select(target_cols)
                wb_subset = weights_before.select(target_cols)
                combined = pl.concat([wb_subset, w_subset]).sort([ENTITY_KEY, "date"])
                min_target_date = dates[0]
                delta_df = combined.with_columns(
                    (pl.col("w").fill_null(0.0) - pl.col("w").fill_null(0.0).shift(1).over(ENTITY_KEY).fill_null(0.0))
                    .abs()
                    .alias("abs_delta_w")
                )
                daily_turnover_df = (
                    delta_df.group_by("date")
                    .agg(pl.col("abs_delta_w").sum().alias("daily_volume"))
                    .sort("date")
                )
                transition_volumes = (
                    daily_turnover_df.filter(pl.col("date") >= min_target_date)["daily_volume"]
                    .fill_null(0.0)
                    .to_list()
                )
            elif len(dates) > 1:
                sorted_weights = weights.sort([ENTITY_KEY, "date"])
                delta_df = sorted_weights.with_columns(
                    (pl.col("w").fill_null(0.0) - pl.col("w").fill_null(0.0).shift(1).over(ENTITY_KEY).fill_null(0.0))
                    .abs()
                    .alias("abs_delta_w")
                )
                daily_turnover_df = (
                    delta_df.group_by("date")
                    .agg(pl.col("abs_delta_w").sum().alias("daily_volume"))
                    .sort("date")
                )
                transition_volumes = (
                    daily_turnover_df.filter(pl.col("date") > dates[0])["daily_volume"]
                    .fill_null(0.0)
                    .to_list()
                )
            else:
                transition_volumes = []

            if transition_volumes:
                mean_daily_volume = sum(transition_volumes) / len(transition_volumes)
                turnover = mean_daily_volume / book_size
                total_traded_volume = sum(transition_volumes)
                if total_traded_volume > 0.0:
                    margin = sum(pnl_list) / total_traded_volume

    if sharpe != 0.0 and returns != 0.0:
        eff_turnover = max(turnover, 0.125)
        fitness = sharpe * math.sqrt(abs(returns) / eff_turnover)
    else:
        fitness = 0.0

    long_count = 0
    short_count = 0
    if not weights.is_empty() and "date" in weights.columns and "w" in weights.columns:
        daily_counts = weights.group_by("date").agg(
            (pl.col("w") > 0).sum().alias("long_n"),
            (pl.col("w") < 0).sum().alias("short_n"),
        )
        if not daily_counts.is_empty():
            long_count = round(daily_counts["long_n"].mean())
            short_count = round(daily_counts["short_n"].mean())

    return Metrics(
        returns=returns,
        volatility=volatility,
        sharpe=sharpe,
        max_drawdown=max_drawdown,
        turnover=turnover,
        fitness=fitness,
        margin=margin,
        win_rate=win_rate,
        long_count=long_count,
        short_count=short_count,
    )


def rating(fitness: float) -> str:
    if fitness >= 2.5:
        return "Spectacular"
    elif fitness >= 2.0:
        return "Excellent"
    elif fitness >= 1.5:
        return "Good"
    elif fitness >= 1.0:
        return "Average"
    else:
        return "Needs Improvement"


def split_train_test(
    pnl_df: pl.DataFrame,
    weights_df: pl.DataFrame,
    book_size: float,
    test_start_date: dt.date | None,
    window: int = TRADING_DAYS_PER_YEAR,
    traded_df: pl.DataFrame | None = None,
) -> tuple[Metrics, Metrics] | None:
    if test_start_date is None:
        return None

    train_pnl_df = pnl_df.filter(pl.col("date") < test_start_date).sort("date")
    train_weights_df = weights_df.filter(pl.col("date") < test_start_date)
    train_pnl = train_pnl_df["pnl"].to_list() if not train_pnl_df.is_empty() else []
    train_traded = (
        traded_df.filter(pl.col("date") < test_start_date).sort("date")["traded"].to_list()
        if traded_df is not None and not traded_df.is_empty() and "traded" in traded_df.columns
        else None
    )
    train_metrics = compute_metrics(
        train_pnl, train_weights_df, book_size=book_size, window=window, traded=train_traded,
    )

    test_pnl_df = pnl_df.filter(pl.col("date") >= test_start_date).sort("date")
    test_weights_df = weights_df.filter(pl.col("date") >= test_start_date)
    test_pnl = test_pnl_df["pnl"].to_list() if not test_pnl_df.is_empty() else []
    test_traded = (
        traded_df.filter(pl.col("date") >= test_start_date).sort("date")["traded"].to_list()
        if traded_df is not None and not traded_df.is_empty() and "traded" in traded_df.columns
        else None
    )

    weights_before = None
    if not train_weights_df.is_empty():
        weights_before = (
            train_weights_df.sort([ENTITY_KEY, "date"])
            .group_by(ENTITY_KEY, maintain_order=True)
            .last()
        )

    test_metrics = compute_metrics(
        test_pnl,
        test_weights_df,
        book_size=book_size,
        window=window,
        weights_before=weights_before,
        traded=test_traded,
    )

    return (train_metrics, test_metrics)


def yearly_metrics(
    pnl_df: pl.DataFrame,
    weights_df: pl.DataFrame,
    book_size: float,
    window: int = TRADING_DAYS_PER_YEAR,
    traded_df: pl.DataFrame | None = None,
) -> dict[int, Metrics]:
    if pnl_df.is_empty() or "date" not in pnl_df.columns:
        return {}

    years = (
        pnl_df.select(pl.col("date").dt.year().alias("year"))
        .unique()
        .sort("year")["year"]
        .to_list()
    )

    result: dict[int, Metrics] = {}
    for i, y in enumerate(years):
        y_pnl_df = pnl_df.filter(pl.col("date").dt.year() == y).sort("date")
        y_weights_df = weights_df.filter(pl.col("date").dt.year() == y)
        y_pnl = y_pnl_df["pnl"].to_list() if not y_pnl_df.is_empty() else []
        y_traded = (
            traded_df.filter(pl.col("date").dt.year() == y).sort("date")["traded"].to_list()
            if traded_df is not None and not traded_df.is_empty() and "traded" in traded_df.columns
            else None
        )

        weights_before = None
        if i > 0 and not weights_df.is_empty():
            prev_weights = weights_df.filter(pl.col("date").dt.year() == y - 1)
            if prev_weights.is_empty():
                prev_weights = weights_df.filter(pl.col("date") < dt.date(y, 1, 1))
            if not prev_weights.is_empty():
                weights_before = (
                    prev_weights.sort([ENTITY_KEY, "date"])
                    .group_by(ENTITY_KEY, maintain_order=True)
                    .last()
                )

        result[y] = compute_metrics(
            y_pnl,
            y_weights_df,
            book_size=book_size,
            window=window,
            weights_before=weights_before,
            traded=y_traded,
        )

    return result
