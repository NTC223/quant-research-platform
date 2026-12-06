import datetime as dt
import numpy as np
import polars as pl
import pytest

from alpha_engine.polars_operators import POLARS_OPERATORS

D0, D1 = dt.date(2026, 1, 5), dt.date(2026, 1, 6)


def _frame(**cols) -> pl.DataFrame:
    return pl.DataFrame(cols)


def test_polars_operators_contains_exactly_sixty_five_keys() -> None:
    expected_keys = {
        "abs",
        "add",
        "and",
        "bucket",
        "days_from_last_change",
        "densify",
        "divide",
        "equal",
        "greater_equal",
        "greater",
        "group_backfill",
        "group_mean",
        "group_neutralize",
        "group_rank",
        "group_scale",
        "group_zscore",
        "hump",
        "if_else",
        "inverse",
        "is_nan",
        "kth_element",
        "last_diff_value",
        "less_equal",
        "less",
        "log",
        "max",
        "min",
        "multiply",
        "normalize",
        "not",
        "not_equal",
        "or",
        "pasteurize",
        "power",
        "quantile",
        "rank",
        "reverse",
        "scale",
        "sign",
        "signed_power",
        "sqrt",
        "subtract",
        "trade_when",
        "ts_arg_max",
        "ts_arg_min",
        "ts_av_diff",
        "ts_backfill",
        "ts_corr",
        "ts_count_nans",
        "ts_covariance",
        "ts_decay_linear",
        "ts_delay",
        "ts_delta",
        "ts_mean",
        "ts_product",
        "ts_quantile",
        "ts_rank",
        "ts_regression",
        "ts_scale",
        "ts_std_dev",
        "ts_step",
        "ts_sum",
        "ts_zscore",
        "winsorize",
        "zscore",
    }
    assert set(POLARS_OPERATORS.keys()) == expected_keys
    assert len(POLARS_OPERATORS) == 65


def test_package_layout_exports_same_operators() -> None:
    from alpha_engine.polars_ops import POLARS_OPERATORS as from_package
    from alpha_engine.polars_operators import POLARS_OPERATORS as from_shim
    assert from_shim is from_package


def test_each_tier_module_is_importable() -> None:
    import importlib
    for module in ("elementwise", "cross_sectional", "group", "timeseries",
                   "windowed", "group_windowed", "sequential"):
        importlib.import_module(f"alpha_engine.polars_ops.{module}")


def test_rank_spans_zero_to_one_inclusive() -> None:
    f = _frame(date=[D0] * 5, symbol=list("ABCDE"), x=[4.0, 3.0, 6.0, 10.0, 2.0])
    out = f.with_columns(POLARS_OPERATORS["rank"](pl.col("x")).alias("r"))
    assert out["r"].to_list() == pytest.approx([0.5, 0.25, 0.75, 1.0, 0.0])


def test_rank_denominator_counts_only_non_null() -> None:
    f = _frame(date=[D0] * 4, symbol=list("ABCD"), x=[1.0, 2.0, 3.0, None])
    out = f.with_columns(POLARS_OPERATORS["rank"](pl.col("x")).alias("r"))
    assert out["r"].to_list()[:3] == pytest.approx([0.0, 0.5, 1.0])
    assert out["r"].to_list()[3] is None


def test_rank_is_per_date_not_global() -> None:
    f = _frame(date=[D0, D0, D1, D1], symbol=list("ABAB"), x=[1.0, 2.0, 10.0, 20.0])
    out = f.with_columns(POLARS_OPERATORS["rank"](pl.col("x")).alias("r"))
    assert out["r"].to_list() == pytest.approx([0.0, 1.0, 0.0, 1.0])


def test_scale_makes_abs_sum_one_per_date() -> None:
    f = _frame(date=[D0] * 3, symbol=list("ABC"), x=[2.0, -3.0, 5.0])
    out = f.with_columns(POLARS_OPERATORS["scale"](pl.col("x")).alias("s"))
    assert out["s"].to_list() == pytest.approx([0.2, -0.3, 0.5])


def test_group_neutralize_subtracts_group_mean_only() -> None:
    f = _frame(date=[D0] * 10, security_id=[f"S{i}" for i in range(10)],
               x=[3.0, 2.0, 6.0, 5.0, 8.0, 9.0, 1.0, 4.0, 8.0, 0.0],
               g=["A"] * 5 + ["B"] * 5)
    out = f.with_columns(POLARS_OPERATORS["group_neutralize"](pl.col("x"), pl.col("g")).alias("n"))
    assert out["n"].to_list()[:5] == pytest.approx([-1.8, -2.8, 1.2, 0.2, 3.2])
    assert out["n"].to_list()[5:] == pytest.approx([4.6, -3.4, -0.4, 3.6, -4.4])


def test_ts_decay_linear_matches_catalog_worked_example() -> None:
    f = _frame(date=[dt.date(2026, 1, d) for d in range(5, 10)],
               security_id=["A"] * 5, x=[2.0, 4.0, 6.0, 8.0, 10.0])
    out = f.with_columns(POLARS_OPERATORS["ts_decay_linear"](pl.col("x"), 3).alias("d"))
    assert out["d"].to_list()[-1] == pytest.approx(52 / 6, rel=1e-6)


def test_ts_decay_linear_dense_mode() -> None:
    f = _frame(
        date=[dt.date(2026, 1, d) for d in range(5, 10)],
        security_id=["A"] * 5,
        x=[2.0, None, 6.0, 8.0, 10.0],
    )
    out_sparse = f.with_columns(
        POLARS_OPERATORS["ts_decay_linear"](pl.col("x"), 3, dense=False).alias("d")
    )
    out_dense = f.with_columns(
        POLARS_OPERATORS["ts_decay_linear"](pl.col("x"), 3, dense=True).alias("d")
    )
    assert out_sparse["d"].to_list()[2] == pytest.approx(20 / 6, rel=1e-6)
    assert out_dense["d"].to_list()[2] is None


def test_pasteurize_nulls_out_of_universe() -> None:
    f = _frame(date=[D0] * 3, security_id=list("ABC"), x=[1.0, 2.0, 3.0],
               in_universe=[True, False, True])
    out = f.with_columns(POLARS_OPERATORS["pasteurize"](pl.col("x")).alias("p"))
    assert out["p"].to_list() == [1.0, None, 3.0]


def test_ts_mean_min_periods_equals_window() -> None:
    f = _frame(date=[dt.date(2026, 1, d) for d in range(5, 10)],
               security_id=["A"] * 5, x=[1.0, 2.0, 3.0, 4.0, 5.0])
    out = f.with_columns(POLARS_OPERATORS["ts_mean"](pl.col("x"), 3).alias("m"))
    assert out["m"].to_list()[:2] == [None, None]
    assert out["m"].to_list()[2:] == pytest.approx([2.0, 3.0, 4.0])


def test_elementwise_log_and_abs() -> None:
    f = _frame(
        date=[D0] * 4,
        security_id=list("ABCD"),
        x=[np.e, 1.0, -5.0, 0.0],
    )
    out = f.with_columns(
        POLARS_OPERATORS["log"](pl.col("x")).alias("l"),
        POLARS_OPERATORS["abs"](pl.col("x")).alias("a"),
    )
    assert out["l"].to_list()[:2] == pytest.approx([1.0, 0.0])
    assert out["l"].to_list()[2:] == [None, 0.0]
    assert out["a"].to_list() == pytest.approx([np.e, 1.0, 5.0, 0.0])


def test_ts_decay_linear_does_not_leak_across_symbols() -> None:
    df = pl.DataFrame({
        "date": [dt.date(2026, 1, d) for d in range(1, 6)] * 2,
        "security_id": ["A"] * 5 + ["B"] * 5,
        "x": [1.0, 2.0, 3.0, 4.0, 5.0, 100.0, 200.0, 300.0, 400.0, 500.0],
    })
    out_combined = df.with_columns(
        POLARS_OPERATORS["ts_decay_linear"](pl.col("x"), 3).alias("decay")
    )
    out_a = df.filter(pl.col("security_id") == "A").with_columns(
        POLARS_OPERATORS["ts_decay_linear"](pl.col("x"), 3).alias("decay")
    )
    out_b = df.filter(pl.col("security_id") == "B").with_columns(
        POLARS_OPERATORS["ts_decay_linear"](pl.col("x"), 3).alias("decay")
    )

    comb_a = out_combined.filter(pl.col("security_id") == "A")["decay"].to_list()
    alone_a = out_a["decay"].to_list()
    assert comb_a == pytest.approx(alone_a, nan_ok=True)

    comb_b = out_combined.filter(pl.col("security_id") == "B")["decay"].to_list()
    alone_b = out_b["decay"].to_list()
    assert comb_b == pytest.approx(alone_b, nan_ok=True)


