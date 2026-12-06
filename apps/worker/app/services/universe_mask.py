from __future__ import annotations

import datetime as dt
from typing import Sequence
import polars as pl

from alpha_engine.entity import ENTITY_KEY
from alpha_engine.polars_operators import POLARS_OPERATORS
from alpha_engine.polars_ops.cross_sectional import UNIVERSE_MASK_COLUMN


def apply_mask(
    frame: pl.DataFrame,
    membership: pl.DataFrame,
    field_names: Sequence[str],
    *,
    mask_col: str,
) -> pl.DataFrame:
    if mask_col not in membership.columns:
        raise ValueError(f"membership thiếu cột mask {mask_col!r}")

    memb_subset = membership.select(["date", ENTITY_KEY, mask_col])
    joined = frame.join(memb_subset, on=["date", ENTITY_KEY], how="left")

    exprs = [
        pl.when(pl.col(mask_col).fill_null(False))
        .then(pl.col(f))
        .otherwise(None)
        .alias(f)
        for f in field_names
        if f in frame.columns
    ]

    return joined.with_columns(exprs).select(frame.columns)


PNL_RETURNS_COL = "pnl_returns"

PNL_EXEC_COL = "pnl_exec"


def prepare_grid(
    grid: pl.DataFrame,
    membership: pl.DataFrame,
    field_names: Sequence[str],
    pasteurize_on: bool,
    *,
    mask_col: str,
    ready_through: dict[str, dt.date] | None = None,
    vwap_ready_through: dt.date | None = None,
) -> pl.DataFrame:
    if "returns" not in grid.columns:
        raise ValueError("prepare_grid cần cột 'returns' để tách lợi suất cho lãi lỗ")
    new_cols = [pl.col("returns").alias(PNL_RETURNS_COL)]
    if "close" in grid.columns and "vwap" in grid.columns:
        vwap_rt = vwap_ready_through
        if vwap_rt is None and ready_through is not None:
            vwap_rt = ready_through.get("vwap")
            if vwap_rt is None:
                vwap_rt = ready_through.get("curated.curated_fields_vwap_daily")

        valid_vwap = (pl.col("vwap") > 0) & pl.col("vwap").is_finite() & pl.col("close").is_finite()
        if vwap_rt is not None and "date" in grid.columns:
            date_dtype = grid.schema["date"]
            if date_dtype in (pl.String, pl.Utf8):
                date_expr = pl.col("date").str.to_date()
            elif isinstance(date_dtype, pl.Datetime) or date_dtype == pl.Datetime:
                date_expr = pl.col("date").dt.date()
            else:
                date_expr = pl.col("date")
            valid_vwap = valid_vwap & (date_expr <= pl.lit(vwap_rt))

        new_cols.append(
            pl.when(valid_vwap)
            .then(pl.col("close") / pl.col("vwap") - 1)
            .otherwise(None)
            .alias(PNL_EXEC_COL)
        )
    grid = grid.with_columns(new_cols)
    if (
        not membership.is_empty()
        and "date" in membership.columns
        and ENTITY_KEY in membership.columns
        and "date" in grid.columns
        and ENTITY_KEY in grid.columns
    ):
        if mask_col not in membership.columns:
            raise ValueError(f"membership thiếu cột mask {mask_col!r}")
        flag = membership.select("date", ENTITY_KEY, pl.col(mask_col).fill_null(False).alias(UNIVERSE_MASK_COLUMN))
        grid = grid.join(flag, on=["date", ENTITY_KEY], how="left").with_columns(
            pl.col(UNIVERSE_MASK_COLUMN).fill_null(False)
        )
    else:
        grid = grid.with_columns(pl.lit(False).alias(UNIVERSE_MASK_COLUMN))
    if pasteurize_on:
        grid = apply_mask(grid, membership, list(field_names), mask_col=mask_col)
    return grid


def restrict_to_universe(
    frame: pl.DataFrame,
    membership: pl.DataFrame,
    columns: Sequence[str],
    *,
    mask_col: str,
) -> pl.DataFrame:
    return apply_mask(frame, membership, columns, mask_col=mask_col)


def apply_data_delay(grid: pl.DataFrame, field_names: Sequence[str], delay: int) -> pl.DataFrame:
    if delay < 0:
        raise ValueError(f"delay phải >= 0, nhận {delay}")
    if delay == 0:
        return grid
    cols = [f for f in field_names if f in grid.columns and f not in (PNL_RETURNS_COL, PNL_EXEC_COL)]

    order = "__row_order__"
    shifted = (
        grid.with_row_index(order)
        .sort([ENTITY_KEY, "date"])
        .with_columns([pl.col(c).shift(delay).over(ENTITY_KEY).alias(c) for c in cols])
        .sort(order)
        .drop(order)
    )
    return shifted


def delay_grid_and_membership(
    grid: pl.DataFrame,
    membership: pl.DataFrame,
    field_names: Sequence[str],
    membership_cols: Sequence[str],
    delay: int,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    memb_tmp = {c: f"__memb_{c}" for c in membership_cols if c in membership.columns}
    grid = grid.join(
        membership.select(["date", ENTITY_KEY, *[pl.col(c).alias(t) for c, t in memb_tmp.items()]]),
        on=["date", ENTITY_KEY], how="left",
    )
    grid = apply_data_delay(grid, [*field_names, UNIVERSE_MASK_COLUMN, *memb_tmp.values()], delay)
    shifted = grid.select(["date", ENTITY_KEY, *[pl.col(t).alias(c) for c, t in memb_tmp.items()]])
    return grid.drop(list(memb_tmp.values())), shifted


def neutralize_before_decay(
    frame: pl.DataFrame,
    membership: pl.DataFrame,
    columns: Sequence[str],
    *,
    mask_col: str,
    neutralization: str,
    group_col: str | None,
) -> pl.DataFrame:
    if neutralization == "none":
        return frame
    if neutralization not in {"market", "sector", "industry"}:
        raise ValueError(f"Unsupported neutralization mode: '{neutralization}'")
    if neutralization != "market" and (not group_col or group_col not in frame.columns):
        raise ValueError(f"Neutralization '{neutralization}' requires group column '{group_col}' in frame")
    restricted = restrict_to_universe(frame, membership, list(columns), mask_col=mask_col)
    keys = ["date"] if neutralization == "market" else ["date", group_col]
    return restricted.with_columns([(pl.col(c) - pl.col(c).mean().over(keys)).alias(c) for c in columns])


def decay_signal(frame: pl.DataFrame, columns: Sequence[str], decay: int) -> pl.DataFrame:
    if decay <= 1:
        return frame
    order = "__row_order__"
    op = POLARS_OPERATORS["ts_decay_linear"]
    return (
        frame.with_row_index(order)
        .sort([ENTITY_KEY, "date"])
        .with_columns([op(pl.col(c), decay, dense=False).alias(c) for c in columns])
        .sort(order)
        .drop(order)
    )


