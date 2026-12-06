from __future__ import annotations

from typing import Callable
import numpy as np
import polars as pl

from alpha_engine.errors import UnsupportedOperatorError
from .config_guard import config_number


def _rank(x: pl.Expr, rate: float = 2) -> pl.Expr:
    rate = config_number(rate, "rank", "rate")
    n = x.count().over("date")
    return (
        pl.when(x.is_null())
        .then(None)
        .when(n <= 1)
        .then(0.0)
        .otherwise((x.rank().over("date") - 1) / (n - 1))
    )


def _scale(x: pl.Expr, scale: float = 1.0, longscale: float = 1.0, shortscale: float = 1.0) -> pl.Expr:
    scale = config_number(scale, "scale", "scale")
    longscale = config_number(longscale, "scale", "longscale")
    shortscale = config_number(shortscale, "scale", "shortscale")
    denom = x.abs().sum().over("date")
    result = pl.when(denom == 0).then(0.0).otherwise(x / denom * scale)
    return pl.when(x.is_null()).then(None).otherwise(result)


UNIVERSE_MASK_COLUMN = "in_universe"


from ._scipy import _ppf


def _quantile(x: pl.Expr, driver: str = "gaussian", sigma: float = 1.0) -> pl.Expr:
    sigma = config_number(sigma, "quantile", "sigma")
    n = x.count().over("date")
    shifted = _rank(x) * (1 - 2 / n) + 1 / n
    shifted = pl.when(n <= 1).then(None).otherwise(shifted)
    if driver == "uniform":
        return (shifted - shifted.mean().over("date")) * sigma
    return shifted.map_batches(
        lambda s: _ppf(s, driver, sigma), return_dtype=pl.Float64
    )


def _normalize(x: pl.Expr, useStd: bool = False, limit: float = 0.0) -> pl.Expr:
    limit = config_number(limit, "normalize", "limit")
    result = x - x.mean().over("date")
    if useStd:
        std = x.std().over("date")
        result = result / pl.when(std == 0).then(None).otherwise(std)
    if limit:
        result = result.clip(-limit, limit)
    return result


def _winsorize(x: pl.Expr, std: float = 4.0) -> pl.Expr:
    std = config_number(std, "winsorize", "std")
    return x.clip(
        x.mean().over("date") - std * x.std(ddof=0).over("date"),
        x.mean().over("date") + std * x.std(ddof=0).over("date"),
    )


CROSS_SECTIONAL_OPERATORS: dict[str, Callable[..., pl.Expr]] = {
    "rank": lambda x, rate=2: _rank(x, rate),
    "scale": lambda x, scale=1.0, longscale=1.0, shortscale=1.0: _scale(x, scale, longscale, shortscale),
    "pasteurize": lambda x: pl.when(pl.col(UNIVERSE_MASK_COLUMN)).then(x).otherwise(None),

    "zscore": lambda x: (x - x.mean().over("date")) / pl.when(
        x.std(ddof=0).over("date") == 0).then(None).otherwise(x.std(ddof=0).over("date")),

    "normalize": lambda x, useStd=False, limit=0.0: _normalize(x, useStd, limit),

    "winsorize": lambda x, std=4.0: _winsorize(x, std),

    "densify": lambda x: pl.when(x.is_null()).then(None).otherwise(
        (x.rank(method="dense").over("date") - 1).cast(pl.Float64)),

    "quantile": _quantile,
}
