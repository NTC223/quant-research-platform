import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
MARTS = {
    "curated_fields_price_daily": (DBT / "models" / "curated" / "alpha_fields" / "curated_fields_price_daily.sql").read_text(encoding="utf-8"),
    "curated_fields_vwap_daily": (DBT / "models" / "curated" / "alpha_fields" / "curated_fields_vwap_daily.sql").read_text(encoding="utf-8"),
    "curated_fields_fundamental_daily": (DBT / "models" / "curated" / "alpha_fields" / "curated_fields_fundamental_daily.sql").read_text(encoding="utf-8"),
    "curated_fields_group_daily": (DBT / "models" / "curated" / "alpha_fields" / "curated_fields_group_daily.sql").read_text(encoding="utf-8"),
    "curated_fields_ratios_daily": (DBT / "models" / "curated" / "alpha_fields" / "curated_fields_ratios_daily.sql").read_text(encoding="utf-8"),
    "curated_fields_rolling_daily": (DBT / "models" / "curated" / "alpha_fields" / "curated_fields_rolling_daily.sql").read_text(encoding="utf-8") if (DBT / "models" / "curated" / "alpha_fields" / "curated_fields_rolling_daily.sql").exists() else "",
}
MACRO = (DBT / "models" / "curated" / "macro" / "curated_macro_daily.sql").read_text(encoding="utf-8")
NO_LOOKAHEAD = (DBT / "tests" / "assert_collapse_asof_no_lookahead.sql").read_text(encoding="utf-8")
SEED = DBT / "seeds" / "seed_macro_series.csv"

PRICE_COLUMNS = [
    "raw_open", "raw_high", "raw_low", "raw_close", "raw_volume",
    "typical_price", "returns", "log_return",
    "dollar_volume", "amplitude", "gap_pct", "prev_close", "adv20", "split", "dividend",
    "price_basis_factor", "split_basis_factor",
]
FUNDAMENTAL_COLUMNS = [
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
GROUP_COLUMNS = ["vendor_sector", "vendor_industry", "market", "exchange", "country", "fama_industry"]
RATIO_COLUMNS = [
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
ALPHA_COLUMNS = PRICE_COLUMNS + FUNDAMENTAL_COLUMNS + GROUP_COLUMNS + RATIO_COLUMNS


def _sql(text: str) -> str:
    text = re.sub(r"\{#.*?#\}", "", text, flags=re.S)
    return "\n".join(line.split("--")[0] for line in text.splitlines())


def _seed() -> list[dict]:
    with SEED.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_alpha_tables_select_exactly_the_field_columns() -> None:
    expected_by_mart = {
        "curated_fields_price_daily": ("p", PRICE_COLUMNS),
        "curated_fields_vwap_daily": ("v", ["raw_vwap"]),
        "curated_fields_fundamental_daily": ("f", FUNDAMENTAL_COLUMNS),
        "curated_fields_group_daily": ("g", GROUP_COLUMNS),
        "curated_fields_ratios_daily": ("r", RATIO_COLUMNS),
    }
    for mart_name, (alias, expected) in expected_by_mart.items():
        sql = _sql(MARTS[mart_name])
        selected = re.findall(
            rf"^\s+(?:coalesce\()?{alias}\.([a-z_0-9]+)(?:, [01]\))?(?: as ([a-z_0-9]+))?,?\s*$", sql, flags=re.M
        )
        actual = [renamed or name for name, renamed in selected]
        assert actual == expected, mart_name
    assert len(ALPHA_COLUMNS) == 142 and len(set(ALPHA_COLUMNS)) == 142


def test_split_and_dividend_are_neutral_on_non_event_days() -> None:
    sql = _sql(MARTS["curated_fields_price_daily"])
    assert re.search(r"^\s+coalesce\(p\.split, 1\) as split,\s*$", sql, flags=re.M)
    assert re.search(r"^\s+coalesce\(p\.dividend, 0\) as dividend,\s*$", sql, flags=re.M)


def test_alpha_tables_are_keyed_by_security_and_carry_no_symbol() -> None:
    expected_fams = {
        "curated_fields_price_daily": "__fam_price",
        "curated_fields_vwap_daily": "__fam_vwap",
        "curated_fields_fundamental_daily": "__fam_fundamental",
        "curated_fields_group_daily": "__fam_group",
        "curated_fields_ratios_daily": "__fam_ratios",
        "curated_fields_rolling_daily": "__fam_rolling",
    }
    for mart_name, fam in expected_fams.items():
        sql = _sql(MARTS[mart_name])
        assert "s.security_id," in sql, mart_name
        assert not re.search(r"\bsymbol\b", sql), f"{mart_name}: mart không được xuất cột symbol"
        assert "std_pd_security" not in sql, f"{mart_name}: không còn join std_pd_security"
        assert f"left join {{{{ ref('{fam}') }}}}" in sql, mart_name
        assert not re.search(r"\.symbol = ", sql), f"{mart_name}: không phép nối nào được theo symbol"


def test_rolling_mart_columns_match_the_catalog() -> None:
    import yaml
    catalog_path = ROOT / "configs" / "fields" / "rolling.yaml"
    rolling_fields = {f["name"] for f in yaml.safe_load(catalog_path.read_text(encoding="utf-8"))["fields"]}
    assert len(rolling_fields) == 35

    path = DBT / "models" / "curated" / "alpha_fields" / "curated_fields_rolling_daily.sql"
    assert path.exists(), "curated_fields_rolling_daily.sql chưa tồn tại"
    sql = _sql(path.read_text(encoding="utf-8"))
    selected_r = set(re.findall(r"^\s+r\.([a-z_0-9]+),?\s*$", sql, flags=re.M))
    assert selected_r == rolling_fields

    assert "s.date," in sql
    assert "s.security_id," in sql
    assert not re.search(r"\bsymbol\b", sql)
    assert "loaded_at" in sql


def test_alpha_tables_have_no_delisting_cut() -> None:
    for mart_name, raw_sql in MARTS.items():
        sql = _sql(raw_sql)
        assert "std_ev_delisting_event" not in sql, mart_name
        assert "case when" not in sql, mart_name
        assert "known_from" not in sql, f"{mart_name}: logic PIT nằm trong collapse_asof và từng họ, không ở đây"


def test_macro_mart_column_list_is_the_seed() -> None:
    pairs = re.findall(r"\('([A-Z0-9]+)', '([a-z_0-9]+)'\)", MACRO)
    assert pairs == [(row["series_id"], row["field_name"]) for row in _seed()]
    assert len(pairs) == 24


def test_macro_mart_picks_latest_observation_then_latest_vintage() -> None:
    assert "period_col='observation_date'" in MACRO
    assert "key_cols=['series_id']" in MACRO
    assert "max_staleness_days=90" in MACRO
    assert "std_cm_treasury_rate" not in _sql(MACRO)
    assert "series_name" not in _sql(MACRO)


def test_no_lookahead_test_covers_every_collapsed_family() -> None:
    models = re.search(r"collapsed_models = \[(.*?)\]", NO_LOOKAHEAD, flags=re.S).group(1)
    assert re.findall(r"'([a-z_]+)'", models) == ["__fam_fundamental", "__fam_ttm", "__fam_earnings", "__fam_group"]
    assert "select '{{ m }}' as model, date, security_id, known_from" in NO_LOOKAHEAD
