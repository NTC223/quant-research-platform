from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
EVENT = ROOT / "analytics" / "dbt" / "models" / "standardize" / "event"
TEXT = (EVENT / "std_ev_symbol_change_event.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((EVENT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ev_symbol_change_event"
)


def test_model_pairs_the_from_and_to_rows_of_one_day() -> None:
    assert "sharadar_action_rows(['tickerchangefrom', 'tickerchangeto'])" in TEXT
    assert "max(case when r.action = 'tickerchangefrom' then r.contra_symbol end) as old_symbol" in TEXT
    assert "max(case when r.action = 'tickerchangeto' then r.contra_symbol end) as new_symbol" in TEXT


def test_sharadar_own_suffix_renames_are_not_symbol_changes() -> None:
    assert "r.contra_symbol = s.symbol" in TEXT
    assert "s.symbol rlike '[0-9]$'" in TEXT
    assert "r.date >= s.last_price_date" in TEXT
    assert "left anti join sharadar_renames" in TEXT


def test_version_chain_key() -> None:
    assert "key_cols=['security_id', 'change_date']" in TEXT
    assert "fingerprint_cols=['old_symbol', 'new_symbol']" in TEXT
    assert "order_by=sharadar_order_by()" not in TEXT


def test_schema_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "change_date", "known_from"] in combos
