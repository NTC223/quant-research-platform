from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MACRO = (ROOT / "analytics/dbt/macros/raw_basis_factor.sql").read_text(encoding="utf-8") if (ROOT / "analytics/dbt/macros/raw_basis_factor.sql").exists() else ""
MODELS = ROOT / "analytics/dbt/models/standardize"


def test_effective_version_predicate():
    assert "valid_from_run <=" in MACRO and "valid_to_run is null or" in MACRO


def test_window_floor_from_load_log_and_var():
    assert "raw_load_log" in MACRO
    assert "price_endpoint='stocks'" in MACRO
    assert "var('settle_window_days')['sharadar'][price_endpoint]" in MACRO


def test_split_product_uses_log_sum():
    assert "exp(sum(ln(" in MACRO.replace(" ", "")


def test_no_hand_copied_factor_blocks_remain():
    for path in [ROOT / "analytics/dbt/macros/std_fundamentals_model.sql", *MODELS.rglob("std_ev_cash_dividend.sql")]:
        text = path.read_text(encoding="utf-8")
        assert "raw_basis_factor(" in text, path
        assert "_px_ranked" not in text and "px_ranked" not in text, path


def test_split_product_error_check_requires_existing_split_date():
    macro_lower = MACRO.lower()
    assert "sp.split_date is not null and" in macro_lower or "split_date is not null and" in macro_lower


def test_assert_no_version_is_a_split_ratio_exists():
    test_path = ROOT / "analytics/dbt/tests/assert_no_version_is_a_split_ratio.sql"
    assert test_path.exists()
    content = test_path.read_text(encoding="utf-8")
    assert "std_pd_share_count_observation" in content
    assert "std_ev_cash_dividend" in content
    assert "std_ac_income_statement" in content
    assert "std_ev_stock_split" in content
    assert "from (" not in content.lower()


def test_std_fundamentals_calls_raw_basis_factor_sequentially():
    fundamentals = (ROOT / "analytics/dbt/macros/std_fundamentals_model.sql").read_text(encoding="utf-8")
    assert "raw_basis_factor('_sfr_kept'" in fundamentals
    assert "raw_basis_factor('_rbf_period_out'" in fundamentals
    assert "_rbf_filing_result" not in fundamentals
    assert "select * from _rbf_filing_out" in fundamentals


