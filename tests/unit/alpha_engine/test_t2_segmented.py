from __future__ import annotations

from typing import Any
import numpy as np
import polars as pl
import pytest

from alpha_engine.entity import ENTITY_KEY
from alpha_engine.errors import EvaluationError
from alpha_engine.polars_ops import POLARS_OPERATORS
from alpha_engine.polars_ops.windowed import (
    WINDOW_CHUNK_ELEMENTS,
    WINDOWED_OPERATORS,
    _ts_backfill_unbounded_expr,
    rolling_apply,
    rolling_apply2,
    segment_starts,
)
from tests.unit.alpha_engine.t2_oracle import (
    ORACLE_WINDOWED_OPERATORS,
    oracle_ts_backfill_unbounded_expr,
    oracle_ts_regression,
)


def _generate_segmented_dataset(seed: int = 42) -> pl.DataFrame:
    rng = np.random.default_rng(seed)
    n_groups = 300
    special_lens = [1, 2, 3, 4, 5, 6, 9]
    random_lens = rng.integers(1, 61, size=n_groups - len(special_lens)).tolist()
    lengths = special_lens + random_lens

    ids: list[str] = []
    vals: list[float | None] = []
    dates: list[int] = []

    for i, length in enumerate(lengths):
        sym = f"SYM_{i:04d}"
        raw = np.round(rng.normal(100.0, 15.0, size=length), 1)

        nan_mask = rng.random(size=length) < 0.05
        raw[nan_mask] = np.nan

        if length >= 5 and i % 10 == 0:
            raw[0] = np.inf
            raw[1] = -np.inf

        v_list: list[float | None] = raw.tolist()
        for j in range(length):
            if rng.random() < 0.02:
                v_list[j] = None

        ids.extend([sym] * length)
        vals.extend(v_list)
        dates.extend(range(length))

    rng_y = np.random.default_rng(seed + 1)
    vals_y: list[float | None] = []
    for i, length in enumerate(lengths):
        raw_y = np.round(rng_y.normal(50.0, 10.0, size=length), 1)
        nan_mask_y = rng_y.random(size=length) < 0.05
        raw_y[nan_mask_y] = np.nan
        vy_list: list[float | None] = raw_y.tolist()
        for j in range(length):
            if rng_y.random() < 0.02:
                vy_list[j] = None
        vals_y.extend(vy_list)

    return pl.DataFrame({
        ENTITY_KEY: ids,
        "date": dates,
        "x": vals,
        "y": vals_y,
    })


@pytest.fixture(scope="module")
def sample_frame() -> pl.DataFrame:
    return _generate_segmented_dataset(seed=20261029)


@pytest.mark.parametrize(
    "op_name,expr_fn",
    [
        ("ts_rank", lambda ops, col: ops["ts_rank"](col, 5, constant=0.0)),
        ("ts_rank", lambda ops, col: ops["ts_rank"](col, 10, constant=0.5)),
        ("ts_arg_max", lambda ops, col: ops["ts_arg_max"](col, 7)),
        ("ts_arg_min", lambda ops, col: ops["ts_arg_min"](col, 7)),
        ("ts_product", lambda ops, col: ops["ts_product"](col, 4)),
        ("kth_element", lambda ops, col: ops["kth_element"](col, 6, k=2)),
        ("kth_element", lambda ops, col: ops["kth_element"](col, 6, k=1, ignore="NaN 0")),
        ("last_diff_value", lambda ops, col: ops["last_diff_value"](col, 3)),
        ("ts_backfill", lambda ops, col: ops["ts_backfill"](col, lookback=5, k=1)),
    ],
)
def test_segmented_matches_oracle(sample_frame: pl.DataFrame, op_name: str, expr_fn: Any) -> None:
    oracle_expr = expr_fn(ORACLE_WINDOWED_OPERATORS, pl.col("x"))
    vector_expr = expr_fn(WINDOWED_OPERATORS, pl.col("x"))

    res_oracle = sample_frame.select(oracle_expr.alias("out"))["out"]
    res_vector = sample_frame.select(vector_expr.alias("out"))["out"]

    assert res_vector.equals(res_oracle, null_equal=True)


def test_ts_rank_runs_native_without_python_udf() -> None:
    assert "python_udf" not in str(WINDOWED_OPERATORS["ts_rank"](pl.col("x"), 60))


@pytest.mark.parametrize(
    "expr_fn",
    [
        lambda ops, col: ops["kth_element"](col, 60, k=2),
        lambda ops, col: ops["kth_element"](col, 60, k=1, ignore="NaN 0"),
        lambda ops, col: ops["last_diff_value"](col, 60),
        lambda ops, col: ops["ts_backfill"](col, lookback=60, k=1),
    ],
)
def test_pick_operators_run_native_without_python_udf(expr_fn: Any) -> None:
    assert "python_udf" not in str(expr_fn(WINDOWED_OPERATORS, pl.col("x")))


def test_chunk_size_invariance(sample_frame: pl.DataFrame, monkeypatch: pytest.MonkeyPatch) -> None:
    d = 7
    op = WINDOWED_OPERATORS["ts_arg_max"]

    res_default = sample_frame.select(op(pl.col("x"), d).alias("out"))["out"]

    import alpha_engine.polars_ops.windowed as win_mod
    monkeypatch.setattr(win_mod, "WINDOW_CHUNK_ELEMENTS", 7 * d)

    res_small_chunk = sample_frame.select(op(pl.col("x"), d).alias("out"))["out"]

    assert res_small_chunk.equals(res_default, null_equal=True)


def test_empty_and_all_null() -> None:
    op = WINDOWED_OPERATORS["ts_rank"]

    empty_df = pl.DataFrame({ENTITY_KEY: pl.Series([], dtype=pl.String), "x": pl.Series([], dtype=pl.Float64)})
    out_empty = empty_df.select(op(pl.col("x"), 5).alias("out"))["out"]
    assert len(out_empty) == 0
    assert out_empty.dtype == pl.Float64

    null_df = pl.DataFrame({
        ENTITY_KEY: ["A", "A", "B", "B", "C"],
        "x": [None, None, None, None, None],
    })
    out_null = null_df.select(op(pl.col("x"), 3).alias("out"))["out"]
    assert len(out_null) == 5
    assert out_null.null_count() == 5


def test_non_contiguous_raises() -> None:
    non_contig_ids = np.array([1, 1, 2, 2, 1])
    with pytest.raises(EvaluationError):
        segment_starts(non_contig_ids)


@pytest.fixture(scope="module")
def interleaved_frame(sample_frame: pl.DataFrame) -> pl.DataFrame:
    return sample_frame.sort(["date", ENTITY_KEY])


@pytest.mark.parametrize(
    "op_name,expr_fn",
    [
        ("ts_rank", lambda ops, col: ops["ts_rank"](col, 5, constant=0.0)),
        ("ts_rank", lambda ops, col: ops["ts_rank"](col, 10, constant=0.5)),
        ("ts_arg_max", lambda ops, col: ops["ts_arg_max"](col, 7)),
        ("ts_arg_min", lambda ops, col: ops["ts_arg_min"](col, 7)),
        ("ts_product", lambda ops, col: ops["ts_product"](col, 4)),
        ("kth_element", lambda ops, col: ops["kth_element"](col, 6, k=2)),
        ("kth_element", lambda ops, col: ops["kth_element"](col, 6, k=1, ignore="NaN 0")),
        ("last_diff_value", lambda ops, col: ops["last_diff_value"](col, 3)),
        ("ts_backfill", lambda ops, col: ops["ts_backfill"](col, lookback=5, k=1)),
    ],
)
def test_interleaved_frame_matches_oracle(
    interleaved_frame: pl.DataFrame, op_name: str, expr_fn: Any
) -> None:
    oracle_expr = expr_fn(ORACLE_WINDOWED_OPERATORS, pl.col("x"))
    vector_expr = expr_fn(WINDOWED_OPERATORS, pl.col("x"))

    res_oracle = interleaved_frame.select(oracle_expr.alias("out"))["out"]
    res_vector = interleaved_frame.select(vector_expr.alias("out"))["out"]

    assert res_vector.equals(res_oracle, null_equal=True)


def test_single_python_call_per_chunk(sample_frame: pl.DataFrame) -> None:
    calls = 0

    def counting_fn(windows: np.ndarray) -> np.ndarray:
        nonlocal calls
        calls += 1
        return np.zeros(len(windows), dtype=np.float64)

    expr = rolling_apply(pl.col("x"), 5, counting_fn)
    sample_frame.select(expr.alias("out"))

    assert calls == 1


@pytest.mark.parametrize("rettype", list(range(10)))
@pytest.mark.parametrize("lag", [0, 2])
@pytest.mark.parametrize("d", [5, 20])
def test_ts_regression_matches_oracle(
    sample_frame: pl.DataFrame, d: int, lag: int, rettype: int
) -> None:
    oracle_expr = oracle_ts_regression(pl.col("y"), pl.col("x"), d=d, lag=lag, rettype=rettype)
    vector_expr = POLARS_OPERATORS["ts_regression"](pl.col("y"), pl.col("x"), d=d, lag=lag, rettype=rettype)

    res_oracle = sample_frame.select(oracle_expr.alias("out"))["out"]
    res_vector = sample_frame.select(vector_expr.alias("out"))["out"]

    assert res_vector.equals(res_oracle, null_equal=True)


@pytest.mark.parametrize(
    "d,lag,rettype",
    [
        (5, 0, 0),
        (5, 0, 1),
        (5, 0, 2),
        (5, 2, 2),
        (20, 0, 6),
        (20, 2, 0),
    ],
)
def test_interleaved_ts_regression_matches_oracle(
    interleaved_frame: pl.DataFrame, d: int, lag: int, rettype: int
) -> None:
    oracle_expr = oracle_ts_regression(pl.col("y"), pl.col("x"), d=d, lag=lag, rettype=rettype)
    vector_expr = POLARS_OPERATORS["ts_regression"](pl.col("y"), pl.col("x"), d=d, lag=lag, rettype=rettype)

    res_oracle = interleaved_frame.select(oracle_expr.alias("out"))["out"]
    res_vector = interleaved_frame.select(vector_expr.alias("out"))["out"]

    assert res_vector.equals(res_oracle, null_equal=True)


def test_ts_regression_single_python_call(
    sample_frame: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0
    import alpha_engine.polars_ops.timeseries as ts_mod

    orig_kernel = ts_mod._ts_regression_kernel

    def counting_kernel(wy: np.ndarray, wx: np.ndarray, rettype: int) -> np.ndarray:
        nonlocal calls
        calls += 1
        return orig_kernel(wy, wx, rettype)

    monkeypatch.setattr(ts_mod, "_ts_regression_kernel", counting_kernel)
    expr = POLARS_OPERATORS["ts_regression"](pl.col("y"), pl.col("x"), 5, lag=0, rettype=0)
    sample_frame.select(expr.alias("out"))

    assert calls == 1


def test_ts_regression_chunk_size_invariance(
    sample_frame: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = 7
    op = POLARS_OPERATORS["ts_regression"]

    res_default = sample_frame.select(op(pl.col("y"), pl.col("x"), d, lag=0, rettype=0).alias("out"))["out"]

    import alpha_engine.polars_ops.windowed as win_mod
    monkeypatch.setattr(win_mod, "WINDOW_CHUNK_ELEMENTS", 7 * d)

    res_small_chunk = sample_frame.select(op(pl.col("y"), pl.col("x"), d, lag=0, rettype=0).alias("out"))["out"]

    assert res_small_chunk.equals(res_default, null_equal=True)


def test_ts_regression_empty_and_all_null() -> None:
    op = POLARS_OPERATORS["ts_regression"]

    empty_df = pl.DataFrame({
        ENTITY_KEY: pl.Series([], dtype=pl.String),
        "x": pl.Series([], dtype=pl.Float64),
        "y": pl.Series([], dtype=pl.Float64),
    })
    out_empty = empty_df.select(op(pl.col("y"), pl.col("x"), 5).alias("out"))["out"]
    assert len(out_empty) == 0
    assert out_empty.dtype == pl.Float64

    null_df = pl.DataFrame({
        ENTITY_KEY: ["A", "A", "B", "B", "C"],
        "x": [None, None, None, None, None],
        "y": [None, None, None, None, None],
    })
    out_null = null_df.select(op(pl.col("y"), pl.col("x"), 3).alias("out"))["out"]
    assert len(out_null) == 5
    assert out_null.null_count() == 5


@pytest.mark.parametrize("k", [2, 4])
def test_ts_backfill_unbounded_matches_oracle(sample_frame: pl.DataFrame, k: int) -> None:
    oracle_expr = oracle_ts_backfill_unbounded_expr(pl.col("x"), k)
    vector_expr = _ts_backfill_unbounded_expr(pl.col("x"), k)

    res_oracle = sample_frame.select(oracle_expr.alias("out"))["out"]
    res_vector = sample_frame.select(vector_expr.alias("out"))["out"]
    assert res_vector.equals(res_oracle, null_equal=True)

    oracle_op = ORACLE_WINDOWED_OPERATORS["ts_backfill"](pl.col("x"), lookback=5, k=k)
    vector_op = WINDOWED_OPERATORS["ts_backfill"](pl.col("x"), lookback=5, k=k)

    res_op_oracle = sample_frame.select(oracle_op.alias("out"))["out"]
    res_op_vector = sample_frame.select(vector_op.alias("out"))["out"]
    assert res_op_vector.equals(res_op_oracle, null_equal=True)


@pytest.mark.parametrize("k", [2, 4])
def test_interleaved_ts_backfill_unbounded_matches_oracle(
    interleaved_frame: pl.DataFrame, k: int
) -> None:
    oracle_expr = oracle_ts_backfill_unbounded_expr(pl.col("x"), k)
    vector_expr = _ts_backfill_unbounded_expr(pl.col("x"), k)

    res_oracle = interleaved_frame.select(oracle_expr.alias("out"))["out"]
    res_vector = interleaved_frame.select(vector_expr.alias("out"))["out"]
    assert res_vector.equals(res_oracle, null_equal=True)

    oracle_op = ORACLE_WINDOWED_OPERATORS["ts_backfill"](pl.col("x"), lookback=5, k=k)
    vector_op = WINDOWED_OPERATORS["ts_backfill"](pl.col("x"), lookback=5, k=k)

    res_op_oracle = interleaved_frame.select(oracle_op.alias("out"))["out"]
    res_op_vector = interleaved_frame.select(vector_op.alias("out"))["out"]
    assert res_op_vector.equals(res_op_oracle, null_equal=True)


def test_ts_backfill_unbounded_single_python_call(
    sample_frame: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0
    import alpha_engine.polars_ops.windowed as win_mod

    target = (
        "_ts_backfill_unbounded_segmented"
        if hasattr(win_mod, "_ts_backfill_unbounded_segmented")
        else "_ts_backfill_unbounded"
    )
    orig_fn = getattr(win_mod, target)

    def counting_fn(*args, **kwargs):
        nonlocal calls
        calls += 1
        return orig_fn(*args, **kwargs)

    monkeypatch.setattr(win_mod, target, counting_fn)
    expr = _ts_backfill_unbounded_expr(pl.col("x"), 2)
    sample_frame.select(expr.alias("out"))

    assert calls == 1


def test_ts_backfill_unbounded_empty_and_all_null() -> None:
    empty_df = pl.DataFrame({
        ENTITY_KEY: pl.Series([], dtype=pl.String),
        "x": pl.Series([], dtype=pl.Float64),
    })
    out_empty = empty_df.select(_ts_backfill_unbounded_expr(pl.col("x"), 2).alias("out"))["out"]
    assert len(out_empty) == 0
    assert out_empty.dtype == pl.Float64

    null_df = pl.DataFrame({
        ENTITY_KEY: ["A", "A", "B", "B", "C"],
        "x": [None, None, None, None, None],
    })
    out_null = null_df.select(_ts_backfill_unbounded_expr(pl.col("x"), 2).alias("out"))["out"]
    assert len(out_null) == 5
    assert out_null.null_count() == 5


