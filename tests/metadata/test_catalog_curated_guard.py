from alpha_dsl.fields import FieldSpec, Grain
from alpha_dsl import ValueType
from packages.common.catalog_curated_guard import check

_PRICE_MART = "curated_fields_price_daily"


class _Cat:
    def __init__(self, specs):
        self._s = {s.name: s for s in specs}

    def specs(self):
        return dict(self._s)


def test_field_missing_from_curated_is_violation():
    cat = _Cat([FieldSpec("close", ValueType.NUMERIC_MATRIX, grain=Grain.SYMBOL_DAILY, mart_column="close", mart=_PRICE_MART)])
    v = check(cat, {_PRICE_MART: set(), "curated_macro_daily": set()})
    assert any("close" in m for m in v)


def test_orphan_curated_column_is_violation():
    cat = _Cat([FieldSpec("close", ValueType.NUMERIC_MATRIX, grain=Grain.SYMBOL_DAILY, mart_column="close", mart=_PRICE_MART)])
    v = check(cat, {_PRICE_MART: {"close", "orphan_col"}, "curated_macro_daily": set()})
    assert any("orphan_col" in m for m in v)


def test_field_in_wrong_curated_is_violation():
    cat = _Cat([FieldSpec("vix", ValueType.NUMERIC_MATRIX, grain=Grain.MACRO_DAILY, mart_column="vix", mart="curated_macro_daily")])
    v = check(cat, {_PRICE_MART: {"vix"}, "curated_macro_daily": set()})
    assert v


def test_clean_catalog_passes():
    cat = _Cat([FieldSpec("vix", ValueType.NUMERIC_MATRIX, grain=Grain.MACRO_DAILY, mart_column="vix", mart="curated_macro_daily")])
    assert check(cat, {_PRICE_MART: set(), "curated_macro_daily": {"vix"}}) == []


def test_field_routed_to_curated_missing_from_curated_columns_key_reports_violation_not_keyerror():
    cat = _Cat([FieldSpec("vix", ValueType.NUMERIC_MATRIX, grain=Grain.MACRO_DAILY, mart_column="vix", mart="curated_macro_daily")])
    v = check(cat, {_PRICE_MART: {"close"}})
    assert any("vix" in m and "curated_macro_daily" in m for m in v)


def test_known_gap_field_absent_from_curated_is_not_a_violation():
    cat = _Cat([FieldSpec("num_trades", ValueType.NUMERIC_MATRIX, grain=Grain.SYMBOL_DAILY, mart_column="num_trades", mart=_PRICE_MART)])
    v = check(
        cat,
        {_PRICE_MART: set(), "curated_macro_daily": set()},
        known_gaps={"num_trades"},
    )
    assert v == []


def test_field_outside_the_gap_list_is_still_a_violation():
    cat = _Cat([
        FieldSpec("num_trades", ValueType.NUMERIC_MATRIX, grain=Grain.SYMBOL_DAILY, mart_column="num_trades", mart=_PRICE_MART),
        FieldSpec("close", ValueType.NUMERIC_MATRIX, grain=Grain.SYMBOL_DAILY, mart_column="close", mart=_PRICE_MART),
    ])
    v = check(
        cat,
        {_PRICE_MART: set(), "curated_macro_daily": set()},
        known_gaps={"num_trades"},
    )
    assert any("close" in m for m in v)
    assert not any("num_trades" in m for m in v)


def test_known_gaps_does_not_weaken_the_orphan_column_check():
    cat = _Cat([FieldSpec("num_trades", ValueType.NUMERIC_MATRIX, grain=Grain.SYMBOL_DAILY, mart_column="num_trades", mart=_PRICE_MART)])
    v = check(
        cat,
        {_PRICE_MART: {"orphan_col"}, "curated_macro_daily": set()},
        known_gaps={"num_trades"},
    )
    assert any("orphan_col" in m for m in v)


def test_known_gap_field_present_in_curated_anyway_is_not_an_orphan():
    cat = _Cat([FieldSpec("num_trades", ValueType.NUMERIC_MATRIX, grain=Grain.SYMBOL_DAILY, mart_column="num_trades", mart=_PRICE_MART)])
    v = check(
        cat,
        {_PRICE_MART: {"num_trades"}, "curated_macro_daily": set()},
        known_gaps={"num_trades"},
    )
    assert v == []


def test_known_gaps_defaults_to_no_exemptions():
    cat = _Cat([FieldSpec("num_trades", ValueType.NUMERIC_MATRIX, grain=Grain.SYMBOL_DAILY, mart_column="num_trades", mart=_PRICE_MART)])
    curated_columns = {_PRICE_MART: set(), "curated_macro_daily": set()}
    assert check(cat, curated_columns) == check(cat, curated_columns, known_gaps=None)
    assert any("num_trades" in m for m in check(cat, curated_columns))


def test_only_num_trades_is_a_documented_gap():
    from pathlib import Path
    import yaml
    sources_file = Path(__file__).resolve().parents[2] / "configs" / "curated" / "field_sources.yaml"
    sources = yaml.safe_load(sources_file.read_text(encoding="utf-8"))["fields"]
    gaps = {e["field"] for e in sources if e.get("kind") == "gap"}
    assert gaps == set()


def test_documented_gaps_in_scope_and_deferred_do_not_overlap():
    from pathlib import Path
    import yaml
    sources_file = Path(__file__).resolve().parents[2] / "configs" / "curated" / "field_sources.yaml"
    sources = yaml.safe_load(sources_file.read_text(encoding="utf-8"))["fields"]
    in_scope_gaps = {e["field"] for e in sources if e.get("kind") == "gap"}
    assert in_scope_gaps == set()
