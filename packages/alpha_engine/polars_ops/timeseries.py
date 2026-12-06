from __future__ import annotations

from typing import Callable
import numpy as np
import polars as pl

from alpha_engine.errors import UnsupportedOperatorError
from ..entity import ENTITY_KEY
from .config_guard import config_int, config_number
from ._scipy import _cdf, _ppf
from .elementwise import _lit, _truthy
from .windowed import rolling_apply2


def _ts_decay_linear(x: pl.Expr, d: int | float, dense: bool = True) -> pl.Expr:
    d_int = int(d)
    denom = d_int * (d_int + 1) / 2
    i = pl.int_range(pl.len()).cast(pl.Float64)
    v = x if dense else pl.coalesce(x, 0.0)
    min_samples = d_int if dense else 1
    w = v.rolling_sum(d_int, min_samples=min_samples)
    iw = (i * v).rolling_sum(d_int, min_samples=min_samples)
    weighted = iw - (i - d_int) * w
    return pl.when(i >= d_int - 1).then(weighted / denom).otherwise(None).over(ENTITY_KEY)


def _require_full_window(value: pl.Expr, d: int) -> pl.Expr:
    return pl.when(pl.int_range(pl.len()) >= int(d) - 1).then(value).otherwise(None)


def _roll(expr: pl.Expr, agg: str, d: int) -> pl.Expr:
    return _require_full_window(getattr(expr, f"rolling_{agg}")(int(d), min_samples=1), d)


def _ts_covariance(y: pl.Expr, x: pl.Expr, d: int) -> pl.Expr:
    return _require_full_window(
        pl.rolling_cov(y, x, window_size=int(d), min_samples=1, ddof=1), d
    )


def _ts_zscore(x: pl.Expr, d: int) -> pl.Expr:
    std = _roll(x, "std", int(d))
    return (x - _roll(x, "mean", int(d))) / pl.when(std == 0).then(None).otherwise(std)


def _ts_scale(x: pl.Expr, d: int, constant: float = 0.0) -> pl.Expr:
    constant = config_number(constant, "ts_scale", "constant")
    lo, hi = _roll(x, "min", int(d)), _roll(x, "max", int(d))
    span = hi - lo
    return (x - lo) / pl.when(span == 0).then(None).otherwise(span) + constant


def _ts_regression_kernel(wy: np.ndarray, wx: np.ndarray, rettype: int) -> np.ndarray:
    nan_mask = np.isnan(wx) | np.isnan(wy)
    valid = ~nan_mask
    n = valid.sum(axis=1)
    safe_n = np.where(n > 0, n, 1)

    mx = np.sum(wx, axis=1, where=valid) / safe_n
    my = np.sum(wy, axis=1, where=valid) / safe_n

    cx = wx - mx[:, None]
    cy = wy - my[:, None]
    if nan_mask.any():
        cx[nan_mask] = 0.0
        cy[nan_mask] = 0.0
    ss_xx = np.einsum("ij,ij->i", cx, cx)
    ss_xy = np.einsum("ij,ij->i", cx, cy)

    x_max = wx.max(axis=1, where=valid, initial=-np.inf)
    x_min = wx.min(axis=1, where=valid, initial=np.inf)
    degenerate = (x_max == x_min) | (ss_xx <= 0)

    safe_ss_xx = np.where(degenerate, 1.0, ss_xx)
    beta = np.where(degenerate, np.nan, ss_xy / safe_ss_xx)
    safe_beta = np.where(degenerate, 0.0, beta)

    if rettype == 2:
        return np.where((n >= 2) & (~degenerate), beta, np.nan)

    alpha = np.where(degenerate, np.nan, my - safe_beta * mx)
    if rettype == 1:
        return np.where((n >= 2) & (~degenerate), alpha, np.nan)

    today_valid = valid[:, -1]
    today_x = wx[:, -1]
    today_y = wy[:, -1]
    y_hat = np.where(~np.isnan(today_x) & (~degenerate), my + safe_beta * (today_x - mx), np.nan)

    if rettype == 3:
        return np.where((n >= 2) & (~degenerate), y_hat, np.nan)
    if rettype == 0:
        residual = np.where(today_valid & (~degenerate), today_y - y_hat, np.nan)
        return np.where((n >= 2) & (~degenerate), residual, np.nan)

    ss_yy = np.einsum("ij,ij->i", cy, cy)
    if rettype == 5:
        return np.where((n >= 2) & (~degenerate), ss_yy, np.nan)

    y_fit = my[:, None] + safe_beta[:, None] * cx
    diff_y = wy - y_fit
    if nan_mask.any():
        diff_y[nan_mask] = 0.0
    sse = np.einsum("ij,ij->i", diff_y, diff_y)

    if rettype == 4:
        return np.where((n >= 2) & (~degenerate), sse, np.nan)
    if rettype == 6:
        safe_ss_yy = np.where(ss_yy == 0, 1.0, ss_yy)
        r2 = np.where(ss_yy == 0, np.nan, 1.0 - sse / safe_ss_yy)
        return np.where((n >= 2) & (~degenerate), r2, np.nan)

    if rettype in (7, 8, 9):
        safe_n_minus_2 = np.where(n > 2, n - 2, 1)
        mse = np.where(n > 2, sse / safe_n_minus_2, np.nan)
        safe_mse = np.where(np.isnan(mse), 0.0, mse)
        if rettype == 7:
            val = mse
        elif rettype == 8:
            val = np.sqrt(np.maximum(0.0, safe_mse / safe_ss_xx))
        else:
            val = np.sqrt(np.maximum(0.0, safe_mse * (1.0 / safe_n + (mx ** 2) / safe_ss_xx)))
        return np.where((n >= 3) & (~degenerate), val, np.nan)

    raise UnsupportedOperatorError(f"ts_regression: unsupported rettype {rettype}")


def _ts_regression(y: pl.Expr, x: pl.Expr, d, lag: int = 0, rettype: int = 0) -> pl.Expr:
    lag = config_int(lag, "ts_regression", "lag")
    rettype = config_int(rettype, "ts_regression", "rettype")
    window = int(d)
    if rettype not in range(10):
        raise UnsupportedOperatorError(f"ts_regression: unsupported rettype {rettype}")
    xl = x.shift(int(lag)).over(ENTITY_KEY) if lag else x
    return rolling_apply2(
        y, xl, window, lambda wy, wx: _ts_regression_kernel(wy, wx, rettype), min_samples=1, skip_below=2
    )


def _trade_when(entry: pl.Expr, x: pl.Expr, exit_: pl.Expr) -> pl.Expr:
    entry_b, exit_b = _truthy(entry), _truthy(exit_)
    entry_group = entry_b.fill_null(False).cum_sum().over(ENTITY_KEY)
    entry_value = x.first().over([ENTITY_KEY, entry_group])
    event = (
        pl.when(exit_b).then(-1.0)
        .when(entry_b).then(1.0)
        .otherwise(None)
    )
    state = event.forward_fill().over(ENTITY_KEY)
    return pl.when(state == 1.0).then(entry_value).otherwise(None)


def _days_from_last_change(x: pl.Expr) -> pl.Expr:
    run = x.rle_id().over(ENTITY_KEY)
    position = pl.int_range(pl.len()).over([ENTITY_KEY, run])
    return position.cast(pl.Float64)


def _ts_quantile(x: pl.Expr, d, driver: str = "gaussian") -> pl.Expr:
    n = int(d)
    std = _roll(x, "std", n)
    z = pl.when(x.is_null()).then(None).otherwise(
        pl.when(std == 0).then(0.0).otherwise((x - _roll(x, "mean", n)) / std)
    )
    if driver == "gaussian":
        return z
    rank = z.map_batches(lambda s: _cdf(s), return_dtype=pl.Float64)
    if driver == "uniform":
        return rank
    return rank.map_batches(lambda s: _ppf(s, driver, 1.0), return_dtype=pl.Float64)


TIMESERIES_OPERATORS: dict[str, Callable[..., pl.Expr]] = {
    "ts_delay": lambda x, d: x.shift(int(d)).over(ENTITY_KEY),
    "ts_delta": lambda x, d: (x - x.shift(int(d))).over(ENTITY_KEY),
    "ts_mean": lambda x, d: _require_full_window(
        x.rolling_mean(int(d), min_samples=1), d).over(ENTITY_KEY),
    "ts_sum": lambda x, d: _require_full_window(
        x.rolling_sum(int(d), min_samples=1), d).over(ENTITY_KEY),
    "ts_decay_linear": _ts_decay_linear,
}

TIMESERIES_OPERATORS.update({
    "ts_std_dev": lambda x, d: _require_full_window(
        x.rolling_std(int(d), min_samples=1, ddof=1), d).over(ENTITY_KEY),

    "ts_corr": lambda x, y, d: _require_full_window(
        pl.rolling_corr(x, y, window_size=int(d), min_samples=1), d).over(ENTITY_KEY),

    "ts_covariance": lambda y, x, d: _ts_covariance(y, x, d).over(ENTITY_KEY),

    "ts_count_nans": lambda x, d: x.is_null().cast(pl.Float64).rolling_sum(
        int(d), min_samples=1).over(ENTITY_KEY),

    "ts_av_diff": lambda x, d: (x - x.rolling_mean(int(d), min_samples=1)).over(ENTITY_KEY),

    "ts_zscore": lambda x, d: _ts_zscore(x, d).over(ENTITY_KEY),
    "ts_scale": lambda x, d, constant=0.0: _ts_scale(x, d, constant).over(ENTITY_KEY),
    "ts_regression": lambda y, x, d, lag=0, rettype=0: (
        _ts_regression(y, x, d, lag, rettype)
    ),
    "trade_when": _trade_when,
    "days_from_last_change": _days_from_last_change,
    "ts_step": lambda d: ((pl.int_range(pl.len()).over(ENTITY_KEY) + 1) * float(d)).cast(pl.Float64),
    "ts_quantile": lambda x, d, driver="gaussian": (
        _ts_quantile(x, d, driver).over(ENTITY_KEY)
    ),
})


