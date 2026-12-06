import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
INTERNAL = DBT / "models" / "curated" / "_internal"
TTM = (DBT / "macros" / "fam_ttm_body.sql").read_text(encoding="utf-8")
EARNINGS = (DBT / "macros" / "fam_earnings_body.sql").read_text(encoding="utf-8")
GROUP = (DBT / "macros" / "fam_group_body.sql").read_text(encoding="utf-8")
RATIOS = (DBT / "macros" / "fam_ratios_body.sql").read_text(encoding="utf-8")

REMOVED_LEGACY_COLUMNS = [
    "other_payables", "accrued_expenses", "common_stock", "preferred_stock", "cash_and_cash_equivalents",
    "short_term_investments", "net_receivables", "account_payables", "net_income_deductions",
    "other_expenses", "capital_lease_obligations", "treasury_stock", "maintenance_capex",
    "share_class_figi", "employee_count",
]
REMOVED_FIELDS = [
    "pe_ratio_fwd", "earnings_surprise_pct", "earnings_surprise_sign", "revenue_surprise_pct",
    "analyst_consensus_score", "revenue_per_employee", "owner_earnings",
]
RATIO_FIELDS = [
    "market_cap", "cap", "sharesout", "pe_ratio", "pb_ratio", "ps_ratio", "total_debt", "net_debt",
    "enterprise_value", "ev_ebitda", "ev_ebit", "ev_sales", "ev_fcf", "price_to_fcf", "price_to_cfo",
    "book_value_per_share",
    "gross_margin", "operating_margin", "ebitda_margin", "net_margin", "net_margin_common", "fcf_margin",
    "rd_intensity", "sga_intensity", "tax_rate_effective", "interest_burden",
    "roe", "roa", "nopat", "invested_capital", "roic", "roce", "gross_profit_on_assets",
    "debt_to_equity", "debt_to_assets", "net_debt_to_ebitda", "net_debt_to_equity", "interest_coverage",
    "equity_multiplier", "altman_z_score",
    "current_ratio", "quick_ratio", "cash_ratio", "working_capital", "working_capital_to_assets",
    "asset_turnover", "inventory_turnover", "receivables_turnover", "payables_turnover",
    "days_inventory_outstanding", "days_sales_outstanding", "days_payable_outstanding",
    "cash_conversion_cycle", "fixed_asset_turnover",
    "revenue_growth_yoy", "revenue_growth_qoq", "gross_profit_growth_yoy", "net_income_growth_yoy",
    "eps_growth_yoy", "ebitda_growth_yoy", "fcf_growth_yoy", "total_assets_growth_yoy", "shares_growth_yoy",
    "cfo_to_net_income", "accruals_ratio", "fcf_to_earnings", "capex_to_revenue", "capex_to_depreciation",
    "stock_comp_to_revenue",
    "standardized_unexpected_earnings",
]


def _sql(text: str) -> str:
    text = re.sub(r"\{#.*?#\}", "", text, flags=re.S)
    return "\n".join(line.split("--")[0] for line in text.splitlines())


def test_no_family_uses_symbol_or_a_legacy_column() -> None:
    for name, text in (("ttm", TTM), ("earnings", EARNINGS), ("group", GROUP), ("ratios", RATIOS)):
        sql = _sql(text)
        assert not re.search(r"\bsymbol\b", sql), name
        for column in REMOVED_LEGACY_COLUMNS:
            assert not re.search(rf"\b{column}\b", sql), f"{name}: {column}"


def test_ttm_reads_the_merged_statements() -> None:
    assert "{% macro fam_ttm_body(statement_rel) %}" in TTM
    assert "key_col='security_id'" in TTM
    assert "axis_col='period_end_date'" in TTM
    assert "statement_rel=ref('__fam_statement_periodic')" in (INTERNAL / "__fam_ttm_periodic.sql").read_text(encoding="utf-8")


def test_ttm_sums_eps_on_the_common_split_basis() -> None:
    assert "then sum(case when __rank <= 3 then {{ expr }} end) end" in TTM
    assert "{{ _ttm_flow('eps_diluted_adj') }}" in TTM
    assert "as eps_diluted_ttm_adj" in TTM
    assert not re.search(r"\beps_diluted_ttm\b", _sql(TTM))
    assert "as shares_diluted_p4" in TTM and "shares_diluted_adj" in TTM


def test_ttm_free_cash_flow_follows_the_sign_of_net_capex() -> None:
    assert "cfo + capital_expenditure" in TTM
    assert "abs(" not in _sql(TTM)


def test_sue_is_known_at_the_filing_date_of_the_statement() -> None:
    assert "{% macro fam_earnings_body(statement_rel) %}" in EARNINGS
    assert "std_ev_earnings_announcement" not in _sql(EARNINGS)
    assert "where eps_diluted_adj is not null" in EARNINGS
    assert "axis_col='period_end_date'" in EARNINGS
    assert "n=12" in EARNINGS
    assert "count(__sdiff) >= 8" in EARNINGS
    text = (INTERNAL / "__fam_earnings.sql").read_text(encoding="utf-8")
    assert "period_col='period_end_date'" in text and "key_cols=['security_id']" in text
    assert not (DBT / "tests" / "curated" / "assert_fam_earnings_period_is_reported.sql").exists()


def test_group_resolves_listing_by_security_and_entity_by_cik() -> None:
    assert "{% macro fam_group_body(listing_rel, spine_rel, security_rel, legal_entity_rel, sector_rel=ref('std_gr_sector'), industry_rel=ref('std_gr_industry')) %}" in GROUP
    assert "key_cols=['security_id']" in GROUP
    assert "key_cols=['cik']" in GROUP
    assert _sql(GROUP).count("shape='B'") == 2
    assert "sec.security_id = la.security_id" in GROUP
    assert "cast('US' as string)" in GROUP
    assert "workforce" not in _sql(GROUP)


def test_market_cap_uses_shares_outstanding_on_the_basis_of_the_date() -> None:
    assert "close * nullif(shares_outstanding, 0) * share_factor as market_cap" in RATIOS


def test_sharesout_treats_zero_shares_as_unknown() -> None:
    assert re.search(r"nullif\(shares_outstanding, 0\) / 1e6\s+as sharesout", RATIOS)


def test_market_cap_treats_zero_shares_as_unknown_and_falls_back_to_vendor() -> None:
    assert "coalesce(close * nullif(shares_outstanding, 0) * share_factor, vendor_market_cap) as market_cap" in RATIOS
    assert "(close * nullif(shares_outstanding, 0) * share_factor is null and vendor_market_cap is not null) as market_cap_is_vendor" in RATIOS
    assert "close * shares_outstanding * share_factor" not in RATIOS
    assert "eps_diluted_ttm_adj / split_adj_factor as eps_diluted_ttm" in RATIOS
    assert "nullif(shares_outstanding, 0) / 1e6" in RATIOS
    assert "close * shares_basic" not in _sql(RATIOS)


def test_altman_excludes_the_sharadar_financial_sector() -> None:
    assert "case when vendor_sector = 'Financial Services' then null else" in RATIOS


def test_ratios_expose_exactly_the_catalog_fields() -> None:
    assert "{% macro fam_ratios_body(fundamental_rel, ttm_rel, price_rel, earnings_rel, group_rel, valuation_rel=none) %}" in RATIOS
    select = _sql(RATIOS)[_sql(RATIOS).rindex("\nselect"):]
    exposed = re.findall(r"\bas ([a-z_0-9]+),?\s*$", select, flags=re.M)
    bare = re.findall(r"^\s+(market_cap|standardized_unexpected_earnings|market_cap_is_vendor),?\s*$", select, flags=re.M)
    assert "market_cap_is_vendor" in bare and "market_cap_is_vendor" not in RATIO_FIELDS
    assert len(RATIO_FIELDS) == 70
    assert sorted((set(exposed) | set(bare)) - {"market_cap_is_vendor"}) == sorted(RATIO_FIELDS)
    for field in REMOVED_FIELDS:
        assert not re.search(rf"\b{field}\b", _sql(RATIOS)), field


def test_fam_ratios_reads_market_cap_from_valuation_rel() -> None:
    assert re.search(r"min_by\(market_cap,\s*known_from\)\s+as\s+vendor_market_cap", RATIOS)
    assert not re.search(r"min_by\(vendor_market_cap,", RATIOS)


def test_universe_membership_reads_market_cap_from_valuation_rel() -> None:
    universe = (DBT / "macros" / "universe_membership_body.sql").read_text(encoding="utf-8")
    assert re.search(r"min_by\(market_cap,\s*known_from\)\s+as\s+market_cap", universe)
    assert not re.search(r"min_by\(vendor_market_cap,", universe)
    assert not re.search(r"\bv\.vendor_market_cap\b", universe)

