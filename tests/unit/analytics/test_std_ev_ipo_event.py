from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
EVENT = ROOT / "analytics" / "dbt" / "models" / "standardize" / "event"
TEXT = (EVENT / "std_ev_ipo_event.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((EVENT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ev_ipo_event"
)


def test_model_is_one_declarative_call_on_listed_actions() -> None:
    assert TEXT.count("{{") == 2, "chỉ được có khối config và một lời gọi macro"
    assert "std_simple_model(" in TEXT
    assert "source_table='raw_sharadar_actions'" in TEXT
    assert "where=\"action = 'listed'\"" in TEXT
    assert "resolve='SEP'" in TEXT
    assert "resolve_window" not in TEXT
    assert "where false" not in TEXT.lower()


def test_key_and_vendor_market_cap() -> None:
    assert "key_cols=['security_id', 'listing_date']" in TEXT
    assert "'listing_date': 'date'" in TEXT
    assert "'vendor_market_cap': 'cast(value * 1000000 as decimal(28,4))'" in TEXT


def test_schema_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "listing_date", "known_from"] in combos
