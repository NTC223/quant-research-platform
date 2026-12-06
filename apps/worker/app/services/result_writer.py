from __future__ import annotations

from dataclasses import asdict, is_dataclass
import datetime as dt
from typing import Any
import polars as pl

from app.services.metrics import Metrics, rating
from app.services.is_window import ISWindow
from app.services.settings_validation import ResolvedSettings
from app.services.portfolio import PORTFOLIO_RULE_VERSION
from alpha_engine.entity import ENTITY_KEY
from alpha_engine.iceberg_reader import LoadProvenance


BOOK_SIZE_DEFAULT = 20_000_000.0


def _daily_turnover(
    weights_df: pl.DataFrame | None,
    dates: list[str],
    book_size: float,
    traded_df: pl.DataFrame | None = None,
) -> list[float | None]:
    if (
        traded_df is not None
        and not traded_df.is_empty()
        and book_size > 0
        and {"date", "traded"} <= set(traded_df.columns)
    ):
        by_date = {
            (d.isoformat() if hasattr(d, "isoformat") else str(d)): float(v) / book_size
            for d, v in zip(traded_df["date"].to_list(), traded_df["traded"].to_list())
        }
        return [by_date.get(d) for d in dates]

    if (
        weights_df is None or weights_df.is_empty() or book_size <= 0
        or not {"date", "w", ENTITY_KEY} <= set(weights_df.columns)
    ):
        return [None] * len(dates)
    delta = (
        weights_df.select(["date", ENTITY_KEY, "w"])
        .sort([ENTITY_KEY, "date"])
        .with_columns(
            (pl.col("w").fill_null(0.0) - pl.col("w").fill_null(0.0).shift(1).over(ENTITY_KEY).fill_null(0.0))
            .abs().alias("d")
        )
        .group_by("date").agg(pl.col("d").sum().alias("vol")).sort("date")
    )
    ds = delta["date"].to_list()
    by_date = {
        (d.isoformat() if hasattr(d, "isoformat") else str(d)): float(v) / book_size
        for d, v in zip(ds[1:], delta["vol"].to_list()[1:])
    }
    return [by_date.get(d) for d in dates]


def build_result_row(
    metrics: Metrics,
    is_gate_checks: list[dict],
    is_gate_pass: bool,
    window: ISWindow,
    settings_resolved: ResolvedSettings,
    provenance: LoadProvenance,
    pnl_df: pl.DataFrame,
    weights_df: pl.DataFrame,
    train_test: tuple[Metrics, Metrics] | None,
    yearly: dict[int, Metrics] | None,
    subuniverse_sharpe: float = 0.0,
    two_year_sharpe: Metrics | float | None = None,
    book_size: float = BOOK_SIZE_DEFAULT,
    dsl_version: str = "1.0.0",
    operator_registry_version: str = "1.0.0",
    catalog_version: str = "1.0.0",
    traded_df: pl.DataFrame | None = None,
) -> dict[str, Any]:
    eps = 1e-6 * book_size

    if pnl_df is not None and not pnl_df.is_empty() and "date" in pnl_df.columns and "pnl" in pnl_df.columns:
        sorted_pnl = pnl_df.sort("date")
        pnl_dates = [
            d.isoformat() if hasattr(d, "isoformat") else str(d)
            for d in sorted_pnl["date"].to_list()
        ]
        pnl_values = [float(x) for x in sorted_pnl["pnl"].to_list()]

        daily_returns = {
            "dates": pnl_dates,
            "values": pnl_values,
            "turnover": _daily_turnover(weights_df, pnl_dates, float(book_size), traded_df=traded_df),
        }
    else:
        daily_returns = {"dates": [], "values": []}

    positions: dict[str, float] = {}
    max_weight_pct = 0.0
    instrument_count_ok = False

    if weights_df is not None and not weights_df.is_empty() and "date" in weights_df.columns:
        last_date = weights_df["date"].max()
        last_day_df = weights_df.filter(pl.col("date") == last_date)
        if ENTITY_KEY in last_day_df.columns and "w" in last_day_df.columns:
            for row in last_day_df.iter_rows(named=True):
                w = row.get("w")
                if w is not None and abs(float(w)) > eps:
                    positions[str(row[ENTITY_KEY])] = float(w)

            abs_weights = [
                abs(float(w)) for w in last_day_df["w"].to_list()
                if w is not None
            ]
            sum_w = sum(abs_weights)
            max_w = max(abs_weights) if abs_weights else 0.0
            if sum_w > 0.0:
                max_weight_pct = float(max_w / sum_w)

            instrument_count_ok = len(positions) > 0

    weight_distribution = {
        "max_weight": max_weight_pct,
        "instrument_count_ok": instrument_count_ok,
    }

    train_test_metrics = None
    if train_test is not None:
        train_m, test_m = train_test
        train_test_metrics = {
            "train": asdict(train_m) if is_dataclass(train_m) else train_m,
            "test": asdict(test_m) if is_dataclass(test_m) else test_m,
        }

    yearly_dict: dict[str, Any] = {}
    if yearly:
        for y, m in yearly.items():
            yearly_dict[str(y)] = asdict(m) if is_dataclass(m) else m

    if isinstance(two_year_sharpe, Metrics):
        two_year_sharpe_val: float | None = float(two_year_sharpe.sharpe)
    elif two_year_sharpe is not None:
        two_year_sharpe_val = float(two_year_sharpe)
    else:
        two_year_sharpe_val = None

    settings_dict = dict(asdict(settings_resolved) if is_dataclass(settings_resolved) else settings_resolved)
    settings_dict["portfolio_rule_version"] = PORTFOLIO_RULE_VERSION
    source_snapshot_ids = getattr(provenance, "snapshot_ids", getattr(provenance, "source_snapshot_ids", {}))
    data_build_id = provenance.data_build_id

    anchor_date = window.anchor_date
    is_start_date = window.is_start_date
    is_end_date = window.is_end_date
    test_start_date = window.test_start_date


    sharpe = float(metrics.sharpe)
    returns = float(metrics.returns)
    volatility = float(metrics.volatility)
    max_drawdown = float(metrics.max_drawdown)
    turnover = float(metrics.turnover)
    win_rate = float(metrics.win_rate)
    fitness = float(metrics.fitness)
    margin = float(metrics.margin)

    return {
        "sharpe": sharpe,
        "returns": returns,
        "volatility": volatility,
        "max_drawdown": max_drawdown,
        "turnover": turnover,
        "win_rate": win_rate,
        "avg_trade_duration": None,
        "daily_returns": daily_returns,
        "positions": positions,
        "execution_time_seconds": None,
        "fitness": fitness,
        "margin": margin,
        "two_year_sharpe": two_year_sharpe_val,
        "subuniverse_sharpe": float(subuniverse_sharpe),
        "train_test_metrics": train_test_metrics,
        "yearly_metrics": yearly_dict,
        "weight_distribution": weight_distribution,
        "is_gate": is_gate_checks,
        "settings_resolved": settings_dict,
        "source_snapshot_ids": source_snapshot_ids,
        "dsl_version": dsl_version,
        "operator_registry_version": operator_registry_version,
        "catalog_version": catalog_version,
        "data_build_id": data_build_id,
        "anchor_date": anchor_date,
        "portfolio_rule_version": PORTFOLIO_RULE_VERSION,
        "is_start_date": is_start_date,
        "is_end_date": is_end_date,
        "test_start_date": test_start_date,
    }
