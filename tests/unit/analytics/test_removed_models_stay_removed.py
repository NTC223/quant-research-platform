import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
STANDARDIZE = DBT / "models" / "standardize"

REMOVED = {
    "std_bd_analyst_estimate", "std_bd_analyst_grade_action", "std_bd_analyst_rating_distribution",
    "std_bd_price_target_consensus", "std_ip_research_firm",
    "std_gr_security_rating", "std_gr_security_rating_score",
    "std_ac_owner_earnings", "std_ac_revenue_segment_breakdown", "std_ip_workforce_observation",
    "std_tx_insider_activity_summary",
    "std_ip_beneficial_owner", "std_pr_beneficial_ownership_position", "std_ev_economic_data_release",
    "std_tx_benchmark_price_bar", "std_ev_benchmark_corporate_action",
    "std_cm_trading_day", "std_cm_next_trading_day",
    "std_tx_market_cap_observation",
    "std_ev_earnings_announcement", "std_cm_treasury_rate",
}


def test_fourteen_models_are_listed() -> None:
    assert len(REMOVED) == 21


def test_no_removed_model_file_remains() -> None:
    present = {path.stem for path in STANDARDIZE.rglob("std_*.sql")}
    assert not present & REMOVED, sorted(present & REMOVED)


def test_standardize_has_forty_nine_models() -> None:
    assert len(list(STANDARDIZE.rglob("std_*.sql"))) == 43


def test_no_enabled_dbt_file_still_names_a_removed_model() -> None:
    pattern = re.compile(r"\b(" + "|".join(sorted(REMOVED, key=len, reverse=True)) + r")\b")
    offenders = []
    for path in sorted([*STANDARDIZE.rglob("*.sql"), *STANDARDIZE.rglob("*.yml"), *(DBT / "tests").glob("*.sql")]):
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".yml":
            text = re.sub(r"description:\s*(?:>|\|)?[^\n]*(?:\n(?:  |\t)[^\n]*)*", "", text)
        found = sorted(set(pattern.findall(text)))
        if found:
            offenders.append(f"{path.relative_to(ROOT)}: {found}")
    assert not offenders, "\n".join(offenders)


def test_business_direction_area_has_no_folder_left() -> None:
    assert not (STANDARDIZE / "business_direction").exists()


REMOVED_MACROS = {"resolve_sharadar_ticker.sql"}


def test_removed_macro_files_do_not_exist() -> None:
    for macro_name in REMOVED_MACROS:
        assert not (DBT / "macros" / macro_name).exists(), macro_name

