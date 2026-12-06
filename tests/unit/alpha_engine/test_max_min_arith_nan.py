from __future__ import annotations

import datetime as dt

import polars as pl
import pytest

from alpha_engine.polars_ops import POLARS_OPERATORS


def _frame(x_vals: list[float | None], y_vals: list[float | None]) -> pl.DataFrame:
    dates = [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(len(x_vals))]
    return pl.DataFrame({
        "date": dates, "security_id": ["A"] * len(x_vals), "x": x_vals, "y": y_vals,
        "in_universe": [True] * len(x_vals),
    })


def test_max_skips_nan_operand_returns_other_value() -> None:
    df = _frame([3.0], [None])
    out = df.with_columns(POLARS_OPERATORS["max"](pl.col("x"), pl.col("y")).alias("r"))
    assert out["r"][-1] == pytest.approx(3.0)


def test_min_skips_nan_operand_returns_other_value() -> None:
    df = _frame([3.0], [None])
    out = df.with_columns(POLARS_OPERATORS["min"](pl.col("x"), pl.col("y")).alias("r"))
    assert out["r"][-1] == pytest.approx(3.0)


@pytest.mark.parametrize("name", ["max", "min"])
def test_max_min_all_operands_nan_is_still_nan(name: str) -> None:
    df = _frame([None], [None])
    out = df.with_columns(POLARS_OPERATORS[name](pl.col("x"), pl.col("y")).alias("r"))
    assert out["r"][-1] is None


@pytest.mark.parametrize("name", ["add", "multiply"])
def test_arith_filter_true_all_inputs_nan_is_nan(name: str) -> None:
    df = _frame([None], [None])
    out = df.with_columns(
        POLARS_OPERATORS[name](pl.col("x"), pl.col("y"), True).alias("r"))
    assert out["r"][-1] is None


@pytest.mark.parametrize("name,neutral", [("add", 0.0), ("multiply", 1.0)])
def test_arith_filter_true_one_input_nan_uses_neutral(name: str, neutral: float) -> None:
    df = _frame([3.0], [None])
    out = df.with_columns(
        POLARS_OPERATORS[name](pl.col("x"), pl.col("y"), True).alias("r"))
    expected = 3.0 + neutral if name == "add" else 3.0 * neutral
    assert out["r"][-1] == pytest.approx(expected)
