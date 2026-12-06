from __future__ import annotations

import datetime as dt
import math
import polars as pl
import pytest

from scripts.dev.check_rolling_oracle import (
    FUNDAMENTAL_A_COLUMNS,
    PRICE_SCAN_COLUMNS,
    ROLLING_COLUMNS,
    asof_join_statement,
    compare_fundamental_fields,
    compute_asof_fundamental,
    compute_fundamental_a,
    compute_rolling,
    verify_benchmark,
)


def _trading_days_feb_mar_2026() -> list[dt.date]:
    days = []
    cur = dt.date(2026, 2, 20)
    end = dt.date(2026, 3, 20)
    while cur <= end:
        if cur.weekday() < 5:
            days.append(cur)
        cur += dt.timedelta(days=1)
    return days


def _bench_log_returns() -> pl.DataFrame:
    data = [
        (dt.date(2026, 2, 23), None),
        (dt.date(2026, 2, 24), 0.015625),
        (dt.date(2026, 2, 25), -0.03125),
        (dt.date(2026, 2, 26), 0.046875),
        (dt.date(2026, 2, 27), 0.0),
        (dt.date(2026, 3, 2), 0.03125),
        (dt.date(2026, 3, 3), -0.015625),
        (dt.date(2026, 3, 4), 0.0625),
        (dt.date(2026, 3, 5), -0.046875),
        (dt.date(2026, 3, 6), 0.015625),
        (dt.date(2026, 3, 9), 0.0),
        (dt.date(2026, 3, 10), -0.03125),
        (dt.date(2026, 3, 11), 0.046875),
        (dt.date(2026, 3, 12), 0.015625),
        (dt.date(2026, 3, 13), -0.015625),
        (dt.date(2026, 3, 16), 0.03125),
        (dt.date(2026, 3, 17), -0.0625),
        (dt.date(2026, 3, 18), 0.0078125),
        (dt.date(2026, 3, 19), 0.0234375),
        (dt.date(2026, 3, 20), -0.0078125),
    ]
    return pl.DataFrame(
        data,
        schema={"date": pl.Date, "log_return": pl.Float64},
        orient="row",
    )


def test_compute_rolling_matches_the_hand_values():
    trading_days = _trading_days_feb_mar_2026()
    bench = _bench_log_returns()

    s1_dates = [d for d in trading_days if dt.date(2026, 3, 2) <= d <= dt.date(2026, 3, 20)]
    bench_map = dict(bench.iter_rows())

    s1_rows = []
    for d in s1_dates:
        m = bench_map.get(d)
        r = None if d == dt.date(2026, 3, 2) or m is None else 2.0 * m
        s1_rows.append({
            "date": d,
            "security_id": 1,
            "log_return": r,
            "raw_high": 10.0,
            "raw_low": 10.0,
            "raw_volume": 100.0,
            "prev_close_asof": 10.0,
            "price_basis_factor": 1.0,
            "split_basis_factor": 1.0,
        })
    df_s1 = pl.DataFrame(s1_rows)

    s4_rows = []
    for d in s1_dates:
        if d <= dt.date(2026, 3, 10):
            high = 21.0
            low = 19.0
            prev_close = None if d == dt.date(2026, 3, 2) else 20.0
            factor = 1.0
            log_ret = None if d == dt.date(2026, 3, 2) else 0.0
        else:
            high = 10.5
            low = 9.5
            prev_close = 10.0
            factor = 2.0
            log_ret = 0.0

        s4_rows.append({
            "date": d,
            "security_id": 2,
            "log_return": log_ret,
            "raw_high": high,
            "raw_low": low,
            "raw_volume": 100.0,
            "prev_close_asof": prev_close,
            "price_basis_factor": factor,
            "split_basis_factor": factor,
        })
    df_s4 = pl.DataFrame(s4_rows)

    df_price = pl.concat([df_s1, df_s4])
    result = compute_rolling(df_price, bench, trading_days)

    assert result.columns == ["date", "security_id"] + ROLLING_COLUMNS

    row_s1_0320 = result.filter(
        (pl.col("security_id") == 1) & (pl.col("date") == dt.date(2026, 3, 20))
    ).to_dicts()[0]

    assert row_s1_0320["beta_last_30_days_spy"] == pytest.approx(2.0, rel=1e-9)
    assert row_s1_0320["correlation_last_30_days_spy"] == pytest.approx(1.0, rel=1e-9)
    assert row_s1_0320["unsystematic_risk_last_30_days"] == pytest.approx(0.0, abs=1e-9)
    assert row_s1_0320["beta_last_60_days_spy"] is None

    row_s4_0320 = result.filter(
        (pl.col("security_id") == 2) & (pl.col("date") == dt.date(2026, 3, 20))
    ).to_dicts()[0]
    assert row_s4_0320["atr14"] == pytest.approx(1.0, rel=1e-9)
    assert row_s4_0320["atr_ratio"] is None

    row_s4_0311 = result.filter(
        (pl.col("security_id") == 2) & (pl.col("date") == dt.date(2026, 3, 11))
    ).to_dicts()[0]
    assert row_s4_0311["adjustment_factor_daily"] == pytest.approx(0.5, rel=1e-9)

    row_s4_0312 = result.filter(
        (pl.col("security_id") == 2) & (pl.col("date") == dt.date(2026, 3, 12))
    ).to_dicts()[0]
    assert row_s4_0312["adjustment_factor_daily"] == pytest.approx(1.0, rel=1e-9)


def test_volatility_n_min_null_and_zero():
    trading_days = _trading_days_feb_mar_2026()
    bench = _bench_log_returns()

    s6_dates = [
        dt.date(2026, 3, 16),
        dt.date(2026, 3, 17),
        dt.date(2026, 3, 18),
        dt.date(2026, 3, 19),
    ]
    s6_rows = [
        {
            "date": d,
            "security_id": 6,
            "log_return": 0.015625,
            "raw_high": 10.0,
            "raw_low": 10.0,
            "raw_volume": 100.0,
            "prev_close_asof": 10.0,
            "price_basis_factor": 1.0,
            "split_basis_factor": 1.0,
        }
        for d in s6_dates
    ]
    s7_rows = [
        {
            "date": d,
            "security_id": 7,
            "log_return": 0.015625,
            "raw_high": 10.0,
            "raw_low": 10.0,
            "raw_volume": 100.0,
            "prev_close_asof": 10.0,
            "price_basis_factor": 1.0,
            "split_basis_factor": 1.0,
        }
        for d in s6_dates + [dt.date(2026, 3, 20)]
    ]

    df_price = pl.concat([pl.DataFrame(s6_rows), pl.DataFrame(s7_rows)])
    res = compute_rolling(df_price, bench, trading_days)

    res_s6_0319 = res.filter(
        (pl.col("security_id") == 6) & (pl.col("date") == dt.date(2026, 3, 19))
    ).to_dicts()[0]
    assert res_s6_0319["historical_volatility_10"] is None

    res_s7_0320 = res.filter(
        (pl.col("security_id") == 7) & (pl.col("date") == dt.date(2026, 3, 20))
    ).to_dicts()[0]
    assert res_s7_0320["historical_volatility_10"] == pytest.approx(0.0, abs=1e-12)


def test_fundamental_a_hand_values():
    stmt = pl.DataFrame({
        "operating_expenses": [50.0, 60.0, None],
        "ebit": [40.0, 45.0, 0.0],
        "non_current_liabilities": [120.0, 130.0, None],
        "net_income": [100.0, 100.0, -10.0],
        "net_income_from_discontinued_operations": [30.0, None, 5.0],
        "cash_and_equivalents": [200.0, 250.0, 300.0],
        "revenue": [1000.0, 1000.0, 500.0],
        "shares_basic_adj": [100.0, 100.0, 0.0],
        "split_adj_factor": [1.0, 2.0, 1.0],
    })

    res = compute_fundamental_a(stmt)
    assert res.columns == FUNDAMENTAL_A_COLUMNS

    dicts = res.to_dicts()
    assert dicts[0]["operating_expense"] == 50.0
    assert dicts[0]["ebit"] == 40.0
    assert dicts[0]["non_current_liabilities"] == 120.0
    assert dicts[0]["income_before_extraordinary"] == 70.0
    assert dicts[0]["cash"] == 200.0
    assert dicts[0]["sales_per_share"] == pytest.approx(10.0, rel=1e-9)

    assert dicts[1]["income_before_extraordinary"] == 100.0
    assert dicts[1]["sales_per_share"] == pytest.approx(5.0, rel=1e-9)

    assert dicts[2]["income_before_extraordinary"] == -15.0
    assert dicts[2]["sales_per_share"] is None


def test_adv30_and_volume_sum_252():
    trading_days = []
    cur = dt.date(2025, 10, 1)
    end = dt.date(2026, 11, 2)
    while cur <= end:
        if cur.weekday() < 5:
            trading_days.append(cur)
        cur += dt.timedelta(days=1)

    sec_days = trading_days[-252:]
    s5_rows = [
        {
            "date": d,
            "security_id": 5,
            "log_return": 0.0,
            "raw_high": 10.0,
            "raw_low": 10.0,
            "raw_volume": 1.0,
            "prev_close_asof": 10.0,
            "price_basis_factor": 1.0,
            "split_basis_factor": 1.0,
        }
        for d in sec_days
    ]

    bench = pl.DataFrame([], schema={"date": pl.Date, "log_return": pl.Float64})
    res = compute_rolling(pl.DataFrame(s5_rows), bench, trading_days)

    last_row = res.filter(pl.col("date") == dt.date(2026, 11, 2)).to_dicts()[0]
    assert last_row["volume_sum_252"] == pytest.approx(252.0, rel=1e-9)
    assert last_row["adv30"] == pytest.approx(1.0, rel=1e-9)


def test_parkinson_volatility_exact_formula():
    trading_days = _trading_days_feb_mar_2026()
    bench = _bench_log_returns()
    dates = [
        dt.date(2026, 3, 16),
        dt.date(2026, 3, 17),
        dt.date(2026, 3, 18),
        dt.date(2026, 3, 19),
        dt.date(2026, 3, 20),
    ]
    rows = [
        {
            "date": d,
            "security_id": 8,
            "log_return": 0.0,
            "raw_high": 20.0,
            "raw_low": 10.0,
            "raw_volume": 100.0,
            "prev_close_asof": 15.0,
            "price_basis_factor": 1.0,
            "split_basis_factor": 1.0,
        }
        for d in dates
    ]
    res = compute_rolling(pl.DataFrame(rows), bench, trading_days)
    row_0320 = res.filter(pl.col("date") == dt.date(2026, 3, 20)).to_dicts()[0]

    expected = math.sqrt(math.log(2.0) / 4.0) * math.sqrt(252.0)
    assert row_0320["parkinson_volatility_10"] == pytest.approx(expected, rel=1e-9)


def test_empty_dataframe_returns_correct_schema():
    trading_days = _trading_days_feb_mar_2026()
    bench = _bench_log_returns()
    empty_price = pl.DataFrame(
        [],
        schema={
            "date": pl.Date,
            "security_id": pl.Int64,
            "log_return": pl.Float64,
            "raw_high": pl.Float64,
            "raw_low": pl.Float64,
            "raw_volume": pl.Float64,
            "prev_close_asof": pl.Float64,
            "price_basis_factor": pl.Float64,
            "split_basis_factor": pl.Float64,
        },
    )
    res = compute_rolling(empty_price, bench, trading_days)
    assert len(res) == 0
    assert res.columns == ["date", "security_id"] + ROLLING_COLUMNS


def test_regression_drops_return_across_suspension():
    trading_days = _trading_days_feb_mar_2026()
    bench = _bench_log_returns()
    bench_map = dict(bench.iter_rows())

    s2_dates = [
        d for d in trading_days
        if dt.date(2026, 2, 23) <= d <= dt.date(2026, 3, 20)
        and d not in {dt.date(2026, 3, 11), dt.date(2026, 3, 12), dt.date(2026, 3, 13)}
    ]

    s2_rows = []
    for d in s2_dates:
        m = bench_map.get(d)
        if d == dt.date(2026, 2, 23):
            r = None
        elif d == dt.date(2026, 3, 16):
            r = 0.5
        else:
            r = None if m is None else 2.0 * m

        s2_rows.append({
            "date": d,
            "security_id": 9,
            "log_return": r,
            "raw_high": 10.0,
            "raw_low": 10.0,
            "raw_volume": 100.0,
            "prev_close_asof": 10.0,
            "price_basis_factor": 1.0,
            "split_basis_factor": 1.0,
        })

    res = compute_rolling(pl.DataFrame(s2_rows), bench, trading_days)
    row_0320 = res.filter(pl.col("date") == dt.date(2026, 3, 20)).to_dicts()[0]
    assert row_0320["beta_last_30_days_spy"] == pytest.approx(2.0, rel=1e-9)


def test_price_scan_columns_spec_6_1():
    expected_columns = (
        "date",
        "security_id",
        "log_return",
        "raw_high",
        "raw_low",
        "raw_volume",
        "prev_close_asof",
        "price_basis_factor",
        "split_basis_factor",
    )
    assert PRICE_SCAN_COLUMNS == expected_columns
    assert len(PRICE_SCAN_COLUMNS) == 9


def test_verify_benchmark_tolerance_and_matching():
    d1 = dt.date(2026, 3, 2)
    d2 = dt.date(2026, 3, 3)
    d3 = dt.date(2026, 3, 4)

    std_bench_df = pl.DataFrame({
        "trade_date": [d1, d2, d3],
        "vendor_adjusted_close": [100.0, 105.0, 110.25],
    })
    bench_df = pl.DataFrame({
        "date": [d1, d2, d3],
        "log_return": [None, math.log(1.05), math.log(1.05)],
    })

    bench_ok, max_diff, matched_pairs = verify_benchmark(bench_df, std_bench_df)
    assert bench_ok is True
    assert matched_pairs == 2
    assert max_diff <= 1e-6

    bad_bench_df = pl.DataFrame({
        "date": [d1, d2, d3],
        "log_return": [None, math.log(1.06), math.log(1.05)],
    })
    bad_ok, bad_diff, bad_pairs = verify_benchmark(bad_bench_df, std_bench_df)
    assert bad_ok is False
    assert bad_pairs == 2
    assert bad_diff > 1e-3


def test_verify_benchmark_accepts_vendor_rounding_error_but_not_more():
    d1, d2 = dt.date(2026, 3, 2), dt.date(2026, 3, 3)
    std_bench_df = pl.DataFrame({"trade_date": [d1, d2], "vendor_adjusted_close": [181.920, 181.383]})
    ratio = 181.383 / 181.920
    within = pl.DataFrame({"date": [d1, d2], "log_return": [None, math.log(ratio + 4e-6)]})
    beyond = pl.DataFrame({"date": [d1, d2], "log_return": [None, math.log(ratio + 1.2e-5)]})
    assert verify_benchmark(within, std_bench_df)[0] is True
    assert verify_benchmark(beyond, std_bench_df)[0] is False


def test_verify_benchmark_zero_matched_pairs_fails():
    empty_std = pl.DataFrame({"trade_date": [], "vendor_adjusted_close": []}, schema={"trade_date": pl.Date, "vendor_adjusted_close": pl.Float64})
    empty_bench = pl.DataFrame({"date": [], "log_return": []}, schema={"date": pl.Date, "log_return": pl.Float64})

    ok, diff, count = verify_benchmark(empty_bench, empty_std)
    assert ok is False
    assert count == 0

    std_df = pl.DataFrame({
        "trade_date": [dt.date(2026, 1, 5), dt.date(2026, 1, 6)],
        "vendor_adjusted_close": [100.0, 101.0],
    })
    bench_df = pl.DataFrame({
        "date": [dt.date(2026, 2, 5), dt.date(2026, 2, 6)],
        "log_return": [0.01, 0.01],
    })
    ok2, diff2, count2 = verify_benchmark(bench_df, std_df)
    assert ok2 is False
    assert count2 == 0


def test_verify_benchmark_uses_latest_known_from_version():
    d1 = dt.date(2026, 3, 2)
    d2 = dt.date(2026, 3, 3)

    std_bench_df = pl.DataFrame({
        "trade_date": [d1, d2, d2],
        "vendor_adjusted_close": [100.0, 101.0, 102.0],
        "known_from": [dt.date(2026, 3, 2), dt.date(2026, 3, 3), dt.date(2026, 3, 4)],
    })
    bench_df = pl.DataFrame({
        "date": [d1, d2],
        "log_return": [None, math.log(1.02)],
    })

    bench_ok, max_diff, matched_pairs = verify_benchmark(bench_df, std_bench_df)
    assert bench_ok is True
    assert matched_pairs == 1
    assert max_diff <= 1e-6


def test_verify_benchmark_fails_if_old_version_used():
    d1 = dt.date(2026, 3, 2)
    d2 = dt.date(2026, 3, 3)

    bench_df = pl.DataFrame({
        "date": [d1, d2],
        "log_return": [None, math.log(1.02)],
    })

    std_bench_old = pl.DataFrame({
        "trade_date": [d1, d2],
        "vendor_adjusted_close": [100.0, 101.0],
        "known_from": [dt.date(2026, 3, 2), dt.date(2026, 3, 3)],
    })

    bench_ok, max_diff, matched_pairs = verify_benchmark(bench_df, std_bench_old)
    assert bench_ok is False
    assert matched_pairs == 1
    assert max_diff > 1e-3
    assert max_diff == pytest.approx(abs(1.01 - 1.02), abs=1e-5)

    bench_df_old_return = pl.DataFrame({
        "date": [d1, d2],
        "log_return": [None, math.log(1.01)],
    })
    std_bench_both = pl.DataFrame({
        "trade_date": [d1, d2, d2],
        "vendor_adjusted_close": [100.0, 101.0, 102.0],
        "known_from": [dt.date(2026, 3, 2), dt.date(2026, 3, 3), dt.date(2026, 3, 4)],
    })
    bench_ok2, max_diff2, matched_pairs2 = verify_benchmark(bench_df_old_return, std_bench_both)
    assert bench_ok2 is False
    assert matched_pairs2 == 1
    assert max_diff2 > 1e-3


def test_asof_join_statement_filings_and_prior_date():
    stmt = pl.DataFrame({
        "reporting_security_id": ["S1", "S1"],
        "period": ["ARQ", "ARQ"],
        "period_end_date": [dt.date(2025, 3, 31), dt.date(2025, 6, 30)],
        "known_from": [dt.date(2025, 5, 1), dt.date(2025, 8, 1)],
        "operating_expenses": [100.0, 120.0],
    })

    target = pl.DataFrame({
        "date": [
            dt.date(2025, 4, 15),
            dt.date(2025, 5, 1),
            dt.date(2025, 6, 15),
            dt.date(2025, 8, 1),
            dt.date(2025, 9, 1),
        ],
        "security_id": ["S1", "S1", "S1", "S1", "S1"],
    })

    res = asof_join_statement(target, stmt, ["operating_expenses"])
    assert len(res) == 5
    rows = dict(zip(res["date"].to_list(), res["operating_expenses"].to_list()))

    assert rows[dt.date(2025, 4, 15)] is None
    assert rows[dt.date(2025, 5, 1)] == 100.0
    assert rows[dt.date(2025, 6, 15)] == 100.0
    assert rows[dt.date(2025, 8, 1)] == 120.0
    assert rows[dt.date(2025, 9, 1)] == 120.0


def test_asof_join_statement_tie_break_max_period_end_date():
    stmt = pl.DataFrame({
        "reporting_security_id": ["S1", "S1"],
        "period": ["ARQ", "ARQ"],
        "period_end_date": [dt.date(2025, 3, 31), dt.date(2025, 6, 30)],
        "known_from": [dt.date(2025, 5, 1), dt.date(2025, 5, 1)],
        "operating_expenses": [100.0, 150.0],
    })

    target = pl.DataFrame({
        "date": [dt.date(2025, 5, 2)],
        "security_id": ["S1"],
    })

    res = asof_join_statement(target, stmt, ["operating_expenses"])
    assert len(res) == 1
    assert res["operating_expenses"][0] == 150.0


def test_compute_asof_fundamental_pipeline():
    mart = pl.DataFrame({
        "date": [dt.date(2025, 6, 1)],
        "security_id": ["S1"],
        "revenue": [5000.0],
        "shares_basic": [250.0],
    })
    income = pl.DataFrame({
        "reporting_security_id": ["S1"],
        "period": ["ARQ"],
        "period_end_date": [dt.date(2025, 3, 31)],
        "known_from": [dt.date(2025, 5, 1)],
        "operating_expenses": [100.0],
        "ebit": [50.0],
        "net_income": [40.0],
        "net_income_from_discontinued_operations": [10.0],
        "revenue": [5000.0],
    })
    balance = pl.DataFrame({
        "reporting_security_id": ["S1"],
        "period": ["ARQ"],
        "period_end_date": [dt.date(2025, 3, 31)],
        "known_from": [dt.date(2025, 5, 1)],
        "non_current_liabilities": [300.0],
        "cash_and_equivalents": [200.0],
    })

    oracle = compute_asof_fundamental(mart, income, balance)
    assert set(oracle.columns) == {"date", "security_id", *FUNDAMENTAL_A_COLUMNS}
    row = oracle.to_dicts()[0]
    assert row["operating_expense"] == 100.0
    assert row["ebit"] == 50.0
    assert row["non_current_liabilities"] == 300.0
    assert row["income_before_extraordinary"] == 30.0
    assert row["cash"] == 200.0
    assert row["sales_per_share"] == 20.0


def test_compare_fundamental_fields_reports_mismatches():
    mart = pl.DataFrame({
        "date": [dt.date(2025, 1, 1), dt.date(2025, 1, 2)],
        "security_id": ["S1", "S1"],
        "operating_expense": [10.0, 20.0],
        "ebit": [5.0, 6.0],
        "non_current_liabilities": [1.0, 2.0],
        "income_before_extraordinary": [4.0, 5.0],
        "cash": [100.0, 200.0],
        "sales_per_share": [1.0, 2.0],
    })

    oracle = pl.DataFrame({
        "date": [dt.date(2025, 1, 1), dt.date(2025, 1, 2)],
        "security_id": ["S1", "S1"],
        "operating_expense": [10.0, 99.0],
        "ebit": [5.0, 6.0],
        "non_current_liabilities": [1.0, None],
        "income_before_extraordinary": [4.0, 5.0000001],
        "cash": [100.0, 200.0],
        "sales_per_share": [1.0, 2.0 + 1e-12],
    })

    passed, stats = compare_fundamental_fields(mart, oracle)
    assert passed is False
    assert stats["operating_expense"]["compared_rows"] == 2
    assert stats["operating_expense"]["mismatches"] == 1
    assert stats["operating_expense"]["status"] == "FAIL"
    assert len(stats["operating_expense"]["examples"]) == 1
    assert stats["operating_expense"]["examples"][0]["security_id"] == "S1"
    assert stats["operating_expense"]["examples"][0]["date"] == dt.date(2025, 1, 2)
    assert stats["operating_expense"]["examples"][0]["mart"] == 20.0
    assert stats["operating_expense"]["examples"][0]["oracle"] == 99.0

    assert stats["ebit"]["mismatches"] == 0
    assert stats["ebit"]["status"] == "PASS"

    assert stats["non_current_liabilities"]["mismatches"] == 1
    assert stats["non_current_liabilities"]["status"] == "FAIL"

    assert stats["income_before_extraordinary"]["mismatches"] == 1
    assert stats["income_before_extraordinary"]["status"] == "FAIL"

    assert stats["cash"]["mismatches"] == 0
    assert stats["cash"]["status"] == "PASS"

    assert stats["sales_per_share"]["mismatches"] == 0
    assert stats["sales_per_share"]["status"] == "PASS"

    perfect_oracle = mart
    passed_perfect, stats_perfect = compare_fundamental_fields(mart, perfect_oracle)
    assert passed_perfect is True
    for col in FUNDAMENTAL_A_COLUMNS:
        assert stats_perfect[col]["mismatches"] == 0
        assert stats_perfect[col]["status"] == "PASS"


def test_asof_join_statement_staleness_expiration():
    k1 = dt.date(2024, 1, 1)
    k2 = dt.date(2024, 8, 1)

    stmt = pl.DataFrame({
        "reporting_security_id": ["S1", "S1"],
        "period": ["ARQ", "ARQ"],
        "period_end_date": [dt.date(2023, 12, 31), dt.date(2024, 6, 30)],
        "known_from": [k1, k2],
        "operating_expenses": [100.0, 150.0],
    })

    d_180 = k1 + dt.timedelta(days=180)
    d_181 = k1 + dt.timedelta(days=181)
    d_gap = dt.date(2024, 7, 15)
    d_new = dt.date(2024, 8, 10)

    target = pl.DataFrame({
        "date": [d_180, d_181, d_gap, d_new],
        "security_id": ["S1", "S1", "S1", "S1"],
    })

    res = asof_join_statement(target, stmt, ["operating_expenses"], max_staleness_days=180)
    rows = dict(zip(res["date"].to_list(), res["operating_expenses"].to_list()))

    assert rows[d_180] == 100.0
    assert rows[d_181] is None
    assert rows[d_gap] is None
    assert rows[d_new] == 150.0


