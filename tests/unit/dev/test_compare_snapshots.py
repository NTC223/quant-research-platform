from __future__ import annotations

import datetime as dt
import json
from unittest.mock import MagicMock, patch
import polars as pl
import pytest

from scripts.dev.compare_snapshots import compare_frames, compare_snapshot, main


def test_identical_frames():
    df_a = pl.DataFrame({
        "date": [dt.date(2026, 11, 1), dt.date(2026, 11, 2)],
        "security_id": [1, 2],
        "x": [10.5, 20.0],
        "y": ["alpha", "beta"],
    })
    df_b = df_a.clone()

    res = compare_frames(df_a, df_b, cols=["x", "y"], keys=["date", "security_id"])

    assert res["rows_a"] == 2
    assert res["rows_b"] == 2
    assert res["missing_keys"] == 0
    assert res["mismatches"] == {}


def test_single_cell_mismatch():
    df_a = pl.DataFrame({
        "date": [dt.date(2026, 11, 1), dt.date(2026, 11, 2)],
        "security_id": [1, 2],
        "x": [10.5, 20.0],
        "y": ["alpha", "beta"],
    })
    df_b = pl.DataFrame({
        "date": [dt.date(2026, 11, 1), dt.date(2026, 11, 2)],
        "security_id": [1, 2],
        "x": [10.5, 99.9],
        "y": ["alpha", "beta"],
    })

    res = compare_frames(df_a, df_b, cols=["x", "y"], keys=["date", "security_id"])

    assert res["rows_a"] == 2
    assert res["rows_b"] == 2
    assert res["missing_keys"] == 0
    assert res["mismatches"] == {"x": 1}


def test_missing_row():
    df_a = pl.DataFrame({
        "date": [dt.date(2026, 11, 1), dt.date(2026, 11, 2), dt.date(2026, 11, 3)],
        "security_id": [1, 2, 3],
        "x": [1.0, 2.0, 3.0],
    })
    df_b = pl.DataFrame({
        "date": [dt.date(2026, 11, 1), dt.date(2026, 11, 2)],
        "security_id": [1, 2],
        "x": [1.0, 2.0],
    })

    res = compare_frames(df_a, df_b, cols=["x"], keys=["date", "security_id"])

    assert res["rows_a"] == 3
    assert res["rows_b"] == 2
    assert res["rows_a"] != res["rows_b"]
    assert res["missing_keys"] == 1
    assert res["mismatches"] == {}


def test_null_cells_equal():
    df_a = pl.DataFrame({
        "id": [1, 2, 3],
        "x": [1.0, None, 3.0],
        "s": ["foo", None, "bar"],
    })
    df_b = pl.DataFrame({
        "id": [1, 2, 3],
        "x": [1.0, None, 3.0],
        "s": ["foo", None, "bar"],
    })

    res = compare_frames(df_a, df_b, cols=["x", "s"], keys=["id"])

    assert res["rows_a"] == 3
    assert res["rows_b"] == 3
    assert res["missing_keys"] == 0
    assert res["mismatches"] == {}

    df_c = pl.DataFrame({
        "id": [1, 2, 3],
        "x": [1.0, 2.0, 3.0],
        "s": ["foo", None, "bar"],
    })
    res_diff = compare_frames(df_a, df_c, cols=["x", "s"], keys=["id"])
    assert res_diff["mismatches"] == {"x": 1}


def test_nan_cells_equal():
    df_a = pl.DataFrame({
        "id": [1, 2],
        "x": [float("nan"), 2.0],
    })
    df_b = pl.DataFrame({
        "id": [1, 2],
        "x": [float("nan"), 2.0],
    })

    res = compare_frames(df_a, df_b, cols=["x"], keys=["id"])
    assert res["missing_keys"] == 0
    assert res["mismatches"] == {}

    df_c = pl.DataFrame({
        "id": [1, 2],
        "x": [1.0, 2.0],
    })
    res2 = compare_frames(df_a, df_c, cols=["x"], keys=["id"])
    assert res2["mismatches"] == {"x": 1}


def test_float_exact_comparison():
    df_a = pl.DataFrame({
        "id": [1],
        "val": [1.000000000000001],
    })
    df_b = pl.DataFrame({
        "id": [1],
        "val": [1.000000000000002],
    })

    res = compare_frames(df_a, df_b, cols=["val"], keys=["id"])
    assert res["mismatches"] == {"val": 1}


def test_both_sides_missing_keys():
    df_a = pl.DataFrame({
        "id": [1, 2],
        "val": [10, 20],
    })
    df_b = pl.DataFrame({
        "id": [2, 3],
        "val": [20, 30],
    })

    res = compare_frames(df_a, df_b, cols=["val"], keys=["id"])
    assert res["rows_a"] == 2
    assert res["rows_b"] == 2
    assert res["missing_keys"] == 2
    assert res["mismatches"] == {}


def test_empty_frames():
    schema = {"id": pl.Int64, "x": pl.Float64}
    df_empty_a = pl.DataFrame(schema=schema)
    df_empty_b = pl.DataFrame(schema=schema)

    res = compare_frames(df_empty_a, df_empty_b, cols=["x"], keys=["id"])
    assert res["rows_a"] == 0
    assert res["rows_b"] == 0
    assert res["missing_keys"] == 0
    assert res["mismatches"] == {}


def test_cli_main(capsys):
    with patch("scripts.dev.compare_snapshots.load_catalog") as mock_load_cat, \
         patch("scripts.dev.compare_snapshots.compare_snapshot") as mock_comp:
        mock_comp.return_value = {
            "rows_a": 10,
            "rows_b": 10,
            "mismatches": {},
            "missing_keys": 0,
        }
        rc = main([
            "--table", "curated.curated_universe_membership",
            "--snap-a", "123",
            "--snap-b", "456",
            "--cols", "c1,c2",
            "--keys", "k1,k2",
            "--where", "date >= '2026-11-01'",
        ])
        assert rc == 0
        captured = capsys.readouterr()
        assert '"rows_a": 10' in captured.out
        mock_comp.assert_called_once()


def test_duplicate_keys_are_counted():
    a = pl.DataFrame({"k": [1, 2, 2], "x": [1.0, 2.0, 2.0]})
    b = pl.DataFrame({"k": [1, 2, 3], "x": [1.0, 2.0, 3.0]})
    res = compare_frames(a, b, cols=["x"], keys=["k"])
    assert res["dup_keys"] == 1


class MockTable:
    def __init__(self, df: pl.DataFrame, col_names: list[str] | None = None):
        self.df = df
        self._col_names = col_names if col_names is not None else df.columns

    def schema(self):
        s = MagicMock()
        s.names = self._col_names
        s.fields = [MagicMock(name=c) for c in self._col_names]
        s.identifier_field_names = set()
        return s

    def scan(self, **kwargs):
        mock_scan = MagicMock()
        mock_scan.to_polars.return_value = self.df
        return mock_scan


def test_compare_two_tables_current_snapshot():
    df_data = pl.DataFrame({
        "id": [1, 2],
        "x": [10.0, 20.0],
        "loaded_at": [dt.datetime(2026, 11, 1), dt.datetime(2026, 11, 2)],
    })
    mock_tbl_a = MockTable(df_data, col_names=["id", "x", "loaded_at"])
    mock_tbl_b = MockTable(df_data, col_names=["id", "x", "loaded_at"])

    res = compare_snapshot(
        table=mock_tbl_a,
        table_b=mock_tbl_b,
        cols="all-common",
        keys=["id"],
    )

    assert res["mismatches"] == {}
    assert res["cols_only_a"] == []
    assert res["cols_only_b"] == []
    assert res["rows_a"] == 2
    assert res["rows_b"] == 2


def test_compare_two_tables_reports_extra_columns(capsys):
    df_a = pl.DataFrame({
        "id": [1, 2],
        "x": [10.0, 20.0],
    })
    df_b = pl.DataFrame({
        "id": [1, 2],
        "x": [10.0, 20.0],
        "num_trades": [100, 200],
    })
    mock_tbl_a = MockTable(df_a, col_names=["id", "x"])
    mock_tbl_b = MockTable(df_b, col_names=["id", "x", "num_trades"])

    mock_catalog = MagicMock()
    mock_catalog.load_table.side_effect = lambda name: mock_tbl_a if name == "table_a" else mock_tbl_b

    with patch("scripts.dev.compare_snapshots.load_catalog", return_value=mock_catalog):
        rc = main([
            "--table", "table_a",
            "--table-b", "table_b",
            "--cols", "all-common",
            "--keys", "id",
        ])

    assert rc == 0
    captured = capsys.readouterr()
    res = json.loads(captured.out)
    assert res["cols_only_b"] == ["num_trades"]
    assert res["cols_only_a"] == []
    assert res["mismatches"] == {}


def test_compare_frames_rel_tol():
    df_a = pl.DataFrame({
        "id": [1, 2],
        "val": [10.0, 100.0],
        "other": ["a", "b"],
    })
    df_close = pl.DataFrame({
        "id": [1, 2],
        "val": [10.0 * (1.0 + 5e-13), 100.0 * (1.0 - 5e-13)],
        "other": ["a", "b"],
    })
    res_close = compare_frames(df_a, df_close, cols=["val", "other"], keys=["id"], rel_tol=1e-12)
    assert res_close["mismatches"] == {}

    df_diff = pl.DataFrame({
        "id": [1, 2],
        "val": [10.0 * (1.0 + 1e-9), 100.0],
        "other": ["a", "b"],
    })
    res_diff = compare_frames(df_a, df_diff, cols=["val", "other"], keys=["id"], rel_tol=1e-12)
    assert res_diff["mismatches"] == {"val": 1}


