from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
TEXT = (DBT / "macros" / "to_raw_basis.sql").read_text(encoding="utf-8")


def test_three_kinds_and_nothing_else() -> None:
    for kind in ("per_share", "share_count", "as_reported"):
        assert f"kind == '{kind}'" in TEXT
    assert "exceptions.raise_compiler_error" in TEXT


def test_per_share_divides_by_the_factor_and_share_count_multiplies() -> None:
    assert "round({{ column }} * {{ closeunadj_col }} / {{ close_col }}, 4)" in TEXT
    assert "round({{ column }} * {{ close_col }} / {{ closeunadj_col }}, 0)" in TEXT


def test_a_missing_or_zero_factor_gives_null_not_infinity() -> None:
    assert "{{ closeunadj_col }} is null" in TEXT
    assert "{{ close_col }} = 0" in TEXT
    assert "{{ closeunadj_col }} = 0" in TEXT


def test_split_invariance_is_proven_with_the_real_macro() -> None:
    text = (DBT / "tests" / "assert_raw_basis_is_split_invariant.sql").read_text(encoding="utf-8")
    assert text.count("to_raw_basis(") >= 3
