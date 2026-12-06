from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
ACCOUNTING = DBT / "models" / "standardize" / "accounting"
TEXT = (ACCOUNTING / "std_ac_cash_flow_statement.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((ACCOUNTING / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ac_cash_flow_statement"
)

AS_REPORTED = {
    "operating_cash_flow": "ncfo", "investing_cash_flow": "ncfi", "financing_cash_flow": "ncff",
    "capital_expenditure": "capex", "net_business_acquisitions": "ncfbus",
    "net_investment_acquisitions": "ncfinv", "net_debt_issuance": "ncfdebt",
    "net_equity_issuance": "ncfcommon", "dividends_paid": "ncfdiv", "fx_effect_on_cash": "ncfx",
    "net_change_in_cash": "ncf", "stock_based_compensation": "sbcomp",
    "depreciation_and_amortization": "depamor",
}


def test_model_is_one_declarative_call_without_raw_basis() -> None:
    assert "std_fundamentals_model(" in TEXT
    assert "raw_basis" not in TEXT
    assert "symbol" not in TEXT


def test_as_reported_columns_follow_the_spec_mapping() -> None:
    assert len(AS_REPORTED) == 13
    for target, source in AS_REPORTED.items():
        assert f"'{target}': 'cast({source} as decimal(28,4))'" in TEXT, target


def test_schema_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["reporting_security_id", "fiscal_year", "period", "known_from"] in combos


def test_capex_sign_test_is_an_error_above_ten_percent_positive() -> None:
    text = (DBT / "tests" / "assert_capex_sign_convention_holds.sql").read_text(encoding="utf-8")
    assert "severity='warn'" not in text
    assert "0.10" in text
    assert "std_ac_cash_flow_statement" in text
