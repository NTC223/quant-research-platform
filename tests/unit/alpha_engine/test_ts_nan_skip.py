from __future__ import annotations

import datetime as dt

import polars as pl
import pytest

from alpha_engine.polars_ops import POLARS_OPERATORS

UNARY_LOOKBACK_D5 = [
    "ts_mean", "ts_sum", "ts_std_dev", "ts_zscore", "ts_scale",
    "ts_quantile", "ts_rank", "ts_product", "ts_arg_max", "ts_arg_min",
]
BINARY_LOOKBACK_D5 = ["ts_corr", "ts_covariance"]


def _unary_frame_one_nan_mid_window() -> pl.DataFrame:
    dates = [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(6)]
    values = [1.0, 2.0, None, 4.0, 5.0, 6.0]
    return pl.DataFrame({
        "date": dates,
        "security_id": ["A"] * 6,
        "x": values,
        "in_universe": [True] * 6,
    })


def _binary_frame_one_nan_mid_window() -> pl.DataFrame:
    dates = [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(6)]
    x_vals = [1.0, 2.0, None, 4.0, 5.0, 6.0]
    y_vals = [2.0, 4.0, 6.0, 8.0, 10.0, 12.0]
    return pl.DataFrame({
        "date": dates,
        "security_id": ["A"] * 6,
        "x": x_vals,
        "y": y_vals,
        "in_universe": [True] * 6,
    })


@pytest.mark.parametrize("name", UNARY_LOOKBACK_D5)
def test_ts_lookback_operator_skips_nan_within_window(name: str) -> None:
    df = _unary_frame_one_nan_mid_window()
    out = df.with_columns(POLARS_OPERATORS[name](pl.col("x"), 5).alias("r"))
    last = out.sort("date")["r"][-1]
    assert last is not None, (
        f"{name}: cửa sổ có 1 NaN (giữa) nhưng 4 ô hợp lệ vẫn trả None -- "
        f"BRAIN (V-12, 2026-09-28) bỏ qua NaN, tính trên ô hợp lệ"
    )


@pytest.mark.parametrize("name", BINARY_LOOKBACK_D5)
def test_ts_lookback_binary_operator_skips_nan_within_window(name: str) -> None:
    df = _binary_frame_one_nan_mid_window()
    out = df.with_columns(POLARS_OPERATORS[name](pl.col("x"), pl.col("y"), 5).alias("r"))
    last = out.sort("date")["r"][-1]
    assert last is not None, (
        f"{name}: cửa sổ có 1 NaN ở x (giữa) nhưng còn cặp hợp lệ vẫn trả None -- "
        f"BRAIN (V-12, 2026-09-28) bỏ qua NaN, tính trên ô hợp lệ"
    )


def test_ts_mean_skips_nan_exact_value() -> None:
    df = _unary_frame_one_nan_mid_window()
    out = df.with_columns(POLARS_OPERATORS["ts_mean"](pl.col("x"), 5).alias("r"))
    last = out.sort("date")["r"][-1]
    assert last == pytest.approx(4.25)


def test_ts_covariance_skips_nan_uses_only_valid_pairs() -> None:
    df = _binary_frame_one_nan_mid_window()
    out = df.with_columns(POLARS_OPERATORS["ts_covariance"](pl.col("x"), pl.col("y"), 5).alias("r"))
    last = out.sort("date")["r"][-1]
    xs = [2.0, 4.0, 5.0, 6.0]
    ys = [4.0, 8.0, 10.0, 12.0]
    n = 4
    mx, my = sum(xs) / n, sum(ys) / n
    exy = sum(a * b for a, b in zip(xs, ys)) / n
    expected = (exy - mx * my) * n / (n - 1)
    assert last == pytest.approx(expected)
