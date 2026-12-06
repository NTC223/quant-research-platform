from __future__ import annotations

from typing import Callable
import polars as pl

from ..nan_handling import current_mode

GROUP_OPERATORS: dict[str, Callable[..., pl.Expr]] = {
    "group_neutralize": lambda x, g: x - x.mean().over(["date", g]),
}


def _group_rank(x: pl.Expr, g: pl.Expr) -> pl.Expr:
    k = x.count().over(["date", g])
    return (
        pl.when(x.is_null()).then(None)
        .when(k <= 1).then(0.5)
        .otherwise((x.rank().over(["date", g]) - 1) / (k - 1))
    )


def _group_scale(x: pl.Expr, g: pl.Expr) -> pl.Expr:
    lo = x.min().over(["date", g])
    span = x.max().over(["date", g]) - lo
    return (
        pl.when(x.is_null()).then(None)
        .when(span == 0).then(None)
        .otherwise((x - lo) / span)
    )


def _group_mean(x: pl.Expr, weight, g: pl.Expr) -> pl.Expr:
    w = weight if isinstance(weight, pl.Expr) else pl.lit(float(weight))
    valid = x.is_not_null() & (~x.is_nan().fill_null(False)) & w.is_not_null() & (~w.is_nan().fill_null(False))
    total_w = pl.when(valid).then(w).otherwise(None).sum().over(["date", g])
    recip_sum = pl.when(valid).then(w / x).otherwise(None).sum().over(["date", g])
    has_zero = (pl.when(valid).then(x == 0).otherwise(False)).any().over(["date", g])
    base = (
        pl.when(has_zero).then(None)
        .when(recip_sum == 0).then(None)
        .otherwise(total_w / recip_sum)
    )
    if current_mode() == "on":
        return base
    x_nan = x.is_null() | x.is_nan().fill_null(False)
    return pl.when(x_nan).then(None).otherwise(base)


GROUP_OPERATORS.update({
    "group_rank": _group_rank,
    "group_zscore": lambda x, g: (x - x.mean().over(["date", g])) / pl.when(
        x.std(ddof=0).over(["date", g]) == 0).then(None)
        .otherwise(x.std(ddof=0).over(["date", g])),
    "group_scale": _group_scale,
    "group_mean": _group_mean,
})


def _mask_null_group(fn: Callable[..., pl.Expr]) -> Callable[..., pl.Expr]:
    def wrapped(*args, **kwargs):
        g = args[-1]
        return pl.when(g.is_null()).then(None).otherwise(fn(*args, **kwargs))
    return wrapped


GROUP_OPERATORS = {name: _mask_null_group(fn) for name, fn in GROUP_OPERATORS.items()}
