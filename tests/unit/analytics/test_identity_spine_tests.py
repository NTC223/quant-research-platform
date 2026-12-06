from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
TESTS = DBT / "tests"


def test_overlap_test_compares_versions_of_the_same_security() -> None:
    text = (TESTS / "assert_no_symbol_interval_overlap.sql").read_text(encoding="utf-8")
    assert "on a.security_id = b.security_id" in text
    assert "and a.valid_from < b.valid_from" in text
    assert "share_class_figi" not in text


def test_version_pick_test_calls_the_real_macro() -> None:
    text = (TESTS / "assert_resolve_security_handles_ticker_reuse.sql").read_text(encoding="utf-8")
    assert "resolve_security_at(" in text


def test_resolve_security_at_joins_on_security_id() -> None:
    text = (DBT / "macros" / "resolve_security_at.sql").read_text(encoding="utf-8")
    assert "_sec.security_id = {{ event_alias }}.{{ security_id_column }}" in text
    assert "_sec.symbol =" not in text


def test_figi_resolution_is_gone() -> None:
    assert not (DBT / "macros" / "resolve_share_class_figi.sql").exists()
    assert not (TESTS / "assert_unresolved_share_class_figi_count.sql").exists()
