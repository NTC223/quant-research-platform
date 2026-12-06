from __future__ import annotations

import datetime as dt
import polars as pl
import pyarrow as pa
import pytest

from alpha_engine import iceberg_reader


def test_load_fields_maps_mart_column_and_renames_to_field_name(monkeypatch):
    grains = {
        "foo": "symbol_daily",
        "m_foo": "macro_daily",
        "g_foo": "group_daily",
    }
    mart_cols = {
        "foo": "bar_col",
        "m_foo": "m_bar_col",
        "g_foo": "g_bar_col",
    }

    def _fake_grain_of(field: str) -> str:
        return grains[field]

    def _fake_mart_col_of(field: str) -> str:
        return mart_cols.get(field, field)

    monkeypatch.setattr(iceberg_reader, "_grain_of", _fake_grain_of)
    monkeypatch.setattr(iceberg_reader, "_mart_column_of", _fake_mart_col_of, raising=False)
    monkeypatch.setattr(iceberg_reader, "_basis_of", lambda f: (0, 0), raising=False)
    monkeypatch.setattr(iceberg_reader, "latest_common_build_id", lambda cat, tables: "BUILD_TEST")
    monkeypatch.setattr(iceberg_reader, "pin", lambda cat, tables, bid: {t: 1 for t in tables})

    scanned_fields: dict[str, tuple] = {}

    class _Scan:
        def __init__(self, table_name: str, selected_fields: tuple):
            self.table_name = table_name
            self.selected_fields = selected_fields

        def to_arrow(self):
            if "curated_fields_price_daily" in self.table_name:
                return pa.table({
                    "date": [dt.date(2024, 1, 2)],
                    "security_id": ["SEC1"],
                    "bar_col": [42.0],
                    "price_basis_factor": [1.0],
                    "split_basis_factor": [1.0],
                })
            elif "curated_fields_group_daily" in self.table_name:
                return pa.table({
                    "date": [dt.date(2024, 1, 2)],
                    "security_id": ["SEC1"],
                    "g_bar_col": ["TECH"],
                })
            elif "curated_macro_daily" in self.table_name:
                return pa.table({
                    "date": [dt.date(2024, 1, 2)],
                    "m_bar_col": [3.5],
                })
            raise ValueError(f"Unknown table {self.table_name}")

    class _Tbl:
        def __init__(self, name: str):
            self.name = name

        def scan(self, selected_fields=(), **kw):
            scanned_fields[self.name] = tuple(selected_fields)
            return _Scan(self.name, selected_fields)

    class _Cat:
        def load_table(self, name: str):
            return _Tbl(name)

    cat = _Cat()
    df, prov = iceberg_reader.load_fields(
        cat,
        fields=["foo", "m_foo", "g_foo"],
        win_start=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 5),
    )

    price_scanned = scanned_fields[iceberg_reader.ENGINE_MARTS["price"]]
    assert "bar_col" in price_scanned, f"selected_fields phải có bar_col, nhận: {price_scanned}"
    assert "foo" not in price_scanned, "selected_fields không được chứa tên field 'foo'"

    group_scanned = scanned_fields[iceberg_reader.ENGINE_MARTS["group"]]
    assert "g_bar_col" in group_scanned, f"selected_fields phải có g_bar_col, nhận: {group_scanned}"
    assert "g_foo" not in group_scanned, "selected_fields không được chứa tên field 'g_foo'"

    macro_scanned = scanned_fields[iceberg_reader.ENGINE_MARTS["macro"]]
    assert "m_bar_col" in macro_scanned, f"selected_fields phải có m_bar_col, nhận: {macro_scanned}"
    assert "m_foo" not in macro_scanned, "selected_fields không được chứa tên field 'm_foo'"

    assert "foo" in df.columns, f"khung trả về phải có cột 'foo', có: {df.columns}"
    assert "bar_col" not in df.columns, "khung trả về không được chứa cột mart_column 'bar_col'"
    assert "g_foo" in df.columns, f"khung trả về phải có cột 'g_foo', có: {df.columns}"
    assert "g_bar_col" not in df.columns, "khung trả về không được chứa cột mart_column 'g_bar_col'"
    assert "m_foo" in df.columns, f"khung trả về phải có cột 'm_foo', có: {df.columns}"
    assert "m_bar_col" not in df.columns, "khung trả về không được chứa cột mart_column 'm_bar_col'"

    assert df["foo"].to_list() == [42.0]
    assert df["g_foo"].to_list() == ["TECH"]
    assert df["m_foo"].to_list() == [3.5]


@pytest.mark.parametrize(
    "order",
    [
        ["fama_industry", "industry"],
        ["industry", "fama_industry"],
    ],
)
def test_load_fields_shared_mart_column_with_base_and_alias(monkeypatch, order):
    grains = {
        "fama_industry": "symbol_daily",
        "industry": "symbol_daily",
    }
    mart_cols = {
        "fama_industry": "fama_industry",
        "industry": "fama_industry",
    }

    monkeypatch.setattr(iceberg_reader, "_grain_of", lambda f: grains[f])
    monkeypatch.setattr(iceberg_reader, "_mart_column_of", lambda f: mart_cols[f], raising=False)
    monkeypatch.setattr(iceberg_reader, "_basis_of", lambda f: (0, 0), raising=False)
    monkeypatch.setattr(iceberg_reader, "latest_common_build_id", lambda cat, tables: "BUILD_TEST")
    monkeypatch.setattr(iceberg_reader, "pin", lambda cat, tables, bid: {t: 1 for t in tables})

    scanned_fields: dict[str, tuple] = {}

    class _Scan:
        def __init__(self, table_name: str, selected_fields: tuple):
            self.table_name = table_name
            self.selected_fields = selected_fields

        def to_arrow(self):
            if "curated_fields_price_daily" in self.table_name:
                return pa.table({
                    "date": [dt.date(2024, 1, 2)],
                    "security_id": ["SEC1"],
                    "price_basis_factor": [1.0],
                    "split_basis_factor": [1.0],
                })
            elif "curated_fields_group_daily" in self.table_name:
                return pa.table({
                    "date": [dt.date(2024, 1, 2)],
                    "security_id": ["SEC1"],
                    "fama_industry": ["TECH"],
                })
            raise ValueError(f"Unknown table {self.table_name}")

    class _Tbl:
        def __init__(self, name: str):
            self.name = name

        def scan(self, selected_fields=(), **kw):
            scanned_fields[self.name] = tuple(selected_fields)
            return _Scan(self.name, selected_fields)

    class _Cat:
        def load_table(self, name: str):
            return _Tbl(name)

    df, prov = iceberg_reader.load_fields(
        _Cat(),
        fields=order,
        win_start=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 5),
    )

    group_scanned = scanned_fields[iceberg_reader.ENGINE_MARTS["group"]]
    assert len(group_scanned) == len(set(group_scanned)), f"selected_fields có phần tử lặp: {group_scanned}"
    assert group_scanned.count("fama_industry") == 1

    assert "fama_industry" in df.columns, f"khung trả về thiếu 'fama_industry', có: {df.columns}"
    assert "industry" in df.columns, f"khung trả về thiếu 'industry', có: {df.columns}"
    assert df["fama_industry"].to_list() == ["TECH"]
    assert df["industry"].to_list() == ["TECH"]
    assert df["fama_industry"].to_list() == df["industry"].to_list()


def test_load_fields_shared_mart_column_two_different_aliases(monkeypatch):
    grains = {
        "alias_a": "symbol_daily",
        "alias_b": "symbol_daily",
    }
    mart_cols = {
        "alias_a": "shared_col",
        "alias_b": "shared_col",
    }

    monkeypatch.setattr(iceberg_reader, "_grain_of", lambda f: grains[f])
    monkeypatch.setattr(iceberg_reader, "_mart_column_of", lambda f: mart_cols[f], raising=False)
    monkeypatch.setattr(iceberg_reader, "_basis_of", lambda f: (0, 0), raising=False)
    monkeypatch.setattr(iceberg_reader, "latest_common_build_id", lambda cat, tables: "BUILD_TEST")
    monkeypatch.setattr(iceberg_reader, "pin", lambda cat, tables, bid: {t: 1 for t in tables})

    class _Scan:
        def __init__(self, table_name: str, selected_fields: tuple):
            self.table_name = table_name
            self.selected_fields = selected_fields

        def to_arrow(self):
            return pa.table({
                "date": [dt.date(2024, 1, 2)],
                "security_id": ["SEC1"],
                "shared_col": [99.0],
                "price_basis_factor": [1.0],
                "split_basis_factor": [1.0],
            })

    class _Tbl:
        def __init__(self, name: str):
            self.name = name

        def scan(self, selected_fields=(), **kw):
            return _Scan(self.name, selected_fields)

    class _Cat:
        def load_table(self, name: str):
            return _Tbl(name)

    df, prov = iceberg_reader.load_fields(
        _Cat(),
        fields=["alias_a", "alias_b"],
        win_start=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 5),
    )

    assert "alias_a" in df.columns, f"khung trả về thiếu 'alias_a', có: {df.columns}"
    assert "alias_b" in df.columns, f"khung trả về thiếu 'alias_b', có: {df.columns}"
    assert df["alias_a"].to_list() == [99.0]
    assert df["alias_b"].to_list() == [99.0]

