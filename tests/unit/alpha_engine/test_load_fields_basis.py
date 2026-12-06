from __future__ import annotations

import datetime as dt

import pyarrow as pa

from alpha_engine import iceberg_reader
from alpha_engine.basis import BASIS_PRICE_COL, BASIS_SPLIT_COL

_MART_COLS = {"close": "raw_close", "raw_close": "raw_close", "volume": "raw_volume", "returns": "returns"}
_BASIS = {"close": (1, 0), "raw_close": (0, 0), "volume": (0, -1), "returns": (0, 0)}


def _load(monkeypatch, fields):
    monkeypatch.setattr(iceberg_reader, "_grain_of", lambda f: "symbol_daily")
    monkeypatch.setattr(iceberg_reader, "_mart_column_of", lambda f: _MART_COLS[f], raising=False)
    monkeypatch.setattr(iceberg_reader, "_basis_of", lambda f: _BASIS[f], raising=False)
    monkeypatch.setattr(iceberg_reader, "latest_common_build_id", lambda cat, tables: "B")
    monkeypatch.setattr(iceberg_reader, "pin", lambda cat, tables, bid: {t: 1 for t in tables})

    class _Scan:
        def to_arrow(self):
            return pa.table({
                "date": [dt.date(2024, 1, d) for d in (2, 3, 4)],
                "security_id": ["S"] * 3,
                "raw_close": [100.0, 102.0, 51.0],
                "raw_volume": [10.0, 10.0, 20.0],
                "returns": [0.0, 0.1, 0.2],
                "price_basis_factor": [1.0, 1.0, 2.0],
                "split_basis_factor": [1.0, 1.0, 2.0],
            })

    class _Tbl:
        def scan(self, **kw):
            return _Scan()

    class _Cat:
        def load_table(self, name):
            return _Tbl()

    df, _ = iceberg_reader.load_fields(_Cat(), fields, dt.date(2024, 1, 1), dt.date(2024, 1, 5))
    return df


def test_price_fields_returned_as_value_of_the_day(monkeypatch):
    df = _load(monkeypatch, ["close", "raw_close", "volume"])
    assert df["close"].to_list() == [100.0, 102.0, 51.0]
    assert df["raw_close"].to_list() == [100.0, 102.0, 51.0]
    assert df["volume"].to_list() == [10.0, 10.0, 20.0]
    assert df[BASIS_PRICE_COL].to_list() == [1.0, 1.0, 2.0]
    assert df[BASIS_SPLIT_COL].to_list() == [1.0, 1.0, 2.0]


def test_factor_columns_present_without_price_fields(monkeypatch):
    df = _load(monkeypatch, ["returns"])
    assert df["returns"].to_list() == [0.0, 0.1, 0.2]
    assert df[BASIS_PRICE_COL].to_list() == [1.0, 1.0, 2.0]
    assert df[BASIS_SPLIT_COL].to_list() == [1.0, 1.0, 2.0]
