import yaml
from pathlib import Path

import pytest

from pipelines.landing.config import load_yaml, resolve_endpoint

ROOT = Path(__file__).resolve().parents[3]
CONFIG = load_yaml(ROOT / "configs" / "sources" / "data_sources.yaml")
SHARADAR = CONFIG["sources"]["sharadar"]["endpoints"]

FACT_ENDPOINTS_TEN_DAY = ["stocks", "daily", "actions", "events", "sp500"]
FACT_ENDPOINTS_THIRTY_DAY = ["fundamentals", "insiders"]
FACT_ENDPOINTS_SEVENTY_FIVE_DAY = ["holdings_ticker"]
ALL_FACT_ENDPOINTS = FACT_ENDPOINTS_TEN_DAY + FACT_ENDPOINTS_THIRTY_DAY + FACT_ENDPOINTS_SEVENTY_FIVE_DAY
FULL_SNAPSHOT = ["tickers"]


def test_only_sharadar_and_fred_are_configured() -> None:
    assert list(CONFIG["sources"]) == ["sharadar", "fred", "alpaca"]


def test_the_ten_sharadar_endpoints_exist_and_are_enabled() -> None:
    assert sorted(SHARADAR) == sorted(ALL_FACT_ENDPOINTS + FULL_SNAPSHOT + ["funds"])
    assert all(endpoint["enabled"] is True for endpoint in SHARADAR.values())
    assert all(endpoint["path"] == f"/data/{name}" for name, endpoint in SHARADAR.items())


def test_funds_endpoint_pulls_only_the_benchmark() -> None:
    funds = SHARADAR["funds"]
    assert funds["path"] == "/data/funds"
    assert funds["publication"] == {"day_offset": 0, "time_et": "17:30", "cadence": "per_session"}

    benchmark = yaml.safe_load((ROOT / "configs" / "universes" / "universe.yaml").read_text(encoding="utf-8"))["benchmark"]

    inc = resolve_endpoint(funds, "incremental")
    assert inc["scope"] == "filtered_pages"
    assert inc["params"]["ticker"] == benchmark
    assert inc["params"]["format"] == "csv"
    assert inc["params"]["limit"] == 10000
    assert inc["window"] == {"param": "date.gte", "origin_column": "date", "settle_window_days": 10}
    assert inc["page"] == {"sort_column": "ticker"}

    bf = resolve_endpoint(funds, "backfill")
    assert bf["scope"] == "filtered_pages"
    assert bf["params"]["ticker"] == benchmark
    assert bf["params"]["format"] == "csv"
    assert bf["params"]["limit"] == 10000
    assert bf["params"]["date.gte"] == "2016-01-01"
    assert bf["window"] == {"param": "date.gte", "origin_column": "date", "settle_window_days": 10}
    assert bf["page"] == {"sort_column": "ticker"}


@pytest.mark.parametrize("name", ALL_FACT_ENDPOINTS + FULL_SNAPSHOT)
def test_backfill_is_a_ten_year_bulk_file(name: str) -> None:
    resolved = resolve_endpoint(SHARADAR[name], "backfill")

    assert resolved["scope"] == "bulk_file"
    assert resolved["params"] == {"years": 10}


@pytest.mark.parametrize("name", FACT_ENDPOINTS_TEN_DAY)
def test_ten_day_window_tables(name: str) -> None:
    resolved = resolve_endpoint(SHARADAR[name], "incremental")

    assert resolved["scope"] == "filtered_pages"
    assert resolved["window"] == {"param": "date.gte", "origin_column": "date", "settle_window_days": 10}
    assert resolved["page"] == {"sort_column": "ticker"}
    assert resolved["params"] == {"format": "csv", "limit": 10000}


@pytest.mark.parametrize("name", FACT_ENDPOINTS_THIRTY_DAY)
def test_thirty_day_window_tables(name: str) -> None:
    resolved = resolve_endpoint(SHARADAR[name], "incremental")

    assert resolved["scope"] == "filtered_pages"
    assert resolved["window"] == {"param": "date.gte", "origin_column": "date", "settle_window_days": 30}
    assert resolved["page"] == {"sort_column": "ticker"}
    assert resolved["params"] == {"format": "csv", "limit": 10000}


def test_holdings_ticker_uses_a_seventy_five_day_window() -> None:
    resolved = resolve_endpoint(SHARADAR["holdings_ticker"], "incremental")

    assert resolved["scope"] == "filtered_pages"
    assert resolved["window"] == {"param": "date.gte", "origin_column": "date", "settle_window_days": 75}
    assert resolved["page"] == {"sort_column": "ticker"}
    assert resolved["params"] == {"format": "csv", "limit": 10000}


def test_tickers_reloads_in_full_every_day() -> None:
    resolved = resolve_endpoint(SHARADAR["tickers"], "incremental")

    assert resolved["scope"] == "bulk_file"
    assert "window" not in resolved


def test_fred_reads_its_own_runtime_set_with_every_vintage() -> None:
    endpoint = CONFIG["sources"]["fred"]["endpoints"]["series_observations"]

    assert endpoint["scope"] == "macro_series"
    assert endpoint["runtime_set"] == "fred_macro_series"
    assert endpoint["params"]["realtime_start"] == "1776-07-04"
    assert endpoint["params"]["realtime_end"] == "9999-12-31"
    assert endpoint["params"]["series_id"] == "{series_id}"
    assert "windows" not in endpoint
    assert endpoint["vintage_windows"] == {
        "vintage_dates_path": "/series/vintagedates",
        "max_vintages_per_request": 1500,
        "no_vintage_series": ["SP500"],
    }


def test_the_fred_runtime_set_has_the_24_series_of_the_spec() -> None:
    assert CONFIG["runtime_sets"]["fred_macro_series"] == [
        "DFF", "SOFR", "CPIAUCSL", "CPILFESL", "PCEPI", "PCEPILFE", "PPIACO", "GDP", "A191RL1Q225SBEA",
        "UNRATE", "PAYEMS", "ICSA", "RSAFS", "DGS1MO", "DGS3MO", "DGS2", "DGS5", "DGS10", "DGS30",
        "BAMLH0A0HYM2", "BAMLC0A0CM", "VIXCLS", "SP500", "DTWEXBGS",
    ]
