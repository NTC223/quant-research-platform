from __future__ import annotations

import datetime as dt
from typing import Any
import polars as pl
import pytest

from alpha_dsl.registry import OperatorRegistry, ValueType
from alpha_engine.polars_ops import POLARS_OPERATORS

UNARY_NUMERIC = [
    name for name, spec in OperatorRegistry()._operators.items()
    if len(spec.args) == 1 and spec.args[0].value_type == ValueType.NUMERIC_MATRIX
    and spec.returns == ValueType.NUMERIC_MATRIX
]
UNARY_NAN_CONSUMING_EXCLUSIONS = {"is_nan", "days_from_last_change"}
UNARY_NULL_PROPAGATING = [n for n in UNARY_NUMERIC if n not in UNARY_NAN_CONSUMING_EXCLUSIONS]
BINARY_NUMERIC = [
    name for name, spec in OperatorRegistry()._operators.items()
    if len(spec.args) == 2
    and spec.args[0].value_type == ValueType.NUMERIC_MATRIX
    and spec.args[1].value_type == ValueType.NUMERIC_MATRIX
    and spec.returns == ValueType.NUMERIC_MATRIX
]
BINARY_NAN_CONSUMING_EXCLUSIONS = {"max", "min"}
BINARY_NULL_PROPAGATING = [n for n in BINARY_NUMERIC if n not in BINARY_NAN_CONSUMING_EXCLUSIONS]

TS_NAN_CONSUMING_EXCLUSIONS = {
    "ts_backfill",
    "ts_count_nans",
}
TS_UNARY_WITH_LOOKBACK = [
    name for name, spec in OperatorRegistry()._operators.items()
    if len(spec.args) >= 2
    and spec.args[0].value_type == ValueType.NUMERIC_MATRIX
    and spec.args[1].value_type == ValueType.SCALAR
    and all(a.has_default for a in spec.args[2:])
    and spec.returns == ValueType.NUMERIC_MATRIX
    and name not in TS_NAN_CONSUMING_EXCLUSIONS
]


def _frame(values: list[list[float | None]]) -> pl.DataFrame:
    dates = [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(len(values))]
    columns = list("ABC")
    d_list, s_list, x_list = [], [], []
    for i, row in enumerate(values):
        for j, val in enumerate(row):
            d_list.append(dates[i])
            s_list.append(columns[j])
            x_list.append(val)
    return pl.DataFrame({"date": d_list, "security_id": s_list, "x": x_list, "in_universe": [True] * len(d_list)})


def _binary_frame(x_vals: list[list[float | None]], y_vals: list[list[float | None]]) -> pl.DataFrame:
    dates = [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(len(x_vals))]
    columns = list("ABC")
    d_list, s_list, x_list, y_list = [], [], [], []
    for i in range(len(x_vals)):
        for j in range(len(columns)):
            d_list.append(dates[i])
            s_list.append(columns[j])
            x_list.append(x_vals[i][j])
            y_list.append(y_vals[i][j])
    return pl.DataFrame({"date": d_list, "security_id": s_list, "x": x_list, "y": y_list, "in_universe": [True] * len(d_list)})


def _ts_frame(n: int = 5) -> pl.DataFrame:
    dates = [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(n)]
    d_list, s_list, x_list = [], [], []
    for i in range(n):
        for s, v in (("A", float(i + 1)), ("B", None), ("C", float(i + 10))):
            d_list.append(dates[i])
            s_list.append(s)
            x_list.append(v)
    return pl.DataFrame({"date": d_list, "security_id": s_list, "x": x_list, "in_universe": [True] * len(d_list)}).sort(["security_id", "date"])


def _last_val(df: pl.DataFrame, col: str, symbol: str) -> Any:
    sub = df.filter(pl.col("security_id") == symbol).sort("date")
    return sub[col][-1]


@pytest.mark.parametrize("name", UNARY_NULL_PROPAGATING)
def test_unary_operator_null_in_null_out(name: str):
    x = _frame([[1.0, None, 3.0], [2.0, None, 4.0], [3.0, None, 5.0]])
    out = x.with_columns(POLARS_OPERATORS[name](pl.col("x")).alias("r"))
    assert _last_val(out, "r", "B") is None, f"{name}: NaN input at B did not propagate to NaN output"
    assert _last_val(out, "r", "A") is not None or _last_val(out, "r", "C") is not None, f"{name}: unexpected all-NaN output — verify operator handles this fixture"


@pytest.mark.parametrize("name", UNARY_NUMERIC)
def test_unary_operator_null_does_not_leak_cross_symbol(name: str):
    x = _frame([[1.0, None, 3.0], [2.0, None, 4.0], [3.0, None, 5.0]])
    out = x.with_columns(POLARS_OPERATORS[name](pl.col("x")).alias("r"))
    assert _last_val(out, "r", "A") is not None, f"{name}: B's NaN leaked into A's output on the same date"


@pytest.mark.parametrize("name", BINARY_NULL_PROPAGATING)
def test_binary_operator_null_in_null_out(name: str):
    df = _binary_frame(
        [[1.0, None, 3.0], [2.0, None, 4.0], [3.0, None, 5.0]],
        [[1.0, 1.0, 1.0], [2.0, 2.0, 2.0], [3.0, 3.0, 3.0]],
    )
    out = df.with_columns(POLARS_OPERATORS[name](pl.col("x"), pl.col("y")).alias("r"))
    assert _last_val(out, "r", "B") is None, f"{name}: NaN input at B did not propagate to NaN output"


@pytest.mark.parametrize("name", ["power", "add", "subtract", "multiply"])
def test_arith_and_power_null_in_null_out(name: str):
    df = _binary_frame(
        [[1.0, None, 3.0], [2.0, None, 4.0], [3.0, None, 5.0]],
        [[1.0, 1.0, None], [2.0, 2.0, None], [3.0, 3.0, None]],
    )
    out = df.with_columns(POLARS_OPERATORS[name](pl.col("x"), pl.col("y"), False).alias("r"))
    assert _last_val(out, "r", "B") is None, f"{name}: NaN input at x (B) did not propagate to NaN output"
    assert _last_val(out, "r", "C") is None, f"{name}: NaN input at y (C) did not propagate to NaN output"
    assert _last_val(out, "r", "A") is not None, f"{name}: unexpected all-NaN output — verify operator handles valid inputs"


@pytest.mark.parametrize("name", TS_UNARY_WITH_LOOKBACK)
def test_ts_lookback_operator_null_in_null_out(name: str):
    x = _ts_frame()
    out = x.with_columns(POLARS_OPERATORS[name](pl.col("x"), 3).alias("r"))
    assert _last_val(out, "r", "B") is None, f"{name}: NaN input at B did not propagate to NaN output"
    assert _last_val(out, "r", "A") is not None or _last_val(out, "r", "C") is not None, f"{name}: unexpected all-NaN output — verify operator handles this fixture"


@pytest.mark.parametrize("name", TS_UNARY_WITH_LOOKBACK)
def test_ts_lookback_operator_null_does_not_leak_cross_symbol(name: str):
    x = _ts_frame()
    out = x.with_columns(POLARS_OPERATORS[name](pl.col("x"), 3).alias("r"))
    assert _last_val(out, "r", "A") is not None, f"{name}: B's NaN leaked into A's output on the same date"
