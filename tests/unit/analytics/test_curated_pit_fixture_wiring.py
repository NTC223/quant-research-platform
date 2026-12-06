import csv
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
SEEDS = DBT / "seeds" / "curated_pit"
MODELS = DBT / "models" / "curated_pit_test"
PROJECT = yaml.safe_load((DBT / "dbt_project.yml").read_text(encoding="utf-8"))
SEED_CONFIG = PROJECT["seeds"]["alpha_lakehouse_dbt"]["curated_pit"]

EXPECTED_SEEDS = {
    "pit_seed_security", "pit_seed_universe_candidate_interval", "pit_seed_next_trading_day", "pit_seed_universe_trading_days",
    "pit_seed_price_bar", "pit_seed_stock_split", "pit_seed_cash_dividend", "pit_seed_spinoff",
    "pit_seed_universe_bars",
    "pit_seed_ar_listing", "pit_seed_ip_legal_entity", "pit_seed_group_spine",
    "pit_seed_gr_sector", "pit_seed_gr_industry",
    "pit_seed_quarterly_metric", "pit_seed_spine", "pit_seed_period_select_metric",
    "pit_seed_period_select_spine", "pit_seed_staleness_metric", "pit_seed_staleness_spine",
    "pit_seed_stmt_income", "pit_seed_stmt_balance", "pit_seed_stmt_cashflow", "pit_seed_stmt_split",
    "pit_seed_stmt_document",
    "pit_seed_share_count", "pit_seed_fundamental_spine", "pit_seed_fundamental_price",
    "pit_seed_earnings_statement",
    "pit_seed_ratios_fundamental", "pit_seed_ratios_ttm", "pit_seed_ratios_price",
    "pit_seed_ratios_group", "pit_seed_ratios_earnings",
}
EXPECTED_CALLS = {
    "__pit_test_price": [
        "fam_price_body(", "bars_rel=ref('pit_seed_price_bar')", "split_rel=ref('__pit_test_split_versions')",
        "dividend_rel=ref('__pit_test_dividend_versions')", "spinoff_rel=ref('__pit_test_spinoff_versions')",
        "next_trading_day_rel=ref('pit_seed_next_trading_day')",
    ],
    "__pit_test_split_versions": ["ref('pit_seed_stock_split')", "known_from", "source_run_date"],
    "__pit_test_dividend_versions": ["ref('pit_seed_cash_dividend')", "known_from", "source_run_date"],
    "__pit_test_spinoff_versions": ["ref('pit_seed_spinoff')", "spunoff_symbol", "known_from", "source_run_date"],
    "__pit_test_universe": [
        "universe_membership_body(", "price_rel=ref('pit_seed_universe_bars')",
        "dim_date_rel=ref('pit_seed_universe_trading_days')", "security_rel=ref('pit_seed_security')",
        "candidate_rel=ref('pit_seed_universe_candidate_interval')",
        "window_days=3", "top_n=3", "include_adv_debug_columns=true",
    ],
    "__pit_test_group": [
        "fam_group_body(", "listing_rel=ref('pit_seed_ar_listing')", "spine_rel=ref('pit_seed_group_spine')",
        "security_rel=ref('pit_seed_security')", "legal_entity_rel=ref('pit_seed_ip_legal_entity')",
        "sector_rel=ref('pit_seed_gr_sector')", "industry_rel=ref('pit_seed_gr_industry')",
    ],
    "__pit_test_fundamental": ["collapse_asof(", "source_rel=ref('pit_seed_quarterly_metric')", "key_cols=['security_id']"],
    "__pit_test_period_select": ["collapse_asof(", "source_rel=ref('pit_seed_period_select_metric')", "key_cols=['security_id']"],
    "__pit_test_staleness": ["collapse_asof(", "source_rel=ref('pit_seed_staleness_metric')", "key_cols=['security_id']"],
    "__pit_test_statement": [
        "fam_statement_body(", "income_rel=ref('pit_seed_stmt_income')", "balance_rel=ref('pit_seed_stmt_balance')",
        "cashflow_rel=ref('pit_seed_stmt_cashflow')", "security_rel=ref('pit_seed_security')",
        "price_rel=ref('pit_seed_stmt_split')", "document_rel=ref('pit_seed_stmt_document')",
    ],
    "__pit_test_share_count": [
        "fam_share_count_body(", "share_count_rel=ref('pit_seed_share_count')",
        "security_rel=ref('pit_seed_security')", "price_rel=ref('pit_seed_stmt_split')",
    ],
    "__pit_test_fundamental_daily": [
        "fam_fundamental_body(", "statement_rel=ref('__pit_test_statement')",
        "share_count_rel=ref('__pit_test_share_count')", "spine_rel=ref('pit_seed_fundamental_spine')",
        "price_rel=ref('pit_seed_fundamental_price')",
    ],
    "__pit_test_ttm": ["fam_ttm_body(", "statement_rel=ref('__pit_test_statement')"],
    "__pit_test_earnings": ["fam_earnings_body(", "statement_rel=ref('pit_seed_earnings_statement')"],
    "__pit_test_ratios": [
        "fam_ratios_body(", "fundamental_rel=ref('pit_seed_ratios_fundamental')", "ttm_rel=ref('pit_seed_ratios_ttm')",
        "price_rel=ref('pit_seed_ratios_price')", "earnings_rel=ref('pit_seed_ratios_earnings')",
        "group_rel=ref('pit_seed_ratios_group')",
    ],
}


def _rows(name: str) -> list[dict[str, str]]:
    with (SEEDS / f"{name}.csv").open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _header(name: str) -> list[str]:
    with (SEEDS / f"{name}.csv").open(newline="", encoding="utf-8") as handle:
        return next(csv.reader(handle))


def test_seed_set_is_exactly_the_expected_one() -> None:
    assert {path.stem for path in SEEDS.glob("*.csv")} == EXPECTED_SEEDS


def test_only_the_security_seed_carries_a_symbol() -> None:
    for name in EXPECTED_SEEDS - {"pit_seed_security"}:
        assert "symbol" not in _header(name), name


def test_every_security_id_is_declared_and_well_formed() -> None:
    declared = {row["security_id"] for row in _rows("pit_seed_security")}
    assert len(declared) == len(_rows("pit_seed_security"))
    for name in EXPECTED_SEEDS:
        for row in _rows(name):
            for column in ("security_id", "reporting_security_id"):
                if column in row:
                    assert re.fullmatch(r"S[0-9A-F]{15}", row[column]), (name, row[column])
                    assert row[column] in declared, (name, row[column])


def test_tiebreak_fixture_orders_the_tied_pair_by_security_id() -> None:
    by_symbol = {row["symbol"]: row["security_id"] for row in _rows("pit_seed_security")}
    assert by_symbol["TIE_C"] < by_symbol["TIE_D"]


def test_column_types_cover_every_seed_column() -> None:
    assert SEED_CONFIG["+schema"] == "curated_pit_test"
    assert set(SEED_CONFIG) - {"+schema"} == EXPECTED_SEEDS
    for name in EXPECTED_SEEDS:
        assert list(SEED_CONFIG[name]["+column_types"]) == _header(name), name


def test_model_set_and_macro_calls() -> None:
    assert {path.stem for path in MODELS.glob("*.sql")} == set(EXPECTED_CALLS)
    for name, snippets in EXPECTED_CALLS.items():
        text = (MODELS / f"{name}.sql").read_text(encoding="utf-8")
        for snippet in snippets:
            assert snippet in text, (name, snippet)
        assert "schema='curated_pit_test'" in text, name
        assert f"alias='{name}'" in text, name
        assert not re.search(r"\bsymbol\b", "\n".join(line.split("--")[0] for line in text.splitlines())), name


def test_fixture_models_are_enabled() -> None:
    pit = PROJECT["models"]["alpha_lakehouse_dbt"]["curated_pit_test"]
    assert pit.get("+enabled", True) is True
    assert pit["+schema"] == "curated_pit_test"
