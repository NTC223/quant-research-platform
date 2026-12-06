from pathlib import Path
from alpha_dsl.yaml_catalog import load_catalog_dir
from alpha_dsl.fields import Grain
from alpha_dsl import ValueType

CATALOG_DIR = Path(__file__).resolve().parents[2] / "configs" / "fields"


def test_catalog_dir_loads():
    cat = load_catalog_dir(CATALOG_DIR)
    assert len(cat.names()) >= 100


def test_core_fields_present_with_right_grain():
    cat = load_catalog_dir(CATALOG_DIR)
    assert cat.resolve("close").grain == Grain.SYMBOL_DAILY
    assert cat.resolve("returns").value_type == ValueType.NUMERIC_MATRIX
    assert cat.resolve("vix").grain == Grain.MACRO_DAILY
    assert cat.resolve("vendor_sector").grain == Grain.GROUP_DAILY


def test_group_fields_are_group_type():
    cat = load_catalog_dir(CATALOG_DIR)
    for name, spec in cat.specs().items():
        if spec.grain == Grain.GROUP_DAILY:
            assert spec.value_type == ValueType.GROUP_FIELD, name


def test_every_field_declares_sign_and_pit_semantics():
    catalog = load_catalog_dir(CATALOG_DIR)
    missing = [
        s.name for s in catalog.specs().values()
        if s.sign is None or s.pit_semantics is None
    ]
    assert missing == [], f"thiếu sign/pit_semantics: {missing}"


def test_sign_magnitude_only_for_fixed_direction_quantities():
    catalog = load_catalog_dir(CATALOG_DIR)
    must_be_signed = {"income_tax", "interest_expense", "net_income", "cfi", "cff"}
    for name in must_be_signed:
        spec = catalog.specs().get(name)
        if spec is not None:
            assert spec.sign == "signed", f"{name} phải là signed, không được magnitude"


EXPECTED_DSL_UNITS = {
    **dict.fromkeys(
        ["open", "high", "low", "close", "vwap",
         "raw_open", "raw_high", "raw_low", "raw_close", "raw_vwap", "prev_close", "typical_price",
         "returns", "dividend", "atr14"],
        "CSPrice:1"),
    **dict.fromkeys(
        ["volume", "raw_volume", "adv20", "cap", "market_cap", "dollar_volume", "adv30", "volume_sum_252"],
        "CSPrice:1,CSShare:1"),
    **dict.fromkeys(
        ["sharesout", "shares_outstanding", "shares_basic", "shares_diluted"],
        "CSShare:1"),
    **dict.fromkeys(
        ["eps_basic", "eps_diluted", "book_value_per_share", "sales_per_share"],
        "CSShare:-1"),
}


def test_dsl_units_match_spec_table_exactly():
    catalog = load_catalog_dir(CATALOG_DIR)
    declared = {n: s.dsl_unit for n, s in catalog.specs().items() if s.dsl_unit is not None}
    assert declared == EXPECTED_DSL_UNITS


def test_money_fundamentals_and_estimates_stay_dimensionless():
    catalog = load_catalog_dir(CATALOG_DIR)
    for name in ["revenue", "total_assets", "total_debt", "net_debt", "working_capital",
                 "enterprise_value", "roe"]:
        assert catalog.resolve(name).dsl_unit is None, name


REMOVED = {"goodwill", "other_current_assets", "changes_working_capital", "share_repurchases", "subindustry", "us_ism_manufacturing"}


def test_fields_without_source_are_not_in_catalog():
    assert not (REMOVED & set(load_catalog_dir(CATALOG_DIR).specs()))


