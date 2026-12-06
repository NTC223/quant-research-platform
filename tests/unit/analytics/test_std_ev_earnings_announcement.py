from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MACROS = ROOT / "analytics" / "dbt" / "macros"
MACRO_PATH = MACROS / "earnings_announcement_rows.sql"
TEXT = MACRO_PATH.read_text(encoding="utf-8")


def test_macro_exists_and_defines_rows() -> None:
    assert "{% macro earnings_announcement_rows() %}" in TEXT


def test_model_filters_item_2_02_from_the_material_event_table() -> None:
    assert "ref('std_ev_material_event')" in TEXT
    assert "where event_code = 22" in TEXT
    assert "raw_" not in TEXT
    assert "bitemporal_version_chain(" not in TEXT


def test_the_event_carries_no_numbers() -> None:
    for gone in ("eps_actual", "eps_estimated", "revenue_actual", "revenue_estimated", "symbol"):
        assert gone not in TEXT


def test_macro_columns() -> None:
    for col in ("cik", "filing_date as announcement_date", "source_run_date", "known_from", "known_from_basis"):
        assert col in TEXT


def test_model_does_not_reference_fiscal_year_or_period() -> None:
    sql_body = TEXT.lower().split("select", 1)[1]
    assert "fiscal_year" not in sql_body
    assert "period" not in sql_body
