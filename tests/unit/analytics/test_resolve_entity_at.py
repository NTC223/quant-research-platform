from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MACRO = ROOT / "analytics/dbt/macros/resolve_entity_at.sql"
TEST = ROOT / "analytics/dbt/tests/assert_no_cik_interval_overlap.sql"


def test_macro_mirrors_resolve_security_at() -> None:
    text = MACRO.read_text(encoding="utf-8")
    assert "{% macro resolve_entity_at(entity_alias, cik_column, date_column) %}" in text
    assert "ref('std_ip_legal_entity_version')" in text
    assert ">= _ent.valid_from" in text
    assert "< _ent.valid_to" in text


def test_cik_overlap_test_uses_tuple_comparison() -> None:
    text = TEST.read_text(encoding="utf-8")
    assert "(a.cik, a.valid_from) < (b.cik, b.valid_from)" in text
