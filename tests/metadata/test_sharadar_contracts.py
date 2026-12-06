from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = ROOT / "contracts" / "raw" / "sharadar"
TABLE_CONFIGS = ROOT / "configs" / "tables" / "raw"

EXPECTED = {
    "tickers": (28, ["source_table", "permaticker", "ticker"]),
    "stocks": (10, ["ticker", "date"]),
    "funds": (10, ["ticker", "date"]),
    "daily": (10, ["ticker", "date"]),
    "fundamentals": (112, ["ticker", "dimension", "date", "reportperiod"]),
    "actions": (7, ["date", "action", "ticker", "name", "contraticker", "contraname"]),
    "events": (3, ["date", "ticker"]),
    "sp500": (7, ["date", "action", "ticker"]),
    "insiders": (23, ["ticker", "date", "formtype", "ownername", "rownum"]),
    "holdings_ticker": (29, ["date", "ticker"]),
}


def load(table: str) -> dict:
    return yaml.safe_load((CONTRACTS / f"raw_sharadar_{table}.schema.yaml").read_text(encoding="utf-8"))


def test_exactly_the_ten_tables_of_the_spec_have_a_contract() -> None:
    found = sorted(path.name for path in CONTRACTS.glob("*.schema.yaml"))

    assert found == sorted(f"raw_sharadar_{table}.schema.yaml" for table in EXPECTED)


@pytest.mark.parametrize("table", sorted(EXPECTED))
def test_column_count_and_natural_key(table: str) -> None:
    contract = load(table)
    count, key = EXPECTED[table]

    assert len(contract["columns"]) == count
    assert contract["primary_key"] == key
    nullable = {column["name"]: column["nullable"] for column in contract["columns"]}
    assert all(nullable[name] is False for name in key)
    assert all(value is True for name, value in nullable.items() if name not in key)


@pytest.mark.parametrize("table", sorted(EXPECTED))
def test_types_are_never_decimal(table: str) -> None:
    types = {column["type"] for column in load(table)["columns"]}

    assert types <= {"string", "bigint", "double", "date"}


@pytest.mark.parametrize("table", sorted(EXPECTED))
def test_contract_reads_csv_and_carries_mode(table: str) -> None:
    contract = load(table)

    assert contract["payload"]["format"] == "csv"
    assert set(contract["payload"]) <= {"format", "csv_multiline"}
    assert "load_mode" in [column["name"] for column in contract["metadata_columns"]]


@pytest.mark.parametrize("table", sorted(EXPECTED))
def test_table_is_partitioned_by_origin_month_and_uses_scd2_merge(table: str) -> None:
    config = yaml.safe_load((TABLE_CONFIGS / f"raw_sharadar_{table}.yaml").read_text(encoding="utf-8"))

    expected_spec = [] if table == "tickers" else [{"transform": "month", "column": "origin_date"}]
    assert config["partition_strategy"]["spec"] == expected_spec
    assert config["write"]["mode"] == "scd2-merge"


def test_tickers_renames_only_the_reserved_table_column() -> None:
    renamed = [(column["source"], column["name"]) for column in load("tickers")["columns"] if column["source"] != column["name"]]

    assert renamed == [("table", "source_table")]


def test_fundamentals_keeps_every_dimension_and_the_filing_date_column() -> None:
    names = [column["name"] for column in load("fundamentals")["columns"]]

    assert {"dimension", "date", "reportperiod", "calendardate", "lastupdated", "sharesbas", "epsdil"} <= set(names)


def test_stocks_and_funds_have_split_adj_volume() -> None:
    stocks = load("stocks")
    stocks_map = {c["source"]: c["name"] for c in stocks["columns"]}
    assert stocks_map["volume"] == "split_adj_volume"

    funds = load("funds")
    funds_map = {c["source"]: c["name"] for c in funds["columns"]}
    assert funds_map["volume"] == "split_adj_volume"


def test_funds_renames_like_stocks_and_resolves_against_sfp() -> None:
    funds = load("funds")
    col_map = {c["source"]: c["name"] for c in funds["columns"]}
    assert col_map["open"] == "split_adj_open"
    assert col_map["high"] == "split_adj_high"
    assert col_map["low"] == "split_adj_low"
    assert col_map["close"] == "split_adj_close"
    assert col_map["closeadj"] == "close"
    assert col_map["closeunadj"] == "raw_close"
    assert col_map["volume"] == "split_adj_volume"

    assert funds["scd2"]["key"] == ["permaticker", "date"]
    assert funds["scd2"]["resolve"]["source_table"] == ["SFP"]

    actions = load("actions")
    assert actions["scd2"]["resolve"]["source_table"] == ["SEP", "SFP", "SF3B", "SF2", "SF1"]


def test_fred_contract_reads_the_nested_observations_as_strings() -> None:
    contract = yaml.safe_load(
        (ROOT / "contracts" / "raw" / "fred" / "raw_fred_series_observations.schema.yaml").read_text(encoding="utf-8")
    )

    assert contract["payload"] == {"root": "payload.observations", "explode": True}
    types = {column["name"]: column["type"] for column in contract["columns"]}
    assert types == {"series_id": "string", "date": "date", "realtime_start": "date", "realtime_end": "date", "value": "string"}
