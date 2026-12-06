import pathlib
import re

import yaml

DBT = pathlib.Path(__file__).resolve().parents[3] / "analytics" / "dbt"
STAR = DBT / "models" / "curated" / "star_schema"

EXPECTED = {
    "curated_bridge_index_membership", "curated_dim_company", "curated_dim_corporate_insider",
    "curated_dim_country", "curated_dim_currency", "curated_dim_exchange",
    "curated_dim_financial_report_document", "curated_dim_industry",
    "curated_dim_insider_transaction_type", "curated_dim_listing", "curated_dim_macro_series",
    "curated_dim_market_index", "curated_dim_material_event_item", "curated_dim_sector",
    "curated_dim_security", "curated_dim_security_identifier", "curated_dim_sic_code",
    "curated_fact_alpaca_daily_bar", "curated_fact_balance_sheet", "curated_fact_cash_dividend",
    "curated_fact_cash_flow", "curated_fact_daily_price", "curated_fact_delisting",
    "curated_fact_earnings_announcement", "curated_fact_income_statement",
    "curated_fact_insider_transaction", "curated_fact_institutional_holding_summary",
    "curated_fact_ipo_event", "curated_fact_macro_observation", "curated_fact_material_event",
    "curated_fact_merger_acquisition", "curated_fact_share_count", "curated_fact_spinoff",
    "curated_fact_stock_split", "curated_fact_symbol_change", "curated_fact_valuation_metric",
    "curated_fact_vendor_financial_metric",
}
STANDARDIZE = {p.stem for p in (DBT / "models" / "standardize").rglob("std_*.sql")}


def _sql(path: pathlib.Path) -> str:
    text = re.sub(r"\{#.*?#\}", "", path.read_text(encoding="utf-8"), flags=re.S)
    return "\n".join(line.split("--")[0] for line in text.splitlines())


def test_star_schema_has_exactly_the_37_models() -> None:
    assert {p.stem for p in STAR.glob("*.sql")} == EXPECTED


def test_schema_yml_documents_exactly_the_same_models() -> None:
    models = set()
    for yml_path in STAR.glob("schema*.yml"):
        doc = yaml.safe_load(yml_path.read_text(encoding="utf-8"))
        models.update(m["name"] for m in doc.get("models", []))
    assert models == EXPECTED


def test_every_model_reads_a_standardize_table_that_exists() -> None:
    for path in STAR.glob("*.sql"):
        code = _sql(path)
        refs = set(re.findall(r"ref\('([a-z0-9_]+)'\)", code))
        if path.stem == "curated_fact_earnings_announcement":
            assert "earnings_announcement_rows" in code, path.name
            continue
        assert refs, path.name
        allowed = STANDARDIZE | {"seed_sec_8k_item"}
        assert refs <= allowed, (path.name, refs - allowed)


def test_no_model_uses_the_display_symbol_or_a_figi_as_a_key() -> None:
    for path in STAR.glob("*.sql"):
        code = _sql(path)
        assert "share_class_figi" not in code, path.name
        assert not re.search(r"resolve_security_at\(\s*'\w+'\s*,\s*'symbol'", code), path.name
        assert "latest_known_flag" not in code, path.name
        for keys in re.findall(r"version_chain\(\[(.*?)\]\)", code, flags=re.S):
            assert "'symbol'" not in keys, path.name


def test_star_schema_is_enabled() -> None:
    project = yaml.safe_load((DBT / "dbt_project.yml").read_text(encoding="utf-8"))
    curated = project["models"]["alpha_lakehouse_dbt"]["curated"]
    assert curated.get("star_schema", {}).get("+enabled", True) is True
