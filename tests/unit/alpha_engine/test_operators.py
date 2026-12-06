from __future__ import annotations

import datetime as dt
from typing import Any
import numpy as np
import polars as pl
import pytest
from scipy.stats import cauchy as scipy_cauchy
from scipy.stats import norm

from alpha_engine.polars_ops import POLARS_OPERATORS


class Result:
    def __init__(self, df: pl.DataFrame, col: str = "r"):
        self.df = df
        self.col = col
        self._dates = df["date"].unique(maintain_order=True).to_list()
        self._symbols = df["security_id"].unique(maintain_order=True).to_list()

    @property
    def columns(self) -> list[str]:
        return list(self._symbols)

    @columns.setter
    def columns(self, names: list[str]) -> None:
        old_symbols = self._symbols
        mapping = dict(zip(old_symbols, names))
        self._symbols = list(names)
        self.df = self.df.with_columns(
            pl.col("security_id").replace_strict(mapping).alias("security_id")
        )

    @property
    def index(self) -> list[dt.date]:
        return list(self._dates)

    class _RowView:
        def __init__(self, parent: Result, date_val: dt.date):
            self.parent = parent
            self.date_val = date_val
            sub = parent.df.filter(pl.col("date") == date_val)
            self._d = dict(zip(sub["security_id"], sub[parent.col]))

        def __getitem__(self, sym: str | list[str]) -> Any:
            if isinstance(sym, (list, tuple)):
                return Result._RowSubsetView(self.parent, self.date_val, list(sym))
            v = self._d.get(sym)
            return float("nan") if v is None else v

        def to_dict(self) -> dict[str, Any]:
            return {s: (self._d.get(s) if self._d.get(s) is not None else float("nan")) for s in self.parent._symbols}

        def tolist(self) -> list[Any]:
            return [self._d.get(s) if self._d.get(s) is not None else float("nan") for s in self.parent._symbols]

        @property
        def values(self) -> np.ndarray:
            return np.array([self._d.get(s) if self._d.get(s) is not None else np.nan for s in self.parent._symbols], dtype=float)

        def __array__(self, dtype=None) -> np.ndarray:
            return np.array([self._d.get(s) if self._d.get(s) is not None else np.nan for s in self.parent._symbols], dtype=dtype or float)

        def max(self) -> float:
            vals = [v for v in self._d.values() if v is not None and not (isinstance(v, float) and np.isnan(v))]
            return max(vals) if vals else float("nan")

        def abs(self) -> Result._AbsView:
            return Result._AbsView(self._d)

        def isna(self) -> Result._IsNaView:
            return Result._IsNaView(self._d)

    class _RowSubsetView:
        def __init__(self, parent: Result, date_val: dt.date, symbols: list[str]):
            self.parent = parent
            self.date_val = date_val
            sub = parent.df.filter(pl.col("date") == date_val)
            all_d = dict(zip(sub["security_id"], sub[parent.col]))
            self._d = {s: all_d.get(s) for s in symbols}

        def isna(self) -> Result._IsNaView:
            return Result._IsNaView(self._d)

    class _AbsView:
        def __init__(self, d: dict[str, Any]):
            self.d = d

        def sum(self) -> float:
            return sum(abs(v) for v in self.d.values() if v is not None and not (isinstance(v, float) and np.isnan(v)))

    class _IsNaView:
        def __init__(self, d: dict[str, Any]):
            self.d = d

        def all(self) -> bool:
            return all(v is None or (isinstance(v, float) and np.isnan(v)) for v in self.d.values())

    class _Iloc:
        def __init__(self, parent: Result):
            self.parent = parent

        def __getitem__(self, idx: int | slice) -> Any:
            if isinstance(idx, int):
                return Result._RowView(self.parent, self.parent._dates[idx])
            elif isinstance(idx, slice):
                return Result._SliceView(self.parent, idx)
            raise TypeError(f"Invalid iloc index: {idx}")

    class _SliceView:
        def __init__(self, parent: Result, sl: slice):
            self.parent = parent
            self.sl = sl

        def isna(self) -> Result._SliceIsNa:
            return Result._SliceIsNa(self.parent, self.sl)

    class _SliceIsNa:
        def __init__(self, parent: Result, sl: slice):
            dates = parent._dates[sl]
            sub = parent.df.filter(pl.col("date").is_in(dates))
            self.vals = sub[parent.col].to_list()

        def all(self) -> Result._AllHelper:
            return Result._AllHelper(self.vals)

    class _AllHelper:
        def __init__(self, vals: list[Any]):
            self.vals = vals

        def all(self) -> bool:
            return all(v is None or (isinstance(v, float) and np.isnan(v)) for v in self.vals)

    @property
    def iloc(self) -> Result._Iloc:
        return Result._Iloc(self)

    def __getitem__(self, sym: str) -> Result._ColView:
        return Result._ColView(self, sym)

    class _ColView:
        def __init__(self, parent: Result, sym: str):
            self.parent = parent
            self.sym = sym
            sub = parent.df.filter(pl.col("security_id") == sym)
            self.vals = sub[parent.col].to_list()

        def __getitem__(self, idx: int) -> Any:
            v = self.vals[idx]
            return float("nan") if v is None else v

        def tolist(self) -> list[Any]:
            return [v if v is not None else float("nan") for v in self.vals]

    @property
    def values(self) -> np.ndarray:
        arr = []
        for d in self._dates:
            sub = self.df.filter(pl.col("date") == d)
            m = dict(zip(sub["security_id"], sub[self.col]))
            arr.append([m.get(s) if m.get(s) is not None else np.nan for s in self._symbols])
        return np.array(arr, dtype=float)

    def equals(self, other: Result) -> bool:
        v1 = self.values
        v2 = other.values
        return bool(np.array_equal(np.isnan(v1), np.isnan(v2)) and np.allclose(np.nan_to_num(v1), np.nan_to_num(v2)))


def tall(values: list[float | None], symbol: str = "A") -> Result:
    df = pl.DataFrame({
        "date": [dt.date(2026, 1, 5) + dt.timedelta(days=i) for i in range(len(values))],
        "security_id": [symbol] * len(values),
        "x": [float(v) if v is not None and not (isinstance(v, float) and np.isnan(v)) else None for v in values],
    })
    return Result(df, col="x")


def cross_section(values: list[float | None], groups: list[str] | None = None) -> Result:
    data = {
        "date": [dt.date(2026, 1, 5)] * len(values),
        "security_id": [f"S{i}" for i in range(len(values))],
        "x": [float(v) if v is not None and not (isinstance(v, float) and np.isnan(v)) else None for v in values],
    }
    if groups is not None:
        data["g"] = groups
    return Result(pl.DataFrame(data), col="x")


def frame(
    values: list[list[Any]],
    columns: list[str] | None = None,
    groups: list[list[str | None]] | None = None,
) -> Result:
    if not values:
        df = pl.DataFrame({"date": [], "security_id": [], "x": []}, schema={"date": pl.Date, "security_id": pl.String, "x": pl.Float64})
        return Result(df, col="x")
    n_cols = len(values[0])
    cols = list(columns) if columns is not None else list("ABCDEFGHIJKLMNOPQRSTUVWXYZ"[:n_cols])
    dates, symbols, xs, gs = [], [], [], []
    base_date = dt.date(2024, 1, 1)
    for i, row in enumerate(values):
        d = base_date + dt.timedelta(days=i)
        for j, val in enumerate(row):
            dates.append(d)
            symbols.append(cols[j])
            if val is None or (isinstance(val, float) and np.isnan(val)):
                xs.append(None)
            elif isinstance(val, (bool, np.bool_)):
                xs.append(bool(val))
            elif isinstance(val, (int, float, np.number)):
                xs.append(float(val))
            else:
                xs.append(val)
            if groups is not None:
                gs.append(groups[i][j])
    data: dict[str, Any] = {"date": dates, "security_id": symbols, "x": xs}
    if groups is not None:
        data["g"] = gs
    return Result(pl.DataFrame(data), col="x")


def _ensure_tall(x: Any) -> pl.DataFrame:
    if isinstance(x, Result):
        return x.df
    if isinstance(x, pl.DataFrame):
        return x
    raise TypeError(f"Expected pl.DataFrame or Result, got {type(x)}")


def rank(x: pl.DataFrame | Result, rate: float = 2) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["rank"](pl.col("x"), rate=rate).alias("r")))


def group_rank(x: pl.DataFrame | Result, group: pl.DataFrame | Result) -> Result:
    fx = _ensure_tall(x)
    fg = _ensure_tall(group)
    joined = fx.with_columns(fg["x"].alias("g") if "g" not in fg.columns else fg["g"])
    res = joined.with_columns(
        pl.when(pl.col("g").is_null()).then(None)
        .otherwise(POLARS_OPERATORS["group_rank"](pl.col("x"), pl.col("g")))
        .alias("r")
    )
    return Result(res)


def scale(x: pl.DataFrame | Result, scale: float = 1, longscale: float = 1, shortscale: float = 1) -> Result:
    f = _ensure_tall(x)
    return Result(
        f.with_columns(
            POLARS_OPERATORS["scale"](
                pl.col("x"), scale=scale, longscale=longscale, shortscale=shortscale
            ).alias("r")
        )
    )


def zscore(x: pl.DataFrame | Result) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["zscore"](pl.col("x")).alias("r")))


def ts_mean(x: pl.DataFrame | Result, d: int) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_mean"](pl.col("x"), d).alias("r")))


def ts_rank(x: pl.DataFrame | Result, d: int, constant: float = 0.0) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_rank"](pl.col("x"), d, constant=constant).alias("r")))


def ts_corr(x: pl.DataFrame | Result, y: pl.DataFrame | Result, d: int) -> Result:
    fx = _ensure_tall(x)
    fy = _ensure_tall(y)
    joined = fx.with_columns(fy["x"].alias("y"))
    return Result(joined.with_columns(POLARS_OPERATORS["ts_corr"](pl.col("x"), pl.col("y"), d).alias("r")))


def binary_op(op: str, left: pl.DataFrame | Result, right: pl.DataFrame | Result) -> Result:
    fl = _ensure_tall(left)
    fr = _ensure_tall(right)
    joined = fl.with_columns(fr["x"].alias("y"))
    op_map = {"/": "divide", "+": "add", "-": "subtract", "*": "multiply",
              "<": "less", "<=": "less_equal", ">": "greater", ">=": "greater_equal",
              "==": "equal", "!=": "not_equal", "and": "and", "or": "or"}
    fn_name = op_map.get(op, op)
    return Result(joined.with_columns(POLARS_OPERATORS[fn_name](pl.col("x"), pl.col("y")).alias("r")))


def ternary(condition: pl.DataFrame | Result, true_value: pl.DataFrame | Result, false_value: pl.DataFrame | Result) -> Result:
    fc = _ensure_tall(condition)
    ft = _ensure_tall(true_value)
    ff = _ensure_tall(false_value)
    joined = fc.with_columns(ft["x"].alias("t"), ff["x"].alias("f"))
    return Result(joined.with_columns(POLARS_OPERATORS["if_else"](pl.col("x"), pl.col("t"), pl.col("f")).alias("r")))


def logical_not(left: pl.DataFrame | Result) -> Result:
    f = _ensure_tall(left)
    return Result(f.with_columns(POLARS_OPERATORS["not"](pl.col("x")).alias("r")))


def add(x: Any, y: Any, filter: bool = False) -> Result:
    if isinstance(x, (int, float)) and isinstance(y, (pl.DataFrame, Result)):
        fy = _ensure_tall(y)
        return Result(fy.with_columns(POLARS_OPERATORS["add"](x, pl.col("x"), filter).alias("r")))
    if isinstance(y, (int, float)) and isinstance(x, (pl.DataFrame, Result)):
        fx = _ensure_tall(x)
        return Result(fx.with_columns(POLARS_OPERATORS["add"](pl.col("x"), y, filter).alias("r")))
    fx = _ensure_tall(x)
    fy = _ensure_tall(y)
    joined = fx.with_columns(fy["x"].alias("y"))
    return Result(joined.with_columns(POLARS_OPERATORS["add"](pl.col("x"), pl.col("y"), filter).alias("r")))


def multiply(x: Any, y: Any, filter: bool = False) -> Result:
    if isinstance(x, (int, float)) and isinstance(y, (pl.DataFrame, Result)):
        fy = _ensure_tall(y)
        return Result(fy.with_columns(POLARS_OPERATORS["multiply"](x, pl.col("x"), filter).alias("r")))
    if isinstance(y, (int, float)) and isinstance(x, (pl.DataFrame, Result)):
        fx = _ensure_tall(x)
        return Result(fx.with_columns(POLARS_OPERATORS["multiply"](pl.col("x"), y, filter).alias("r")))
    fx = _ensure_tall(x)
    fy = _ensure_tall(y)
    joined = fx.with_columns(fy["x"].alias("y"))
    return Result(joined.with_columns(POLARS_OPERATORS["multiply"](pl.col("x"), pl.col("y"), filter).alias("r")))


def subtract(x: Any, y: Any, filter: bool = False) -> Result:
    if isinstance(x, (int, float)) and isinstance(y, (pl.DataFrame, Result)):
        fy = _ensure_tall(y)
        return Result(fy.with_columns(POLARS_OPERATORS["subtract"](x, pl.col("x"), filter).alias("r")))
    if isinstance(y, (int, float)) and isinstance(x, (pl.DataFrame, Result)):
        fx = _ensure_tall(x)
        return Result(fx.with_columns(POLARS_OPERATORS["subtract"](pl.col("x"), y, filter).alias("r")))
    fx = _ensure_tall(x)
    fy = _ensure_tall(y)
    joined = fx.with_columns(fy["x"].alias("y"))
    return Result(joined.with_columns(POLARS_OPERATORS["subtract"](pl.col("x"), pl.col("y"), filter).alias("r")))


def divide(x: pl.DataFrame | Result, y: pl.DataFrame | Result) -> Result:
    fx = _ensure_tall(x)
    fy = _ensure_tall(y)
    joined = fx.with_columns(fy["x"].alias("y"))
    return Result(joined.with_columns(POLARS_OPERATORS["divide"](pl.col("x"), pl.col("y")).alias("r")))


def inverse(x: pl.DataFrame | Result) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["inverse"](pl.col("x")).alias("r")))


def max_op(*xs: Any) -> Any:
    dfs = [x for x in xs if isinstance(x, (pl.DataFrame, Result))]
    if not dfs:
        return float(max(xs))
    base = _ensure_tall(dfs[0])
    exprs = []
    for i, x in enumerate(xs):
        if isinstance(x, (pl.DataFrame, Result)):
            f = _ensure_tall(x)
            base = base.with_columns(f["x"].alias(f"__m{i}"))
            exprs.append(pl.col(f"__m{i}"))
        else:
            exprs.append(x)
    return Result(base.with_columns(POLARS_OPERATORS["max"](*exprs).alias("r")))


def min_op(*xs: Any) -> Any:
    dfs = [x for x in xs if isinstance(x, (pl.DataFrame, Result))]
    if not dfs:
        return float(min(xs))
    base = _ensure_tall(dfs[0])
    exprs = []
    for i, x in enumerate(xs):
        if isinstance(x, (pl.DataFrame, Result)):
            f = _ensure_tall(x)
            base = base.with_columns(f["x"].alias(f"__m{i}"))
            exprs.append(pl.col(f"__m{i}"))
        else:
            exprs.append(x)
    return Result(base.with_columns(POLARS_OPERATORS["min"](*exprs).alias("r")))


def signed_power(x: Any, p: Any) -> Any:
    if not isinstance(x, (pl.DataFrame, Result)):
        return pl.DataFrame({}).select(POLARS_OPERATORS["signed_power"](pl.lit(x), p).alias("r"))["r"][0]
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["signed_power"](pl.col("x"), p).alias("r")))


def power(x: pl.DataFrame | Result, p: Any) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["power"](pl.col("x"), p).alias("r")))


def sign(x: pl.DataFrame | Result) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["sign"](pl.col("x")).alias("r")))


def sqrt_op(x: pl.DataFrame | Result) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["sqrt"](pl.col("x")).alias("r")))


def and_op(left: pl.DataFrame | Result, right: pl.DataFrame | Result) -> Result:
    return binary_op("and", left, right)


def or_op(left: pl.DataFrame | Result, right: pl.DataFrame | Result) -> Result:
    return binary_op("or", left, right)


def not_op(x: pl.DataFrame | Result) -> Result:
    return logical_not(x)


def if_else(cond: pl.DataFrame | Result, a: pl.DataFrame | Result, b: pl.DataFrame | Result) -> Result:
    return ternary(cond, a, b)


def less(x: pl.DataFrame | Result, y: pl.DataFrame | Result) -> Result:
    return binary_op("<", x, y)


def equal(x: pl.DataFrame | Result, y: pl.DataFrame | Result) -> Result:
    return binary_op("==", x, y)


def normalize(x: pl.DataFrame | Result, useStd: bool = False, limit: float = 0.0) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["normalize"](pl.col("x"), useStd=useStd, limit=limit).alias("r")))


def winsorize(x: pl.DataFrame | Result, std: float = 4.0) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["winsorize"](pl.col("x"), std=std).alias("r")))


def quantile(x: pl.DataFrame | Result, driver: str = "gaussian", sigma: float = 1.0) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["quantile"](pl.col("x"), driver=driver, sigma=sigma).alias("r")))


def group_scale(x: pl.DataFrame | Result, group: pl.DataFrame | Result) -> Result:
    fx = _ensure_tall(x)
    fg = _ensure_tall(group)
    joined = fx.with_columns(fg["x"].alias("g") if "g" not in fg.columns else fg["g"])
    return Result(joined.with_columns(POLARS_OPERATORS["group_scale"](pl.col("x"), pl.col("g")).alias("r")))


def group_zscore(x: pl.DataFrame | Result, group: pl.DataFrame | Result) -> Result:
    fx = _ensure_tall(x)
    fg = _ensure_tall(group)
    joined = fx.with_columns(fg["x"].alias("g") if "g" not in fg.columns else fg["g"])
    return Result(joined.with_columns(POLARS_OPERATORS["group_zscore"](pl.col("x"), pl.col("g")).alias("r")))


def group_mean(x: pl.DataFrame | Result, weight: Any, group: pl.DataFrame | Result) -> Result:
    fx = _ensure_tall(x)
    fg = _ensure_tall(group)
    g_col = fg["x"].alias("g") if "g" not in fg.columns else fg["g"]
    if isinstance(weight, (pl.DataFrame, Result)):
        fw = _ensure_tall(weight)
        joined = fx.with_columns(fw["x"].alias("w"), g_col)
        return Result(joined.with_columns(POLARS_OPERATORS["group_mean"](pl.col("x"), pl.col("w"), pl.col("g")).alias("r")))
    else:
        joined = fx.with_columns(g_col)
        return Result(joined.with_columns(POLARS_OPERATORS["group_mean"](pl.col("x"), weight, pl.col("g")).alias("r")))


def group_backfill(x: pl.DataFrame | Result, group: pl.DataFrame | Result, d: int, std: float = 4.0) -> Result:
    fx = _ensure_tall(x)
    fg = _ensure_tall(group)
    joined = fx.with_columns(fg["x"].alias("g") if "g" not in fg.columns else fg["g"])
    return Result(joined.with_columns(POLARS_OPERATORS["group_backfill"](pl.col("x"), pl.col("g"), d, std=std).alias("r")))


def bucket(x: pl.DataFrame | Result, range: str = "0.0,1.0,0.1", buckets: str | None = None,
           skipBegin: bool = False, skipEnd: bool = False, skipBoth: bool = False,
           NaNGroup: bool = False) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["bucket"](
        pl.col("x"), range, buckets, skipBegin, skipEnd, skipBoth, NaNGroup
    ).alias("r")))


def trade_when(entry: pl.DataFrame | Result, x: pl.DataFrame | Result, exit_: pl.DataFrame | Result) -> Result:
    fe = _ensure_tall(entry)
    fx = _ensure_tall(x)
    fex = _ensure_tall(exit_)
    joined = fx.with_columns(fe["x"].alias("entry"), fex["x"].alias("exit"))
    return Result(joined.with_columns(POLARS_OPERATORS["trade_when"](pl.col("entry"), pl.col("x"), pl.col("exit")).alias("r")))


def ts_backfill(x: pl.DataFrame | Result, lookback: int = 3, k: int = 1) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_backfill"](pl.col("x"), lookback=lookback, k=k).alias("r")))


def hump(x: pl.DataFrame | Result, hump: float = 0.01) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["hump"](pl.col("x"), hump=hump).alias("r")))


def ts_av_diff(x: pl.DataFrame | Result, d: int) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_av_diff"](pl.col("x"), d).alias("r")))


def ts_scale(x: pl.DataFrame | Result, d: int, constant: float = 0.0) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_scale"](pl.col("x"), d, constant=constant).alias("r")))


def ts_zscore(x: pl.DataFrame | Result, d: int) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_zscore"](pl.col("x"), d).alias("r")))


def kth_element(x: pl.DataFrame | Result, d: int, k: int, ignore: str = "NaN") -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["kth_element"](pl.col("x"), d, k, ignore=ignore).alias("r")))


def ts_arg_max(x: pl.DataFrame | Result, d: int) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_arg_max"](pl.col("x"), d).alias("r")))


def ts_arg_min(x: pl.DataFrame | Result, d: int) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_arg_min"](pl.col("x"), d).alias("r")))


def ts_count_nans(x: pl.DataFrame | Result, d: int) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_count_nans"](pl.col("x"), d).alias("r")))


def ts_covariance(y: pl.DataFrame | Result, x: pl.DataFrame | Result, d: int) -> Result:
    fy = _ensure_tall(y)
    fx = _ensure_tall(x)
    joined = fy.with_columns(fx["x"].alias("x_col"))
    return Result(joined.with_columns(POLARS_OPERATORS["ts_covariance"](pl.col("x"), pl.col("x_col"), d).alias("r")))


def ts_product(x: pl.DataFrame | Result, d: int) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_product"](pl.col("x"), d).alias("r")))


def ts_quantile_op(x: pl.DataFrame | Result, d: int, driver: str = "gaussian") -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_quantile"](pl.col("x"), d, driver=driver).alias("r")))


def ts_regression(y: pl.DataFrame | Result, x: pl.DataFrame | Result, d: int, lag: int = 0, rettype: int = 0) -> Result:
    fy = _ensure_tall(y)
    fx = _ensure_tall(x)
    joined = fy.with_columns(fx["x"].alias("x_col"))
    return Result(joined.with_columns(POLARS_OPERATORS["ts_regression"](pl.col("x"), pl.col("x_col"), d, lag=lag, rettype=rettype).alias("r")))


def last_diff_value(x: pl.DataFrame | Result, d: int) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["last_diff_value"](pl.col("x"), d).alias("r")))


def days_from_last_change(x: pl.DataFrame | Result) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["days_from_last_change"](pl.col("x")).alias("r")))


def densify(group: pl.DataFrame | Result) -> Result:
    f = _ensure_tall(group)
    return Result(f.with_columns(POLARS_OPERATORS["densify"](pl.col("x")).alias("r")))


def reverse_op(x: pl.DataFrame | Result) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["reverse"](pl.col("x")).alias("r")))


def ts_std_dev(x: pl.DataFrame | Result, d: int) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_std_dev"](pl.col("x"), d).alias("r")))


def ts_decay_linear(x: pl.DataFrame | Result, d: int, dense: bool = True) -> Result:
    f = _ensure_tall(x)
    return Result(f.with_columns(POLARS_OPERATORS["ts_decay_linear"](pl.col("x"), d, dense=dense).alias("r")))


class _OperatorsNamespace:
    ts_std_dev = staticmethod(ts_std_dev)
    zscore = staticmethod(zscore)
    winsorize = staticmethod(winsorize)
    kth_element = staticmethod(kth_element)
    ts_decay_linear = staticmethod(ts_decay_linear)


operators = _OperatorsNamespace()

def isna(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, (float, np.floating)) and np.isnan(val):
        return True
    return False


def test_rank_is_cross_sectional_normalized_rank_per_date():
    result = rank(frame([[3, 1, 2], [1, np.nan, 2]]))

    assert result.iloc[0].to_dict() == {"A": 1.0, "B": 0.0, "C": 0.5}
    assert result.iloc[1]["A"] == 0.0
    assert np.isnan(result.iloc[1]["B"])
    assert result.iloc[1]["C"] == 1.0


def test_rank_matches_official_doc_worked_example():
    result = rank(frame([[4, 3, 6, 10, 2]]))
    assert result.iloc[0].to_dict() == {"A": 0.5, "B": 0.25, "C": 0.75, "D": 1.0, "E": 0.0}


def test_rank_single_valid_member_is_zero_not_undefined():
    result = rank(frame([[5, np.nan, np.nan]]))
    assert result.iloc[0]["A"] == 0.0
    assert result.iloc[0][["B", "C"]].isna().all()


def test_group_rank_ranks_within_group_and_missing_group_is_nan():
    x = frame([[1, 3, 2], [2, 4, 6]])
    group = frame([["g1", "g1", "g2"], ["g1", None, "g1"]])

    result = group_rank(x, group)

    assert result.iloc[0].to_dict() == {"A": 0.0, "B": 1.0, "C": 0.5}
    assert result.iloc[1]["A"] == 0.0
    assert np.isnan(result.iloc[1]["B"])
    assert result.iloc[1]["C"] == 1.0


def test_group_rank_matches_official_doc_worked_example():
    x = frame([[10, 20, 30, 40, 50]])
    group = frame([["1", "1", "1", "1", "1"]])
    result = group_rank(x, group)
    assert result.iloc[0].to_dict() == {"A": 0.0, "B": 0.25, "C": 0.5, "D": 0.75, "E": 1.0}


def test_scale_divides_by_row_absolute_sum_and_zero_rows_become_zero():
    result = scale(frame([[1, -1, 2], [0, 0, 0]]))

    assert result.iloc[0].to_dict() == {"A": 0.25, "B": -0.25, "C": 0.5}
    assert result.iloc[1].to_dict() == {"A": 0.0, "B": 0.0, "C": 0.0}


def test_scale_null_member_stays_null_when_other_members_force_denom_zero():
    result = scale(frame([[None, 0.0, 0.0]]))

    row = result.iloc[0]
    assert np.isnan(row["A"])
    assert row["B"] == 0.0
    assert row["C"] == 0.0


def test_zscore_uses_cross_sectional_mean_and_std_with_zero_std_nan():
    result = zscore(frame([[1, 2, 3], [5, 5, 5]]))

    assert np.isclose(result.iloc[0]["A"], -np.sqrt(1.5))
    assert np.isclose(result.iloc[0]["B"], 0.0)
    assert np.isclose(result.iloc[0]["C"], np.sqrt(1.5))
    assert result.iloc[1].isna().all()


def test_time_series_operators_require_full_window():
    x = frame([[1, 3, 2], [2, 4, 3], [3, 5, 1], [4, 6, 5]])

    mean = ts_mean(x, 3)
    ranked = ts_rank(x, 3)

    assert mean.iloc[:2].isna().all().all()
    assert mean.iloc[2].to_dict() == {"A": 2.0, "B": 4.0, "C": 2.0}
    assert ranked.iloc[:2].isna().all().all()
    assert ranked.iloc[2]["A"] == 1.0
    assert ranked.iloc[2]["C"] == 0.0


def test_ts_rank_matches_official_doc_worked_example():
    x = frame([[10], [12], [11], [15], [13]])
    result = ts_rank(x, 5)
    assert result.iloc[4]["A"] == pytest.approx(0.75)


def test_ts_rank_constant_shifts_result_per_official_doc_worked_example():
    x = frame([[10], [12], [11], [15], [13]])
    result = ts_rank(x, 5, constant=0.1)
    assert result.iloc[4]["A"] == pytest.approx(0.85)


def test_ts_rank_default_constant_is_zero():
    x = frame([[10], [12], [11], [15], [13]])
    assert ts_rank(x, 5).iloc[4]["A"] == pytest.approx(ts_rank(x, 5, constant=0).iloc[4]["A"])


def test_ts_corr_uses_full_window_per_instrument():
    x = frame([[1, 2, 3], [2, 3, 4], [3, 4, 5]])
    y = frame([[2, 4, 6], [4, 6, 8], [6, 8, 10]])

    result = ts_corr(x, y, 3)

    assert result.iloc[:2].isna().all().all()
    assert np.allclose(result.iloc[2], [1.0, 1.0, 1.0])


def test_divide_by_zero_returns_zero():
    from wq_e2e import cs_frame, run_expr
    assert run_expr("a / b", cs_frame(a=[1.0, 2.0, 3.0], b=[1.0, 0.0, None])) == [1.0, 0.0, None]


def test_divide_null_numerator_stays_null_even_when_denominator_is_zero():
    from wq_e2e import cs_frame, run_expr
    assert run_expr("divide(a, b)", cs_frame(a=[None, 5.0], b=[0.0, 0.0])) == [None, 0.0]


def test_ternary_keeps_nan_when_condition_is_nan():
    condition = frame([[True, False, np.nan]])
    true_value = frame([[1, 1, 1]])
    false_value = frame([[2, 2, 2]])

    result = ternary(condition, true_value, false_value)

    assert result.iloc[0]["A"] == 1
    assert result.iloc[0]["B"] == 2
    assert np.isnan(result.iloc[0]["C"])


def test_logical_and_or_not_preserve_nan_masks():
    left = frame([[True, True, False, np.nan]], columns=list("ABCD"))
    right = frame([[True, False, False, True]], columns=list("ABCD"))

    and_result = binary_op("and", left, right)
    or_result = binary_op("or", left, right)
    not_result = logical_not(left)

    assert and_result.iloc[0]["A"] is True
    assert and_result.iloc[0]["B"] is False
    assert and_result.iloc[0]["C"] is False
    assert np.isnan(and_result.iloc[0]["D"])
    assert or_result.iloc[0]["A"] is True
    assert or_result.iloc[0]["B"] is True
    assert or_result.iloc[0]["C"] is False
    assert np.isnan(or_result.iloc[0]["D"])
    assert not_result.iloc[0]["A"] == False
    assert not_result.iloc[0]["C"] == True
    assert np.isnan(not_result.iloc[0]["D"])


def test_add_default_no_filter_leaves_nan():
    x = frame([[1, np.nan, 3]])
    y = frame([[1, 1, 1]])
    result = add(x, y, False)
    assert result.iloc[0]["A"] == 2.0
    assert np.isnan(result.iloc[0]["B"])
    assert result.iloc[0]["C"] == 4.0


def test_add_filter_true_treats_nan_as_zero():
    x = frame([[1, np.nan, 3]])
    y = frame([[1, 1, 1]])
    result = add(x, y, True)
    assert result.iloc[0]["B"] == 1.0


def test_multiply_filter_true_treats_nan_as_one():
    x = frame([[2, np.nan, 3]])
    y = frame([[2, 2, 2]])
    result = multiply(x, y, True)
    assert result.iloc[0]["B"] == 2.0


def test_subtract_default_no_filter_leaves_nan():
    x = frame([[3, np.nan, 5]])
    y = frame([[1, 1, 1]])
    result = subtract(x, y, False)
    assert result.iloc[0]["A"] == 2.0
    assert np.isnan(result.iloc[0]["B"])
    assert result.iloc[0]["C"] == 4.0


def test_subtract_filter_true_treats_nan_as_zero():
    x = frame([[3, np.nan, 5]])
    y = frame([[1, 1, 1]])
    result = subtract(x, y, True)
    assert result.iloc[0]["B"] == -1.0


def test_add_with_scalar_first_operand_and_filter_true_does_not_crash():
    x = frame([[1, np.nan, 3]])
    result = add(1, x, True)
    assert result.iloc[0]["A"] == 2.0
    assert result.iloc[0]["B"] == 1.0
    assert result.iloc[0]["C"] == 4.0


def test_multiply_with_scalar_second_operand_and_filter_true_does_not_crash():
    x = frame([[2, np.nan, 3]])
    result = multiply(x, 2, True)
    assert result.iloc[0]["A"] == 4.0
    assert result.iloc[0]["B"] == 2.0
    assert result.iloc[0]["C"] == 6.0


def test_divide_by_zero_is_zero_not_error():
    from wq_e2e import cs_frame, run_expr
    assert run_expr("divide(a, b)", cs_frame(a=[4.0, 6.0, 8.0], b=[2.0, 0.0, -2.0])) == [2.0, 0.0, -4.0]


def test_inverse():
    result = inverse(frame([[2, 4, -0.5]]))
    assert result.iloc[0].to_dict() == {"A": 0.5, "B": 0.25, "C": -2.0}


def test_max_is_variadic_elementwise():
    result = max_op(frame([[1, 5, 3]]), frame([[4, 2, 3]]), frame([[0, 1, 9]]))
    assert result.iloc[0].to_dict() == {"A": 4.0, "B": 5.0, "C": 9.0}


def test_max_skips_nan_from_one_operand():
    result = max_op(frame([[1, 5, 3]]), frame([[4, np.nan, 3]]), frame([[0, 1, 9]]))
    assert result.iloc[0]["A"] == 4.0
    assert result.iloc[0]["B"] == 5.0
    assert result.iloc[0]["C"] == 9.0


def test_min_is_variadic_elementwise():
    result = min_op(frame([[1, 5, 3]]), frame([[4, 2, 3]]))
    assert result.iloc[0].to_dict() == {"A": 1.0, "B": 2.0, "C": 3.0}


def test_min_skips_nan_from_one_operand():
    result = min_op(frame([[1, 5, 3]]), frame([[4, np.nan, 3]]))
    assert result.iloc[0]["A"] == 1.0
    assert result.iloc[0]["B"] == 5.0
    assert result.iloc[0]["C"] == 3.0


def test_max_with_scalar_second_operand_does_not_crash():
    result = max_op(frame([[1, -5, np.nan]]), 0)
    assert result.iloc[0]["A"] == 1.0
    assert result.iloc[0]["B"] == 0.0
    assert result.iloc[0]["C"] == 0.0


def test_max_with_scalar_first_operand_does_not_crash():
    result = max_op(0, frame([[1, -5, np.nan]]))
    assert result.iloc[0]["A"] == 1.0
    assert result.iloc[0]["B"] == 0.0
    assert result.iloc[0]["C"] == 0.0


def test_min_with_scalar_second_operand_does_not_crash():
    result = min_op(frame([[1, -5, np.nan]]), 0)
    assert result.iloc[0]["A"] == 0.0
    assert result.iloc[0]["B"] == -5.0
    assert result.iloc[0]["C"] == 0.0


def test_min_with_scalar_first_operand_does_not_crash():
    result = min_op(0, frame([[1, -5, np.nan]]))
    assert result.iloc[0]["A"] == 0.0
    assert result.iloc[0]["B"] == -5.0
    assert result.iloc[0]["C"] == 0.0


def test_max_min_with_only_scalar_operands_stay_scalar():
    assert max_op(2, 5) == 5.0
    assert min_op(2, 5) == 2.0


def test_signed_power_with_scalar_x_does_not_crash():
    assert signed_power(-4, 2) == -16.0


def test_power():
    result = power(frame([[2, 3, 4]]), 2)
    assert result.iloc[0].to_dict() == {"A": 4.0, "B": 9.0, "C": 16.0}


def test_sign():
    result = sign(frame([[-3, 0, 5]]))
    assert result.iloc[0].to_dict() == {"A": -1.0, "B": 0.0, "C": 1.0}


def test_sqrt_negative_is_nan():
    result = sqrt_op(frame([[4, -1, 9]]))
    assert result.iloc[0]["A"] == 2.0
    assert np.isnan(result.iloc[0]["B"])
    assert result.iloc[0]["C"] == 3.0


def test_and_or_named_calls_match_infix_binary_op():
    left = binary_op("<", frame([[1, 0, 1]]), frame([[2, 2, 2]]))
    right = binary_op("<", frame([[1, 1, 0]]), frame([[2, 2, 2]]))
    assert and_op(left, right).equals(binary_op("and", left, right))
    assert or_op(left, right).equals(binary_op("or", left, right))


def test_not_named_call_matches_logical_not():

    x = binary_op("<", frame([[1, 0, np.nan]]), frame([[2, 2, 2]]))
    assert not_op(x).equals(logical_not(x))


def test_if_else_named_call_matches_ternary():
    cond = binary_op("<", frame([[1, 0, 1]]), frame([[2, 2, 2]]))
    a = frame([[10, 20, 30]])
    b = frame([[1, 2, 3]])
    assert if_else(cond, a, b).equals(ternary(cond, a, b))


def test_comparison_named_calls_match_infix():
    x = frame([[1, 2, 3]])
    y = frame([[2, 2, 2]])
    assert less(x, y).equals(binary_op("<", x, y))
    assert equal(x, y).equals(binary_op("==", x, y))


def test_rank_rate_zero_is_normalized_rank_with_tie_average():
    result = rank(frame([[1, 1, 2]]), rate=0)
    assert result.iloc[0]["A"] == 0.25
    assert result.iloc[0]["B"] == 0.25
    assert result.iloc[0]["C"] == 1.0


def test_rank_default_rate_is_normalized_rank_with_tie_average():
    result = rank(frame([[1, 1, 2]]), rate=2)
    assert result.iloc[0]["A"] == 0.25
    assert result.iloc[0]["C"] == 1.0


def test_scale_default_matches_previous_behavior():
    result = scale(frame([[1, -1, 2]]), scale=1, longscale=1, shortscale=1)
    assert result.iloc[0].to_dict() == {"A": 0.25, "B": -0.25, "C": 0.5}


def test_scale_longscale_shortscale_have_no_effect():
    with_ls = scale(frame([[2, -2, 0]]), scale=1, longscale=2, shortscale=1)
    default = scale(frame([[2, -2, 0]]), scale=1, longscale=1, shortscale=1)
    assert with_ls.iloc[0].to_dict() == default.iloc[0].to_dict()
    assert with_ls.iloc[0].to_dict() == {"A": 0.5, "B": -0.5, "C": 0.0}


def test_scale_non_default_scale_with_default_longscale_shortscale_uses_uniform_path():
    result = scale(frame([[1, -1, 2]]), scale=3)
    assert result.iloc[0].abs().sum() == pytest.approx(3.0)


def test_normalize_subtracts_mean():
    result = normalize(frame([[1, 2, 3]]), useStd=False, limit=0.0)
    assert result.iloc[0].to_dict() == {"A": -1.0, "B": 0.0, "C": 1.0}


def test_normalize_use_std_divides_by_std():
    result = normalize(frame([[1, 2, 3]]), useStd=True, limit=0.0)
    assert result.iloc[0]["B"] == 0.0


def test_winsorize_clips_to_std_band():
    x = frame([[0, 0, 0, 0, 100]] * 1)
    result = winsorize(x, std=1)
    assert result.iloc[0].max() < 100


def test_quantile_maps_to_gaussian_distribution():
    result = quantile(frame([[1, 2, 3, 4]]), driver="gaussian", sigma=1.0)
    assert result.iloc[0]["A"] < result.iloc[0]["D"]


def test_quantile_matches_official_doc_worked_example():
    x = frame([[0.2, 0.5, -0.1, 0.8, 0.3]])
    n = 5
    shifted = {"A": 0.35, "B": 0.65, "C": 0.2, "D": 0.8, "E": 0.5}

    uniform = quantile(x, driver="uniform")
    mean_shifted = sum(shifted.values()) / n
    for col, s in shifted.items():
        assert uniform.iloc[0][col] == pytest.approx(s - mean_shifted)

    gaussian = quantile(x, driver="gaussian")
    for col, s in shifted.items():
        assert gaussian.iloc[0][col] == pytest.approx(norm.ppf(s))

    cauchy = quantile(x, driver="cauchy")
    for col, s in shifted.items():
        assert cauchy.iloc[0][col] == pytest.approx(scipy_cauchy.ppf(s))


def test_quantile_sigma_scales_output_only_not_ranking():
    x = frame([[0.2, 0.5, -0.1, 0.8, 0.3]])
    base = quantile(x, driver="gaussian", sigma=1.0)
    scaled = quantile(x, driver="gaussian", sigma=2.0)
    for col in x.columns:
        assert scaled.iloc[0][col] == pytest.approx(base.iloc[0][col] * 2.0)


def test_quantile_single_valid_member_has_no_cross_section_to_map():
    result = quantile(frame([[5, np.nan, np.nan]]), driver="uniform")
    assert result.iloc[0].isna().all()


def test_group_scale_min_max_per_group():
    x = frame([[1, 3, 2]])
    group = frame([["g1", "g1", "g2"]])
    result = group_scale(x, group)
    assert result.iloc[0]["A"] == 0.0
    assert result.iloc[0]["B"] == 1.0
    assert np.isnan(result.iloc[0]["C"])


def test_group_scale_zero_span_group_keeps_nan_members_nan():
    x = frame([[5, 5, np.nan]])
    group = frame([["g1", "g1", "g1"]])
    result = group_scale(x, group)
    assert np.isnan(result.iloc[0]["A"])
    assert np.isnan(result.iloc[0]["B"])
    assert np.isnan(result.iloc[0]["C"])


def test_group_scale_single_valid_member_group_keeps_nan_members_nan():
    x = frame([[7, np.nan, np.nan]])
    group = frame([["g1", "g1", "g1"]])
    result = group_scale(x, group)
    assert np.isnan(result.iloc[0]["A"])
    assert np.isnan(result.iloc[0]["B"])
    assert np.isnan(result.iloc[0]["C"])


def test_group_scale_single_element_group_is_nan():
    x = frame([[42.0]])
    group = frame([["g1"]])
    result = group_scale(x, group)
    assert np.isnan(result.iloc[0]["A"])


def test_group_scale_all_equal_values_is_nan():
    x = frame([[10.0, 10.0, 10.0]])
    group = frame([["g1", "g1", "g1"]])
    result = group_scale(x, group)
    assert np.isnan(result.iloc[0]["A"])
    assert np.isnan(result.iloc[0]["B"])
    assert np.isnan(result.iloc[0]["C"])


def test_group_zscore_within_group():
    x = frame([[1, 3, 100]])
    group = frame([["g1", "g1", "g2"]])
    result = group_zscore(x, group)
    assert result.iloc[0]["A"] == pytest.approx(-1.0)
    assert result.iloc[0]["B"] == pytest.approx(1.0)
    assert np.isnan(result.iloc[0]["C"])


def test_group_mean_is_weighted_harmonic_mean():
    x = frame([[1, 3, 2]])
    weight = frame([[1, 3, 1]])
    group = frame([["g1", "g1", "g2"]])
    result = group_mean(x, weight, group)
    assert result.iloc[0]["A"] == pytest.approx(2.0)
    assert result.iloc[0]["B"] == pytest.approx(2.0)
    assert result.iloc[0]["C"] == pytest.approx(2.0)


def test_group_mean_matches_official_doc_unweighted_worked_example():
    x = frame([[10, 15, 20]])
    weight = frame([[1, 1, 1]])
    group = frame([["industry", "industry", "industry"]])
    result = group_mean(x, weight, group)
    expected = 3 / (1 / 10 + 1 / 15 + 1 / 20)
    assert result.iloc[0]["A"] == pytest.approx(expected)
    assert result.iloc[0]["B"] == pytest.approx(expected)
    assert result.iloc[0]["C"] == pytest.approx(expected)
    assert result.iloc[0]["A"] == pytest.approx(13.846, rel=1e-3)


def test_group_mean_zero_value_makes_whole_group_nan():
    x = frame([[1, 0, 5]])
    weight = frame([[1, 1, 1]])
    group = frame([["g1", "g1", "g2"]])
    result = group_mean(x, weight, group)
    assert np.isnan(result.iloc[0]["A"])
    assert np.isnan(result.iloc[0]["B"])
    assert result.iloc[0]["C"] == pytest.approx(5.0)


def test_group_mean_nan_member_does_not_inflate_result():
    x = frame([[10, np.nan]], columns=["A", "B"])
    weight = frame([[1, 1]], columns=["A", "B"])
    group = frame([["g1", "g1"]], columns=["A", "B"])
    result = group_mean(x, weight, group)
    assert result.iloc[0]["A"] == pytest.approx(10.0)
    assert np.isnan(result.iloc[0]["B"])

    from alpha_engine.nan_handling import nan_handling_scope
    with nan_handling_scope("on"):
        result_on = group_mean(x, weight, group)
        assert result_on.iloc[0]["A"] == pytest.approx(10.0)
        assert result_on.iloc[0]["B"] == pytest.approx(10.0)


def test_group_mean_accepts_scalar_weight_like_official_doc_example():
    x = frame([[10, 15, 20]])
    group = frame([["industry", "industry", "industry"]])
    result = group_mean(x, 1, group)
    expected = 3 / (1 / 10 + 1 / 15 + 1 / 20)
    assert result.iloc[0]["A"] == pytest.approx(expected)
    assert result.iloc[0]["B"] == pytest.approx(expected)
    assert result.iloc[0]["C"] == pytest.approx(expected)


def test_group_backfill_fills_from_group_stat_within_window():
    x = frame([[np.nan, 3, 2], [1, np.nan, 2], [1, 3, 2]])
    group = frame([["g1", "g1", "g2"]] * 3)
    result = group_backfill(x, group, 3, std=4.0)
    assert not isna(result.iloc[0]["A"])


def test_group_backfill_only_looks_backward_no_lookahead():
    x = frame([[np.nan, 5], [1, 5], [1, 5]], columns=["A", "B"])
    group = frame([["g1", "g1"]] * 3, columns=["A", "B"])
    result = group_backfill(x, group, 3, std=4.0)
    assert result.iloc[0]["A"] == pytest.approx(5.0)


def test_group_backfill_winsorizes_outliers_before_averaging():
    x = frame([[np.nan, 1, 1, 1000]], columns=["A", "B", "C", "D"])
    group = frame([["g1", "g1", "g1", "g1"]], columns=["A", "B", "C", "D"])
    tight = group_backfill(x, group, 1, std=0.3)
    loose = group_backfill(x, group, 1, std=1000.0)
    assert loose.iloc[0]["A"] == pytest.approx(334.0)
    assert tight.iloc[0]["A"] == pytest.approx(276.32, abs=0.01)
    assert tight.iloc[0]["A"] < loose.iloc[0]["A"]


def test_group_backfill_matches_official_doc_worked_example():
    x = frame([
        [5, 9, np.nan],
        [5, 2, 2],
        [2, np.nan, -4],
        [4, 7, np.nan],
    ], columns=["i1", "i2", "i3"])
    group = frame([["g", "g", "g"]] * 4, columns=["i1", "i2", "i3"])
    result = group_backfill(x, group, 4, std=4.0)
    today = result.iloc[3]
    assert today["i1"] == pytest.approx(4.0)
    assert today["i2"] == pytest.approx(7.0)
    assert today["i3"] == pytest.approx(32 / 9)


def test_quantile_gaussian_does_not_produce_inf_for_row_extremes():
    result = quantile(frame([[1, 2, 3, 4]]), driver="gaussian", sigma=1.0)
    assert not np.isinf(result.values).any()


def test_bucket_discretizes_into_range_buckets():
    x = frame([[0.05, 0.55, 0.95]])
    result = bucket(x, range="0.0,1.0,0.1")
    assert result.iloc[0]["A"] == 0
    assert result.iloc[0]["B"] == 5
    assert result.iloc[0]["C"] == 9


def test_bucket_matches_official_doc_worked_example_including_boundary_grid_point():
    x = frame([[0.05, 0.45, 0.9]])
    result = bucket(x, range="0.0,1.0,0.1")
    assert result.iloc[0]["A"] == 0
    assert result.iloc[0]["B"] == 4
    assert result.iloc[0]["C"] == 8


def test_bucket_exact_interior_boundary_falls_into_lower_bucket():
    x = frame([[0.5]])
    x.columns = ["A"]
    result = bucket(x, range="0.0,1.0,0.1")
    assert result.iloc[0]["A"] == 4


def test_bucket_out_of_range_values_get_a_distinct_hidden_bucket_not_the_boundary_bucket():
    x = frame([[-5.0, 0.5, 50.0]])
    result = bucket(x, range="0.0,1.0,0.1")
    below_hidden = result.iloc[0]["A"]
    in_range = result.iloc[0]["B"]
    above_hidden = result.iloc[0]["C"]
    assert below_hidden != 0
    assert above_hidden != 9
    assert below_hidden != above_hidden
    assert in_range == 4


def test_bucket_preserves_nan():
    x = frame([[np.nan, 0.5, 0.9]])
    result = bucket(x, range="0.0,1.0,0.1")
    assert np.isnan(result.iloc[0]["A"])


def test_bucket_value_exactly_at_range_stop_is_the_last_in_range_bucket():
    x = frame([[1.0]])
    x.columns = ["A"]
    result = bucket(x, range="0.0,1.0,0.1")
    assert result.iloc[0]["A"] == 9


def test_bucket_value_exactly_at_range_start_is_the_hidden_below_bucket_not_bucket_zero():
    x = frame([[0.0]])
    x.columns = ["A"]
    result = bucket(x, range="0.0,1.0,0.1")
    assert result.iloc[0]["A"] == -1


def test_trade_when_holds_until_entry_forces_flat_on_exit():
    x = frame([[1, 2, 3], [1, 2, 3], [1, 2, 3]])
    entry = frame([[True, False, True]] * 3)
    exit_ = frame([[False, False, True]] * 3)
    result = trade_when(entry, x, exit_)
    assert result.iloc[0]["A"] == 1
    assert np.isnan(result.iloc[0]["B"])
    assert np.isnan(result.iloc[0]["C"])


def test_trade_when_stays_flat_after_exit_until_the_next_entry_event():
    x = frame([[10], [20], [30], [40], [50]], columns=["A"])
    entry = frame([[True], [False], [False], [False], [True]], columns=["A"])
    exit_ = frame([[False], [False], [True], [False], [False]], columns=["A"])
    result = trade_when(entry, x, exit_)
    assert result["A"].tolist()[0] == 10
    assert result["A"].tolist()[1] == 10
    assert np.isnan(result["A"].tolist()[2])
    assert np.isnan(result["A"].tolist()[3])
    assert result["A"].tolist()[4] == 50


def test_trade_when_entry_immediately_followed_by_exit_next_day():
    x = frame([[10.0], [20.0], [30.0]], columns=["A"])
    entry = frame([[True], [False], [False]], columns=["A"])
    exit_ = frame([[False], [True], [False]], columns=["A"])
    result = trade_when(entry, x, exit_)
    assert result["A"].tolist()[0] == 10
    assert np.isnan(result["A"].tolist()[1])
    assert np.isnan(result["A"].tolist()[2])


def test_trade_when_multiple_entry_exit_cycles():
    x = frame([[1.0], [2.0], [3.0], [4.0], [5.0], [6.0]], columns=["A"])
    entry = frame([[True], [False], [False], [True], [False], [False]], columns=["A"])
    exit_ = frame([[False], [True], [False], [False], [True], [False]], columns=["A"])
    result = trade_when(entry, x, exit_)
    values = result["A"].tolist()
    assert values[0] == 1
    assert np.isnan(values[1])
    assert np.isnan(values[2])
    assert values[3] == 4
    assert np.isnan(values[4])
    assert np.isnan(values[5])


def test_trade_when_nan_x_on_entry_day_produces_nan_not_a_resurrected_stale_value():
    x = frame([[10.0], [20.0], [np.nan], [40.0]], columns=["A"])
    entry = frame([[True], [False], [True], [False]], columns=["A"])
    exit_ = frame([[False], [False], [False], [False]], columns=["A"])
    result = trade_when(entry, x, exit_)
    values = result["A"].tolist()
    assert values[0] == 10
    assert values[1] == 10
    assert np.isnan(values[2])
    assert np.isnan(values[3])


def test_trade_when_nan_x_entry_does_not_leak_a_pre_exit_value_across_a_flat_window():
    x = frame([[2.0], [6.0], [16.0], [np.nan], [16.0], [22.0], [36.0], [13.0]], columns=["A"])
    entry = frame([[False], [True], [True], [True], [False], [False], [True], [True]], columns=["A"])
    exit_ = frame([[False], [True], [True], [False], [False], [False], [False], [False]], columns=["A"])
    result = trade_when(entry, x, exit_)
    values = result["A"].tolist()
    assert np.isnan(values[0])
    assert np.isnan(values[1])
    assert np.isnan(values[2])
    assert np.isnan(values[3])
    assert np.isnan(values[4])
    assert np.isnan(values[5])
    assert values[6] == 36
    assert values[7] == 13


def test_ts_backfill_fills_from_last_non_nan_within_lookback():
    x = frame([[1, 1, 1], [np.nan, 2, 2], [np.nan, np.nan, 3], [4, 4, 4]])
    result = ts_backfill(x, lookback=3, k=1)
    assert result.iloc[1]["A"] == 1.0
    assert result.iloc[2]["A"] == 1.0


def test_ts_backfill_leaves_non_nan_values_untouched():
    x = frame([[1], [2], [3]])
    result = ts_backfill(x, lookback=3, k=1)
    assert result["A"].tolist() == [1.0, 2.0, 3.0]


def test_hump_threshold_scales_with_cross_sectional_magnitude_and_update_is_clamped():
    x = frame([[100.0], [100.5], [200.0]])
    result = hump(x, hump=0.01)
    assert result.iloc[1]["A"] == pytest.approx(100.0)
    assert result.iloc[2]["A"] == pytest.approx(102.0)


def test_hump_limit_is_shared_across_columns_on_the_same_date():
    x = frame([[10.0, 10.0], [10.2, 500.0]])
    result = hump(x, hump=0.01)
    assert result.iloc[1]["A"] == pytest.approx(10.0)
    assert result.iloc[1]["B"] == pytest.approx(15.102)


def test_hump_nan_input_outputs_nan_without_advancing_state():
    x = frame([[1.0], [np.nan], [1.5]])
    result = hump(x, hump=0.01)
    assert result.iloc[0]["A"] == pytest.approx(1.0)
    assert np.isnan(result.iloc[1]["A"])
    assert result.iloc[2]["A"] == pytest.approx(1.015)


def test_ts_av_diff_subtracts_rolling_mean_ignoring_nan():
    x = frame([[1, 1, 1], [2, 2, 2], [3, 3, 3]])
    result = ts_av_diff(x, 3)
    assert result.iloc[2]["A"] == pytest.approx(1.0)


def test_ts_scale_min_max_over_window():
    x = frame([[1, 1, 1], [2, 2, 2], [3, 3, 3]])
    result = ts_scale(x, 3)
    assert result.iloc[2]["A"] == 1.0


def test_ts_scale_returns_nan_before_window_is_full():
    x = frame([[1], [2], [3]])
    result = ts_scale(x, 3)
    assert np.isnan(result.iloc[0]["A"])
    assert np.isnan(result.iloc[1]["A"])
    assert result.iloc[2]["A"] == pytest.approx(1.0)


def test_ts_zscore_matches_manual_calc():
    x = frame([[1, 1, 1], [2, 2, 2], [3, 3, 3], [4, 4, 4]])
    result = ts_zscore(x, 3)
    assert result.iloc[3]["A"] == pytest.approx((4 - 3) / 1.0)


def test_ts_zscore_returns_nan_before_window_is_full():
    x = frame([[1], [2]])
    result = ts_zscore(x, 3)
    assert np.isnan(result.iloc[0]["A"])
    assert np.isnan(result.iloc[1]["A"])


def test_kth_element_ignores_nan_by_default():
    x = frame([[1, 1, 1], [np.nan, 2, 2], [3, 3, 3]])
    result = kth_element(x, 3, 1, ignore="NaN")
    assert result.iloc[1]["A"] == 1.0
    assert result.iloc[2]["A"] == 3.0


def test_kth_element_k2_returns_second_most_recent_non_nan():
    x = frame([[1], [np.nan], [3], [np.nan]])
    result = kth_element(x, 4, 2, ignore="NaN")
    assert result.iloc[2]["A"] == 1.0
    assert result.iloc[3]["A"] == 1.0


def test_ts_arg_max_is_days_ago_of_window_max():
    x = frame([[1, 1, 1], [5, 5, 5], [2, 2, 2]])
    result = ts_arg_max(x, 3)
    assert result.iloc[2]["A"] == 1


def test_ts_arg_max_matches_doc_worked_example():
    x = frame([[4], [9], [5], [8], [2], [6]])
    result = ts_arg_max(x, 6)
    assert result.iloc[5]["A"] == 4.0


def test_ts_arg_max_returns_nan_before_window_is_full():
    x = frame([[1], [5]])
    result = ts_arg_max(x, 3)
    assert np.isnan(result.iloc[0]["A"])
    assert np.isnan(result.iloc[1]["A"])


def test_ts_arg_min_is_days_ago_of_window_min():
    x = frame([[5, 5, 5], [1, 1, 1], [3, 3, 3]])
    result = ts_arg_min(x, 3)
    assert result.iloc[2]["A"] == 1


def test_ts_arg_min_matches_doc_worked_example():
    x = frame([[4], [9], [5], [8], [2], [6]])
    result = ts_arg_min(x, 6)
    assert result.iloc[5]["A"] == 1.0


def test_ts_count_nans_counts_within_window():
    x = frame([[1, np.nan, 1], [np.nan, np.nan, 2], [3, 3, 3]])
    result = ts_count_nans(x, 3)
    assert result.iloc[2]["A"] == 1
    assert result.iloc[2]["B"] == 2


def test_ts_count_nans_matches_doc_worked_examples():
    x = frame([[300], [np.nan], [200], [np.nan], [100]])
    assert ts_count_nans(x, 5).iloc[4]["A"] == 2
    y = frame([[110], [np.nan], [100], [90], [80], [np.nan], [np.nan], [60], [50], [np.nan]])
    assert ts_count_nans(y, 10).iloc[9]["A"] == 4


def test_ts_covariance_matches_manual_calc():
    x = frame([[1, 2, 3], [2, 4, 6], [3, 6, 9]])
    y = frame([[1, 1, 1], [2, 2, 2], [3, 3, 3]])
    result = ts_covariance(y, x, 3)
    assert result.iloc[2]["A"] > 0


def test_ts_covariance_matches_brain_sample_covariance():
    y = frame([[2], [4], [6], [8], [10]])
    x = frame([[1], [3], [5], [7], [9]])
    result = ts_covariance(y, x, 5)
    assert result.iloc[4]["A"] == pytest.approx(10.0)


def test_ts_product_rolling_multiplication():
    x = frame([[2, 2, 2], [3, 3, 3], [2, 2, 2]])
    result = ts_product(x, 3)
    assert result.iloc[2]["A"] == 12.0


def test_ts_product_matches_doc_worked_example():
    x = frame([[1.01], [0.99], [1.02], [1.00], [1.03]])
    result = ts_product(x, 5)
    assert result.iloc[4]["A"] == pytest.approx(1.05049494, abs=1e-9)


def test_ts_quantile_gaussian_reduces_to_window_zscore():
    x = frame([[2], [3], [5], [6], [4], [10], [8]])
    result = ts_quantile_op(x, 7, driver="gaussian")
    assert result.iloc[6]["A"] == pytest.approx(0.9118551953836533, abs=1e-6)


def test_ts_quantile_uniform_driver_matches_doc_worked_example():
    x = frame([[2], [3], [5], [6], [4], [10], [8]])
    result = ts_quantile_op(x, 7, driver="uniform")
    assert result.iloc[6]["A"] == pytest.approx(0.8190775249642022, abs=1e-6)


def test_ts_quantile_op_maps_window_rank_to_gaussian():
    x = frame([[1, 1, 1], [2, 2, 2], [3, 3, 3]])
    result = ts_quantile_op(x, 3, driver="gaussian")
    assert not isna(result.iloc[2]["A"])


def test_ts_quantile_null_input_stays_null_when_window_std_is_zero():
    x = frame([[5, 5], [5, 5], [None, 5]])
    result = ts_quantile_op(x, 3, driver="gaussian")
    assert isna(result.iloc[2]["A"])


def test_ts_regression_returns_residual_by_default():
    x = frame([[1, 1, 1], [2, 2, 2], [3, 3, 3]])
    y = frame([[2, 2, 2], [4, 4, 4], [6, 6, 6]])
    result = ts_regression(y, x, 3, lag=0, rettype=0)
    assert result.iloc[2]["A"] == pytest.approx(0.0, abs=1e-6)


def test_ts_regression_rettype_matches_official_doc_table():
    x = frame([[1], [2], [3]])
    y = frame([[1], [3], [4]])
    assert ts_regression(y, x, 3, rettype=0).iloc[2]["A"] == pytest.approx(-1 / 6)
    assert ts_regression(y, x, 3, rettype=1).iloc[2]["A"] == pytest.approx(-1 / 3)
    assert ts_regression(y, x, 3, rettype=2).iloc[2]["A"] == pytest.approx(1.5)
    assert ts_regression(y, x, 3, rettype=3).iloc[2]["A"] == pytest.approx(25 / 6)
    assert ts_regression(y, x, 3, rettype=4).iloc[2]["A"] == pytest.approx(1 / 6)
    assert ts_regression(y, x, 3, rettype=5).iloc[2]["A"] == pytest.approx(14 / 3)
    assert ts_regression(y, x, 3, rettype=6).iloc[2]["A"] == pytest.approx(27 / 28)
    assert ts_regression(y, x, 3, rettype=7).iloc[2]["A"] == pytest.approx(1 / 6)
    assert ts_regression(y, x, 3, rettype=8).iloc[2]["A"] == pytest.approx(0.28867513459481275)
    assert ts_regression(y, x, 3, rettype=9).iloc[2]["A"] == pytest.approx(0.6236095644623233)


def test_ts_regression_null_until_two_valid_pairs_then_computes():
    x = frame([[1], [2]])
    y = frame([[1], [3]])
    result = ts_regression(y, x, 3)
    assert np.isnan(result.iloc[0]["A"])
    assert result.iloc[1]["A"] == 0.0


def test_last_diff_value_finds_most_recent_different_value():
    x = frame([[1, 1, 1], [1, 1, 1], [2, 2, 2]])
    result = last_diff_value(x, 3)
    assert result.iloc[2]["A"] == 1.0


def test_last_diff_value_returns_nan_when_today_is_nan_not_a_leaked_historical_value():
    x = frame([[1.0], [1.0], [2.0], [np.nan]])
    result = last_diff_value(x, 4)
    assert np.isnan(result.iloc[3]["A"])


def test_days_from_last_change_counts_up_since_change():
    x = frame([[1, 1, 1], [1, 1, 1], [2, 2, 2], [2, 2, 2]])
    result = days_from_last_change(x)
    assert result.iloc[1]["A"] == 1
    assert result.iloc[3]["A"] == 1


def test_days_from_last_change_matches_doc_worked_example():
    x = frame([[10], [10], [12], [12], [12], [15]])
    result = days_from_last_change(x)
    assert result.iloc[4]["A"] == 2
    assert result.iloc[5]["A"] == 0


def test_densify_maps_group_values_to_0_n_minus_1():
    group = frame([["g5", "g5", "g9", None]], columns=list("ABCD"))
    result = densify(group)
    assert result.iloc[0]["A"] == 0
    assert result.iloc[0]["B"] == 0
    assert result.iloc[0]["C"] == 1
    assert isna(result.iloc[0]["D"])


def test_reverse_negates():
    result = reverse_op(frame([[1, -2, 0]]))
    assert result.iloc[0].to_dict() == {"A": -1.0, "B": 2.0, "C": 0.0}


def test_ts_std_dev_uses_sample_ddof_one():
    x = frame([[0.10], [0.12], [0.14], [0.13], [0.11]], columns=["A"])
    got = operators.ts_std_dev(x, 5).iloc[-1]["A"]
    assert got == pytest.approx(0.015811, abs=5e-5)


def test_zscore_uses_population_ddof_zero():
    x = frame([[100.0, 0.0, 50.0, 60.0, 25.0]], columns=list("ABCDE"))
    got = operators.zscore(x).iloc[0].tolist()
    assert got == pytest.approx([1.57, -1.39, 0.09, 0.39, -0.65], abs=0.01)


def test_winsorize_uses_population_ddof_zero():
    x = frame([[2.0, 3.0, 4.0, 5.0, 100.0]], columns=list("ABCDE"))
    got = operators.winsorize(x, std=1).iloc[0].tolist()
    assert got == pytest.approx([2.0, 3.0, 4.0, 5.0, 61.4], abs=0.1)


def test_kth_element_ignore_is_space_separated_value_list():
    x = frame([[0.5], [np.nan], [0.0], [0.7], [0.0]], columns=["A"])
    got = operators.kth_element(x, 5, 1, ignore="NaN 0")["A"].tolist()
    assert got == pytest.approx([0.5, 0.5, 0.5, 0.7, 0.7], nan_ok=False)


def test_ts_decay_linear_dense_false_treats_nan_as_zero_whereas_dense_true_is_nan():
    x = frame([[2], [4], [np.nan], [8], [10]])
    res_dense_true = operators.ts_decay_linear(x, 3, dense=True)
    res_dense_false = operators.ts_decay_linear(x, 3, dense=False)
    res_default = operators.ts_decay_linear(x, 3)

    assert np.isnan(res_dense_true.iloc[4]["A"])
    assert np.isnan(res_default.iloc[4]["A"])
    assert res_dense_false.iloc[4]["A"] == pytest.approx(46.0 / 6.0)


