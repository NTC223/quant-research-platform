from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
EVENT = DBT / "models" / "standardize" / "event"
TEXT = (EVENT / "std_ev_delisting_event.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((EVENT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ev_delisting_event"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_model_reads_all_four_delisting_actions() -> None:
    assert (
        "sharadar_action_rows(['delisted', 'regulatorydelisting', 'voluntarydelisting', 'bankruptcyliquidation'])"
    ) in TEXT
    assert "symbol" not in TEXT


def test_same_day_rows_collapse_into_one_event_with_a_reason() -> None:
    assert "group by security_id, date, run_date, mode" in TEXT
    for reason in ("'bankruptcy_liquidation'", "'regulatory'", "'voluntary'", "'unspecified'"):
        assert reason in TEXT, reason
    values = next(
        t["accepted_values"]["values"] for t in COLUMNS["delisting_reason"]["data_tests"]
        if isinstance(t, dict) and "accepted_values" in t
    )
    assert sorted(values) == ["bankruptcy_liquidation", "regulatory", "unspecified", "voluntary"]


def test_version_chain_key() -> None:
    assert "key_cols=['security_id', 'delisted_date']" in TEXT
    assert "fingerprint_cols=['delisting_reason', 'vendor_market_cap']" in TEXT
    assert "order_by=sharadar_order_by()" not in TEXT


def test_security_is_a_hard_foreign_key_and_the_orphan_guard_is_gone() -> None:
    rel = next(t["relationships"] for t in COLUMNS["security_id"]["data_tests"] if isinstance(t, dict) and "relationships" in t)
    assert "std_pd_security" in rel["to"]
    assert not (DBT / "tests" / "assert_delisting_event_orphan_count.sql").exists()


def test_schema_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "delisted_date", "known_from"] in combos
