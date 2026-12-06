from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
EVENT = ROOT / "analytics" / "dbt" / "models" / "standardize" / "event"
TEXT = (EVENT / "std_ev_stock_split.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((EVENT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ev_stock_split"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_only_the_split_action_is_read() -> None:
    assert "sharadar_action_rows(['split'])" in TEXT
    assert "symbol" not in TEXT


def test_ratio_is_value_over_one() -> None:
    assert "cast(value as double) as numerator" in TEXT
    assert "cast(1 as double) as denominator" in TEXT


def test_version_chain_is_anchored_on_the_effective_date() -> None:
    assert "key_cols=['security_id', 'split_effective_date']" in TEXT
    assert "fingerprint_cols=['numerator', 'denominator']" in TEXT
    assert "first_known_from_expr='split_effective_date'" in TEXT
    assert "order_by=sharadar_order_by()" not in TEXT


def test_schema_key_and_foreign_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "split_effective_date", "known_from"] in combos
    rel = next(t["relationships"] for t in COLUMNS["security_id"]["data_tests"] if isinstance(t, dict) and "relationships" in t)
    assert "std_pd_security" in rel["to"]
