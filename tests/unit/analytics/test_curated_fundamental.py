import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
INTERNAL = DBT / "models" / "curated" / "_internal"
STATEMENT = (DBT / "macros" / "fam_statement_body.sql").read_text(encoding="utf-8")
FUNDAMENTAL = (DBT / "macros" / "fam_fundamental_body.sql").read_text(encoding="utf-8")
FUNDAMENTAL_MODEL = (INTERNAL / "__fam_fundamental.sql").read_text(encoding="utf-8")
PERIODIC_MODEL = (INTERNAL / "__fam_statement_periodic.sql").read_text(encoding="utf-8")
SHARES_MODEL = (INTERNAL / "__fam_share_count_periodic.sql").read_text(encoding="utf-8")
PROJECT = yaml.safe_load((DBT / "dbt_project.yml").read_text(encoding="utf-8"))

REMOVED_LEGACY_COLUMNS = [
    "other_payables", "accrued_expenses", "common_stock", "preferred_stock", "cash_and_cash_equivalents",
    "short_term_investments", "net_receivables", "prepaids", "tax_payables", "treasury_stock",
    "net_income_deductions", "other_expenses", "account_payables", "capital_lease_obligations",
    "common_dividends_paid", "common_stock_repurchased", "effect_of_forex_changes_on_cash",
]
FIELDS = [
    "revenue", "cogs", "gross_profit", "rd_expense", "sga_expense", "operating_income", "interest_expense",
    "pretax_income", "income_tax", "net_income", "net_income_common", "ebitda", "depreciation",
    "eps_basic", "eps_diluted", "shares_basic", "shares_diluted",
    "total_assets", "current_assets", "cash_equivalents", "receivables", "inventories", "non_current_assets",
    "pp_and_e", "intangibles", "total_liabilities", "current_liabilities", "accounts_payable",
    "short_term_debt", "long_term_debt", "total_equity", "common_equity", "retained_earnings",
    "shares_outstanding",
    "cfo", "cfi", "cff", "capex", "depreciation_cf", "stock_based_comp", "dividends_paid",
    "net_change_cash", "free_cash_flow",
    "operating_expense", "ebit", "non_current_liabilities", "income_before_extraordinary", "cash",
    "sales_per_share",
]


def _sql(text: str) -> str:
    text = re.sub(r"\{#.*?#\}", "", text, flags=re.S)
    return "\n".join(line.split("--")[0] for line in text.splitlines())


def test_models_are_enabled() -> None:
    internal = PROJECT["models"]["alpha_lakehouse_dbt"]["curated"].get("_internal", {})
    for name in ("__fam_statement_periodic", "__fam_share_count_periodic", "__fam_fundamental"):
        assert internal.get("+enabled", True) is True or internal.get(name, {}).get("+enabled") is True, name


def test_statement_periodic_drops_annual_rows() -> None:
    assert STATEMENT.count("where period in ('Q1', 'Q2', 'Q3', 'Q4')") == 3


def test_statements_are_joined_as_of_each_version_point() -> None:
    assert "version_points as (" in STATEMENT
    assert "and v.known_from <= vp.known_from" in STATEMENT
    assert "order by v.known_from desc" in STATEMENT


def test_statement_versions_merge_on_period_end_date() -> None:
    assert "partition by vp.reporting_security_id, vp.fiscal_year, vp.period, vp.period_end_date, vp.known_from" in STATEMENT
    assert "join {{ document_rel }} doc" in STATEMENT
    assert "and doc.known_from <= vp.known_from" in STATEMENT
    assert "order by doc.known_from desc" in STATEMENT
    assert "and b.period_end_date = i.period_end_date" in STATEMENT
    assert "and c.period_end_date = i.period_end_date" in STATEMENT


def test_duplicate_reporting_securities_are_resolved_deterministically() -> None:
    assert "partition by s.security_id" in STATEMENT
    assert "j.first_own_known_from is null" in STATEMENT
    assert "j.known_from < j.first_own_known_from" in STATEMENT
    assert "partition by j.security_id, j.period_end_date, j.known_from" in STATEMENT
    assert "partition by j.security_id, j.observation_date, j.known_from" in STATEMENT
    assert "case when j.reporting_security_id = j.security_id then 0 else 1 end" in STATEMENT


def test_statements_fan_out_to_every_universe_security_of_the_company() -> None:
    assert re.search(r"on\s+s\.cik\s*=\s*m\.cik", STATEMENT)
    assert re.search(r"on\s+s\.cik\s*=\s*o\.cik", STATEMENT)
    assert "is_universe_candidate" not in STATEMENT


def test_split_basis_comes_from_the_price_family_not_from_the_event_table() -> None:
    assert "std_ev_stock_split" not in _sql(STATEMENT)
    assert STATEMENT.count("where split is not null and split > 0") == 2
    assert "price_rel=ref('__fam_price')" in PERIODIC_MODEL
    assert "price_rel=ref('__fam_price')" in SHARES_MODEL


def test_per_share_values_are_anchored_at_period_end_and_share_count_at_filing() -> None:
    assert "se.ex_date > e.period_end_date" in STATEMENT
    assert "se.ex_date > e.filing_date" in STATEMENT
    assert "e.eps_diluted * b.split_factor_after_anchor" in STATEMENT
    assert "e.weighted_average_shs_out_dil / b.split_factor_after_anchor" in STATEMENT
    assert "e.outstanding_shares / b.split_factor_after_anchor" in STATEMENT


def test_fundamental_rolls_per_share_values_to_the_basis_of_the_date() -> None:
    assert "i.eps_diluted_adj / p.split_adj_factor" in FUNDAMENTAL
    assert "i.eps_basic_adj / p.split_adj_factor" in FUNDAMENTAL
    assert "i.shares_basic_adj * p.split_adj_factor" in FUNDAMENTAL
    assert "i.shares_diluted_adj * p.split_adj_factor" in FUNDAMENTAL
    assert "sh.shares_outstanding_adj * p.split_adj_factor" in FUNDAMENTAL


def test_fundamental_joins_by_security_never_by_symbol() -> None:
    assert not re.search(r"\bsymbol\b", _sql(FUNDAMENTAL))
    assert FUNDAMENTAL.count("key_cols=['security_id']") == 2
    assert "period_col='period_end_date'" in FUNDAMENTAL
    assert "period_col='observation_date'" in FUNDAMENTAL


def test_fundamental_reads_totals_directly() -> None:
    sql = _sql(FUNDAMENTAL) + _sql(STATEMENT)
    for column in REMOVED_LEGACY_COLUMNS:
        assert not re.search(rf"\b{column}\b", sql), column
    assert "std_ac_owner_earnings" not in sql


def test_free_cash_flow_follows_the_sign_of_net_capex() -> None:
    assert "i.operating_cash_flow + i.capital_expenditure" in FUNDAMENTAL
    assert "abs(" not in _sql(FUNDAMENTAL)


def test_fundamental_exposes_exactly_the_catalog_fields() -> None:
    select = _sql(FUNDAMENTAL)[_sql(FUNDAMENTAL).rindex("\nselect"):]
    renamed = re.findall(r"\bas ([a-z_0-9]+),?\s*$", select, flags=re.M)
    passthrough = re.findall(r"^\s+i\.([a-z_0-9]+),\s*$", select, flags=re.M)
    assert len(FIELDS) == 49
    assert (set(renamed) | set(passthrough)) - {
        "known_from", "loaded_at", "statement_period_end_date", "share_factor"
    } == set(FIELDS)


def test_fundamental_model_calls_the_shared_body_with_the_real_relations() -> None:
    assert "{% macro fam_fundamental_body(statement_rel, share_count_rel, spine_rel, price_rel) %}" in FUNDAMENTAL
    model = _sql(FUNDAMENTAL_MODEL)
    assert "fam_fundamental_body(" in model
    assert "statement_rel=ref('__fam_statement_periodic')" in model
    assert "share_count_rel=ref('__fam_share_count_periodic')" in model
    assert "spine_rel=ref('__spine_daily')" in model
    assert "price_rel=ref('__fam_price')" in model
    assert "collapse_asof" not in model
    assert "ref(" not in _sql(FUNDAMENTAL)
