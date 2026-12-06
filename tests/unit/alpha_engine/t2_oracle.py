from __future__ import annotations

from typing import Callable
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
import polars as pl

from alpha_engine.entity import ENTITY_KEY
from alpha_engine.errors import UnsupportedOperatorError
from alpha_engine.polars_ops.timeseries import _ts_regression_kernel


def oracle_rolling_apply(
    expr: pl.Expr,
    d: int,
    fn: Callable[[np.ndarray], np.ndarray],
    min_samples: int | None = None,
    require_full_length: bool = False,
) -> pl.Expr:
    d = int(d)
    if d <= 0:
        raise ValueError("Window arguments must be positive")
    need = d if min_samples is None else int(min_samples)

    def _batch(series: pl.Series) -> pl.Series:
        if len(series) == 0:
            return pl.Series(dtype=pl.Float64)
        values = series.to_numpy(allow_copy=True).astype("float64")
        padded = np.concatenate([np.full(d - 1, np.nan, dtype="float64"), values])
        windows = sliding_window_view(padded, d)
        result = np.asarray(fn(windows), dtype="float64")
        valid = (~np.isnan(windows)).sum(axis=1) >= need
        if require_full_length:
            valid &= np.arange(len(values)) >= d - 1
        return pl.Series(np.where(valid, result, np.nan), nan_to_null=True)

    return expr.map_batches(_batch, return_dtype=pl.Float64).over(ENTITY_KEY)


def oracle_rolling_apply2(
    y: pl.Expr,
    x: pl.Expr,
    d: int,
    fn: Callable[[np.ndarray, np.ndarray], np.ndarray],
    min_samples: int | None = None,
) -> pl.Expr:
    d = int(d)
    if d <= 0:
        raise ValueError("Window arguments must be positive")
    need = d if min_samples is None else int(min_samples)

    def _batch(series: pl.Series) -> pl.Series:
        if len(series) == 0:
            return pl.Series(dtype=pl.Float64)
        y_vals = series.struct.field("y").to_numpy(allow_copy=True)
        if y_vals.dtype != np.float64:
            y_vals = y_vals.astype(np.float64, copy=False)
        x_vals = series.struct.field("x").to_numpy(allow_copy=True)
        if x_vals.dtype != np.float64:
            x_vals = x_vals.astype(np.float64, copy=False)
        n = len(y_vals)
        padded_y = np.empty(n + d - 1, dtype=np.float64)
        padded_y[:d - 1] = np.nan
        padded_y[d - 1:] = y_vals
        padded_x = np.empty(n + d - 1, dtype=np.float64)
        padded_x[:d - 1] = np.nan
        padded_x[d - 1:] = x_vals
        wy = sliding_window_view(padded_y, d)
        wx = sliding_window_view(padded_x, d)
        result = np.asarray(fn(wy, wx), dtype=np.float64)
        if need > 1:
            valid = ((~np.isnan(wy)) & (~np.isnan(wx))).sum(axis=1) >= need
            result = np.where(valid, result, np.nan)
        return pl.Series(result, nan_to_null=True)

    return pl.struct([y.alias("y"), x.alias("x")]).map_batches(_batch, return_dtype=pl.Float64).over(ENTITY_KEY)


def _ts_rank(windows: np.ndarray, constant: float = 0.0) -> np.ndarray:
    last = windows[:, -1]
    less = (windows < last[:, None]).sum(axis=1)
    equal = (windows == last[:, None]).sum(axis=1)
    n_valid = (~np.isnan(windows)).sum(axis=1)
    average_rank = less + (equal + 1) / 2.0
    safe_denom = np.maximum(n_valid - 1, 1)
    out = np.where(n_valid <= 1, 0.0, (average_rank - 1) / safe_denom)
    out = np.where(np.isnan(last), np.nan, out)
    return out + constant


def _kth_from_end(windows: np.ndarray, keep: np.ndarray, k: int) -> np.ndarray:
    reversed_keep = keep[:, ::-1]
    running = np.cumsum(reversed_keep, axis=1)
    target = reversed_keep & (running == k)
    found = target.any(axis=1)
    idx = target.argmax(axis=1)
    picked = windows[:, ::-1][np.arange(len(windows)), idx]
    return np.where(found, picked, np.nan)


def _kth_element(windows: np.ndarray, k: int, ignore: str) -> np.ndarray:
    keep = np.ones(windows.shape, dtype=bool)
    for token in str(ignore).split():
        if token.lower() == "nan":
            keep &= ~np.isnan(windows)
        else:
            keep &= windows != float(token)
    return _kth_from_end(windows, keep, int(k))


def _last_diff_value(windows: np.ndarray) -> np.ndarray:
    if windows.shape[1] <= 1:
        return np.full(len(windows), np.nan)
    current = windows[:, -1]
    history = windows[:, :-1][:, ::-1]
    candidate = (~np.isnan(history)) & (history != current[:, None])
    found = candidate.any(axis=1)
    idx = candidate.argmax(axis=1)
    picked = history[np.arange(len(windows)), idx]
    out = np.where(found, picked, np.nan)
    return np.where(np.isnan(current), np.nan, out)


def _ts_backfill_fill(windows: np.ndarray, k: int) -> np.ndarray:
    return _kth_from_end(windows, ~np.isnan(windows), int(k))


def _ts_backfill_unbounded(values: np.ndarray, k: int) -> np.ndarray:
    valid_mask = ~np.isnan(values)
    valid_vals = values[valid_mask]
    csum = np.cumsum(valid_mask)
    c_before = np.concatenate(([0], csum[:-1])) if len(values) else csum
    pick_pos = c_before - int(k)
    ok = pick_pos >= 0
    out = np.full(len(values), np.nan, dtype="float64")
    out[ok] = valid_vals[pick_pos[ok]]
    return out


def oracle_ts_backfill_unbounded_expr(x: pl.Expr, k: int) -> pl.Expr:
    def _batch(series: pl.Series) -> pl.Series:
        if len(series) == 0:
            return pl.Series(dtype=pl.Float64)
        values = series.to_numpy(allow_copy=True).astype("float64")
        return pl.Series(_ts_backfill_unbounded(values, k), nan_to_null=True)

    return x.map_batches(_batch, return_dtype=pl.Float64).over(ENTITY_KEY)


ORACLE_WINDOWED_OPERATORS: dict[str, Callable[..., pl.Expr]] = {
    "ts_rank": lambda x, d, constant=0.0: oracle_rolling_apply(
        x, d, lambda w: _ts_rank(w, float(constant)), min_samples=1, require_full_length=True),

    "ts_product": lambda x, d: oracle_rolling_apply(
        x, d, lambda w: np.nanprod(w, axis=1), min_samples=1, require_full_length=True),

    "ts_arg_max": lambda x, d: oracle_rolling_apply(
        x, d, lambda w: (w.shape[1] - 1 - np.argmax(np.nan_to_num(w, nan=-np.inf), axis=1)).astype("float64"),
        min_samples=1, require_full_length=True),
    "ts_arg_min": lambda x, d: oracle_rolling_apply(
        x, d, lambda w: (w.shape[1] - 1 - np.argmin(np.nan_to_num(w, nan=np.inf), axis=1)).astype("float64"),
        min_samples=1, require_full_length=True),

    "kth_element": lambda x, d, k, ignore="NaN": oracle_rolling_apply(
        x, d, lambda w: _kth_element(w, k, ignore), min_samples=1),

    "last_diff_value": lambda x, d: oracle_rolling_apply(
        x, int(d) + 1, _last_diff_value, min_samples=1),

    "ts_backfill": lambda x, lookback, k=1: pl.coalesce(
        x,
        oracle_rolling_apply(x, lookback, lambda w: _ts_backfill_fill(w, k), min_samples=1)
        if int(k) <= 1 else oracle_ts_backfill_unbounded_expr(x, int(k)),
    ),
}


def oracle_ts_regression(y: pl.Expr, x: pl.Expr, d, lag: int = 0, rettype: int = 0) -> pl.Expr:
    window = int(d)
    rettype = int(rettype)
    if rettype not in range(10):
        raise UnsupportedOperatorError(f"ts_regression: unsupported rettype {rettype}")
    xl = x.shift(int(lag)).over(ENTITY_KEY) if lag else x
    return oracle_rolling_apply2(
        y, xl, window, lambda wy, wx: _ts_regression_kernel(wy, wx, rettype), min_samples=1
    ).over(ENTITY_KEY)
