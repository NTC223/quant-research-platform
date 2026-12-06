from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
LOCATION = ROOT / "analytics" / "dbt" / "models" / "standardize" / "location"
TEXT = (LOCATION / "std_lo_exchange_venue.sql").read_text(encoding="utf-8")


def test_model_reads_current_tickers_and_exchange_change_events() -> None:
    assert "source('raw', 'raw_sharadar_tickers')" in TEXT
    assert "source('raw', 'raw_sharadar_actions')" in TEXT
    assert "action in ('exchangefrom', 'exchangeto')" in TEXT


def test_exchange_names_from_actions_come_from_contraname() -> None:
    assert "nullif(nullif(trim(contraname), ''), 'N/A')" in TEXT


def test_schema_declares_pk_tests() -> None:
    doc = yaml.safe_load((LOCATION / "schema.yml").read_text(encoding="utf-8"))
    model = next(m for m in doc["models"] if m["name"] == "std_lo_exchange_venue")
    column = next(c for c in model["columns"] if c["name"] == "exchange_code")
    assert set(column["data_tests"]) == {"not_null", "unique"}
