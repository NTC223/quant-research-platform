from pathlib import Path

import pytest

from alpha_dsl.yaml_catalog import CatalogError, load_catalog_dir

CATALOG = load_catalog_dir(Path(__file__).resolve().parents[2] / "configs" / "fields")
EXPECTED = {
    "open": ("raw_open", 1, 0), "high": ("raw_high", 1, 0), "low": ("raw_low", 1, 0), "close": ("raw_close", 1, 0),
    "vwap": ("raw_vwap", 1, 0), "typical_price": ("typical_price", 1, 0), "prev_close": ("prev_close", 1, 0),
    "volume": ("raw_volume", 0, -1), "adv20": ("adv20", 0, -1),
    "atr14": ("atr14", 1, 0), "adv30": ("adv30", 0, -1), "volume_sum_252": ("volume_sum_252", 0, -1),
}


def test_basis_fields_declare_column_and_exponents():
    for name, (column, p, q) in EXPECTED.items():
        spec = CATALOG.resolve(name)
        assert (spec.mart_column, spec.basis_price, spec.basis_split) == (column, p, q), name
        assert spec.pit_semantics == "observation", name


def test_every_other_field_is_basis_free():
    for name, spec in CATALOG.specs().items():
        if name not in EXPECTED:
            assert (spec.basis_price, spec.basis_split) == (0, 0), name


def test_factor_columns_and_adj_factor_are_not_fields():
    for name in ("price_basis_factor", "split_basis_factor", "adj_factor"):
        assert CATALOG.resolve(name) is None, name


_FIELD_LINE = ('fields:\n  - {name: x, value_type: numeric_matrix, grain: symbol_daily, mart_column: x, '
               'mart: curated_fields_price_daily, sign: signed, pit_semantics: observation, description: "d", basis: %s}\n')


@pytest.mark.parametrize("basis", ["{foo: 1}", "{price: 1.5}", "{price: true}", '{price: "1"}', "3"])
def test_bad_basis_raises_catalog_error(tmp_path, basis):
    (tmp_path / "f.yaml").write_text(_FIELD_LINE % basis, encoding="utf-8")
    with pytest.raises(CatalogError):
        load_catalog_dir(tmp_path)


def test_good_basis_loads(tmp_path):
    (tmp_path / "f.yaml").write_text(_FIELD_LINE % "{price: 1, split: -1}", encoding="utf-8")
    spec = load_catalog_dir(tmp_path).resolve("x")
    assert (spec.basis_price, spec.basis_split) == (1, -1)


def test_engine_loader_reads_basis():
    from alpha_engine.iceberg_reader import _basis_of
    assert _basis_of("close") == (1, 0)
    assert _basis_of("volume") == (0, -1)
    assert _basis_of("raw_close") == (0, 0)
    assert _basis_of("returns") == (0, 0)
