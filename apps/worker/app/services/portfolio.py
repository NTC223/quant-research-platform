from __future__ import annotations

from typing import Literal, TYPE_CHECKING
import polars as pl

from alpha_engine.entity import ENTITY_KEY

if TYPE_CHECKING:
    from app.services.settings_validation import ResolvedSettings


EXECUTION_PRICE: Literal["vwap", "close"] = "vwap"
PORTFOLIO_RULE_VERSION: str = "2"


class PortfolioError(Exception):
    pass


def build_weights(
    signal_frame: pl.DataFrame,
    settings: ResolvedSettings,
    group_col: str | None = None,
) -> pl.DataFrame:
    for req_col in ("date", ENTITY_KEY, "signal"):
        if req_col not in signal_frame.columns:
            raise PortfolioError(
                f"Required column '{req_col}' not found in signal_frame (available: {signal_frame.columns})"
            )

    df = signal_frame.sort([ENTITY_KEY, "date"])

    s = pl.col("signal")

    neutralization = settings.neutralization
    if neutralization == "none":
        s_neut = s
    elif neutralization == "market":
        s_neut = s - s.mean().over("date")
    elif neutralization in {"sector", "industry"}:
        if not group_col or group_col not in df.columns:
            raise PortfolioError(
                f"Neutralization '{neutralization}' requires group column '{group_col}' "
                f"to be present in frame, but it was missing (available columns: {df.columns})."
            )
        if df.is_empty() or df[group_col].is_null().all():
            raise PortfolioError(
                f"Neutralization '{neutralization}' failed: group column '{group_col}' "
                f"is entirely null (missing group classification data)."
            )
        s_neut = s - s.mean().over(["date", group_col])
    else:
        raise PortfolioError(f"Unsupported neutralization mode: '{neutralization}'")

    abs_sum = s_neut.abs().sum().over("date")
    w_norm = (
        pl.when(s_neut.is_null())
        .then(None)
        .when((abs_sum == 0.0) | abs_sum.is_null())
        .then(0.0)
        .otherwise(s_neut / abs_sum * settings.book_size)
    )
    df = df.with_columns(w_norm.alias("w"))

    if settings.truncation > 0:
        limit = settings.truncation * settings.book_size
        dates_to_truncate = (
            df.filter(pl.col("w").abs() > limit + 1e-6)["date"]
            .unique()
            .to_list()
        )
        if dates_to_truncate:
            if neutralization == "none":
                w_clipped = (
                    pl.when(pl.col("w").is_null())
                    .then(None)
                    .when(pl.col("w") > limit)
                    .then(limit)
                    .when(pl.col("w") < -limit)
                    .then(-limit)
                    .otherwise(pl.col("w"))
                )
                clipped_abs_sum = w_clipped.abs().sum().over("date")
                w_rescaled = (
                    pl.when(w_clipped.is_null())
                    .then(None)
                    .when((clipped_abs_sum == 0.0) | clipped_abs_sum.is_null())
                    .then(0.0)
                    .otherwise(w_clipped / clipped_abs_sum * settings.book_size)
                )
                df = df.with_columns(
                    pl.when(pl.col("date").is_in(dates_to_truncate))
                    .then(w_rescaled)
                    .otherwise(pl.col("w"))
                    .alias("w")
                )
            else:
                active_dates = set(dates_to_truncate)
                for _ in range(50):
                    if not active_dates:
                        break
                    still_active = (
                        df.filter(
                            pl.col("date").is_in(active_dates)
                            & (pl.col("w").abs() > limit + 1e-6)
                        )["date"]
                        .unique()
                        .to_list()
                    )
                    if not still_active:
                        break
                    active_dates = set(still_active)

                    w_clipped = (
                        pl.when(pl.col("w").is_null())
                        .then(None)
                        .when(pl.col("w") > limit)
                        .then(limit)
                        .when(pl.col("w") < -limit)
                        .then(-limit)
                        .otherwise(pl.col("w"))
                    )
                    clipped_abs_sum = w_clipped.abs().sum().over("date")
                    w_rescaled = (
                        pl.when(w_clipped.is_null())
                        .then(None)
                        .when((clipped_abs_sum == 0.0) | clipped_abs_sum.is_null())
                        .then(0.0)
                        .otherwise(w_clipped / clipped_abs_sum * settings.book_size)
                    )
                    df = df.with_columns(
                        pl.when(pl.col("date").is_in(active_dates))
                        .then(w_rescaled)
                        .otherwise(pl.col("w"))
                        .alias("w")
                    )

                neut_key = "date" if neutralization == "market" else ["date", group_col]
                mean_w = pl.col("w").mean().over(neut_key)
                w_neut = (
                    pl.when(pl.col("w").is_null())
                    .then(None)
                    .otherwise(pl.col("w") - mean_w)
                )
                reneut_abs_sum = w_neut.abs().sum().over("date")
                w_final = (
                    pl.when(w_neut.is_null())
                    .then(None)
                    .when((reneut_abs_sum == 0.0) | reneut_abs_sum.is_null())
                    .then(0.0)
                    .otherwise(w_neut / reneut_abs_sum * settings.book_size)
                )
                df = df.with_columns(
                    pl.when(pl.col("date").is_in(dates_to_truncate))
                    .then(w_final)
                    .otherwise(pl.col("w"))
                    .alias("w")
                )

    w_eff_expr = pl.col("w").shift(1).over(ENTITY_KEY)
    df = df.with_columns(w_eff_expr.alias("w_eff"))

    return df.sort(["date", ENTITY_KEY])


def compute_pnl(
    weights: pl.DataFrame,
    returns_col: str = "returns",
    exec_col: str | None = None,
) -> pl.DataFrame:
    if "date" not in weights.columns:
        raise PortfolioError(f"Missing 'date' column in weights DataFrame (available: {weights.columns})")
    if "w_eff" not in weights.columns:
        raise PortfolioError(f"Missing 'w_eff' column in weights DataFrame (available: {weights.columns})")
    if returns_col not in weights.columns:
        raise PortfolioError(f"Missing returns column '{returns_col}' in weights DataFrame (available: {weights.columns})")
    if exec_col is not None:
        if exec_col not in weights.columns:
            raise PortfolioError(f"Missing execution price column '{exec_col}' in weights DataFrame (available: {weights.columns})")
        if "w" not in weights.columns:
            raise PortfolioError(f"Missing 'w' column in weights DataFrame required when exec_col is provided (available: {weights.columns})")

    sym_pnl = pl.col("w_eff") * pl.col(returns_col)
    if exec_col is not None:
        traded = pl.col("w").fill_null(0.0) - pl.col("w_eff").fill_null(0.0)
        sym_pnl = sym_pnl.fill_null(0.0) + (traded * pl.col(exec_col)).fill_null(0.0)

    pnl_df = (
        weights.with_columns(
            sym_pnl.alias("_sym_pnl")
        )
        .group_by("date")
        .agg(
            pl.col("_sym_pnl").sum().fill_null(0.0).alias("pnl")
        )
        .sort("date")
    )
    return pnl_df

