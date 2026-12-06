import datetime as dt
import polars as pl
import pytest

from app.services.result_writer import build_result_row
from app.services.metrics import Metrics
from app.services.is_window import ISWindow
from app.services.settings_validation import ResolvedSettings
from alpha_engine.iceberg_reader import LoadProvenance


def _run() -> dict:
    metrics = Metrics(
        returns=0.25,
        volatility=0.15,
        sharpe=1.67,
        max_drawdown=-0.08,
        turnover=0.20,
        fitness=1.80,
        margin=0.015,
        win_rate=0.54,
        long_count=2,
        short_count=2,
    )
    is_gate_checks = [
        {"name": "Sharpe", "status": "PASS", "value": 1.67, "cutoff": 1.25, "message": "OK"},
        {"name": "Fitness", "status": "PASS", "value": 1.80, "cutoff": 1.0, "message": "OK"},
    ]
    window = ISWindow(
        anchor_date=dt.date(2024, 1, 15),
        is_start_date=dt.date(2017, 1, 15),
        is_end_date=dt.date(2022, 1, 15),
        test_start_date=dt.date(2021, 1, 15),
    )
    settings = ResolvedSettings(
        delay=1,
        decay=0,
        truncation=0.08,
        neutralization="market",
        pasteurize="on",
        nan_handling="off",
        book_size=20_000_000.0,
        test_period_years=1,
    )
    provenance = LoadProvenance(
        data_build_id="2026-08-30-v1",
        source_snapshot_ids={"curated.curated_fields_price_daily": 123456789},
    )
    dates = [dt.date(2022, 1, 13), dt.date(2022, 1, 14), dt.date(2022, 1, 15)]
    pnl_df = pl.DataFrame({
        "date": dates,
        "pnl": [1000.0, 2000.0, -500.0],
    })
    weights_df = pl.DataFrame([
        {"date": dt.date(2022, 1, 13), "security_id": "AAPL", "w": 5_000_000.0},
        {"date": dt.date(2022, 1, 13), "security_id": "MSFT", "w": -5_000_000.0},
        {"date": dt.date(2022, 1, 14), "security_id": "AAPL", "w": 6_000_000.0},
        {"date": dt.date(2022, 1, 14), "security_id": "MSFT", "w": -6_000_000.0},
        {"date": dt.date(2022, 1, 15), "security_id": "AAPL", "w": 4_000_000.0},
        {"date": dt.date(2022, 1, 15), "security_id": "MSFT", "w": -4_000_000.0},
        {"date": dt.date(2022, 1, 15), "security_id": "GOOG", "w": 0.0},
    ])
    train_metrics = Metrics(
        returns=0.20,
        volatility=0.14,
        sharpe=1.42,
        max_drawdown=-0.07,
        turnover=0.18,
        fitness=1.50,
        margin=0.012,
        win_rate=0.52,
        long_count=2,
        short_count=2,
    )
    test_metrics = Metrics(
        returns=0.30,
        volatility=0.16,
        sharpe=1.87,
        max_drawdown=-0.09,
        turnover=0.22,
        fitness=2.10,
        margin=0.018,
        win_rate=0.56,
        long_count=2,
        short_count=2,
    )

    return {
        "metrics": metrics,
        "is_gate_checks": is_gate_checks,
        "is_gate_pass": True,
        "window": window,
        "settings_resolved": settings,
        "provenance": provenance,
        "pnl_df": pnl_df,
        "weights_df": weights_df,
        "subuniverse_sharpe": 1.45,
        "train_test": (train_metrics, test_metrics),
        "yearly": {2021: train_metrics, 2022: test_metrics},
        "two_year_sharpe": 1.60,
        "book_size": 20_000_000.0,
        "dsl_version": "1.0.0",
        "operator_registry_version": "1.0.0",
        "catalog_version": "1.0.0",
    }


def test_all_spec_columns_exist_on_model() -> None:
    from app.db.run_result import WRITABLE

    cols = set(WRITABLE)
    required = {
        "fitness", "margin", "train_test_metrics", "yearly_metrics",
        "weight_distribution", "subuniverse_sharpe", "is_gate",
        "sharpe", "mdd", "hitrate", "returns", "volatility", "turnover",
        "daily_returns", "positions",
    }
    assert required <= cols, f"thiếu: {sorted(required - cols)}"


def test_payload_omits_dropped_columns() -> None:
    row = build_result_row(**_run())
    assert "equity_curve" not in row
    assert "fitness_rating" not in row
    assert "is_gate_pass" not in row
    assert "total_trades" not in row


def test_daily_returns_stores_dates_alongside_values() -> None:
    row = build_result_row(**_run())
    assert set(row["daily_returns"]) == {"dates", "values", "turnover"}


def test_positions_stores_last_day_snapshot_only() -> None:
    row = build_result_row(**_run())
    assert isinstance(row["positions"], dict)
    assert len(row["positions"]) <= 3000


def test_daily_turnover_chart_uses_traded_df() -> None:
    from app.services.result_writer import _daily_turnover
    dates = ["2022-01-13", "2022-01-14", "2022-01-15"]
    traded_df = pl.DataFrame({
        "date": [dt.date(2022, 1, 13), dt.date(2022, 1, 14), dt.date(2022, 1, 15)],
        "traded": [2_000_000.0, 1_000_000.0, 3_000_000.0],
    })
    book = 20_000_000.0
    to = _daily_turnover(None, dates, book, traded_df=traded_df)
    assert to[0] == pytest.approx(0.1)
    assert to[1] == pytest.approx(0.05)
    assert to[2] == pytest.approx(0.15)

