from __future__ import annotations

import math
from typing import Any, Callable
import polars as pl


def _lit(v: Any) -> pl.Expr:
    return v if isinstance(v, pl.Expr) else pl.lit(v)


def _any_null(*operands: Any) -> pl.Expr:
    mask: pl.Expr | None = None
    for op in operands:
        term = _lit(op).is_null()
        mask = term if mask is None else (mask | term)
    return mask


def _truthy(x: Any) -> pl.Expr:
    return _lit(x).cast(pl.Float64) > 0


def _truthy_nonzero(x: Any) -> pl.Expr:
    return _lit(x).cast(pl.Float64) != 0


def _arith(op: str, xs: tuple[Any, ...], filter: bool = False) -> pl.Expr:
    neutral = 1.0 if op == "*" else 0.0
    exprs = [_lit(v) for v in xs]
    if filter:
        all_null = exprs[0].is_null()
        for e in exprs[1:]:
            all_null = all_null & e.is_null()
        exprs = [e.fill_null(neutral) for e in exprs]
    result = exprs[0]
    for e in exprs[1:]:
        result = result + e if op == "+" else (result - e if op == "-" else result * e)
    if filter:
        result = pl.when(all_null).then(None).otherwise(result)
    return result


def _logical(op: str, x: Any, y: Any) -> pl.Expr:
    left, right = _truthy_nonzero(x), _truthy_nonzero(y)
    combined = (left & right) if op == "and" else (left | right)
    return pl.when(_any_null(x, y)).then(None).otherwise(combined)


def _extremum(kind: str, *xs: Any) -> pl.Expr:
    exprs = [_lit(v) for v in xs]
    return pl.max_horizontal(exprs) if kind == "max" else pl.min_horizontal(exprs)


def _edges(spec: str) -> list[float]:
    return [float(p) for p in spec.split(",")]


def _bucket(x: pl.Expr, rng: str | None = None, buckets: str | None = None,
            skipBegin: bool = False, skipEnd: bool = False, skipBoth: bool = False,
            NaNGroup: bool = False, **kwargs: Any) -> pl.Expr:
    if rng is None and "range" in kwargs:
        rng = kwargs.pop("range")
    x = _lit(x)
    xr = x.round(9)
    if rng is not None:
        start, end, step = _edges(rng)
        n = int(round((end - start) / step))
        edges = [round(start + k * step, 9) for k in range(n + 1)]
        idx = sum((xr > e).cast(pl.Int64) for e in edges) - 1
        first, last, nan_idx = -1, n, n + 1
    else:
        edges = _edges(buckets)
        idx = sum((xr > e).cast(pl.Int64) for e in edges)
        first, last, nan_idx = 0, len(edges), len(edges) + 1
    out = idx.cast(pl.Float64)
    if skipBegin or skipBoth:
        out = pl.when(idx == first).then(None).otherwise(out)
    if skipEnd or skipBoth:
        out = pl.when(idx == last).then(None).otherwise(out)
    return pl.when(x.is_null()).then(float(nan_idx) if NaNGroup else None).otherwise(out)


ELEMENTWISE_OPERATORS: dict[str, Callable[..., pl.Expr]] = {
    "log": lambda x: pl.when(x > 0).then(x.log()).when(x == 0).then(0.0).otherwise(None),
    "abs": lambda x: x.abs(),
    "add": lambda *args: _arith("+", args[:-1], args[-1]),
    "subtract": lambda *args: _arith("-", args[:-1], args[-1]),
    "multiply": lambda *args: _arith("*", args[:-1], args[-1]),
    "divide": lambda x, y: pl.when(_lit(x).is_null()).then(None).otherwise(
        pl.when(_lit(y) == 0).then(0.0).otherwise(_lit(x) / _lit(y))
    ),
    "inverse": lambda x: pl.when(_lit(x) == 0).then(0.0).otherwise(pl.lit(1.0) / x),
    "power": lambda x, y, precise=False: _lit(x).pow(_lit(y)),
    "signed_power": lambda x, y: _lit(x).sign() * _lit(x).abs().pow(_lit(y)),
    "sqrt": lambda x: pl.when(x >= 0).then(x.sqrt()).otherwise(None),
    "sign": lambda x: pl.when(x.is_null()).then(None).otherwise(x.sign().cast(pl.Float64)),
    "reverse": lambda x: -x,
    "max": lambda *xs: _extremum("max", *xs),
    "min": lambda *xs: _extremum("min", *xs),
    "bucket": _bucket,
    "and": lambda x, y: _logical("and", x, y),
    "or": lambda x, y: _logical("or", x, y),
    "not": lambda x: ~_truthy_nonzero(x),
    "if_else": lambda cond, a, b: pl.when(_lit(cond).is_null()).then(None)
                                    .when(_truthy_nonzero(cond)).then(_lit(a))
                                    .otherwise(_lit(b)),
    "less": lambda x, y: _lit(x) < _lit(y),
    "less_equal": lambda x, y: _lit(x) <= _lit(y),
    "greater": lambda x, y: _lit(x) > _lit(y),
    "greater_equal": lambda x, y: _lit(x) >= _lit(y),
    "equal": lambda x, y: _lit(x) == _lit(y),
    "not_equal": lambda x, y: _lit(x) != _lit(y),
    "is_nan": lambda x: _lit(x).is_null(),
}
