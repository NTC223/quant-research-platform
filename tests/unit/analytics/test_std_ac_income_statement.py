from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
ACCOUNTING = ROOT / "analytics" / "dbt" / "models" / "standardize" / "accounting"
TEXT = (ACCOUNTING / "std_ac_income_statement.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((ACCOUNTING / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ac_income_statement"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}

AS_REPORTED = {
    "revenue": "revenue", "cost_of_revenue": "cor", "gross_profit": "gp",
    "research_and_development_expenses": "rnd", "selling_general_and_administrative_expenses": "sgna",
    "operating_expenses": "opex", "operating_income": "opinc", "interest_expense": "intexp",
    "ebit": "ebit", "ebitda": "ebitda", "income_before_tax": "ebt", "income_tax_expense": "taxexp",
    "net_income_consolidated": "consolinc", "net_income_noncontrolling": "netincnci",
    "net_income": "netinc", "preferred_dividends_impact": "prefdivis", "net_income_common": "netinccmn",
    "net_income_from_discontinued_operations": "netincdis",
}
RAW_BASIS = {
    "eps_basic": "['eps', 'per_share', 'period', 'double']",
    "eps_diluted": "['epsdil', 'per_share', 'period', 'double']",
    "weighted_average_shs_out": "['shareswa', 'share_count', 'period', 'bigint']",
    "weighted_average_shs_out_dil": "['shareswadil', 'share_count', 'period', 'bigint']",
    "dividends_per_share": "['dps', 'per_share', 'period', 'double']",
}


def test_model_is_one_declarative_call() -> None:
    assert "std_fundamentals_model(" in TEXT
    assert "symbol" not in TEXT


def test_as_reported_columns_follow_the_spec_mapping() -> None:
    for target, source in AS_REPORTED.items():
        assert f"'{target}': 'cast({source} as decimal(28,4))'" in TEXT, target


def test_split_adjusted_quantities_go_back_to_raw_basis() -> None:
    for target, spec in RAW_BASIS.items():
        assert f"'{target}': {spec}" in TEXT, target


def test_schema_key_and_foreign_keys() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["reporting_security_id", "fiscal_year", "period", "known_from"] in combos
    for column, target in (("reporting_security_id", "std_pd_security"),):
        rel = next(t["relationships"] for t in COLUMNS[column]["data_tests"] if isinstance(t, dict) and "relationships" in t)
        assert target in rel["to"]
    assert "cik" not in COLUMNS
    assert "symbol" not in COLUMNS


def test_description_warns_that_zero_may_mean_not_reported() -> None:
    assert "không báo cáo" in MODEL["description"]
