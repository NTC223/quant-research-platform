import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
PROJECT = yaml.safe_load((DBT / "dbt_project.yml").read_text(encoding="utf-8"))
CURATED = PROJECT["models"]["alpha_lakehouse_dbt"]["curated"]

STILL_DISABLED_TESTS = set()
ENABLED_PIT_TESTS = {
    "assert_curated_asof_picks_right_version.sql",
    "assert_curated_no_lookahead.sql",
}
STAR_SCHEMA_TESTS = {
    "assert_curated_dim_company_industry_orphan_count.sql",
    "assert_curated_dim_company_sector_orphan_count.sql",
    "assert_curated_dim_company_single_current.sql",
    "assert_curated_dim_listing_single_current.sql",
    "assert_curated_fact_known_from_not_before_event.sql",
}
ENABLED_CURATED = {
    "__fam_price",
    "curated_universe_membership",
    "__spine_daily",
    "curated_dim_date",
    "__fam_statement_periodic",
    "__fam_share_count_periodic",
    "__fam_fundamental",
    "__fam_ttm_periodic",
    "__fam_ttm",
    "__fam_earnings_periodic",
    "__fam_earnings",
    "__fam_group",
    "__fam_ratios",
    "curated_fields_price_daily",
    "curated_fields_vwap_daily",
    "curated_fields_fundamental_daily",
    "curated_fields_group_daily",
    "curated_fields_ratios_daily",
    "curated_fields_rolling_daily",
    "curated_macro_daily",
}


def test_curated_models_are_all_enabled() -> None:
    assert CURATED == {"+enabled": True}
    pit = PROJECT["models"]["alpha_lakehouse_dbt"]["curated_pit_test"]
    assert pit.get("+enabled", True) is True
    assert pit["+schema"] == "curated_pit_test"


def test_every_internal_family_is_enabled() -> None:
    assert "_internal" not in CURATED


def test_analyst_families_are_gone() -> None:
    internal = DBT / "models" / "curated" / "_internal"
    assert not (internal / "__fam_analyst.sql").exists()
    assert not (internal / "__fam_analyst_event.sql").exists()


def test_no_singular_test_of_curated_is_disabled() -> None:
    tests_cfg = PROJECT.get("data_tests", {}).get("alpha_lakehouse_dbt", {})
    assert "curated" not in tests_cfg, tests_cfg
    on_disk = {path.name for path in (DBT / "tests" / "curated").glob("*.sql")}
    assert on_disk == STAR_SCHEMA_TESTS | ENABLED_PIT_TESTS


def test_no_enabled_singular_test_refs_a_disabled_model() -> None:
    offenders = []
    for path in (DBT / "tests").glob("*.sql"):
        refs = set(re.findall(r"ref\('([a-z_0-9]+)'\)", path.read_text(encoding="utf-8")))
        bad = sorted(n for n in refs if not n.startswith(("std_", "seed_")) and n not in ENABLED_CURATED)
        if bad:
            offenders.append(f"{path.name}: {bad}")
    assert not offenders, "\n".join(offenders)
