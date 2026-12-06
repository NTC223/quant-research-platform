from __future__ import annotations

import datetime as dt
import math
import numpy as np
import polars as pl
import pytest

from app.services.portfolio import (
    PortfolioError,
    build_weights,
    compute_pnl,
)
from app.services.settings_validation import (
    ResolvedSettings,
    validate_settings,
)


def _settings(**overrides) -> ResolvedSettings:
    return validate_settings(overrides)


def _signal() -> pl.DataFrame:
    dates = [
        dt.date(2026, 1, 5),
        dt.date(2026, 1, 6),
        dt.date(2026, 1, 7),
        dt.date(2026, 1, 8),
        dt.date(2026, 1, 9),
    ]
    symbols = ["AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA", "TSLA", "JPM"]
    rows = []
    rng = np.random.RandomState(123)
    for d in dates:
        for s in symbols:
            rows.append({
                "date": d,
                "security_id": s,
                "signal": float(rng.randn()),
                "returns": float(rng.randn() * 0.02),
            })
    return pl.DataFrame(rows)


def _signal_concentrated() -> pl.DataFrame:
    d0 = dt.date(2026, 1, 5)
    symbols = [f"SYM_{i:02d}" for i in range(20)]
    signals = [100.0] + [1.0] * 19
    returns = [0.01] * 20
    return pl.DataFrame({
        "date": [d0] * 20,
        "security_id": symbols,
        "signal": signals,
        "returns": returns,
    })


def _signal_two_days() -> pl.DataFrame:
    d0 = dt.date(2026, 1, 5)
    d1 = dt.date(2026, 1, 6)
    return pl.DataFrame({
        "date": [d0, d1, d0, d1],
        "security_id": ["AAPL", "AAPL", "MSFT", "MSFT"],
        "signal": [1.5, 2.5, -1.0, -2.0],
        "returns": [0.01, -0.01, 0.02, -0.02],
    })


def test_market_neutralize_makes_sum_zero() -> None:
    df = _signal()
    s = _settings(neutralization="market", decay=0, truncation=0)
    out = build_weights(df, s)
    num_days = df["date"].n_unique()
    per_day = out.group_by("date").agg(pl.col("w").sum().alias("sum_w")).sort("date")
    assert per_day["sum_w"].to_list() == pytest.approx([0.0] * num_days, abs=1e-6)


def test_normalize_makes_abs_sum_equal_book() -> None:
    df = _signal()
    s = _settings(book_size=20_000_000.0, decay=0, truncation=0)
    out = build_weights(df, s)
    num_days = df["date"].n_unique()
    per_day = out.group_by("date").agg(pl.col("w").abs().sum().alias("gross")).sort("date")
    assert per_day["gross"].to_list() == pytest.approx([20_000_000.0] * num_days)


def test_build_weights_ignores_the_decay_setting() -> None:
    df = _signal()
    a = build_weights(df, _settings(book_size=20_000_000.0, decay=0, truncation=0))
    b = build_weights(df, _settings(book_size=20_000_000.0, decay=3, truncation=0))
    assert a.select(["date", "security_id", "w"]).equals(b.select(["date", "security_id", "w"]))


def test_decay_signal_matches_the_documented_worked_example() -> None:
    from app.services.universe_mask import decay_signal
    H = [-0.22, -0.16, -0.09, -0.03, 0.03, 0.09, 0.16, 0.22]
    N = [-0.03, -0.16, -0.22, 0.03, -0.09, 0.22, 0.09, 0.16]
    O = [0.03, -0.03, 0.09, -0.16, 0.22, -0.22, 0.16, -0.09]
    P = [(3 * h + 2 * n + o) / 6 for h, n, o in zip(H, N, O)]
    dates = [dt.date(2026, 1, 30), dt.date(2026, 2, 2), dt.date(2026, 2, 3)]
    rows = []
    for i in range(8):
        for d, v in zip(dates, (O[i], N[i], H[i])):
            rows.append({"date": d, "security_id": f"Stock_{i + 1}", "signal": v})
    for d in dates:
        rows.append({"date": d, "security_id": "Stock_4_mid", "signal": 999.0})
    out = decay_signal(pl.DataFrame(rows), ["signal"], 3)
    day3 = out.filter(pl.col("date") == dates[2])
    got = dict(zip(day3["security_id"].to_list(), day3["signal"].to_list()))
    assert [got[f"Stock_{i + 1}"] for i in range(8)] == pytest.approx(P)
    assert got["Stock_4_mid"] == pytest.approx(999.0)


def test_truncation_clips_then_rescales_to_book() -> None:
    df = _signal_concentrated()
    book = 20_000_000.0
    truncation = 0.1
    s = _settings(book_size=book, truncation=truncation, decay=0, neutralization="none")
    out = build_weights(df, s)

    limit = truncation * book
    w0 = book / 119.0
    expected_sym00 = limit / (limit + 19 * w0) * book
    sym00_w = out.filter(pl.col("security_id") == "SYM_00")["w"][0]
    assert sym00_w == pytest.approx(expected_sym00, rel=1e-6)
    assert sym00_w > limit

    per_day = out.group_by("date").agg(pl.col("w").abs().sum().alias("g"))
    assert per_day["g"].to_list() == pytest.approx([book])


def test_one_outlier_market_goes_half_book() -> None:
    d0 = dt.date(2026, 1, 5)
    rows = [{"date": d0, "security_id": "OUT", "signal": 100000.0}]
    for i in range(99):
        rows.append({"date": d0, "security_id": f"SYM_{i:02d}", "signal": 1.0})
    df = pl.DataFrame(rows)
    out = build_weights(df, _settings(book_size=20e6, truncation=0.08, decay=0, neutralization="market"))
    assert out.filter(pl.col("security_id") == "OUT")["w"][0] == pytest.approx(10e6, rel=1e-3)
    assert out.filter(pl.col("security_id") != "OUT")["w"].max() < 0
    assert out["w"].sum() == pytest.approx(0.0, abs=1e-3)
    assert out["w"].abs().sum() == pytest.approx(20e6)


def test_only_clipped_days_change() -> None:
    d0 = dt.date(2026, 1, 5)
    d1 = dt.date(2026, 1, 6)
    rows = [
        {"date": d0, "security_id": "OUT", "signal": 100000.0},
    ]
    for i in range(99):
        rows.append({"date": d0, "security_id": f"SYM_{i:02d}", "signal": 1.0})
    for i in range(100):
        sid = "OUT" if i == 0 else f"SYM_{i-1:02d}"
        rows.append({"date": d1, "security_id": sid, "signal": float(i + 1)})
    df = pl.DataFrame(rows)
    s_trunc = _settings(book_size=20e6, truncation=0.08, decay=0, neutralization="market")
    s_zero = _settings(book_size=20e6, truncation=0, decay=0, neutralization="market")
    out_trunc = build_weights(df, s_trunc)
    out_zero = build_weights(df, s_zero)
    w_d1_trunc = out_trunc.filter(pl.col("date") == d1).sort("security_id")["w"].to_list()
    w_d1_zero = out_zero.filter(pl.col("date") == d1).sort("security_id")["w"].to_list()
    assert w_d1_trunc == w_d1_zero
    w_d0_trunc = out_trunc.filter(pl.col("date") == d0).sort("security_id")["w"].to_list()
    w_d0_zero = out_zero.filter(pl.col("date") == d0).sort("security_id")["w"].to_list()
    assert w_d0_trunc != w_d0_zero


def test_truncation_not_binding_is_unchanged() -> None:
    d0 = dt.date(2026, 1, 5)
    rows = [{"date": d0, "security_id": f"SYM_{i:02d}", "signal": float(i + 1)} for i in range(100)]
    df = pl.DataFrame(rows)
    s_trunc = _settings(book_size=20e6, truncation=0.08, decay=0, neutralization="market")
    s_zero = _settings(book_size=20e6, truncation=0, decay=0, neutralization="market")
    out_trunc = build_weights(df, s_trunc)
    out_zero = build_weights(df, s_zero)
    assert out_trunc["w"].to_list() == out_zero["w"].to_list()


def test_neutralization_none_clips_once_then_scales() -> None:
    d0 = dt.date(2026, 1, 5)
    rows = [{"date": d0, "security_id": "OUT", "signal": 100000.0}]
    for i in range(99):
        rows.append({"date": d0, "security_id": f"SYM_{i:02d}", "signal": 1.0})
    df = pl.DataFrame(rows)
    book = 20e6
    truncation = 0.08
    s = _settings(book_size=book, truncation=truncation, decay=0, neutralization="none")
    out = build_weights(df, s)
    w0 = book / 100099.0
    limit = truncation * book
    expected_out = limit / (limit + 99.0 * w0) * book
    assert expected_out == pytest.approx(19.755e6, rel=1e-3)
    out_w = out.filter(pl.col("security_id") == "OUT")["w"][0]
    assert out_w == pytest.approx(expected_out, rel=1e-6)
    assert out_w > limit
    assert out["w"].abs().sum() == pytest.approx(book)


def test_neutralization_none_not_binding_is_unchanged() -> None:
    d0 = dt.date(2026, 1, 5)
    rows = [{"date": d0, "security_id": f"SYM_{i:02d}", "signal": 1.0} for i in range(100)]
    df = pl.DataFrame(rows)
    s_trunc = _settings(book_size=20e6, truncation=0.08, decay=0, neutralization="none")
    s_zero = _settings(book_size=20e6, truncation=0, decay=0, neutralization="none")
    out_trunc = build_weights(df, s_trunc)
    out_zero = build_weights(df, s_zero)
    assert out_trunc["w"].to_list() == out_zero["w"].to_list()


def test_neutralized_keeps_loop_not_single_pass() -> None:
    d0 = dt.date(2026, 1, 5)
    raw_signals = [600.0, 350.0, 50.0, -200.0, -300.0, -500.0]
    symbols = [f"S_{i}" for i in range(len(raw_signals))]
    df = pl.DataFrame({
        "date": [d0] * len(raw_signals),
        "security_id": symbols,
        "signal": raw_signals,
    })
    book = 20_000_000.0
    truncation = 0.20
    limit = truncation * book

    s = _settings(book_size=book, truncation=truncation, decay=0, neutralization="market")
    out = build_weights(df, s)
    actual_w = out.sort("security_id")["w"].to_numpy()

    s_arr = np.array(raw_signals, dtype=np.float64)
    s_neut = s_arr - np.mean(s_arr)
    w = s_neut / np.sum(np.abs(s_neut)) * book

    w_sp = np.clip(w, -limit, limit)
    w_sp = w_sp / np.sum(np.abs(w_sp)) * book
    w_sp = w_sp - np.mean(w_sp)
    w_sp = w_sp / np.sum(np.abs(w_sp)) * book

    for _ in range(50):
        if np.max(np.abs(w)) <= limit + 1e-6:
            break
        w = np.clip(w, -limit, limit)
        w = w / np.sum(np.abs(w)) * book

    w = w - np.mean(w)
    expected_w = w / np.sum(np.abs(w)) * book

    np.testing.assert_allclose(actual_w, expected_w, rtol=1e-6)
    assert not np.allclose(actual_w, w_sp, atol=1e-3)


def test_truncation_zero_is_unchanged() -> None:
    df = _signal()
    s0 = _settings(book_size=20e6, truncation=0.0, decay=0, neutralization="market")
    out = build_weights(df, s0)
    per_day = out.group_by("date").agg(pl.col("w").abs().sum().alias("g"))
    assert per_day["g"].to_list() == pytest.approx([20e6] * df["date"].n_unique())


def test_all_null_or_zero_day_no_nan() -> None:
    d0 = dt.date(2026, 1, 5)
    d1 = dt.date(2026, 1, 6)
    df = pl.DataFrame({
        "date": [d0, d0, d1, d1],
        "security_id": ["A", "B", "A", "B"],
        "signal": [None, None, 0.0, 0.0],
    })
    s = _settings(book_size=20e6, truncation=0.08, decay=0, neutralization="market")
    out = build_weights(df, s)
    assert not out["w"].is_nan().any()
    d0_w = out.filter(pl.col("date") == d0)["w"].to_list()
    assert d0_w == [None, None]
    d1_w = out.filter(pl.col("date") == d1)["w"].to_list()
    assert d1_w == [0.0, 0.0]


def test_single_member_group_no_error() -> None:
    d0 = dt.date(2026, 1, 5)
    df = pl.DataFrame({
        "date": [d0, d0, d0],
        "security_id": ["A", "B", "C"],
        "signal": [10.0, 20.0, 30.0],
        "sector": ["SEC_1", "SEC_2", "SEC_2"],
    })
    s = _settings(book_size=20e6, truncation=0.08, decay=0, neutralization="sector")
    out = build_weights(df, s, group_col="sector")
    a_w = out.filter(pl.col("security_id") == "A")["w"][0]
    assert a_w == 0.0
    assert not out["w"].is_nan().any()
    assert out["w"].abs().sum() == pytest.approx(20e6)


def test_null_group_forms_own_group() -> None:
    d0 = dt.date(2026, 1, 5)
    df = pl.DataFrame({
        "date": [d0, d0, d0, d0],
        "security_id": ["A", "B", "C", "D"],
        "signal": [10.0, 20.0, 100.0, 200.0],
        "industry": [None, None, "TECH", "TECH"],
    })
    s = _settings(book_size=20e6, truncation=0.4, decay=0, neutralization="industry")
    limit = s.truncation * s.book_size
    out_no_trunc = build_weights(
        df, _settings(book_size=20e6, truncation=0, decay=0, neutralization="industry"), group_col="industry"
    )
    assert out_no_trunc["w"].abs().max() > limit

    out = build_weights(df, s, group_col="industry")
    null_group = out.filter(pl.col("industry").is_null())
    assert null_group["w"].sum() == pytest.approx(0.0, abs=1e-6)
    tech_group = out.filter(pl.col("industry") == "TECH")
    assert tech_group["w"].sum() == pytest.approx(0.0, abs=1e-6)
    assert out["w"].abs().sum() == pytest.approx(20e6)


def test_industry_group_keys_used_for_reneutralize() -> None:
    d0 = dt.date(2026, 1, 5)
    rows = [
        {"date": d0, "security_id": "OUT", "signal": 100000.0, "industry": "IND_A"},
    ]
    for i in range(19):
        rows.append({"date": d0, "security_id": f"A_{i}", "signal": 1.0, "industry": "IND_A"})
    for i in range(20):
        rows.append({"date": d0, "security_id": f"B_{i}", "signal": float(i + 1), "industry": "IND_B"})
    df = pl.DataFrame(rows)
    s = _settings(book_size=20e6, truncation=0.08, decay=0, neutralization="industry")
    out = build_weights(df, s, group_col="industry")
    grp_a = out.filter(pl.col("industry") == "IND_A")
    grp_b = out.filter(pl.col("industry") == "IND_B")
    assert grp_a["w"].sum() == pytest.approx(0.0, abs=1e-3)
    assert grp_b["w"].sum() == pytest.approx(0.0, abs=1e-3)
    assert out["w"].abs().sum() == pytest.approx(20e6)


def test_delay_is_applied_exactly_once() -> None:
    df = _signal_two_days()
    out = build_weights(df, _settings(decay=0, truncation=0)).sort(["security_id", "date"])

    aapl_w = out.filter(pl.col("security_id") == "AAPL").sort("date")["w"].to_list()
    aapl_w_eff = out.filter(pl.col("security_id") == "AAPL").sort("date")["w_eff"].to_list()

    assert aapl_w_eff[0] is None
    assert aapl_w_eff[1] == pytest.approx(aapl_w[0])

    msft_w = out.filter(pl.col("security_id") == "MSFT").sort("date")["w"].to_list()
    msft_w_eff = out.filter(pl.col("security_id") == "MSFT").sort("date")["w_eff"].to_list()

    assert msft_w_eff[0] is None
    assert msft_w_eff[1] == pytest.approx(msft_w[0])


def test_no_lookahead_returns_alpha_gives_sane_sharpe() -> None:
    num_days = 120
    num_symbols = 20
    start_date = dt.date(2025, 1, 1)
    dates = [start_date + dt.timedelta(days=i) for i in range(num_days)]
    symbols = [f"SYM_{i:02d}" for i in range(num_symbols)]

    rng = np.random.RandomState(42)
    rows = []
    for d in dates:
        ret_day = rng.randn(num_symbols) * 0.02
        for sym_idx, sym in enumerate(symbols):
            ret = float(ret_day[sym_idx])
            rows.append({
                "date": d,
                "security_id": sym,
                "signal": ret,
                "returns": ret,
            })
    df = pl.DataFrame(rows)

    s = _settings(neutralization="market", decay=0, truncation=0)
    weights = build_weights(df, s)
    pnl_df = compute_pnl(weights, returns_col="returns")

    pnl_series = pnl_df.filter(pl.col("date") > dates[0])["pnl"]
    pnl_mean = pnl_series.mean()
    pnl_std = pnl_series.std()
    assert pnl_std > 0

    sharpe = (pnl_mean / pnl_std) * math.sqrt(250)
    assert abs(sharpe) < 10.0


def test_sector_industry_neutralization() -> None:
    d0 = dt.date(2026, 1, 5)
    df = pl.DataFrame({
        "date": [d0] * 6,
        "security_id": ["A1", "A2", "A3", "B1", "B2", "B3"],
        "sector": ["Tech", "Tech", "Tech", "Energy", "Energy", "Energy"],
        "signal": [1.0, 2.0, 3.0, 10.0, 20.0, 30.0],
        "returns": [0.01] * 6,
    })
    s = _settings(neutralization="sector", decay=0, truncation=0)
    out = build_weights(df, s, group_col="sector")

    per_sector = out.group_by(["date", "sector"]).agg(pl.col("w").sum().alias("sum_w")).sort("sector")
    assert per_sector["sum_w"].to_list() == pytest.approx([0.0, 0.0], abs=1e-6)


def test_sector_neutralization_fails_fast_on_missing_or_all_null_group() -> None:
    d0 = dt.date(2026, 1, 5)
    df = pl.DataFrame({
        "date": [d0] * 2,
        "security_id": ["A", "B"],
        "vendor_sector": [None, None],
        "signal": [1.0, 2.0],
    })
    s = _settings(neutralization="sector")

    with pytest.raises(PortfolioError, match="requires group column"):
        build_weights(df, s, group_col=None)

    with pytest.raises(PortfolioError, match="entirely null"):
        build_weights(df, s, group_col="vendor_sector")


def test_normalize_all_zeros_gives_zero_weights() -> None:
    d0 = dt.date(2026, 1, 5)
    df = pl.DataFrame({
        "date": [d0] * 3,
        "security_id": ["A", "B", "C"],
        "signal": [0.0, 0.0, None],
        "returns": [0.01, 0.02, 0.03],
    })
    s = _settings(decay=0, truncation=0)
    out = build_weights(df, s)
    assert out.filter(pl.col("security_id") == "A")["w"].to_list() == [0.0]
    assert out.filter(pl.col("security_id") == "B")["w"].to_list() == [0.0]
    assert out.filter(pl.col("security_id") == "C")["w"].to_list() == [None]


def test_compute_pnl_validation() -> None:
    df_no_weff = pl.DataFrame({"date": [dt.date(2026, 1, 5)], "returns": [0.01]})
    with pytest.raises(PortfolioError, match="Missing 'w_eff'"):
        compute_pnl(df_no_weff)

    df_no_returns = pl.DataFrame({"date": [dt.date(2026, 1, 5)], "w_eff": [100.0]})
    with pytest.raises(PortfolioError, match="Missing returns column"):
        compute_pnl(df_no_returns, returns_col="returns")


def test_build_weights_names_the_missing_entity_key() -> None:
    import datetime as dt

    import polars as pl
    import pytest

    from app.services.portfolio import build_weights

    frame = pl.DataFrame({"date": [dt.date(2024, 1, 2)], "symbol": ["AAPL"], "signal": [1.0]})
    with pytest.raises(Exception, match="security_id"):
        build_weights(frame, None)


def test_compute_pnl_adds_intraday_execution_on_traded_weight():
    weights = pl.DataFrame({
        "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 3)],
        "security_id": ["A", "A"],
        "w": [100.0, 150.0],
        "w_eff": [None, 100.0],
        "returns": [0.0, 0.01],
        "pnl_exec": [0.0, 0.02],
    })
    out = compute_pnl(weights, returns_col="returns", exec_col="pnl_exec")
    assert out.filter(pl.col("date") == dt.date(2024, 1, 3))["pnl"].item() == pytest.approx(2.0)


def test_compute_pnl_without_exec_col_is_unchanged():
    weights = pl.DataFrame({
        "date": [dt.date(2024, 1, 3)], "security_id": ["A"], "w": [150.0], "w_eff": [100.0],
        "returns": [0.01], "pnl_exec": [0.02],
    })
    assert compute_pnl(weights, returns_col="returns")["pnl"].item() == pytest.approx(1.0)


def test_compute_pnl_first_day_trades_from_zero_and_null_exec_adds_nothing():
    weights = pl.DataFrame({
        "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 2)], "security_id": ["A", "B"],
        "w": [100.0, -100.0], "w_eff": [None, None], "returns": [0.03, 0.03], "pnl_exec": [0.01, None],
    })
    assert compute_pnl(weights, returns_col="returns", exec_col="pnl_exec")["pnl"].item() == pytest.approx(1.0)


def test_compute_pnl_validates_exec_col():
    weights = pl.DataFrame({
        "date": [dt.date(2024, 1, 2)], "security_id": ["A"],
        "w": [100.0], "w_eff": [None], "returns": [0.01],
    })
    with pytest.raises(PortfolioError, match="Missing execution price column"):
        compute_pnl(weights, exec_col="pnl_exec")

    weights_no_w = pl.DataFrame({
        "date": [dt.date(2024, 1, 2)], "security_id": ["A"],
        "w_eff": [None], "returns": [0.01], "pnl_exec": [0.02],
    })
    with pytest.raises(PortfolioError, match="Missing 'w' column"):
        compute_pnl(weights_no_w, exec_col="pnl_exec")


def test_execution_price_default_is_vwap():
    from app.services.portfolio import EXECUTION_PRICE
    assert EXECUTION_PRICE == "vwap"


def test_execution_price_toggle_close_ignores_vwap(monkeypatch):
    import asyncio
    from pathlib import Path
    from unittest import mock
    from alpha_dsl import OperatorRegistry, compile_alpha
    from alpha_dsl.yaml_catalog import load_catalog_dir
    from alpha_engine.iceberg_reader import LoadProvenance
    from app.services import backtest as backtest_mod
    from app.services.backtest import BacktestService
    from app.services.is_window import resolve_is_window

    monkeypatch.setattr(backtest_mod, "EXECUTION_PRICE", "close")

    days = [dt.date(2010, 1, 1) + dt.timedelta(days=i) for i in range(5000)]
    window = resolve_is_window(days[-1], days, 0)
    book = 20_000_000.0
    i0 = days.index(window.is_start_date) + 10
    d0, d1, d2 = days[i0], days[i0 + 1], days[i0 + 2]

    ret_map = {
        d0: {"A": 0.01, "B": -0.01},
        d1: {"A": 0.05, "B": -0.01},
        d2: {"A": 0.02, "B": -0.01},
    }
    field_rows = [
        (d, s, 100.0, 50.0, ret_map[d][s])
        for d in (d0, d1, d2) for s in ("A", "B")
    ]
    fields_df = pl.DataFrame(
        field_rows,
        schema=["date", "security_id", "close", "vwap", "returns"],
        orient="row",
    ).with_columns(pl.lit(1.0).alias("__basis_price"), pl.lit(1.0).alias("__basis_split"))
    memb_rows = [(d, s, True) for d in days for s in ("A", "B")]
    memb_df = pl.DataFrame(memb_rows, schema=["date", "security_id", "in_top3000"], orient="row")

    artifact = compile_alpha(
        "returns", alpha_id="t", field_catalog=load_catalog_dir(Path("configs/fields")),
        operator_registry=OperatorRegistry(),
    ).to_dict()
    settings = validate_settings({
        "neutralization": "none", "pasteurize": "on", "truncation": 0.0, "decay": 0,
        "book_size": book, "test_period_years": 0,
    })

    captured_fields_needed = []

    def fake_load_fields(catalog, fields_needed, *args, **kwargs):
        captured_fields_needed.extend(fields_needed)
        return fields_df, LoadProvenance("b1", {})

    async def _no_progress(_p, _s):
        return None

    with mock.patch("app.services.backtest.load_fields", side_effect=fake_load_fields), \
         mock.patch("app.services.backtest.load_universe_membership", return_value=memb_df), \
         mock.patch("app.services.backtest.compute_pnl", wraps=compute_pnl) as spy_compute_pnl:
        _m, weights, pnl_df, _p, _mm, _d, *_rest = asyncio.run(BacktestService()._run_window(
            artifact=artifact, resolved_settings=settings, window=window, all_days=days,
            build_id=None, catalog=None, update_progress=_no_progress,
        ))

    assert "vwap" not in captured_fields_needed

    spy_compute_pnl.assert_called_once()
    _, call_kwargs = spy_compute_pnl.call_args
    assert call_kwargs.get("exec_col") is None

    pnl = dict(zip(pnl_df["date"].to_list(), pnl_df["pnl"].to_list()))
    expected_pnl_d2 = (
        weights.filter(pl.col("date") == d2)
        .select((pl.col("w_eff") * pl.col("returns")).sum())
        .item()
    )
    assert pnl[d2] == pytest.approx(expected_pnl_d2)
    traded_d2 = weights.filter(pl.col("date") == d2).select((pl.col("w") - pl.col("w_eff")).abs().sum()).item()
    assert traded_d2 > 0


def test_backtest_vwap_missing_exec_col_raises_portfolio_error():
    import asyncio
    from pathlib import Path
    from unittest import mock
    from alpha_dsl import OperatorRegistry, compile_alpha
    from alpha_dsl.yaml_catalog import load_catalog_dir
    from alpha_engine.iceberg_reader import LoadProvenance
    from app.services.backtest import BacktestService
    from app.services.is_window import resolve_is_window

    days = [dt.date(2010, 1, 1) + dt.timedelta(days=i) for i in range(5000)]
    window = resolve_is_window(days[-1], days, 0)
    i0 = days.index(window.is_start_date) + 10
    d0 = days[i0]

    fields_df = pl.DataFrame(
        [(d0, "A", 0.01)],
        schema=["date", "security_id", "returns"],
        orient="row",
    ).with_columns(pl.lit(1.0).alias("__basis_price"), pl.lit(1.0).alias("__basis_split"))
    memb_df = pl.DataFrame([(d0, "A", True)], schema=["date", "security_id", "in_top3000"], orient="row")

    artifact = compile_alpha(
        "returns", alpha_id="t", field_catalog=load_catalog_dir(Path("configs/fields")),
        operator_registry=OperatorRegistry(),
    ).to_dict()
    settings = validate_settings({
        "neutralization": "none", "pasteurize": "on", "truncation": 0.0, "decay": 0,
        "book_size": 20_000_000.0, "test_period_years": 0,
    })

    async def _no_progress(_p, _s):
        return None

    with mock.patch("app.services.backtest.load_fields", return_value=(fields_df, LoadProvenance("b1", {}))), \
         mock.patch("app.services.backtest.load_universe_membership", return_value=memb_df):
        with pytest.raises(PortfolioError, match="EXECUTION_PRICE = vwap nhưng thiếu cột close / vwap"):
            asyncio.run(BacktestService()._run_window(
                artifact=artifact, resolved_settings=settings, window=window, all_days=days,
                build_id=None, catalog=None, update_progress=_no_progress,
            ))


