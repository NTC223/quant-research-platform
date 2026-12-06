from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[3]
MACRO = ROOT / "analytics" / "dbt" / "macros" / "bitemporal_version_chain.sql"


def _macro_sql_only() -> str:
    text = MACRO.read_text(encoding="utf-8")
    text = re.sub(r"\{#.*?#\}", "", text, flags=re.S)
    return "\n".join(line.split("--")[0] for line in text.split("\n"))


def _macro_signature() -> str:
    text = MACRO.read_text(encoding="utf-8")
    assert "{% macro bitemporal_version_chain(" in text
    start = text.index("{% macro bitemporal_version_chain(")
    return text[start : text.index("%}", start)]


def test_macro_exists_and_declares_signature() -> None:
    signature = _macro_signature()
    for param in (
        "source_cte",
        "key_cols",
        "fingerprint_cols",
        "first_known_from_expr",
        "publication",
        "order_by",
    ):
        assert param in signature


def test_publication_is_required_param() -> None:
    signature = _macro_signature()
    assert "publication" in signature
    assert "publication=" not in signature
    text = MACRO.read_text(encoding="utf-8")
    assert "raise_compiler_error" in text


def test_dedup_partition_always_carries_run_date() -> None:
    text = MACRO.read_text(encoding="utf-8")
    assert "partition by {{ key_cols | join(', ') }}, run_date" in text


def test_first_version_known_from_is_clamped_to_run_date() -> None:
    text = MACRO.read_text(encoding="utf-8")
    assert "least(r._bvc_kf_business, r._bvc_kf_pull)" in text


def test_uses_attr_fingerprint_macro_not_inline_hash() -> None:
    text = MACRO.read_text(encoding="utf-8")
    assert "attr_fingerprint(fingerprint_cols)" in text
    assert "xxhash64" not in text


def test_known_from_uses_session_calendar_not_next_trading_day() -> None:
    text = MACRO.read_text(encoding="utf-8")
    assert "prev_session()" in text
    assert "ref('std_cm_next_trading_day')" not in text


def test_exposes_source_run_date_for_ordering_versions() -> None:
    text = MACRO.read_text(encoding="utf-8")
    assert "r.run_date as source_run_date" in text


def test_no_anonymous_subquery() -> None:
    text = MACRO.read_text(encoding="utf-8")
    assert "from (" not in text.lower().replace("from (\n", "from (")


def test_macro_declares_new_pit_provenance_params() -> None:
    signature = _macro_signature()
    for param in ("fingerprint_excluded_cols", "first_known_from_is_system_time"):
        assert param in signature


def test_known_from_basis_is_emitted_per_row() -> None:
    text = MACRO.read_text(encoding="utf-8")
    assert "as known_from_basis" in text
    assert "'business_date'" in text
    assert "'system_time'" in text


def test_known_from_basis_maps_each_branch_to_the_right_label() -> None:
    sql = _macro_sql_only()
    assert re.search(
        r"when\s+r\.prev_hash\s+is\s+null\s+and\s+.*_kf_business\s*<=\s*.*_kf_pull\s*"
        r"then\s+'\{\{\s*first_known_from_basis_label\s*\}\}'\s*"
        r"else\s+'system_time'\s*"
        r"end\s+as\s+known_from_basis",
        sql,
    )


def test_system_time_flag_branch_emits_system_time_only() -> None:
    sql = _macro_sql_only()
    assert re.search(
        r"\{%-?\s*if\s+first_known_from_is_system_time\s*-?%\}\s*"
        r"'system_time'\s+as\s+known_from_basis\s*"
        r"\{%-?\s*else\s*-?%\}",
        sql,
    )


def test_collision_after_rounding_is_deduped() -> None:
    text = _macro_sql_only()
    assert "_bvc_collision_ranked" in text
    assert "partition by {{ key_cols | join(', ') }}, known_from" in text
    assert "where _bvc_collision_rn = 1" in text


def test_collision_dedupe_orders_by_requested_at() -> None:
    text = _macro_sql_only()
    assert "partition by {{ key_cols | join(', ') }}, known_from" in text
    assert re.search(r"order\s+by\s+.*requested_at\s+desc", text)


def test_no_qualify_clause() -> None:
    text = MACRO.read_text(encoding="utf-8")
    assert "qualify" not in text.lower()


def test_first_known_from_basis_label_is_a_parameter_defaulting_to_business_date() -> None:
    text = MACRO.read_text(encoding="utf-8")
    assert "first_known_from_basis_label='business_date'" in text
    assert "then '{{ first_known_from_basis_label }}'" in text


def test_basis_label_only_applies_to_the_first_version() -> None:
    sql = _macro_sql_only()
    start = sql.index("{% if first_known_from_is_system_time %}")
    else_at = sql.index("{% else %}", start)
    endif_at = sql.index("{% endif %}", else_at)
    else_branch = sql[else_at:endif_at]
    assert re.search(
        r"else\s+'system_time'\s*end\s+as\s+known_from_basis",
        else_branch,
    )


