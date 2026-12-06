from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
EVENT = ROOT / "analytics" / "dbt" / "models" / "standardize" / "event"
TEXT = (EVENT / "std_ev_merger_acquisition.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((EVENT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ev_merger_acquisition"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_model_reads_the_two_actions_the_spec_maps() -> None:
    assert "sharadar_action_rows(['acquisitionby', 'mergerfrom'])" in TEXT


def test_counterparty_name_is_the_key_because_the_symbol_is_often_missing() -> None:
    assert "coalesce(contra_name, contra_symbol) as counterparty_name" in TEXT
    assert "key_cols=['security_id', 'event_date', 'counterparty_name']" in TEXT
    assert "fingerprint_cols=['event_type', 'counterparty_symbol']" in TEXT
    assert "not_null" not in (COLUMNS["counterparty_symbol"].get("data_tests") or [])


def test_event_type_says_which_side_the_security_is_on() -> None:
    assert "'acquired_by'" in TEXT and "'merged_from'" in TEXT
    values = next(
        t["accepted_values"]["values"] for t in COLUMNS["event_type"]["data_tests"]
        if isinstance(t, dict) and "accepted_values" in t
    )
    assert sorted(values) == ["acquired_by", "merged_from"]


def test_first_version_is_anchored_on_the_event_date_not_on_run_date() -> None:
    assert "first_known_from_expr='event_date'" in TEXT
    assert "first_known_from_is_system_time" not in TEXT
    assert "order_by=sharadar_order_by()" not in TEXT


def test_schema_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "event_date", "counterparty_name", "known_from"] in combos
