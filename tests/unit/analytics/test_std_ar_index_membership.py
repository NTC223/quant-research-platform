from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
ARRANGEMENT = DBT / "models" / "standardize" / "arrangement"
TEXT = (ARRANGEMENT / "std_ar_index_membership.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((ARRANGEMENT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ar_index_membership"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_identity_uses_the_filing_window_so_late_removals_still_close_the_interval() -> None:
    assert "sharadar_versions(source('raw', 'raw_sharadar_sp500'))" in TEXT
    assert "resolve_permaticker('sp500_src', 'SEP')" in TEXT


def test_versions_come_from_dated_events_not_from_the_version_chain() -> None:
    assert "bitemporal_version_chain(" not in TEXT
    assert "action in ('added', 'removed')" in TEXT
    assert "action in ('historical', 'current')" in TEXT


def test_members_without_an_added_row_open_an_assumed_interval() -> None:
    assert "f.security_id is null or f.first_action = 'removed'" in TEXT
    assert "'assumed_since_ipo' as basis" in TEXT
    assert "'business_date'" in TEXT
    values = next(
        t["accepted_values"]["values"] for t in COLUMNS["known_from_basis"]["data_tests"]
        if isinstance(t, dict) and "accepted_values" in t
    )
    assert sorted(values) == ["assumed_since_ipo", "business_date"]


def test_last_interval_closes_from_the_snapshots_when_there_is_no_removed_row() -> None:
    assert "in_current" in TEXT
    assert "date_add(s.last_snapshot_date, 1)" in TEXT


def test_announcement_date_is_parsed_from_the_note() -> None:
    assert "regexp_extract(i.note, 'Announced ([0-9]{4}-[0-9]{2}-[0-9]{2})', 1)" in TEXT


def test_no_anonymous_subquery() -> None:
    assert "from (" not in TEXT
    assert "join (" not in TEXT


def test_company_attributes_are_not_in_membership() -> None:
    for column in ("sub_sector", "head_quarter", "founded"):
        assert column not in TEXT


def test_schema_key_and_foreign_keys() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["index_symbol", "security_id", "valid_from", "known_from"] in combos
    for column, target, field in (
        ("index_symbol", "std_pd_market_index", "index_symbol"),
        ("security_id", "std_pd_security", "security_id"),
    ):
        rel = next(t["relationships"] for t in COLUMNS[column]["data_tests"] if isinstance(t, dict) and "relationships" in t)
        assert target in rel["to"] and rel["field"] == field


def test_guards_exist() -> None:
    for name in ("assert_index_membership_closed_for_delisted.sql", "assert_index_membership_intervals_do_not_overlap.sql"):
        assert (DBT / "tests" / name).exists(), name


def test_uses_session_calendar_not_next_trading_day() -> None:
    assert "prev_session()" in TEXT
    assert "std_cm_next_trading_day" not in TEXT


def test_is_current_is_removed() -> None:
    assert "(valid_to is null) as is_current" not in TEXT
    assert "is_current" not in COLUMNS


