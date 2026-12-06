from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
ARRANGEMENT = DBT / "models" / "standardize" / "arrangement"
TEXT = (ARRANGEMENT / "std_ar_listing.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((ARRANGEMENT / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ar_listing"
)
COLUMNS = {c["name"]: c for c in MODEL["columns"]}


def test_model_builds_from_security_and_change_events() -> None:
    assert "ref('std_pd_security')" in TEXT
    assert "source('raw', 'raw_sharadar_tickers')" in TEXT
    assert "source('raw', 'raw_sharadar_actions')" in TEXT
    assert "'tickerchangefrom', 'tickerchangeto', 'exchangefrom', 'exchangeto'" in TEXT
    assert "share_class_figi" not in TEXT


def test_uses_sharadar_versions_not_live_rows() -> None:
    assert "sharadar_versions(source('raw', 'raw_sharadar_actions'))" in TEXT
    assert "sharadar_live_rows(" not in TEXT


def test_symbols_come_from_contraticker_and_exchanges_from_contraname() -> None:
    assert "nullif(nullif(trim(a.contraticker), ''), 'N/A')" in TEXT
    assert "nullif(nullif(trim(a.contraname), ''), 'N/A')" in TEXT


def test_events_before_the_first_price_date_do_not_open_a_version() -> None:
    assert "greatest(c.event_date, coalesce(s.first_price_date, s.first_seen_date)) as valid_from" in TEXT


def test_one_version_per_change_day() -> None:
    assert "group by security_id, valid_from" in TEXT


def test_event_dated_versions_do_not_use_the_snapshot_chain() -> None:
    assert "bitemporal_version_chain(" not in TEXT
    assert "lag(attr_hash)" not in TEXT


def test_delisted_security_closes_the_day_after_its_last_price() -> None:
    assert "date_add(last_price_date, 1)" in TEXT


def test_schema_key_and_basis() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["security_id", "valid_from", "known_from"] in combos
    basis = next(t["accepted_values"]["values"] for t in COLUMNS["known_from_basis"]["data_tests"] if isinstance(t, dict))
    assert sorted(basis) == ["assumed_since_ipo", "business_date"]
    exchange_tests = COLUMNS["exchange_code"]["data_tests"]
    assert any(isinstance(t, dict) and "relationships" in t for t in exchange_tests)


def test_sharadar_suffix_rename_is_identified_by_three_conditions() -> None:
    assert "sharadar_renames as (" in TEXT
    assert "trim(a.contraticker) = s.symbol" in TEXT
    assert "s.symbol rlike '[0-9]$'" in TEXT
    assert "a.date >= s.last_price_date" in TEXT


def test_rename_rows_do_not_open_a_version() -> None:
    assert "where not is_sharadar_rename" in TEXT


def test_rename_from_row_survives_the_last_price_date_filter() -> None:
    assert "or (r.security_id is not null and a.action in ('tickerchangefrom', 'tickerchangeto'))" in TEXT


def test_current_symbol_is_kept_when_no_rename_event() -> None:
    assert "coalesce(c.symbol_carried, i.first_symbol, s.symbol) as symbol" in TEXT
    assert "regexp_replace" not in TEXT


def test_suffix_version_singular_test_exists() -> None:
    text = (DBT / "tests" / "assert_listing_has_no_sharadar_suffix_version.sql").read_text(encoding="utf-8")
    assert "ref('std_ar_listing')" in text
    assert "from (" not in text


def test_uses_session_calendar_not_next_trading_day() -> None:
    assert "prev_session()" in TEXT
    assert "std_cm_next_trading_day" not in TEXT


def test_is_current_is_removed() -> None:
    assert "(valid_to is null) as is_current" not in TEXT
    assert "is_current" not in COLUMNS


