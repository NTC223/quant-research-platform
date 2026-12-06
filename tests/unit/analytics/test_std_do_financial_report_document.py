from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DOCUMENTATION = ROOT / "analytics" / "dbt" / "models" / "standardize" / "documentation"
TEXT = (DOCUMENTATION / "std_do_financial_report_document.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((DOCUMENTATION / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_do_financial_report_document"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_model_is_one_declarative_call() -> None:
    assert "std_fundamentals_model(" in TEXT
    assert "'report_dimension': 'dimension'" in TEXT
    assert "symbol" not in TEXT


def test_known_from_is_the_real_filing_date_not_an_assumed_lag() -> None:
    assert "filing_lag_days" not in TEXT
    assert "assumed_filing_lag" not in TEXT
    values = next(
        t["accepted_values"]["values"] for t in COLUMNS["known_from_basis"]["data_tests"]
        if isinstance(t, dict) and "accepted_values" in t
    )
    assert sorted(values) == ["business_date", "system_time"]


def test_schema_key_and_foreign_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["reporting_security_id", "fiscal_year", "period", "known_from"] in combos
    rel = next(
        t["relationships"] for t in COLUMNS["reporting_security_id"]["data_tests"]
        if isinstance(t, dict) and "relationships" in t
    )
    assert "std_pd_security" in rel["to"]
