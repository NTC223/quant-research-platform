from __future__ import annotations

import datetime as dt
from pathlib import Path
import pyarrow as pa
import pytest
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import DateType, DoubleType, NestedField, StringType

from scripts.dev.check_column_invariant import check_column_invariant, main


@pytest.fixture
def sqlite_catalog(tmp_path: Path):
    cat = SqlCatalog("test_sqlite", uri=f"sqlite:///{tmp_path}/cat.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")
    return cat


def test_check_column_invariant_only_changed_column_diff_exits_0(sqlite_catalog):
    schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "unchanged_col", DoubleType(), required=False),
        NestedField(4, "changed_col", DoubleType(), required=False),
    )
    tbl = sqlite_catalog.create_table("curated.test_tbl_a", schema=schema)

    df_before = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "security_id": ["SEC1", "SEC2"],
        "unchanged_col": [100.0, 200.0],
        "changed_col": [1.0, 2.0],
    }, schema=schema.as_arrow())
    tbl.append(df_before)
    s_before = tbl.current_snapshot().snapshot_id

    df_after = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "security_id": ["SEC1", "SEC2"],
        "unchanged_col": [100.0, 200.0],
        "changed_col": [1.5, 2.5],
    }, schema=schema.as_arrow())
    tbl.overwrite(df_after)
    s_after = tbl.current_snapshot().snapshot_id

    res = check_column_invariant(
        table=tbl,
        table_name="curated.test_tbl_a",
        before_snapshot_id=s_before,
        after_snapshot_id=s_after,
        changed_columns=["changed_col"],
        key_cols=["date", "security_id"],
    )
    assert res["invariant_ok"] is True
    assert res["key_diff"] == 0
    assert res["col_diff"] == 0

    exit_code = main([
        "--table", "curated.test_tbl_a",
        "--before-snapshot", str(s_before),
        "--after-snapshot", str(s_after),
        "--changed-columns", "changed_col",
        "--key", "date,security_id",
    ], catalog=sqlite_catalog)
    assert exit_code == 0


def test_check_column_invariant_other_column_diff_exits_1(sqlite_catalog):
    schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "unchanged_col", DoubleType(), required=False),
        NestedField(4, "changed_col", DoubleType(), required=False),
    )
    tbl = sqlite_catalog.create_table("curated.test_tbl_b", schema=schema)

    df_before = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["SEC1"],
        "unchanged_col": [100.0],
        "changed_col": [1.0],
    }, schema=schema.as_arrow())
    tbl.append(df_before)
    s_before = tbl.current_snapshot().snapshot_id

    df_after = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["SEC1"],
        "unchanged_col": [100.0001],
        "changed_col": [2.0],
    }, schema=schema.as_arrow())
    tbl.overwrite(df_after)
    s_after = tbl.current_snapshot().snapshot_id

    res = check_column_invariant(
        table=tbl,
        table_name="curated.test_tbl_b",
        before_snapshot_id=s_before,
        after_snapshot_id=s_after,
        changed_columns=["changed_col"],
        key_cols=["date", "security_id"],
    )
    assert res["invariant_ok"] is False
    assert res["col_diff"] > 0

    exit_code = main([
        "--table", "curated.test_tbl_b",
        "--before-snapshot", str(s_before),
        "--after-snapshot", str(s_after),
        "--changed-columns", "changed_col",
        "--key", "date,security_id",
    ], catalog=sqlite_catalog)
    assert exit_code == 1


def test_check_column_invariant_added_row_exits_1(sqlite_catalog):
    schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "col_val", DoubleType(), required=False),
    )
    tbl = sqlite_catalog.create_table("curated.test_tbl_c", schema=schema)

    df_before = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["SEC1"],
        "col_val": [10.0],
    }, schema=schema.as_arrow())
    tbl.append(df_before)
    s_before = tbl.current_snapshot().snapshot_id

    df_after = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 1)],
        "security_id": ["SEC1", "SEC2"],
        "col_val": [10.0, 20.0],
    }, schema=schema.as_arrow())
    tbl.overwrite(df_after)
    s_after = tbl.current_snapshot().snapshot_id

    res = check_column_invariant(
        table=tbl,
        table_name="curated.test_tbl_c",
        before_snapshot_id=s_before,
        after_snapshot_id=s_after,
        changed_columns=["col_val"],
        key_cols=["date", "security_id"],
    )
    assert res["invariant_ok"] is False
    assert res["key_diff"] > 0

    exit_code = main([
        "--table", "curated.test_tbl_c",
        "--before-snapshot", str(s_before),
        "--after-snapshot", str(s_after),
        "--changed-columns", "col_val",
        "--key", "date,security_id",
    ], catalog=sqlite_catalog)
    assert exit_code == 1


def test_check_column_invariant_add_columns_exits_0(sqlite_catalog):
    schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "c1", DoubleType(), required=False),
    )
    tbl = sqlite_catalog.create_table("curated.test_tbl_d", schema=schema)

    df_before = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "security_id": ["SEC1", "SEC2"],
        "c1": [10.0, 20.0],
    }, schema=schema.as_arrow())
    tbl.append(df_before)
    s_before = tbl.current_snapshot().snapshot_id

    with tbl.update_schema() as update:
        update.add_column("c2", DoubleType())

    df_after = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "security_id": ["SEC1", "SEC2"],
        "c1": [10.0, 20.0],
        "c2": [99.0, 88.0],
    }, schema=tbl.schema().as_arrow())
    tbl.overwrite(df_after)
    s_after = tbl.current_snapshot().snapshot_id

    res = check_column_invariant(
        table=tbl,
        table_name="curated.test_tbl_d",
        before_snapshot_id=s_before,
        after_snapshot_id=s_after,
        changed_columns=["c2"],
        key_cols=["date", "security_id"],
    )
    assert res["invariant_ok"] is True
    assert res["key_diff"] == 0
    assert res["col_diff"] == 0

    exit_code = main([
        "--table", "curated.test_tbl_d",
        "--before-snapshot", str(s_before),
        "--after-snapshot", str(s_after),
        "--changed-columns", "c2",
        "--key", "date,security_id",
    ], catalog=sqlite_catalog)
    assert exit_code == 0


def test_check_column_invariant_deleted_row_exits_1(sqlite_catalog):
    schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "c1", DoubleType(), required=False),
    )
    tbl = sqlite_catalog.create_table("curated.test_tbl_del", schema=schema)

    df_before = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "security_id": ["SEC1", "SEC2"],
        "c1": [10.0, 20.0],
    }, schema=schema.as_arrow())
    tbl.append(df_before)
    s_before = tbl.current_snapshot().snapshot_id

    df_after = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["SEC1"],
        "c1": [10.0],
    }, schema=schema.as_arrow())
    tbl.overwrite(df_after)
    s_after = tbl.current_snapshot().snapshot_id

    res = check_column_invariant(
        table=tbl,
        table_name="curated.test_tbl_del",
        before_snapshot_id=s_before,
        after_snapshot_id=s_after,
        changed_columns=["c1"],
        key_cols=["date", "security_id"],
    )
    assert res["invariant_ok"] is False
    assert res["key_diff"] > 0

    exit_code = main([
        "--table", "curated.test_tbl_del",
        "--before-snapshot", str(s_before),
        "--after-snapshot", str(s_after),
        "--changed-columns", "c1",
        "--key", "date,security_id",
    ], catalog=sqlite_catalog)
    assert exit_code == 1


def test_check_column_invariant_macro_table(sqlite_catalog):
    schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "vix", DoubleType(), required=False),
        NestedField(3, "gdp", DoubleType(), required=False),
    )
    tbl = sqlite_catalog.create_table("curated.test_macro", schema=schema)

    df_before = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "vix": [15.0, 16.0],
        "gdp": [100.0, 100.0],
    }, schema=schema.as_arrow())
    tbl.append(df_before)
    s_before = tbl.current_snapshot().snapshot_id

    df_after = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "vix": [15.5, 16.5],
        "gdp": [100.0, 100.0],
    }, schema=schema.as_arrow())
    tbl.overwrite(df_after)
    s_after = tbl.current_snapshot().snapshot_id

    res = check_column_invariant(
        table=tbl,
        table_name="curated.test_macro",
        before_snapshot_id=s_before,
        after_snapshot_id=s_after,
        changed_columns=["vix"],
        key_cols=["date"],
    )
    assert res["invariant_ok"] is True
    assert res["key_diff"] == 0
    assert res["col_diff"] == 0

    exit_code = main([
        "--table", "curated.test_macro",
        "--before-snapshot", str(s_before),
        "--after-snapshot", str(s_after),
        "--changed-columns", "vix",
        "--key", "date",
    ], catalog=sqlite_catalog)
    assert exit_code == 0


def test_check_column_invariant_non_float_columns_no_is_nan_crash(sqlite_catalog):
    from pyiceberg.types import IntegerType

    schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "category_str", StringType(), required=False),
        NestedField(4, "status_int", IntegerType(), required=False),
        NestedField(5, "changed_col", DoubleType(), required=False),
    )
    tbl = sqlite_catalog.create_table("curated.test_non_float", schema=schema)

    df_before = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "security_id": ["S1", "S2"],
        "category_str": ["tech", "finance"],
        "status_int": [1, 2],
        "changed_col": [10.0, 20.0],
    }, schema=schema.as_arrow())
    tbl.append(df_before)
    s_before = tbl.current_snapshot().snapshot_id

    df_after = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "security_id": ["S1", "S2"],
        "category_str": ["health", "finance"],
        "status_int": [9, 2],
        "changed_col": [15.0, 25.0],
    }, schema=schema.as_arrow())
    tbl.overwrite(df_after)
    s_after = tbl.current_snapshot().snapshot_id

    res = check_column_invariant(
        table=tbl,
        table_name="curated.test_non_float",
        before_snapshot_id=s_before,
        after_snapshot_id=s_after,
        changed_columns=["changed_col"],
        key_cols=["date", "security_id"],
    )

    assert res["invariant_ok"] is False
    assert len(res["mismatched_sample"]) > 0
    sample = res["mismatched_sample"][0]
    assert sample["type"] == "column_mismatch"
    assert "category_str" in sample["diffs"] or "status_int" in sample["diffs"]

    exit_code = main([
        "--table", "curated.test_non_float",
        "--before-snapshot", str(s_before),
        "--after-snapshot", str(s_after),
        "--changed-columns", "changed_col",
        "--key", "date,security_id",
    ], catalog=sqlite_catalog)
    assert exit_code == 1


def test_check_column_invariant_row_count_mismatch_fails(sqlite_catalog):
    schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "val", DoubleType(), required=False),
    )
    tbl = sqlite_catalog.create_table("curated.test_row_count", schema=schema)

    df_before = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "security_id": ["S1", "S2"],
        "val": [10.0, 20.0],
    }, schema=schema.as_arrow())
    tbl.append(df_before)
    s_before = tbl.current_snapshot().snapshot_id

    df_after = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "val": [10.0],
    }, schema=schema.as_arrow())
    tbl.overwrite(df_after)
    s_after = tbl.current_snapshot().snapshot_id

    res = check_column_invariant(
        table=tbl,
        table_name="curated.test_row_count",
        before_snapshot_id=s_before,
        after_snapshot_id=s_after,
        changed_columns=[],
        key_cols=["date", "security_id"],
    )

    assert res["invariant_ok"] is False
    assert res["rows_before"] != res["rows_after"]
    assert res["rows_before"] == 2
    assert res["rows_after"] == 1


def test_check_column_invariant_deleted_year_detected(sqlite_catalog):
    schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "val", DoubleType(), required=False),
    )
    tbl = sqlite_catalog.create_table("curated.test_tbl_del_yr", schema=schema)

    df_before = pa.Table.from_pydict({
        "date": [dt.date(2024, 6, 1), dt.date(2025, 6, 1)],
        "security_id": ["S1", "S1"],
        "val": [10.0, 20.0],
    }, schema=schema.as_arrow())
    tbl.append(df_before)
    s_before = tbl.current_snapshot().snapshot_id

    df_after = pa.Table.from_pydict({
        "date": [dt.date(2024, 6, 1)],
        "security_id": ["S1"],
        "val": [10.0],
    }, schema=schema.as_arrow())
    tbl.overwrite(df_after)
    s_after = tbl.current_snapshot().snapshot_id

    res = check_column_invariant(
        table=tbl,
        table_name="curated.test_tbl_del_yr",
        before_snapshot_id=s_before,
        after_snapshot_id=s_after,
        changed_columns=["dummy_col"],
        key_cols=["date", "security_id"],
    )

    assert res["invariant_ok"] is False
    assert res["key_diff"] > 0
    assert res["rows_before"] == 2
    assert res["rows_after"] == 1
    scanned_years = [ys["year"] for ys in res["year_summaries"]]
    assert "2024" in scanned_years
    assert "2025" in scanned_years

