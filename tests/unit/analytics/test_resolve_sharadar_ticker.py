from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
TEXT = (DBT / "macros" / "resolve_permaticker.sql").read_text(encoding="utf-8")


def test_it_is_an_inner_join_on_the_identifier_map_and_security() -> None:
    assert "ref('std_pd_security_identifier')" in TEXT
    assert "scheme = 'sharadar_permaticker'" in TEXT
    assert "ref('std_pd_security')" in TEXT
    assert "_rpm_sec.security_id = _rpm_id.security_id" in TEXT


def test_no_date_windows_at_standardize() -> None:
    assert "firstpricedate" not in TEXT
    assert "lastpricedate" not in TEXT
    assert ".ticker =" not in TEXT


def test_resolved_rows_carry_the_currency_of_the_matched_current_tickers_row() -> None:
    assert "source('raw', 'raw_sharadar_tickers')" in TEXT
    assert "sharadar_latest(source('raw', 'raw_sharadar_tickers'), ['permaticker', 'source_table'])" in TEXT
    assert "_sl.source_table" in TEXT
    assert "_rpm_c.currency as ticker_currency" in TEXT


