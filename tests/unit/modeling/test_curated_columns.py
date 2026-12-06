import sys
import types

import pytest

from pipelines.modeling import curated_columns


class _Field:
    def __init__(self, name):
        self.name = name


class _Table:
    def __init__(self, cols):
        self._cols = cols

    def schema(self):
        return types.SimpleNamespace(fields=[_Field(c) for c in self._cols])


class _Catalog:
    def __init__(self, tables):
        self.tables = tables
        self.loaded = []

    def load_table(self, ident):
        self.loaded.append(ident)
        if ident not in self.tables:
            from pyiceberg.exceptions import NoSuchTableError

            raise NoSuchTableError(ident)
        return _Table(self.tables[ident])


@pytest.fixture
def fake_catalog(monkeypatch):
    cat = _Catalog({
        "curated.curated_fields_price_daily": ["date", "security_id", "close"],
        "curated.curated_fields_vwap_daily": ["date", "security_id", "vwap"],
    })
    monkeypatch.setattr("pyiceberg.catalog.load_catalog", lambda name, **kw: cat)
    monkeypatch.delitem(sys.modules, "trino", raising=False)
    return cat


def test_returns_column_names_per_table_from_the_curated_namespace(fake_catalog):
    got = curated_columns.read_curated_columns(
        ["curated_fields_price_daily", "curated_fields_vwap_daily"]
    )
    assert got == {
        "curated_fields_price_daily": {"date", "security_id", "close"},
        "curated_fields_vwap_daily": {"date", "security_id", "vwap"},
    }
    assert fake_catalog.loaded == [
        "curated.curated_fields_price_daily",
        "curated.curated_fields_vwap_daily",
    ]


def test_missing_table_gives_an_empty_column_set_like_the_trino_version(fake_catalog):
    got = curated_columns.read_curated_columns(["curated_fields_price_daily", "no_such_mart"])
    assert got["no_such_mart"] == set()
    assert got["curated_fields_price_daily"] == {"date", "security_id", "close"}


def test_empty_names_returns_empty_without_touching_the_catalog(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("không được mở catalog khi không có tên bảng")

    monkeypatch.setattr("pyiceberg.catalog.load_catalog", boom)
    assert curated_columns.read_curated_columns([]) == {}


def test_does_not_need_a_trino_client(fake_catalog, monkeypatch):
    monkeypatch.setitem(sys.modules, "trino", None)
    for var in ("TRINO_HOST", "TRINO_PORT"):
        monkeypatch.delenv(var, raising=False)
    assert curated_columns.read_curated_columns(["curated_fields_price_daily"])
