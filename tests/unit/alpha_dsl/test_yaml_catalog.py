from pathlib import Path
import pytest
from alpha_dsl.yaml_catalog import YamlFieldCatalog, compute_catalog_version, CatalogError
from alpha_dsl.fields import Grain
from alpha_dsl import ValueType


def _write(tmp_path, name, body):
    p = tmp_path / name
    p.write_text(body)
    return p


def test_loads_fields_and_resolves(tmp_path):
    p = _write(tmp_path, "price.yaml", """
fields:
  - name: close
    value_type: numeric_matrix
    grain: symbol_daily
    mart_column: close
    mart: curated_fields_price_daily
  - name: vix
    value_type: numeric_matrix
    grain: macro_daily
    mart_column: vix
    mart: curated_macro_daily
""")
    cat = YamlFieldCatalog([p])
    assert cat.resolve("close").value_type == ValueType.NUMERIC_MATRIX
    assert cat.resolve("close").mart == "curated_fields_price_daily"
    assert cat.resolve("vix").grain == Grain.MACRO_DAILY
    assert cat.resolve("vix").mart == "curated_macro_daily"
    assert cat.resolve("nope") is None


def test_duplicate_name_raises(tmp_path):
    p = _write(tmp_path, "a.yaml", """
fields:
  - {name: close, value_type: numeric_matrix, grain: symbol_daily, mart_column: close, mart: curated_fields_price_daily}
  - {name: close, value_type: numeric_matrix, grain: symbol_daily, mart_column: c2, mart: curated_fields_price_daily}
""")
    with pytest.raises(CatalogError, match="duplicate field"):
        YamlFieldCatalog([p])


def test_requires_exactly_one_source(tmp_path):
    p = _write(tmp_path, "a.yaml", """
fields:
  - {name: close, value_type: numeric_matrix, grain: symbol_daily, mart: curated_fields_price_daily}
""")
    with pytest.raises(CatalogError, match="exactly one"):
        YamlFieldCatalog([p])


def test_requires_exactly_one_source_not_both(tmp_path):
    p = _write(tmp_path, "a.yaml", """
fields:
  - {name: close, value_type: numeric_matrix, grain: symbol_daily, mart_column: close, expression: "close * 2", mart: curated_fields_price_daily}
""")
    with pytest.raises(CatalogError, match="exactly one"):
        YamlFieldCatalog([p])


def test_missing_or_bad_mart_raises(tmp_path):
    p = _write(tmp_path, "a.yaml", """
fields:
  - {name: close, value_type: numeric_matrix, grain: symbol_daily, mart_column: close}
""")
    with pytest.raises(CatalogError, match="missing or bad 'mart'"):
        YamlFieldCatalog([p])


def test_catalog_version_stable_and_sensitive(tmp_path):
    p1 = _write(tmp_path, "a.yaml", "fields: [{name: close, value_type: numeric_matrix, grain: symbol_daily, mart_column: close, mart: curated_fields_price_daily}]")
    v1 = compute_catalog_version([p1])
    assert v1 == compute_catalog_version([p1])
    p1.write_text("fields: [{name: close, value_type: numeric_matrix, grain: symbol_daily, mart_column: adj_close, mart: curated_fields_price_daily}]")
    assert compute_catalog_version([p1]) != v1


def test_dsl_unit_is_read_into_field_spec(tmp_path):
    p = _write(tmp_path, "price.yaml", """
fields:
  - {name: close, value_type: numeric_matrix, mart_column: close, dsl_unit: "CSPrice:1", mart: curated_fields_price_daily}
  - {name: revenue, value_type: numeric_matrix, mart_column: revenue, mart: curated_fields_fundamental_daily}
""")
    cat = YamlFieldCatalog([p])
    assert cat.resolve("close").dsl_unit == "CSPrice:1"
    assert cat.resolve("revenue").dsl_unit is None


@pytest.mark.parametrize("bad", ['"Price:1"', '"CSPrice:1.5"', "1"])
def test_bad_dsl_unit_fails_catalog_load(tmp_path, bad):
    p = _write(tmp_path, "price.yaml", f"""
fields:
  - {{name: close, value_type: numeric_matrix, mart_column: close, dsl_unit: {bad}, mart: curated_fields_price_daily}}
""")
    with pytest.raises(CatalogError, match="dsl_unit"):
        YamlFieldCatalog([p])


def test_dsl_unit_on_group_field_fails_catalog_load(tmp_path):
    p = _write(tmp_path, "dim.yaml", """
fields:
  - {name: industry, value_type: group_field, grain: group_daily, mart_column: industry, dsl_unit: "CSPrice:1", mart: curated_fields_group_daily}
""")
    with pytest.raises(CatalogError, match="dsl_unit"):
        YamlFieldCatalog([p])

