from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
EVENT = ROOT / "analytics" / "dbt" / "models" / "standardize" / "event"
TEXT = (EVENT / "std_ev_cash_dividend.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((EVENT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ev_cash_dividend"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_model_reads_dividend_actions_through_the_shared_macro() -> None:
    assert "sharadar_action_rows(['dividend'])" in TEXT
    assert "symbol" not in TEXT


def test_version_chain_is_anchored_on_the_ex_date() -> None:
    assert "key_cols=['security_id', 'ex_dividend_date']" in TEXT
    assert "first_known_from_expr='ex_dividend_date'" in TEXT
    assert "order_by=sharadar_order_by()" not in TEXT


def test_columns_legacy_source_had_and_sharadar_lacks_are_gone() -> None:
    for gone in ("record_date", "payment_date", "declaration_date", "frequency"):
        assert gone not in TEXT
        assert gone not in COLUMNS


def test_schema_key_and_foreign_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "ex_dividend_date", "known_from"] in combos
    rel = next(t["relationships"] for t in COLUMNS["security_id"]["data_tests"] if isinstance(t, dict) and "relationships" in t)
    assert "std_pd_security" in rel["to"]
