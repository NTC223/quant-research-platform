from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
PROPERTY = DBT / "models" / "standardize" / "property"
TEXT = (PROPERTY / "std_pr_institutional_holding_summary.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((PROPERTY / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_pr_institutional_holding_summary"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}

PREFIXES = {
    "share": "shr", "call": "cll", "put": "put", "warrant": "wnt",
    "debt": "dbt", "preferred": "prf", "fund": "fnd", "unidentified": "und",
}


def test_model_is_one_declarative_call() -> None:
    assert TEXT.count("{{") == 2, "chỉ được có khối config và một lời gọi macro"
    assert "std_simple_model(" in TEXT
    assert "source_table='raw_sharadar_holdings_ticker'" in TEXT
    assert "key_cols=['security_id', 'quarter_end_date']" in TEXT
    assert "resolve='SEP'" in TEXT
    assert "resolve_window" not in TEXT


def test_units_and_values_are_scaled_to_whole_units_and_dollars() -> None:
    for target, source in PREFIXES.items():
        assert f"'{target}_holders': '{source}holders'" in TEXT, target
        assert f"'{target}_units': 'cast(round({source}units * 1000) as bigint)'" in TEXT, target
        assert f"'{target}_value': 'cast({source}value * 1000000 as decimal(28,4))'" in TEXT, target
    assert "'total_value': 'cast(totalvalue * 1000000 as decimal(28,4))'" in TEXT
    assert "'percent_of_total': 'percentoftotal'" in TEXT


def test_known_from_is_quarter_end_plus_60_days_and_labelled_as_an_assumption() -> None:
    assert "known_from_expr='date_add(quarter_end_date, 60)'" in TEXT
    assert "first_known_from_roll_calendar='FED'" in TEXT
    assert "first_known_from_basis_label='assumed_filing_lag'" in TEXT
    assert "45" not in TEXT
    values = next(
        t["accepted_values"]["values"] for t in COLUMNS["known_from_basis"]["data_tests"]
        if isinstance(t, dict) and "accepted_values" in t
    )
    assert sorted(values) == ["assumed_filing_lag", "business_date", "system_time"]


def test_the_quarter_in_progress_is_filtered_out() -> None:
    assert "where='date_add(date, 60) <= run_date'" in TEXT
    guard = (DBT / "tests" / "assert_holding_summary_has_no_partial_quarter.sql").read_text(encoding="utf-8")
    assert "date_add(quarter_end_date, 60) > source_run_date" in guard


def test_schema_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "quarter_end_date", "known_from"] in combos
