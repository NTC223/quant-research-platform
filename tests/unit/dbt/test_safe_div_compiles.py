import re
from pathlib import Path

MACRO = Path("analytics/dbt/macros/safe_div.sql").read_text(encoding="utf-8")


def test_macro_declares_three_modes():
    assert "'nonzero'" in MACRO
    assert "'positive'" in MACRO
    assert "'sign_aware'" in MACRO


def test_unknown_mode_raises_compiler_error():
    assert "raise_compiler_error" in MACRO


def test_positive_mode_guards_le_zero_not_just_zero():
    body = MACRO.split("{% macro safe_div")[1]
    assert re.search(r"else -%}\s*case when \(\{\{ den \}\}\) >= \{\{ eps \}\}", body)


def test_tiny_denominator_counts_as_zero_in_every_mode():
    body = MACRO.split("{% macro safe_div")[1]
    assert "{%- set eps = '1e-9' -%}" in body
    assert "abs({{ den }}) >= {{ eps }}" in body
    assert "nullif" not in body
