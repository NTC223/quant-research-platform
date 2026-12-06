from __future__ import annotations

import datetime as dt
import math
import numpy as np
import polars as pl
import pytest

from apps.worker.app.services.metrics import (
    Metrics,
    compute_metrics,
    daily_traded,
    rating,
    split_train_test,
    trim_leading_zero_days,
    yearly_metrics,
)


def _flat_weights() -> pl.DataFrame:
    dates = [dt.date(2025, 1, 1) + dt.timedelta(days=i) for i in range(250)]
    symbols = ["AAPL", "MSFT"]
    rows = []
    for d in dates:
        for s in symbols:
            rows.append({
                "date": d,
                "security_id": s,
                "w": 5_000_000.0,
                "w_eff": 5_000_000.0,
            })
    return pl.DataFrame(rows)


def _pnl_df() -> pl.DataFrame:
    dates = [dt.date(2025, 1, 1), dt.date(2025, 1, 2)]
    return pl.DataFrame({
        "date": dates,
        "pnl": [1000.0, 2000.0],
    })


def test_returns_uses_half_book_denominator() -> None:
    book = 20_000_000
    pnl = [0.1 * book / 250] * 250
    m = compute_metrics(pnl, _flat_weights(), book)
    assert m.returns == pytest.approx(0.2, rel=1e-6)


def test_drawdown_uses_half_book_denominator() -> None:
    book = 20_000_000
    pnl = [0.1 * book] + [-0.1 * book] + [0.0] * 250
    m = compute_metrics(pnl, _flat_weights(), book)
    assert m.max_drawdown == pytest.approx(-0.2, rel=1e-6)


def test_turnover_uses_FULL_book_denominator() -> None:
    book = 20_000_000.0
    dates = [dt.date(2026, 1, 5), dt.date(2026, 1, 6), dt.date(2026, 1, 7)]
    weights_df = pl.DataFrame({
        "date": [dates[0], dates[0], dates[1], dates[1], dates[2], dates[2]],
        "security_id": ["A", "B", "A", "B", "A", "B"],
        "w": [1000.0, 2000.0, 3000.0, 1000.0, 3000.0, 3000.0],
    })
    pnl = [100.0, 200.0, 300.0]
    m = compute_metrics(pnl, weights_df, book_size=book)

    expected_turnover = 2500.0 / book
    assert m.turnover == pytest.approx(expected_turnover, rel=1e-6)

    assert m.margin == pytest.approx(600.0 / 5000.0, rel=1e-6)


def test_fitness_rating_thresholds() -> None:
    assert rating(2.6) == "Spectacular"
    assert rating(2.1) == "Excellent"
    assert rating(1.6) == "Good"
    assert rating(1.1) == "Average"
    assert rating(0.9) == "Needs Improvement"


def test_test_period_zero_gives_null_split() -> None:
    assert split_train_test(_pnl_df(), _flat_weights(), 20_000_000, test_start_date=None) is None


def test_volatility_uses_half_book_denominator() -> None:
    book = 20_000_000.0
    pnl = [10_000.0, 20_000.0, 30_000.0, 40_000.0]
    pnl_std = float(np.std(pnl, ddof=1))
    expected_vol = pnl_std * math.sqrt(250) / (0.5 * book)
    m = compute_metrics(pnl, _flat_weights(), book)
    assert m.volatility == pytest.approx(expected_vol, rel=1e-6)


def test_sharpe_is_pure_dollar_ratio_independent_of_book() -> None:
    pnl = [1000.0, 2000.0, 3000.0, 4000.0]
    pnl_mean = float(np.mean(pnl))
    pnl_std = float(np.std(pnl, ddof=1))
    expected_sharpe = (pnl_mean / pnl_std) * math.sqrt(250)

    m1 = compute_metrics(pnl, _flat_weights(), book_size=20_000_000.0)
    m2 = compute_metrics(pnl, _flat_weights(), book_size=100_000_000.0)

    assert m1.sharpe == pytest.approx(expected_sharpe, rel=1e-6)
    assert m2.sharpe == pytest.approx(expected_sharpe, rel=1e-6)


def test_win_rate() -> None:
    pnl = [100.0, -50.0, 200.0, 0.0, 300.0]
    m = compute_metrics(pnl, _flat_weights(), book_size=20_000_000.0)
    assert m.win_rate == pytest.approx(0.6, rel=1e-6)


def test_fitness_turnover_floor_and_scaling() -> None:
    book = 20_000_000.0
    pnl = [10_000.0, 20_000.0, 30_000.0]
    m1 = compute_metrics(pnl, _flat_weights(), book_size=book)
    expected_fitness_1 = m1.sharpe * math.sqrt(abs(m1.returns) / 0.125)
    assert m1.fitness == pytest.approx(expected_fitness_1, rel=1e-6)

    dates = [dt.date(2026, 1, 5), dt.date(2026, 1, 6)]
    high_turnover_weights = pl.DataFrame({
        "date": [dates[0], dates[1]],
        "security_id": ["A", "A"],
        "w": [0.0, 10_000_000.0],
    })
    m2 = compute_metrics([10_000.0, 20_000.0], high_turnover_weights, book_size=book)
    assert m2.turnover == pytest.approx(0.5, rel=1e-6)
    expected_fitness_2 = m2.sharpe * math.sqrt(abs(m2.returns) / 0.5)
    assert m2.fitness == pytest.approx(expected_fitness_2, rel=1e-6)


def test_split_train_test() -> None:
    dates = [
        dt.date(2024, 6, 1),
        dt.date(2024, 6, 2),
        dt.date(2025, 1, 1),
        dt.date(2025, 1, 2),
    ]
    pnl_df = pl.DataFrame({
        "date": dates,
        "pnl": [1000.0, 1000.0, 2000.0, 2000.0],
    })
    weights_df = pl.DataFrame({
        "date": dates,
        "security_id": ["A"] * 4,
        "w": [1000.0] * 4,
    })
    book = 20_000_000.0
    split = split_train_test(
        pnl_df=pnl_df,
        weights_df=weights_df,
        book_size=book,
        test_start_date=dt.date(2025, 1, 1),
    )
    assert split is not None
    train_m, test_m = split

    assert train_m.returns == pytest.approx((1000.0 * 250) / (0.5 * book), rel=1e-6)
    assert test_m.returns == pytest.approx((2000.0 * 250) / (0.5 * book), rel=1e-6)


def test_yearly_metrics() -> None:
    dates = [
        dt.date(2024, 1, 1),
        dt.date(2024, 1, 2),
        dt.date(2025, 1, 1),
        dt.date(2025, 1, 2),
    ]
    pnl_df = pl.DataFrame({
        "date": dates,
        "pnl": [1000.0, 1000.0, 3000.0, 3000.0],
    })
    weights_df = pl.DataFrame({
        "date": dates,
        "security_id": ["A"] * 4,
        "w": [500.0] * 4,
    })
    book = 20_000_000.0
    ym = yearly_metrics(pnl_df, weights_df, book_size=book)

    assert set(ym.keys()) == {2024, 2025}
    assert ym[2024].returns == pytest.approx((1000.0 * 250) / (0.5 * book), rel=1e-6)
    assert ym[2025].returns == pytest.approx((3000.0 * 250) / (0.5 * book), rel=1e-6)


def test_empty_and_single_day_inputs() -> None:
    book = 20_000_000.0
    empty_weights = pl.DataFrame({"date": [], "security_id": [], "w": []}, schema={"date": pl.Date, "security_id": pl.Utf8, "w": pl.Float64})
    m_empty = compute_metrics([], empty_weights, book_size=book)
    assert m_empty.returns == 0.0
    assert m_empty.volatility == 0.0
    assert m_empty.sharpe == 0.0
    assert m_empty.max_drawdown == 0.0
    assert m_empty.turnover == 0.0
    assert m_empty.fitness == 0.0
    assert m_empty.margin == 0.0
    assert m_empty.win_rate == 0.0

    single_day_weights = pl.DataFrame({"date": [dt.date(2026, 1, 5)], "security_id": ["A"], "w": [1000.0]})
    m_single = compute_metrics([500.0], single_day_weights, book_size=book)
    assert m_single.returns == pytest.approx((500.0 * 250) / (0.5 * book), rel=1e-6)
    assert m_single.volatility == 0.0
    assert m_single.sharpe == 0.0
    assert m_single.turnover == 0.0
    assert m_single.win_rate == 1.0


def test_max_drawdown_captures_day_one_loss() -> None:
    book = 20_000_000.0
    pnl = [-0.1 * book, -0.1 * book] + [0.0] * 250
    m = compute_metrics(pnl, _flat_weights(), book)
    assert m.max_drawdown == pytest.approx(-0.2, rel=1e-6)


def test_split_train_test_does_not_lose_boundary_day_turnover() -> None:
    dates = [
        dt.date(2025, 1, 1),
        dt.date(2025, 1, 2),
        dt.date(2025, 1, 3),
        dt.date(2025, 1, 4),
    ]
    weights_df = pl.DataFrame({
        "date": dates,
        "security_id": ["A"] * 4,
        "w": [1000.0, 1000.0, 3000.0, 3000.0],
    })
    pnl_df = pl.DataFrame({
        "date": dates,
        "pnl": [100.0, 100.0, 200.0, 200.0],
    })
    book = 20_000_000.0
    split = split_train_test(
        pnl_df=pnl_df,
        weights_df=weights_df,
        book_size=book,
        test_start_date=dt.date(2025, 1, 3),
    )
    assert split is not None
    _, test_m = split
    assert test_m.turnover > 0.0
    assert test_m.turnover == pytest.approx(1000.0 / book, rel=1e-6)


def test_new_symbol_entry_counts_full_opening_turnover() -> None:
    book = 20_000_000.0
    d_prev = dt.date(2026, 1, 4)
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)

    weights_before = pl.DataFrame({
        "date": [d_prev],
        "security_id": ["A"],
        "w": [100.0],
    })

    weights = pl.DataFrame({
        "date": [d1, d1, d2, d2],
        "security_id": ["A", "B", "A", "B"],
        "w": [200.0, 500.0, 200.0, 500.0],
    })
    pnl = [120.0, 180.0]

    m = compute_metrics(
        pnl=pnl,
        weights=weights,
        book_size=book,
        weights_before=weights_before,
    )

    expected_turnover = 300.0 / book
    assert m.turnover == pytest.approx(expected_turnover, rel=1e-6)
    assert m.margin == pytest.approx(300.0 / 600.0, rel=1e-6)


def test_long_short_count_averages_daily_nonzero_positions() -> None:
    book = 20_000_000.0
    d1, d2, d3 = dt.date(2026, 2, 2), dt.date(2026, 2, 3), dt.date(2026, 2, 4)
    weights_df = pl.DataFrame({
        "date": [d1, d1, d2, d2, d2, d3, d3, d3, d3],
        "security_id": ["A", "B", "A", "C", "B", "A", "C", "D", "B"],
        "w": [1000.0, -500.0, 1000.0, 700.0, -500.0, 1000.0, 700.0, 300.0, -500.0],
    })
    pnl = [10.0, 20.0, 30.0]
    m = compute_metrics(pnl, weights_df, book_size=book)

    assert m.long_count == 2
    assert m.short_count == 1


def test_annualization_is_250() -> None:
    pnl = [1.0, -0.5, 2.0, 0.0] * 50
    book = 20_000_000.0
    dates = [dt.date(2025, 1, 1) + dt.timedelta(days=i) for i in range(len(pnl))]
    weights = pl.DataFrame({
        "date": dates,
        "security_id": ["AAPL"] * len(pnl),
        "w": [1_000_000.0] * len(pnl),
    })
    m = compute_metrics(pnl, weights, book)
    mean_val = float(np.mean(pnl))
    std_val = float(np.std(pnl, ddof=1))
    expected_sharpe = (mean_val / std_val) * math.sqrt(250)
    expected_returns = (mean_val * 250) / 10_000_000.0
    assert m.sharpe == pytest.approx(expected_sharpe, abs=1e-12)
    assert m.returns == pytest.approx(expected_returns, abs=1e-12)


def test_daily_traded_bridges_excluded_month():
    dates = [
        dt.date(2020, 2, 27),
        dt.date(2020, 2, 28),
        dt.date(2020, 3, 2),
        dt.date(2020, 3, 31),
        dt.date(2020, 4, 1),
    ]
    rows = []
    w_map = {
        dt.date(2020, 2, 27): {"A": 100.0, "B": -100.0},
        dt.date(2020, 2, 28): {"A": 110.0, "B": -110.0},
        dt.date(2020, 3, 2):  {"A": 120.0, "B": -120.0},
        dt.date(2020, 3, 31): {"A": 130.0, "B": -130.0},
        dt.date(2020, 4, 1):  {"A": 135.0, "B": -135.0},
    }
    for d in dates:
        for s in ("A", "B"):
            rows.append({"date": d, "security_id": s, "w": w_map[d][s]})
    wf = pl.DataFrame(rows)
    td = daily_traded(wf, start=dt.date(2020, 2, 27))
    out_dates = td["date"].to_list()
    assert all(not (dt.date(2020, 3, 1) <= d <= dt.date(2020, 3, 31)) for d in out_dates)
    val_apr1 = td.filter(pl.col("date") == dt.date(2020, 4, 1))["traded"].item()
    assert val_apr1 == pytest.approx(10.0)


def test_daily_traded_first_day_uses_warmup():
    d1 = dt.date(2025, 1, 2)
    d2 = dt.date(2025, 1, 3)
    wf = pl.DataFrame([
        {"date": d1, "security_id": "A", "w": 100.0},
        {"date": d1, "security_id": "B", "w": -100.0},
        {"date": d2, "security_id": "A", "w": 150.0},
        {"date": d2, "security_id": "B", "w": -80.0},
    ])
    td = daily_traded(wf, start=d2)
    assert td["date"].to_list() == [d2]
    assert td["traded"].item() == pytest.approx(70.0)


def test_compute_metrics_with_traded():
    n = 10
    book = 20_000_000.0
    pnl = [10_000.0] * n
    traded = [2_000_000.0] * n
    weights = pl.DataFrame(schema={"date": pl.Date, "security_id": pl.String, "w": pl.Float64})
    m = compute_metrics(pnl, weights, book_size=book, traded=traded)
    assert m.turnover == pytest.approx(2_000_000.0 / book)
    assert m.margin == pytest.approx(sum(pnl) / sum(traded))


def test_compute_metrics_without_traded_unchanged():
    book = 20_000_000.0
    dates = [dt.date(2026, 1, 5), dt.date(2026, 1, 6), dt.date(2026, 1, 7)]
    weights_df = pl.DataFrame({
        "date": [dates[0], dates[0], dates[1], dates[1], dates[2], dates[2]],
        "security_id": ["A", "B", "A", "B", "A", "B"],
        "w": [1000.0, 2000.0, 3000.0, 1000.0, 3000.0, 3000.0],
    })
    pnl = [100.0, 200.0, 300.0]
    m = compute_metrics(pnl, weights_df, book_size=book)
    assert m.turnover == pytest.approx(2500.0 / book, rel=1e-6)
    assert m.margin == pytest.approx(600.0 / 5000.0, rel=1e-6)


def test_yearly_and_split_slice_traded():
    book = 20_000_000.0
    d_y1 = [dt.date(2021, 6, 1), dt.date(2021, 6, 2)]
    d_y2 = [dt.date(2022, 6, 1), dt.date(2022, 6, 2)]
    all_d = d_y1 + d_y2
    pnl_df = pl.DataFrame({
        "date": all_d,
        "pnl": [1000.0, 2000.0, 3000.0, 4000.0],
    })
    traded_df = pl.DataFrame({
        "date": all_d,
        "traded": [1_000_000.0, 1_000_000.0, 2_000_000.0, 2_000_000.0],
    })
    weights = pl.DataFrame(schema={"date": pl.Date, "security_id": pl.String, "w": pl.Float64})
    ym = yearly_metrics(pnl_df, weights, book_size=book, traded_df=traded_df)
    assert 2021 in ym and 2022 in ym
    assert ym[2021].turnover == pytest.approx(1_000_000.0 / book)
    assert ym[2022].turnover == pytest.approx(2_000_000.0 / book)

    split = split_train_test(pnl_df, weights, book_size=book, test_start_date=dt.date(2022, 1, 1), traded_df=traded_df)
    assert split is not None
    train_m, test_m = split
    assert train_m.turnover == pytest.approx(1_000_000.0 / book)
    assert test_m.turnover == pytest.approx(2_000_000.0 / book)


def test_drawdown_peak_from_first_day():
    book = 20_000_000.0
    pnl = [-1_000_000.0, -1_000_000.0, 3_000_000.0, -1_000_000.0]
    weights = pl.DataFrame(schema={"date": pl.Date, "security_id": pl.String, "w": pl.Float64})
    m = compute_metrics(pnl, weights, book_size=book)
    assert m.max_drawdown == pytest.approx(-1_000_000.0 / 10_000_000.0)


def test_trim_leading_zero_days():
    dates = [dt.date(2025, 1, 1) + dt.timedelta(days=i) for i in range(8)]
    pnl_df = pl.DataFrame({
        "date": dates,
        "pnl": [0.0, 0.0, 0.0, 10.0, 20.0, 30.0, 0.0, 40.0],
    })
    traded_df = pl.DataFrame({
        "date": dates,
        "traded": [100.0] * 8,
    })
    trimmed_pnl, trimmed_traded = trim_leading_zero_days(pnl_df, traded_df)
    assert trimmed_pnl["date"].to_list() == dates[3:]
    assert trimmed_pnl["pnl"].to_list() == [10.0, 20.0, 30.0, 0.0, 40.0]
    assert trimmed_traded is not None
    assert trimmed_traded["date"].to_list() == dates[3:]
    assert len(trimmed_traded) == 5


def test_middle_zero_kept():
    dates = [dt.date(2025, 1, 1) + dt.timedelta(days=i) for i in range(4)]
    pnl_df = pl.DataFrame({
        "date": dates,
        "pnl": [10.0, 0.0, 20.0, 0.0],
    })
    trimmed_pnl, _ = trim_leading_zero_days(pnl_df, None)
    assert trimmed_pnl["date"].to_list() == dates


def test_all_zero_series_trims_to_empty():
    dates = [dt.date(2025, 1, 1) + dt.timedelta(days=i) for i in range(4)]
    pnl_df = pl.DataFrame({
        "date": dates,
        "pnl": [0.0, 0.0, 0.0, 0.0],
    })
    trimmed_pnl, _ = trim_leading_zero_days(pnl_df, None)
    assert trimmed_pnl.is_empty()
    weights = pl.DataFrame(schema={"date": pl.Date, "security_id": pl.String, "w": pl.Float64})
    m = compute_metrics(trimmed_pnl["pnl"].to_list(), weights, book_size=20_000_000.0)
    assert m.sharpe == 0.0
    assert m.returns == 0.0
    assert m.max_drawdown == 0.0


def test_yearly_only_first_year_trimmed():
    book = 20_000_000.0
    d1 = [dt.date(2021, 1, 1), dt.date(2021, 1, 2)]
    d2 = [dt.date(2022, 1, 1), dt.date(2022, 1, 2)]
    all_d = d1 + d2
    pnl_df = pl.DataFrame({
        "date": all_d,
        "pnl": [0.0, 100.0, 0.0, 200.0],
    })
    trimmed_pnl, _ = trim_leading_zero_days(pnl_df, None)
    assert trimmed_pnl["date"].to_list() == [dt.date(2021, 1, 2), dt.date(2022, 1, 1), dt.date(2022, 1, 2)]
    weights = pl.DataFrame(schema={"date": pl.Date, "security_id": pl.String, "w": pl.Float64})
    ym = yearly_metrics(trimmed_pnl, weights, book_size=book)
    assert 2022 in ym
    assert ym[2022].win_rate == pytest.approx(0.5)


def test_is_metrics_trimmed_but_yearly_first_year_not_trimmed():
    book = 20_000_000.0
    d2021_1 = dt.date(2021, 1, 4)
    d2021_2 = dt.date(2021, 1, 5)
    d2022_1 = dt.date(2022, 1, 3)
    pnl_df = pl.DataFrame({
        "date": [d2021_1, d2021_2, d2022_1],
        "pnl": [0.0, 100_000.0, 200_000.0],
    })
    traded_df = pl.DataFrame({
        "date": [d2021_1, d2021_2, d2022_1],
        "traded": [1_000_000.0, 1_000_000.0, 1_000_000.0],
    })
    weights = pl.DataFrame(schema={"date": pl.Date, "security_id": pl.String, "w": pl.Float64})

    pnl_trimmed, traded_trimmed = trim_leading_zero_days(pnl_df, traded_df)
    assert pnl_trimmed["date"].to_list() == [d2021_2, d2022_1]
    is_metrics = compute_metrics(
        pnl_trimmed["pnl"].to_list(),
        weights,
        book_size=book,
        traded=traded_trimmed["traded"].to_list(),
    )
    assert is_metrics.returns == pytest.approx((150_000.0 * 250) / (0.5 * book))

    ym = yearly_metrics(pnl_df, weights, book_size=book, traded_df=traded_df)
    assert ym[2021].returns == pytest.approx((50_000.0 * 250) / (0.5 * book))
    assert ym[2021].win_rate == pytest.approx(0.5)
    assert ym[2022].returns == pytest.approx((200_000.0 * 250) / (0.5 * book))


