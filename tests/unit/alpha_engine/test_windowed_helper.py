from __future__ import annotations

import datetime as dt
import numpy as np
import polars as pl
import pytest

from alpha_engine.polars_ops.windowed import rolling_apply

D0 = dt.date(2026, 1, 5)


def _frame(values, symbols=None):
    n = len(values)
    symbols = symbols or ["A"] * n
    per_symbol = {}
    dates = []
    for s in symbols:
        per_symbol.setdefault(s, 0)
        dates.append(D0 + dt.timedelta(days=per_symbol[s]))
        per_symbol[s] += 1
    return pl.DataFrame({"date": dates, "security_id": symbols, "x": values})


def test_window_matrix_rows_end_at_their_own_row():
    captured = {}
    def fn(w):
        captured["w"] = w.copy()
        return w[:, -1]
    f = _frame([1.0, 2.0, 3.0, 4.0])
    f.with_columns(rolling_apply(pl.col("x"), 3, fn, min_samples=1).alias("r"))
    w = captured["w"]
    assert w.shape == (4, 3)
    assert np.isnan(w[0, 0]) and np.isnan(w[0, 1]) and w[0, 2] == 1.0
    assert list(w[3]) == [2.0, 3.0, 4.0]


def test_min_samples_d_nulls_short_and_holey_windows():
    f = _frame([1.0, None, 2.0, 3.0, 4.0])
    out = f.with_columns(
        rolling_apply(pl.col("x"), 3, lambda w: np.nansum(w, axis=1)).alias("r"))
    got = out["r"].to_list()
    assert got[:2] == [None, None]
    assert got[2] is None and got[3] is None
    assert got[4] == pytest.approx(9.0)


def test_min_samples_one_keeps_partial_windows():
    f = _frame([1.0, 2.0, 3.0])
    out = f.with_columns(
        rolling_apply(pl.col("x"), 3, lambda w: np.nansum(w, axis=1), min_samples=1).alias("r"))
    assert out["r"].to_list() == pytest.approx([1.0, 3.0, 6.0])


def test_series_shorter_than_window_does_not_raise():
    f = _frame([1.0, 2.0])
    out = f.with_columns(
        rolling_apply(pl.col("x"), 10, lambda w: np.nansum(w, axis=1)).alias("r"))
    assert out["r"].to_list() == [None, None]


def test_does_not_leak_across_symbols():
    f = _frame([1.0, 2.0, 3.0, 100.0, 200.0, 300.0], symbols=["A"] * 3 + ["B"] * 3)
    out = f.with_columns(
        rolling_apply(pl.col("x"), 2, lambda w: np.nansum(w, axis=1)).alias("r"))
    got = out["r"].to_list()
    assert got[3] is None
    assert got[4] == pytest.approx(300.0)
