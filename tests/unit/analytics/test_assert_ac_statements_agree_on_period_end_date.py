from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[3]
TEST_SQL = ROOT / "analytics" / "dbt" / "tests" / "assert_ac_statements_agree_on_period_end_date.sql"
MODELS = ROOT / "analytics" / "dbt" / "models" / "standardize"


def test_singular_test_is_removed_due_to_s15_structural_guarantee() -> None:
    assert not TEST_SQL.exists()


def test_period_end_date_is_centralized_in_document_not_in_statements() -> None:
    doc_schema = yaml.safe_load((MODELS / "documentation" / "schema.yml").read_text(encoding="utf-8"))
    doc_model = next(m for m in doc_schema["models"] if m["name"] == "std_do_financial_report_document")
    doc_cols = [c["name"] for c in doc_model.get("columns", [])]
    assert "period_end_date" in doc_cols

    ac_schema = yaml.safe_load((MODELS / "accounting" / "schema.yml").read_text(encoding="utf-8"))
    for model_name in ("std_ac_income_statement", "std_ac_balance_sheet_statement", "std_ac_cash_flow_statement"):
        model = next(m for m in ac_schema["models"] if m["name"] == model_name)
        statement_cols = [c["name"] for c in model.get("columns", [])]
        assert "period_end_date" not in statement_cols, f"{model_name} không được chứa period_end_date (S15)"


def test_statements_and_document_share_composite_key() -> None:
    expected_key = ["reporting_security_id", "fiscal_year", "period", "known_from"]
    doc_schema = yaml.safe_load((MODELS / "documentation" / "schema.yml").read_text(encoding="utf-8"))
    doc_model = next(m for m in doc_schema["models"] if m["name"] == "std_do_financial_report_document")
    doc_combo = next(
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in doc_model.get("data_tests", [])
        if isinstance(t, dict) and "dbt_utils.unique_combination_of_columns" in t
    )
    assert doc_combo == expected_key

    ac_schema = yaml.safe_load((MODELS / "accounting" / "schema.yml").read_text(encoding="utf-8"))
    for model_name in ("std_ac_income_statement", "std_ac_balance_sheet_statement", "std_ac_cash_flow_statement"):
        model = next(m for m in ac_schema["models"] if m["name"] == model_name)
        combo = next(
            t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
            for t in model.get("data_tests", [])
            if isinstance(t, dict) and "dbt_utils.unique_combination_of_columns" in t
        )
        assert combo == expected_key, f"{model_name} key không khớp"

