from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT_PATH = ROOT / "scripts" / "dev" / "metadata" / "gen_sharadar_contracts.py"

spec = importlib.util.spec_from_file_location("gen_sharadar_contracts", SCRIPT_PATH)
generator = importlib.util.module_from_spec(spec)
assert spec.loader is not None
sys.modules[spec.name] = generator
spec.loader.exec_module(generator)

TICKERS_SQL = """-- Sharadar table schema: tickers (PostgreSQL)

CREATE TABLE IF NOT EXISTS tickers (
  "table" text NOT NULL,
  permaticker bigint NOT NULL,
  ticker text NOT NULL,
  name text,
  siccode bigint,
  lastupdated date,
  PRIMARY KEY ("table", permaticker, ticker)
);

CREATE INDEX IF NOT EXISTS tickers_ticker_idx ON public.tickers USING btree (ticker);
"""

DAILY_SQL = """CREATE TABLE IF NOT EXISTS daily (
  ticker text NOT NULL,
  date date NOT NULL,
  ev double precision,
  PRIMARY KEY (ticker, date)
);
"""


def test_parse_schema_reads_columns_in_order_and_the_primary_key() -> None:
    columns, primary_key = generator.parse_schema(TICKERS_SQL)

    assert columns == [
        ("table", "text"), ("permaticker", "bigint"), ("ticker", "text"),
        ("name", "text"), ("siccode", "bigint"), ("lastupdated", "date"),
    ]
    assert primary_key == ["table", "permaticker", "ticker"]


def test_parse_schema_ignores_index_statements() -> None:
    columns, _ = generator.parse_schema(TICKERS_SQL)

    assert "tickers_ticker_idx" not in [name for name, _ in columns]


def test_parse_schema_without_a_primary_key_is_an_error() -> None:
    with pytest.raises(ValueError, match="no PRIMARY KEY"):
        generator.parse_schema("CREATE TABLE IF NOT EXISTS x (\n  a text\n);\n")


def test_build_contract_renames_the_reserved_table_column_but_keeps_its_source() -> None:
    columns, primary_key = generator.parse_schema(TICKERS_SQL)

    contract = generator.build_contract("tickers", columns, primary_key)

    first = contract["columns"][0]
    assert first == {"name": "source_table", "source": "table", "type": "string", "nullable": False}
    assert contract["primary_key"] == ["source_table", "permaticker", "ticker"]
    assert contract["payload"] == {"format": "csv"}
    assert contract["target_table"] == "lakehouse.raw.raw_sharadar_tickers"
    assert (contract["source"], contract["source_endpoint"]) == ("sharadar", "tickers")


def test_build_contract_maps_types_and_nullability() -> None:
    columns, primary_key = generator.parse_schema(DAILY_SQL)

    contract = generator.build_contract("daily", columns, primary_key)

    assert contract["columns"] == [
        {"name": "ticker", "source": "ticker", "type": "string", "nullable": False},
        {"name": "date", "source": "date", "type": "date", "nullable": False},
        {"name": "ev", "source": "ev", "type": "double", "nullable": True},
    ]


def test_metadata_columns_match_catalog_schema() -> None:
    columns, primary_key = generator.parse_schema(DAILY_SQL)

    contract = generator.build_contract("daily", columns, primary_key)

    assert [column["name"] for column in contract["metadata_columns"]] == [
        "source", "source_endpoint", "requested_at", "landing_key", "origin_date",
        "permaticker", "attr_hash", "load_mode", "valid_from_run", "valid_to_run",
    ]
    nullables = {col["name"]: col["nullable"] for col in contract["metadata_columns"]}
    assert nullables["valid_to_run"] is True
    assert all(nullable is False for name, nullable in nullables.items() if name != "valid_to_run")


def test_table_config_scd2_merge_partitions_by_origin_date_and_tickers_unpartitioned() -> None:
    config = generator.build_table_config("daily", ["ticker", "date"])

    assert config["table"] == "lakehouse.raw.raw_sharadar_daily"
    assert config["contract"] == "contracts/raw/sharadar/raw_sharadar_daily.schema.yaml"
    assert config["write"] == {"mode": "scd2-merge"}
    assert config["partition_strategy"]["spec"] == [
        {"transform": "month", "column": "origin_date"},
    ]
    assert config["data_profile"]["entity_keys"] == ["ticker"]

    tickers_config = generator.build_table_config("tickers", ["table", "permaticker", "ticker"])
    assert tickers_config["table"] == "lakehouse.raw.raw_sharadar_tickers"
    assert tickers_config["write"] == {"mode": "scd2-merge"}
    assert tickers_config["partition_strategy"]["spec"] == []
