from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
EVENT = ROOT / "analytics" / "dbt" / "models" / "standardize" / "event"
TEXT = (EVENT / "std_ev_spinoff.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((EVENT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ev_spinoff"
)


def test_model_pairs_the_ratio_and_value_rows_of_one_spinoff() -> None:
    assert "sharadar_action_rows(['spinoff', 'spinoffdividend'])" in TEXT
    assert "max(case when action = 'spinoff' then value end) as spinoff_ratio" in TEXT
    assert "max(case when action = 'spinoffdividend' then value end) as spinoff_value_per_share" in TEXT
    assert "group by security_id, date, contra_symbol, run_date, mode" in TEXT


def test_version_chain_key() -> None:
    assert "key_cols=['security_id', 'spinoff_date', 'spunoff_symbol']" in TEXT
    assert "fingerprint_cols=['spunoff_name', 'spinoff_ratio', 'spinoff_value_per_share']" in TEXT
    assert "first_known_from_expr='spinoff_date'" in TEXT
    assert "order_by=sharadar_order_by()" not in TEXT


def test_schema_key_and_basis_warning() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "spinoff_date", "spunoff_symbol", "known_from"] in combos
    assert "chưa xác định" in MODEL["description"]
