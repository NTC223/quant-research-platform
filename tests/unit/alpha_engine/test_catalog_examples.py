from __future__ import annotations

import datetime as dt
import polars as pl
import pytest

from alpha_engine.polars_ops import POLARS_OPERATORS

D0 = dt.date(2026, 1, 5)


def _row(**cols) -> pl.DataFrame:
    n = len(next(iter(cols.values())))
    return pl.DataFrame({"date": [D0] * n, "security_id": [f"S{i}" for i in range(n)], **cols})


def test_logical_and_returns_null_not_kleene():
    f = _row(a=[1.0, 0.0, None], b=[0.0, None, 1.0])
    out = f.with_columns(POLARS_OPERATORS["and"](pl.col("a"), pl.col("b")).alias("r"))
    assert out["r"].to_list() == [False, None, None]


def test_logical_or_returns_null_not_kleene():
    f = _row(a=[1.0, 0.0, None], b=[0.0, None, 1.0])
    out = f.with_columns(POLARS_OPERATORS["or"](pl.col("a"), pl.col("b")).alias("r"))
    assert out["r"].to_list() == [True, None, None]


def test_max_skips_single_null_operand():
    f = _row(a=[1.0, 5.0, None], b=[3.0, None, 2.0])
    out = f.with_columns(POLARS_OPERATORS["max"](pl.col("a"), pl.col("b")).alias("r"))
    assert out["r"].to_list() == [3.0, 5.0, 2.0]


def test_divide_by_zero_is_zero():
    from wq_e2e import cs_frame, run_expr
    assert run_expr("divide(a, b)", cs_frame(a=[1.0, -1.0, 0.0], b=[0.0, 0.0, 0.0])) == [0.0, 0.0, 0.0]


def test_inverse_of_zero_is_zero():
    f = _row(a=[2.0, 0.0])
    out = f.with_columns(POLARS_OPERATORS["inverse"](pl.col("a")).alias("r"))
    assert out["r"].to_list() == [0.5, 0.0]


def test_log_of_zero_is_zero():
    f = _row(a=[1.0, 0.0, -1.0])
    out = f.with_columns(POLARS_OPERATORS["log"](pl.col("a")).alias("r"))
    assert out["r"].to_list() == [0.0, 0.0, None]


def test_sqrt_of_negative_is_null():
    f = _row(a=[4.0, -4.0, 0.0])
    out = f.with_columns(POLARS_OPERATORS["sqrt"](pl.col("a")).alias("r"))
    assert out["r"].to_list() == [2.0, None, 0.0]


def test_bucket_boundary_belongs_to_lower_bucket():
    f = _row(a=[0.9, 0.85, 0.0, -0.5, 1.5])
    out = f.with_columns(POLARS_OPERATORS["bucket"](pl.col("a"), "0.0,1.0,0.1", None, False, False, False, False).alias("r"))
    got = out["r"].to_list()
    assert got[0] == 8.0
    assert got[1] == 8.0
    assert got[2] == -1.0
    assert got[3] == -1.0
    assert got[4] == 10.0


def test_add_filter_true_treats_null_as_zero_unless_all_null():
    f = _row(a=[1.0, None], b=[None, None])
    plain = f.with_columns(POLARS_OPERATORS["add"](pl.col("a"), pl.col("b"), False).alias("r"))
    filtered = f.with_columns(POLARS_OPERATORS["add"](pl.col("a"), pl.col("b"), True).alias("r"))
    assert plain["r"].to_list() == [None, None]
    assert filtered["r"].to_list() == [1.0, None]


@pytest.mark.parametrize("name", ["less", "less_equal", "greater",
                                  "greater_equal", "equal", "not_equal"])
def test_comparisons_propagate_null(name):
    f = _row(a=[1.0, None, 2.0], b=[2.0, 2.0, None])
    out = f.with_columns(POLARS_OPERATORS[name](pl.col("a"), pl.col("b")).alias("r"))
    assert out["r"].to_list()[1] is None
    assert out["r"].to_list()[2] is None


def test_is_nan_matches_null_representation():
    f = _row(a=[1.0, None, 2.0])
    out = f.with_columns(POLARS_OPERATORS["is_nan"](pl.col("a")).alias("r"))
    assert out["r"].to_list() == [False, True, False]


def test_signed_power_zero_to_negative_power_is_null_not_nan():
    from wq_e2e import cs_frame, run_expr
    out = run_expr("signed_power(a, -1)", cs_frame(a=[0.0, 2.0, -2.0]))
    assert out[0] is None
    assert out[1] == pytest.approx(0.5)
    assert out[2] == pytest.approx(-0.5)


def test_zscore_matches_catalog_example():
    f = _row(x=[100.0, 0.0, 50.0, 60.0, 25.0])
    out = f.with_columns(POLARS_OPERATORS["zscore"](pl.col("x")).alias("r"))
    assert out["r"].to_list() == pytest.approx([1.57, -1.39, 0.09, 0.39, -0.65], abs=0.01)


def test_winsorize_matches_catalog_example():
    f = _row(x=[2.0, 3.0, 4.0, 5.0, 100.0])
    out = f.with_columns(POLARS_OPERATORS["winsorize"](pl.col("x"), 1.0).alias("r"))
    assert out["r"].to_list() == pytest.approx([2.0, 3.0, 4.0, 5.0, 61.4], abs=0.1)


def test_normalize_keeps_sample_std_ddof_one():
    f = _row(x=[1.0, 2.0, 3.0, 4.0, 5.0])
    centred = f.with_columns(POLARS_OPERATORS["normalize"](pl.col("x")).alias("r"))
    assert centred["r"].to_list() == pytest.approx([-2.0, -1.0, 0.0, 1.0, 2.0])
    scaled = f.with_columns(POLARS_OPERATORS["normalize"](pl.col("x"), True).alias("r"))
    assert scaled["r"].to_list() == pytest.approx(
        [-1.2649, -0.6325, 0.0, 0.6325, 1.2649], abs=1e-3)


def test_normalize_limit_clips_both_tails():
    f = _row(x=[1.0, 2.0, 3.0, 4.0, 5.0])
    out = f.with_columns(POLARS_OPERATORS["normalize"](pl.col("x"), False, 1.5).alias("r"))
    assert out["r"].to_list() == pytest.approx([-1.5, -1.0, 0.0, 1.0, 1.5])


def test_densify_compresses_to_consecutive_group_ids():
    f = _row(x=[10.0, 10.0, 50.0, None, 99.0])
    out = f.with_columns(POLARS_OPERATORS["densify"](pl.col("x")).alias("r"))
    assert out["r"].to_list() == [0.0, 0.0, 1.0, None, 2.0]


def test_quantile_gaussian_matches_catalog_example():
    from scipy import stats
    f = _row(x=[0.2, 0.5, -0.1, 0.8, 0.3])
    out = f.with_columns(POLARS_OPERATORS["quantile"](pl.col("x")).alias("r"))
    expected = [float(stats.norm.ppf(v)) for v in (0.35, 0.65, 0.2, 0.8, 0.5)]
    assert out["r"].to_list() == pytest.approx(expected, abs=1e-9)


def test_quantile_uniform_driver_subtracts_shifted_mean():
    f = _row(x=[0.2, 0.5, -0.1, 0.8, 0.3])
    out = f.with_columns(POLARS_OPERATORS["quantile"](pl.col("x"), "uniform").alias("r"))
    assert out["r"].to_list() == pytest.approx([-0.15, 0.15, -0.30, 0.30, 0.0], abs=1e-9)


def test_quantile_single_member_day_is_null():
    f = _row(x=[0.4])
    out = f.with_columns(POLARS_OPERATORS["quantile"](pl.col("x")).alias("r"))
    assert out["r"].to_list() == [None]


def _grouped(**cols) -> pl.DataFrame:
    n = len(next(iter(cols.values())))
    return pl.DataFrame({"date": [D0] * n, "security_id": [f"S{i}" for i in range(n)], **cols})


def test_group_rank_denominator_is_group_size_not_universe():
    f = _grouped(x=[10.0, 20.0, 30.0, 40.0, 50.0, 1.0, 2.0],
                 g=["Tech"] * 5 + ["Other"] * 2)
    out = f.with_columns(POLARS_OPERATORS["group_rank"](pl.col("x"), pl.col("g")).alias("r"))
    assert out["r"].to_list()[:5] == pytest.approx([0.0, 0.25, 0.5, 0.75, 1.0])
    assert out["r"].to_list()[5:] == pytest.approx([0.0, 1.0])


def test_group_rank_single_member_group_is_midpoint_not_division_by_zero():
    f = _grouped(x=[7.0, 1.0, 2.0], g=["Solo", "Pair", "Pair"])
    out = f.with_columns(POLARS_OPERATORS["group_rank"](pl.col("x"), pl.col("g")).alias("r"))
    assert out["r"].to_list() == pytest.approx([0.5, 0.0, 1.0])


def test_group_zscore_uses_population_ddof_zero():
    f = _grouped(x=[10.0, 20.0, 30.0], g=["A"] * 3)
    out = f.with_columns(POLARS_OPERATORS["group_zscore"](pl.col("x"), pl.col("g")).alias("r"))
    assert out["r"].to_list() == pytest.approx([-1.2247, 0.0, 1.2247], abs=1e-3)


def test_group_scale_maps_group_to_zero_one():
    f = _grouped(x=[10.0, 20.0, 30.0, 5.0], g=["A", "A", "A", "B"])
    out = f.with_columns(POLARS_OPERATORS["group_scale"](pl.col("x"), pl.col("g")).alias("r"))
    assert out["r"].to_list()[:3] == pytest.approx([0.0, 0.5, 1.0])
    assert out["r"].to_list()[3] is None


def test_group_mean_is_weighted_harmonic_mean():
    f = _grouped(x=[10.0, 15.0, 20.0], g=["A"] * 3)
    out = f.with_columns(
        POLARS_OPERATORS["group_mean"](pl.col("x"), 1.0, pl.col("g")).alias("r"))
    assert out["r"].to_list() == pytest.approx([13.846, 13.846, 13.846], abs=1e-3)


def test_group_mean_group_containing_zero_is_null_for_every_member():
    f = _grouped(x=[10.0, 0.0, 20.0], g=["A"] * 3)
    out = f.with_columns(
        POLARS_OPERATORS["group_mean"](pl.col("x"), 1.0, pl.col("g")).alias("r"))
    assert out["r"].to_list() == [None, None, None]


def test_group_mean_null_x_member_still_receives_group_value():
    f = _grouped(x=[10.0, 15.0, None], g=["A"] * 3)
    out = f.with_columns(
        POLARS_OPERATORS["group_mean"](pl.col("x"), 1.0, pl.col("g")).alias("r"))
    assert out["r"].to_list() == pytest.approx([12.0, 12.0, None], abs=1e-9)

    from alpha_engine.nan_handling import nan_handling_scope
    with nan_handling_scope("on"):
        out_on = f.with_columns(
            POLARS_OPERATORS["group_mean"](pl.col("x"), 1.0, pl.col("g")).alias("r"))
        assert out_on["r"].to_list() == pytest.approx([12.0, 12.0, 12.0], abs=1e-9)


def _series(values, d0=D0):
    return pl.DataFrame({
        "date": [d0 + dt.timedelta(days=i) for i in range(len(values))],
        "security_id": ["A"] * len(values),
        "x": values,
    })


def test_ts_std_dev_keeps_sample_ddof_one():
    f = _series([0.01, 0.02, -0.01, 0.00, 0.03])
    out = f.with_columns(POLARS_OPERATORS["ts_std_dev"](pl.col("x"), 5).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(0.015811, abs=5e-5)
    assert out["r"].to_list()[:4] == [None] * 4


def test_ts_zscore_keeps_sample_ddof_one():
    f = _series([10.0, 12.0, 11.0, 13.0, 15.0])
    out = f.with_columns(POLARS_OPERATORS["ts_zscore"](pl.col("x"), 5).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(1.46, abs=0.01)


def test_ts_corr_matches_catalog_example():
    f = pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(7)],
        "security_id": ["A"] * 7,
        "x": [10.0, 8.0, 3.0, 6.0, 5.0, 3.0, 2.0],
        "y": [240.0, 220.0, 210.0, 180.0, 150.0, 190.0, 100.0],
    })
    out = f.with_columns(
        POLARS_OPERATORS["ts_corr"](pl.col("x"), pl.col("y"), 7).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(0.6891, abs=1e-3)


def test_ts_covariance_is_sample_covariance():
    f = pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(5)],
        "security_id": ["A"] * 5,
        "y": [2.0, 4.0, 6.0, 8.0, 10.0],
        "x": [1.0, 3.0, 5.0, 7.0, 9.0],
    })
    out = f.with_columns(
        POLARS_OPERATORS["ts_covariance"](pl.col("y"), pl.col("x"), 5).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(10.0, abs=1e-9)


def test_ts_av_diff_uses_min_samples_one_not_d():
    f = _series([6.0, 2.0, 8.0, 5.0, 9.0])
    out = f.with_columns(POLARS_OPERATORS["ts_av_diff"](pl.col("x"), 6).alias("r"))
    assert out["r"].to_list()[0] == pytest.approx(0.0)
    assert out["r"].to_list()[-1] == pytest.approx(3.0)
    assert None not in out["r"].to_list()


def test_ts_count_nans_counts_within_window():
    f = _series([1.0, None, None, 4.0, 5.0])
    out = f.with_columns(POLARS_OPERATORS["ts_count_nans"](pl.col("x"), 3).alias("r"))
    assert out["r"].to_list() == pytest.approx([0.0, 1.0, 2.0, 2.0, 1.0])


def test_ts_count_nans_matches_catalog_examples():
    f1 = _series([100.0, None, 200.0, None, 300.0])
    out1 = f1.with_columns(POLARS_OPERATORS["ts_count_nans"](pl.col("x"), 5).alias("r"))
    assert out1["r"].to_list()[-1] == 2.0

    f2 = _series([None, 50.0, 60.0, None, None, 80.0, 90.0, 100.0, None, 110.0])
    out2 = f2.with_columns(POLARS_OPERATORS["ts_count_nans"](pl.col("x"), 10).alias("r"))
    assert out2["r"].to_list()[-1] == 4.0


def test_ts_scale_matches_catalog_example():
    f = _series([4.0, 9.0, 5.0, 8.0, 2.0, 6.0])
    out = f.with_columns(POLARS_OPERATORS["ts_scale"](pl.col("x"), 6, 1.0).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(1.5714, abs=1e-2)


def test_ts_scale_flat_window_is_null_not_division_by_zero():
    f = _series([7.0, 7.0, 7.0])
    out = f.with_columns(POLARS_OPERATORS["ts_scale"](pl.col("x"), 3).alias("r"))
    assert out["r"].to_list()[-1] is None


def test_rolling_operators_do_not_leak_across_symbols():
    df = pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(4)] * 2,
        "security_id": ["A"] * 4 + ["B"] * 4,
        "x": [1.0, 2.0, 3.0, 4.0, 100.0, 200.0, 300.0, 400.0],
    })
    for name in ("ts_std_dev", "ts_zscore", "ts_scale", "ts_av_diff", "ts_count_nans"):
        combined = df.with_columns(POLARS_OPERATORS[name](pl.col("x"), 2).alias("r"))
        alone = df.filter(pl.col("security_id") == "B").with_columns(
            POLARS_OPERATORS[name](pl.col("x"), 2).alias("r"))
        assert combined.filter(pl.col("security_id") == "B")["r"].to_list() == pytest.approx(
            alone["r"].to_list(), nan_ok=True), f"{name} lẹm chéo symbol"


def test_ts_regression_all_ten_rettypes_on_exact_line():
    x = [1.0, 2.0, 3.0, 4.0, 5.0]
    f = pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(5)],
        "security_id": ["A"] * 5,
        "x": x,
        "y": [2 * v + 1 for v in x],
    })
    def run(rettype):
        return f.with_columns(POLARS_OPERATORS["ts_regression"](
            pl.col("y"), pl.col("x"), 5, 0, rettype).alias("r"))["r"].to_list()[-1]

    assert run(0) == pytest.approx(0.0, abs=1e-9)
    assert run(1) == pytest.approx(1.0, abs=1e-9)
    assert run(2) == pytest.approx(2.0, abs=1e-9)
    assert run(3) == pytest.approx(11.0, abs=1e-9)
    assert run(4) == pytest.approx(0.0, abs=1e-9)
    assert run(5) == pytest.approx(40.0, abs=1e-9)
    assert run(6) == pytest.approx(1.0, abs=1e-9)
    assert run(7) == pytest.approx(0.0, abs=1e-9)
    assert run(8) == pytest.approx(0.0, abs=1e-9)
    assert run(9) == pytest.approx(0.0, abs=1e-9)


def test_ts_regression_short_window_nulls_df_dependent_rettypes():
    f = pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(3)],
        "security_id": ["A"] * 3, "x": [1.0, 2.0, 3.0], "y": [2.0, 4.0, 6.0],
    })
    for rettype in (7, 8, 9):
        out = f.with_columns(POLARS_OPERATORS["ts_regression"](
            pl.col("y"), pl.col("x"), 2, 0, rettype).alias("r"))
        assert out["r"].to_list() == [None, None, None]


def test_ts_regression_uses_only_valid_pairs_when_either_side_has_null():
    f = pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(4)],
        "security_id": ["A"] * 4, "x": [1.0, None, 3.0, 4.0], "y": [2.0, 4.0, 6.0, 8.0],
    })
    out = f.with_columns(POLARS_OPERATORS["ts_regression"](
        pl.col("y"), pl.col("x"), 3, 0, 5).alias("r"))
    assert out["r"].to_list() == [None, None, 8.0, 2.0]


def test_ts_regression_flat_x_is_null():
    f = pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(3)],
        "security_id": ["A"] * 3, "x": [5.0, 5.0, 5.0], "y": [1.0, 2.0, 3.0],
    })
    out = f.with_columns(POLARS_OPERATORS["ts_regression"](
        pl.col("y"), pl.col("x"), 3, 0, 2).alias("r"))
    assert out["r"].to_list()[-1] is None


def test_trade_when_holds_flat_until_next_entry():
    f = pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(6)],
        "security_id": ["A"] * 6,
        "entry": [True, False, False, False, True, False],
        "x": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
        "exit": [False, False, True, False, False, False],
    })
    out = f.with_columns(POLARS_OPERATORS["trade_when"](
        pl.col("entry"), pl.col("x"), pl.col("exit")).alias("r"))
    assert out["r"].to_list() == [10.0, 10.0, None, None, 50.0, 50.0]


def test_trade_when_null_x_on_entry_day_is_not_papered_over():
    f = pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(4)],
        "security_id": ["A"] * 4,
        "entry": [True, False, True, False],
        "x": [10.0, 20.0, None, 40.0],
        "exit": [False] * 4,
    })
    out = f.with_columns(POLARS_OPERATORS["trade_when"](
        pl.col("entry"), pl.col("x"), pl.col("exit")).alias("r"))
    assert out["r"].to_list() == [10.0, 10.0, None, None]


def test_trade_when_exit_wins_when_both_fire_same_day():
    f = pl.DataFrame({
        "date": [D0, D0 + dt.timedelta(days=1)], "security_id": ["A"] * 2,
        "entry": [True, True], "x": [10.0, 20.0], "exit": [False, True],
    })
    out = f.with_columns(POLARS_OPERATORS["trade_when"](
        pl.col("entry"), pl.col("x"), pl.col("exit")).alias("r"))
    assert out["r"].to_list() == [10.0, None]


def test_trade_when_does_not_leak_across_symbols():
    f = pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(3)] * 2,
        "security_id": ["A"] * 3 + ["B"] * 3,
        "entry": [True, False, False, False, False, False],
        "x": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
        "exit": [False] * 6,
    })
    out = f.with_columns(POLARS_OPERATORS["trade_when"](
        pl.col("entry"), pl.col("x"), pl.col("exit")).alias("r"))
    assert out["r"].to_list()[3:] == [None, None, None]


def test_days_from_last_change_counts_consecutive_equal_values():
    f = _series([5.0, 5.0, 5.0, 7.0, 7.0])
    out = f.with_columns(POLARS_OPERATORS["days_from_last_change"](pl.col("x")).alias("r"))
    assert out["r"].to_list() == pytest.approx([0.0, 1.0, 2.0, 0.0, 1.0])


def test_days_from_last_change_treats_null_as_a_comparable_value():
    f = _series([1.0, None, None, 1.0])
    out = f.with_columns(POLARS_OPERATORS["days_from_last_change"](pl.col("x")).alias("r"))
    assert out["r"].to_list() == [0.0, 0.0, 1.0, 0.0]


def test_ts_rank_spans_zero_to_one_inclusive():
    f = _series([10.0, 20.0, 30.0, 40.0, 50.0])
    out = f.with_columns(POLARS_OPERATORS["ts_rank"](pl.col("x"), 5).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(1.0)
    g = _series([50.0, 40.0, 30.0, 20.0, 10.0])
    out2 = g.with_columns(POLARS_OPERATORS["ts_rank"](pl.col("x"), 5).alias("r"))
    assert out2["r"].to_list()[-1] == pytest.approx(0.0)


def test_ts_rank_averages_ties():
    f = _series([1.0, 2.0, 2.0])
    out = f.with_columns(POLARS_OPERATORS["ts_rank"](pl.col("x"), 3).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(0.75)


def test_ts_rank_skips_null_within_full_window():
    f = _series([1.0, None, 3.0])
    out = f.with_columns(POLARS_OPERATORS["ts_rank"](pl.col("x"), 3).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(1.0)


def test_ts_product_multiplies_window():
    f = _series([1.01, 0.99, 1.02, 1.00, 1.03])
    out = f.with_columns(POLARS_OPERATORS["ts_product"](pl.col("x"), 5).alias("r"))
    assert out["r"].to_list()[:4] == [None] * 4
    assert out["r"].to_list()[-1] == pytest.approx(1.05049494, abs=1e-6)


def test_ts_arg_max_counts_days_back_from_today():
    f = _series([4.0, 9.0, 5.0, 8.0, 2.0, 6.0])
    out = f.with_columns(POLARS_OPERATORS["ts_arg_max"](pl.col("x"), 6).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(4.0)


def test_ts_arg_min_counts_days_back_from_today():
    f = _series([4.0, 9.0, 5.0, 8.0, 2.0, 6.0])
    out = f.with_columns(POLARS_OPERATORS["ts_arg_min"](pl.col("x"), 6).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(1.0)


def test_kth_element_ignore_drops_listed_values():
    f = _series([0.5, None, None, 0.7, 0.0])
    out = f.with_columns(
        POLARS_OPERATORS["kth_element"](pl.col("x"), 5, 1, "NaN 0").alias("r"))
    assert out["r"].to_list() == pytest.approx([0.5, 0.5, 0.5, 0.7, 0.7])


def test_kth_element_returns_null_when_fewer_than_k_kept():
    f = _series([None, None, 1.0])
    out = f.with_columns(
        POLARS_OPERATORS["kth_element"](pl.col("x"), 3, 2, "NaN").alias("r"))
    assert out["r"].to_list()[-1] is None


def test_last_diff_value_finds_most_recent_different_value():
    f = _series([5.0, 5.0, 5.0, 7.0])
    out = f.with_columns(POLARS_OPERATORS["last_diff_value"](pl.col("x"), 4).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(5.0)


def test_last_diff_value_null_today_is_null():
    f = _series([5.0, 7.0, None])
    out = f.with_columns(POLARS_OPERATORS["last_diff_value"](pl.col("x"), 3).alias("r"))
    assert out["r"].to_list()[-1] is None


def test_ts_backfill_fills_only_missing_cells():
    f = _series([100.0, None, 120.0, None, None])
    out = f.with_columns(POLARS_OPERATORS["ts_backfill"](pl.col("x"), 3).alias("r"))
    assert out["r"].to_list() == pytest.approx([100.0, 100.0, 120.0, 120.0, 120.0])
    assert out["r"].to_list()[-1] == pytest.approx(120.0)


def test_ts_backfill_k_selects_kth_most_recent_non_null():
    f = _series([100.0, None, 120.0, None, None])
    out = f.with_columns(POLARS_OPERATORS["ts_backfill"](pl.col("x"), 3, 2).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(100.0)


def test_ts_quantile_gaussian_reduces_to_window_zscore():
    f = _series([2.0, 3.0, 5.0, 6.0, 4.0, 10.0, 8.0])
    out = f.with_columns(POLARS_OPERATORS["ts_quantile"](pl.col("x"), 7).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(0.911, abs=1e-2)


def test_ts_quantile_uniform_driver_returns_bare_rank():
    f = _series([2.0, 3.0, 5.0, 6.0, 4.0, 10.0, 8.0])
    out = f.with_columns(
        POLARS_OPERATORS["ts_quantile"](pl.col("x"), 7, "uniform").alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(0.82, abs=1e-2)


def test_ts_quantile_short_window_is_null():
    f = _series([1.0, 2.0, 3.0])
    out = f.with_columns(POLARS_OPERATORS["ts_quantile"](pl.col("x"), 7).alias("r"))
    assert out["r"].to_list() == [None, None, None]


def test_ts_quantile_degenerate_window_is_zero_not_null():
    f = _series([1.0, 1.0, 1.0, 1.0, 1.0])
    out = f.with_columns(POLARS_OPERATORS["ts_quantile"](pl.col("x"), 5).alias("r"))
    assert out["r"].to_list()[-1] == pytest.approx(0.0)


def test_group_backfill_matches_catalog_example():
    dates = [D0 + dt.timedelta(days=i) for i in range(4)]
    f = pl.DataFrame({
        "date": dates * 3,
        "security_id": ["i1"] * 4 + ["i2"] * 4 + ["i3"] * 4,
        "x": [5.0, 5.0, 2.0, 4.0,   9.0, 2.0, None, 7.0,   None, 2.0, -4.0, None],
        "g": ["T"] * 12,
    })
    out = f.with_columns(POLARS_OPERATORS["group_backfill"](
        pl.col("x"), pl.col("g"), 4).alias("r"))
    today = out.filter(pl.col("date") == dates[-1]).sort("security_id")
    assert today["r"].to_list()[0] == pytest.approx(4.0)
    assert today["r"].to_list()[1] == pytest.approx(7.0)
    assert today["r"].to_list()[2] == pytest.approx(3.5555555555555554, abs=1e-9)


def test_group_backfill_leaves_non_null_cells_untouched():
    f = pl.DataFrame({
        "date": [D0] * 3, "security_id": ["A", "B", "C"],
        "x": [1.0, 2.0, 3.0], "g": ["T"] * 3,
    })
    out = f.with_columns(POLARS_OPERATORS["group_backfill"](
        pl.col("x"), pl.col("g"), 1).alias("r"))
    assert out["r"].to_list() == pytest.approx([1.0, 2.0, 3.0])


def test_group_backfill_empty_pool_stays_null():
    f = pl.DataFrame({
        "date": [D0] * 2, "security_id": ["A", "B"], "x": [None, None], "g": ["T"] * 2,
    })
    out = f.with_columns(POLARS_OPERATORS["group_backfill"](
        pl.col("x"), pl.col("g"), 3).alias("r"))
    assert out["r"].to_list() == [None, None]


def test_group_backfill_does_not_look_ahead():
    dates = [D0 + dt.timedelta(days=i) for i in range(2)]
    f = pl.DataFrame({
        "date": [dates[0]] * 2 + [dates[1]] * 2,
        "security_id": ["A", "B"] * 2,
        "x": [None, None, 100.0, 200.0],
        "g": ["T"] * 4,
    })
    out = f.with_columns(POLARS_OPERATORS["group_backfill"](
        pl.col("x"), pl.col("g"), 2).alias("r"))
    assert out["r"].to_list()[:2] == [None, None]


def test_hump_holds_when_change_below_limit():
    f = pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(3)],
        "security_id": ["A"] * 3,
        "x": [100.0, 100.0001, 100.0002],
    })
    out = f.with_columns(POLARS_OPERATORS["hump"](pl.col("x"), 0.01).alias("r"))
    assert out["r"].to_list() == pytest.approx([100.0, 100.0, 100.0])


def test_hump_clamps_to_limit_when_change_exceeds_it():
    f = pl.DataFrame({
        "date": [D0, D0 + dt.timedelta(days=1)],
        "security_id": ["A"] * 2,
        "x": [2.0, 5.0],
    })
    out = f.with_columns(POLARS_OPERATORS["hump"](pl.col("x"), 0.3).alias("r"))
    assert out["r"].to_list() == pytest.approx([2.0, 3.5])


def test_hump_limit_is_cross_sectional_not_per_symbol():
    f = pl.DataFrame({
        "date": [D0, D0, D0 + dt.timedelta(days=1), D0 + dt.timedelta(days=1)],
        "security_id": ["A", "B", "A", "B"],
        "x": [2.0, 100.0, 5.0, 100.0],
    })
    out = f.with_columns(POLARS_OPERATORS["hump"](pl.col("x"), 0.01).alias("r"))
    assert out["r"].to_list()[2] == pytest.approx(3.05)


def test_hump_null_input_is_null_and_does_not_advance_state():
    f = pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(3)],
        "security_id": ["A"] * 3,
        "x": [2.0, None, 2.0],
    })
    out = f.with_columns(POLARS_OPERATORS["hump"](pl.col("x"), 0.3).alias("r"))
    got = out["r"].to_list()
    assert got[0] == pytest.approx(2.0)
    assert got[1] is None
    assert got[2] == pytest.approx(2.0)


