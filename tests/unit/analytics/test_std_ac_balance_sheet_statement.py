from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
ACCOUNTING = ROOT / "analytics" / "dbt" / "models" / "standardize" / "accounting"
TEXT = (ACCOUNTING / "std_ac_balance_sheet_statement.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((ACCOUNTING / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ac_balance_sheet_statement"
)

AS_REPORTED = {
    "total_assets": "assets", "current_assets": "assetsc", "non_current_assets": "assetsnc",
    "cash_and_equivalents": "cashneq", "investments": "investments", "investments_current": "investmentsc",
    "investments_non_current": "investmentsnc", "receivables": "receivables", "inventory": "inventory",
    "property_plant_equipment_net": "ppnenet", "goodwill_and_intangibles": "intangibles", "tax_assets": "taxassets",
    "total_liabilities": "liabilities", "current_liabilities": "liabilitiesc",
    "non_current_liabilities": "liabilitiesnc", "payables": "payables", "deferred_revenue": "deferredrev",
    "deposits": "deposits", "total_debt": "debt", "debt_current": "debtc", "debt_non_current": "debtnc",
    "tax_liabilities": "taxliabilities", "equity_parent": "equity", "retained_earnings": "retearn",
    "accumulated_other_comprehensive_income": "accoci",
}


def test_model_is_one_declarative_call_without_raw_basis() -> None:
    assert "std_fundamentals_model(" in TEXT
    assert "raw_basis" not in TEXT
    assert "symbol" not in TEXT


def test_as_reported_columns_follow_the_spec_mapping() -> None:
    assert len(AS_REPORTED) == 25
    for target, source in AS_REPORTED.items():
        assert f"'{target}': 'cast({source} as decimal(28,4))'" in TEXT, target


def test_schema_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["reporting_security_id", "fiscal_year", "period", "known_from"] in combos
