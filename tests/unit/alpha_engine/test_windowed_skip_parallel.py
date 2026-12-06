from __future__ import annotations

from typing import Callable
import numpy as np
import polars as pl
import pytest

from alpha_engine.entity import ENTITY_KEY
from alpha_engine.errors import EvaluationError
from alpha_engine.polars_ops import POLARS_OPERATORS
import alpha_engine.polars_ops.windowed as win_mod
from alpha_engine.polars_ops.windowed import (
    WINDOW_CHUNK_ELEMENTS,
    rolling_apply,
    rolling_apply2,
    rows_windows,
    segment_starts,
    segmented_windows,
    window_threads,
)
from alpha_engine.polars_ops.timeseries import _ts_regression_kernel


def _legacy_rolling_apply(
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
        n = len(series)
        if n == 0:
            return pl.Series(dtype=pl.Float64)
        values = series.struct.field("v").to_numpy(allow_copy=True)
        if values.dtype != np.float64:
            values = values.astype(np.float64, copy=False)
        ids = series.struct.field("k").to_numpy(allow_copy=True)
        try:
            group_start = segment_starts(ids)
            order = None
        except EvaluationError:
            order = np.argsort(ids, kind="stable")
            ids = ids[order]
            values = values[order]
            group_start = segment_starts(ids)

        chunk_rows = max(1, 50_000_000 // d)
        out = np.empty(n, dtype=np.float64)

        for lo in range(0, n, chunk_rows):
            hi = min(lo + chunk_rows, n)
            win = segmented_windows(values, group_start, d, lo, hi)
            res = np.asarray(fn(win), dtype=np.float64)
            valid = (~np.isnan(win)).sum(axis=1) >= need
            if require_full_length:
                pos = np.arange(lo, hi) - group_start[lo:hi]
                valid &= pos >= d - 1
            out[lo:hi] = np.where(valid, res, np.nan)

        if order is not None:
            res = out
            out = np.empty(n, dtype=np.float64)
            out[order] = res

        return pl.Series(out, nan_to_null=True)

    return pl.struct([expr.alias("v"), pl.col(ENTITY_KEY).alias("k")]).map_batches(
        _batch, return_dtype=pl.Float64
    )


def _legacy_rolling_apply2(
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
        n = len(series)
        if n == 0:
            return pl.Series(dtype=pl.Float64)
        y_vals = series.struct.field("y").to_numpy(allow_copy=True)
        if y_vals.dtype != np.float64:
            y_vals = y_vals.astype(np.float64, copy=False)
        x_vals = series.struct.field("x").to_numpy(allow_copy=True)
        if x_vals.dtype != np.float64:
            x_vals = x_vals.astype(np.float64, copy=False)
        ids = series.struct.field("k").to_numpy(allow_copy=True)
        try:
            group_start = segment_starts(ids)
            order = None
        except EvaluationError:
            order = np.argsort(ids, kind="stable")
            ids = ids[order]
            y_vals = y_vals[order]
            x_vals = x_vals[order]
            group_start = segment_starts(ids)

        chunk_rows = max(1, 50_000_000 // d)
        out = np.empty(n, dtype=np.float64)

        for lo in range(0, n, chunk_rows):
            hi = min(lo + chunk_rows, n)
            wy = segmented_windows(y_vals, group_start, d, lo, hi)
            wx = segmented_windows(x_vals, group_start, d, lo, hi)
            res = np.asarray(fn(wy, wx), dtype=np.float64)
            if need > 1:
                valid = ((~np.isnan(wy)) & (~np.isnan(wx))).sum(axis=1) >= need
                res = np.where(valid, res, np.nan)
            out[lo:hi] = res

        if order is not None:
            res = out
            out = np.empty(n, dtype=np.float64)
            out[order] = res

        return pl.Series(out, nan_to_null=True)

    return pl.struct([
        y.alias("y"),
        x.alias("x"),
        pl.col(ENTITY_KEY).alias("k"),
    ]).map_batches(_batch, return_dtype=pl.Float64)


def _legacy_ts_regression(y: pl.Expr, x: pl.Expr, d: int, rettype: int, lag: int = 0) -> pl.Expr:
    window = int(d)
    rettype = int(rettype)
    xl = x.shift(int(lag)).over(ENTITY_KEY) if lag else x
    return _legacy_rolling_apply2(
        y, xl, window, lambda wy, wx: _ts_regression_kernel(wy, wx, rettype), min_samples=1
    )


@pytest.fixture(scope="module")
def panel_dataset() -> pl.DataFrame:
    rng = np.random.default_rng(20261105)
    n_symbols = 40
    n_days = 300
    all_rows = n_symbols * n_days

    ids: list[str] = []
    dates: list[int] = []
    for i in range(n_symbols):
        sym = f"SYM_{i:02d}"
        ids.extend([sym] * n_days)
        dates.extend(range(n_days))

    x = rng.normal(100.0, 15.0, size=all_rows)
    nan_mask_x = rng.random(size=all_rows) < 0.30
    x[nan_mask_x] = np.nan

    y = rng.normal(50.0, 10.0, size=all_rows)
    nan_mask_y = rng.random(size=all_rows) < 0.30
    y[nan_mask_y] = np.nan

    for sym_idx in (5, 35):
        start = sym_idx * n_days
        end = start + n_days
        x[start:end] = np.nan
        y[start:end] = np.nan

    return pl.DataFrame({
        ENTITY_KEY: ids,
        "date": dates,
        "x": x,
        "y": y,
    })


@pytest.mark.parametrize("threads", [1, 4])
@pytest.mark.parametrize("op,d", [("ts_arg_max", 12), ("ts_arg_min", 12), ("ts_product", 5)])
def test_rolling_apply_equals_legacy(
    panel_dataset: pl.DataFrame, op: str, d: int, threads: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALPHA_ENGINE_WINDOW_THREADS", str(threads))
    monkeypatch.setattr(win_mod, "WINDOW_CHUNK_ELEMENTS", 30 * d)

    if op == "ts_product":
        legacy_expr = _legacy_rolling_apply(
            pl.col("x"), d, lambda w: np.nanprod(w, axis=1), min_samples=1, require_full_length=True
        )
    elif op == "ts_arg_max":
        legacy_expr = _legacy_rolling_apply(
            pl.col("x"),
            d,
            lambda w: (w.shape[1] - 1 - np.argmax(np.nan_to_num(w, nan=-np.inf), axis=1)).astype("float64"),
            min_samples=1,
            require_full_length=True,
        )
    elif op == "ts_arg_min":
        legacy_expr = _legacy_rolling_apply(
            pl.col("x"),
            d,
            lambda w: (w.shape[1] - 1 - np.argmin(np.nan_to_num(w, nan=np.inf), axis=1)).astype("float64"),
            min_samples=1,
            require_full_length=True,
        )
    else:
        raise ValueError(f"Unknown op: {op}")

    new_expr = POLARS_OPERATORS[op](pl.col("x"), d)

    res_legacy = panel_dataset.select(legacy_expr.alias("out"))["out"].to_numpy()
    res_new = panel_dataset.select(new_expr.alias("out"))["out"].to_numpy()

    assert np.array_equal(res_new, res_legacy, equal_nan=True)


@pytest.mark.parametrize("rettype", list(range(10)))
@pytest.mark.parametrize("threads", [1, 4])
def test_ts_regression_equals_legacy(
    panel_dataset: pl.DataFrame, rettype: int, threads: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALPHA_ENGINE_WINDOW_THREADS", str(threads))
    d = 10
    monkeypatch.setattr(win_mod, "WINDOW_CHUNK_ELEMENTS", 30 * d)

    legacy_expr = _legacy_ts_regression(pl.col("y"), pl.col("x"), d=d, rettype=rettype, lag=0)
    new_expr = POLARS_OPERATORS["ts_regression"](pl.col("y"), pl.col("x"), d=d, lag=0, rettype=rettype)

    res_legacy = panel_dataset.select(legacy_expr.alias("out"))["out"].to_numpy()
    res_new = panel_dataset.select(new_expr.alias("out"))["out"].to_numpy()

    assert np.array_equal(res_new, res_legacy, equal_nan=True)


def test_rows_windows_matches_segmented_windows() -> None:
    rng = np.random.default_rng(42)
    values = rng.normal(100.0, 15.0, size=100)
    group_start = np.repeat([0, 30, 70], [30, 40, 30])
    d = 7

    all_seg = segmented_windows(values, group_start, d, 0, 100)

    test_rows = np.array([0, 1, 5, 29, 30, 31, 50, 69, 70, 71, 99], dtype=np.int64)
    win_rows = rows_windows(values, group_start, d, test_rows)
    expected = all_seg[test_rows]

    assert np.array_equal(win_rows, expected, equal_nan=True)


def test_all_nan_frame_returns_all_null() -> None:
    df = pl.DataFrame({
        ENTITY_KEY: ["A"] * 10 + ["B"] * 10,
        "x": [np.nan] * 20,
        "y": [np.nan] * 20,
    })
    for op in ("ts_product", "ts_arg_max", "ts_arg_min"):
        res = df.select(POLARS_OPERATORS[op](pl.col("x"), 5).alias("out"))["out"]
        assert res.null_count() == 20

    res_reg = df.select(POLARS_OPERATORS["ts_regression"](pl.col("y"), pl.col("x"), 5, rettype=0).alias("out"))["out"]
    assert res_reg.null_count() == 20


def test_empty_frame() -> None:
    df = pl.DataFrame({
        ENTITY_KEY: pl.Series([], dtype=pl.String),
        "x": pl.Series([], dtype=pl.Float64),
        "y": pl.Series([], dtype=pl.Float64),
    })
    for op in ("ts_product", "ts_arg_max", "ts_arg_min"):
        res = df.select(POLARS_OPERATORS[op](pl.col("x"), 5).alias("out"))["out"]
        assert len(res) == 0
        assert res.dtype == pl.Float64

    res_reg = df.select(POLARS_OPERATORS["ts_regression"](pl.col("y"), pl.col("x"), 5, rettype=0).alias("out"))["out"]
    assert len(res_reg) == 0
    assert res_reg.dtype == pl.Float64


def test_non_contiguous_frame_equals_legacy(panel_dataset: pl.DataFrame) -> None:
    interleaved = panel_dataset.sort(["date", ENTITY_KEY])
    d = 8

    legacy_arg_max = _legacy_rolling_apply(
        pl.col("x"),
        d,
        lambda w: (w.shape[1] - 1 - np.argmax(np.nan_to_num(w, nan=-np.inf), axis=1)).astype("float64"),
        min_samples=1,
        require_full_length=True,
    )
    new_arg_max = POLARS_OPERATORS["ts_arg_max"](pl.col("x"), d)

    res_leg = interleaved.select(legacy_arg_max.alias("out"))["out"].to_numpy()
    res_new = interleaved.select(new_arg_max.alias("out"))["out"].to_numpy()
    assert np.array_equal(res_new, res_leg, equal_nan=True)

    legacy_reg = _legacy_ts_regression(pl.col("y"), pl.col("x"), d=d, rettype=2, lag=0)
    new_reg = POLARS_OPERATORS["ts_regression"](pl.col("y"), pl.col("x"), d=d, lag=0, rettype=2)

    res_reg_leg = interleaved.select(legacy_reg.alias("out"))["out"].to_numpy()
    res_reg_new = interleaved.select(new_reg.alias("out"))["out"].to_numpy()
    assert np.array_equal(res_reg_new, res_reg_leg, equal_nan=True)


def test_require_full_length_warmup_preserved() -> None:
    df = pl.DataFrame({
        ENTITY_KEY: ["A"] * 10,
        "x": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0],
    })
    d = 4
    expr = rolling_apply(pl.col("x"), d, lambda w: np.sum(w, axis=1), min_samples=1, require_full_length=True)
    res = df.select(expr.alias("out"))["out"].to_list()
    assert res[:3] == [None, None, None]
    assert res[3] == 100.0


def test_skipped_rows_are_not_passed_to_fn() -> None:
    df = pl.DataFrame({
        ENTITY_KEY: ["A"] * 20 + ["B"] * 20,
        "x": [1.0] * 20 + [np.nan] * 20,
    })
    d = 5
    called_rows = 0

    def fn_counting(w: np.ndarray) -> np.ndarray:
        nonlocal called_rows
        called_rows += len(w)
        return np.ones(len(w), dtype=np.float64)

    expr = rolling_apply(pl.col("x"), d, fn_counting, min_samples=1)
    df.select(expr.alias("out"))

    assert called_rows == 20
    assert called_rows < 40


def test_fn_exception_propagates_from_worker_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALPHA_ENGINE_WINDOW_THREADS", "4")
    monkeypatch.setattr(win_mod, "WINDOW_CHUNK_ELEMENTS", 10)

    df = pl.DataFrame({
        ENTITY_KEY: ["A"] * 100,
        "x": [1.0] * 100,
    })

    def failing_fn(w: np.ndarray) -> np.ndarray:
        raise ValueError("Lỗi cố ý từ worker thread")

    expr = rolling_apply(pl.col("x"), 2, failing_fn, min_samples=1)
    with pytest.raises(ValueError, match="Lỗi cố ý từ worker thread"):
        df.select(expr.alias("out"))
