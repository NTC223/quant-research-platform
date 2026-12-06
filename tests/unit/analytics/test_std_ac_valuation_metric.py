from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
ACCOUNTING = ROOT / "analytics" / "dbt" / "models" / "standardize" / "accounting"
TEXT = (ACCOUNTING / "std_ac_valuation_metric.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((ACCOUNTING / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ac_valuation_metric"
)


def test_model_is_declared_through_std_simple_model() -> None:
    assert "std_simple_model(" in TEXT
    assert "source_table='raw_sharadar_daily'" in TEXT


def test_enterprise_value_is_scaled_from_millions_to_units() -> None:
    assert "'enterprise_value': 'cast(ev * 1000000 as decimal(28,4))'" in TEXT


def test_market_cap_is_scaled_from_millions_to_units() -> None:
    assert "'market_cap': 'cast(marketcap * 1000000 as decimal(28,4))'" in TEXT
    assert "vendor_market_cap" not in TEXT


def test_schema_has_market_cap_and_no_vendor_market_cap() -> None:
    col_names = [c["name"] for c in MODEL["columns"]]
    assert "market_cap" in col_names
    assert "vendor_market_cap" not in col_names


def test_schema_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "trade_date", "known_from"] in combos
