from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import polars as pl
from pyiceberg.catalog import load_catalog


def compare_frames(
    a: pl.DataFrame,
    b: pl.DataFrame,
    cols: list[str],
    keys: list[str],
    rel_tol: float = 0.0,
) -> dict[str, Any]:
    rows_a = len(a)
    rows_b = len(b)

    cols_only_a = [c for c in a.columns if c not in b.columns]
    cols_only_b = [c for c in b.columns if c not in a.columns]

    if rows_a == 0 and rows_b == 0:
        return {
            "rows_a": 0,
            "rows_b": 0,
            "mismatches": {},
            "missing_keys": 0,
            "cols_only_a": cols_only_a,
            "cols_only_b": cols_only_b,
        }

    if rows_a == 0:
        return {
            "rows_a": 0,
            "rows_b": rows_b,
            "mismatches": {},
            "missing_keys": rows_b,
            "cols_only_a": cols_only_a,
            "cols_only_b": cols_only_b,
        }

    if rows_b == 0:
        return {
            "rows_a": rows_a,
            "rows_b": 0,
            "mismatches": {},
            "missing_keys": rows_a,
            "cols_only_a": cols_only_a,
            "cols_only_b": cols_only_b,
        }

    a_keys = a.select(keys)
    b_keys = b.select(keys)
    missing_in_b = len(a_keys.join(b_keys, on=keys, how="anti"))
    missing_in_a = len(b_keys.join(a_keys, on=keys, how="anti"))
    missing_keys = missing_in_b + missing_in_a

    cols_to_check = [c for c in cols if c not in keys]
    mismatches: dict[str, int] = {}

    if cols_to_check:
        a_sub = a.select(keys + [pl.col(c).alias(f"{c}__a") for c in cols_to_check])
        b_sub = b.select(keys + [pl.col(c).alias(f"{c}__b") for c in cols_to_check])
        matched = a_sub.join(b_sub, on=keys, how="inner")

        if len(matched) > 0:
            for c in cols_to_check:
                col_a = pl.col(f"{c}__a")
                col_b = pl.col(f"{c}__b")
                is_float = matched.schema[f"{c}__a"] in (pl.Float32, pl.Float64)
                if is_float:
                    if rel_tol > 0:
                        max_abs = pl.max_horizontal(col_a.abs(), col_b.abs())
                        diff = (col_a - col_b).abs()
                        val_diff = (col_a.is_nan() != col_b.is_nan()) | (
                            ~col_a.is_nan() & ~col_b.is_nan() & (diff > (rel_tol * max_abs + rel_tol))
                        )
                    else:
                        val_diff = (col_a.is_nan() != col_b.is_nan()) | (
                            ~col_a.is_nan() & ~col_b.is_nan() & (col_a != col_b)
                        )
                else:
                    val_diff = col_a != col_b

                diff_expr = (col_a.is_null() != col_b.is_null()) | (
                    col_a.is_not_null() & col_b.is_not_null() & val_diff
                )
                diff_count = int(matched.select(diff_expr.cast(pl.Int64).sum()).item() or 0)
                if diff_count > 0:
                    mismatches[c] = diff_count

    dup_keys = (rows_a - a_keys.n_unique()) + (rows_b - b_keys.n_unique())
    return {
        "rows_a": rows_a,
        "rows_b": rows_b,
        "mismatches": mismatches,
        "missing_keys": missing_keys,
        "dup_keys": dup_keys,
        "cols_only_a": cols_only_a,
        "cols_only_b": cols_only_b,
    }


def compare_snapshot(
    table: str | Any,
    snap_a: int | None = None,
    snap_b: int | None = None,
    cols: list[str] | str = "all-common",
    keys: list[str] | None = None,
    where: Any = None,
    catalog: Any = None,
    table_b: str | Any = None,
    rel_tol: float = 0.0,
) -> dict[str, Any]:
    if catalog is None and (isinstance(table, str) or isinstance(table_b, str)):
        catalog = load_catalog("default")

    tbl_a = catalog.load_table(table) if isinstance(table, str) else table
    tbl_b = (catalog.load_table(table_b) if isinstance(table_b, str) else table_b) if table_b is not None else tbl_a

    def _get_col_names(t: Any) -> list[str]:
        if hasattr(t, "schema") and callable(t.schema):
            s = t.schema()
            if hasattr(s, "names"):
                return list(s.names)
            if hasattr(s, "fields"):
                return [f.name for f in s.fields]
        elif hasattr(t, "schema") and hasattr(t.schema, "names"):
            return list(t.schema.names)
        elif hasattr(t, "schema") and hasattr(t.schema, "fields"):
            return [f.name for f in t.schema.fields]
        elif hasattr(t, "columns"):
            return list(t.columns)
        return []

    cols_a = _get_col_names(tbl_a)
    cols_b = _get_col_names(tbl_b)

    if table_b is not None:
        cols_only_a = [c for c in cols_a if c not in cols_b]
        cols_only_b = [c for c in cols_b if c not in cols_a]
    else:
        cols_only_a = []
        cols_only_b = []

    if cols == "all-common" or cols == ["all-common"]:
        if table_b is not None:
            cols_to_compare = [c for c in cols_a if c in cols_b and c != "loaded_at"]
        else:
            cols_to_compare = [c for c in cols_a if c != "loaded_at"]
    else:
        cols_to_compare = list(cols)

    keys_list = list(keys) if keys is not None else []

    selected_fields_a = list(dict.fromkeys(keys_list + [c for c in cols_to_compare if not cols_a or c in cols_a]))
    scan_kwargs_a: dict[str, Any] = {}
    if selected_fields_a:
        scan_kwargs_a["selected_fields"] = tuple(selected_fields_a)
    if snap_a is not None:
        scan_kwargs_a["snapshot_id"] = snap_a
    if where is not None:
        scan_kwargs_a["row_filter"] = where

    selected_fields_b = list(dict.fromkeys(keys_list + [c for c in cols_to_compare if not cols_b or c in cols_b]))
    scan_kwargs_b: dict[str, Any] = {}
    if selected_fields_b:
        scan_kwargs_b["selected_fields"] = tuple(selected_fields_b)
    if snap_b is not None:
        scan_kwargs_b["snapshot_id"] = snap_b
    if where is not None:
        scan_kwargs_b["row_filter"] = where

    scan_a = tbl_a.scan(**scan_kwargs_a)
    scan_b = tbl_b.scan(**scan_kwargs_b)

    df_a = scan_a.to_polars()
    df_b = scan_b.to_polars()

    res = compare_frames(df_a, df_b, cols=cols_to_compare, keys=keys_list, rel_tol=rel_tol)
    res["cols_only_a"] = cols_only_a
    res["cols_only_b"] = cols_only_b
    return res


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="So sánh 2 snapshot Iceberg")
    parser.add_argument("--table", required=True, help="Tên bảng (vd: curated.curated_universe_membership)")
    parser.add_argument("--table-b", default=None, help="Tên bảng B nếu so hai bảng khác nhau")
    parser.add_argument("--snap-a", type=int, default=None, help="Snapshot ID A (trước)")
    parser.add_argument("--snap-b", type=int, default=None, help="Snapshot ID B (sau)")
    parser.add_argument("--cols", default="all-common", help="Danh sách cột so sánh cách nhau bằng dấu phẩy, hoặc 'all-common'")
    parser.add_argument("--keys", required=True, help="Danh sách khoá cách nhau bằng dấu phẩy")
    parser.add_argument("--where", default=None, help="Bộ lọc dòng (vd: date >= '2026-11-01')")
    parser.add_argument("--catalog", default="default", help="Tên catalog Iceberg (mặc định: default)")
    parser.add_argument("--rel-tol", type=float, default=0.0, help="Ngưỡng sai số tương đối cho cột float")

    args = parser.parse_args(argv)

    if args.cols == "all-common":
        cols: list[str] | str = "all-common"
    else:
        cols = [c.strip() for c in args.cols.split(",") if c.strip()]
    keys = [k.strip() for k in args.keys.split(",") if k.strip()]

    cat = load_catalog(args.catalog)

    res = compare_snapshot(
        table=args.table,
        snap_a=args.snap_a,
        snap_b=args.snap_b,
        cols=cols,
        keys=keys,
        where=args.where,
        catalog=cat,
        table_b=args.table_b,
        rel_tol=args.rel_tol,
    )

    print(json.dumps(res, indent=2))
    ok = (
        res["rows_a"] == res["rows_b"]
        and res.get("missing_keys", 0) == 0
        and res.get("dup_keys", 0) == 0
        and not res.get("mismatches")
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
