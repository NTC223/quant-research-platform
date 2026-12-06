from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from typing import Any

import polars as pl
import pyarrow.compute as pc
from pyiceberg.catalog import load_catalog
from pyiceberg.expressions import And, GreaterThanOrEqual, LessThan

from scripts.dev.check_recompute_invariant import compare_polars_dataframes


def get_table_years(table: Any, snapshot_ids: list[int | None] | None = None) -> list[int]:
    years: set[int] = set()
    if hasattr(table, "inspect"):
        try:
            p_table = table.inspect.partitions()
            if "partition" in getattr(p_table, "column_names", []):
                for row in p_table.to_pylist():
                    part_dict = row.get("partition") or {}
                    dm = part_dict.get("date_month")
                    if dm is not None and isinstance(dm, int):
                        y = 1970 + dm // 12
                        years.add(y)
        except Exception:
            pass

    fields = [f.name for f in table.schema().fields]
    if "date" in fields:
        snaps = snapshot_ids if snapshot_ids is not None else [None]
        for s in snaps:
            try:
                scan = table.scan(snapshot_id=s, selected_fields=("date",)) if s is not None else table.scan(selected_fields=("date",))
                arrow_dates = scan.to_arrow()["date"]
                if len(arrow_dates) > 0:
                    try:
                        distinct_yrs = pc.unique(pc.year(arrow_dates)).to_pylist()
                        years.update(y for y in distinct_yrs if y is not None)
                    except Exception:
                        min_d = pc.min(arrow_dates).as_py()
                        max_d = pc.max(arrow_dates).as_py()
                        if min_d and max_d:
                            start_year = min_d.year if hasattr(min_d, "year") else int(str(min_d)[:4])
                            end_year = max_d.year if hasattr(max_d, "year") else int(str(max_d)[:4])
                            years.update(range(start_year, end_year + 1))
            except Exception:
                pass

    return sorted(years)


def find_mismatched_rows(
    df_b: pl.DataFrame,
    df_a: pl.DataFrame,
    key_cols: list[str],
    max_rows: int = 20,
) -> list[dict[str, Any]]:
    mismatches: list[dict[str, Any]] = []

    k_b = df_b.select(key_cols)
    k_a = df_a.select(key_cols)

    only_in_b = k_b.join(k_a, on=key_cols, how="anti")
    for row in only_in_b.head(max_rows).iter_rows(named=True):
        mismatches.append({"type": "deleted_row", "key": row})
        if len(mismatches) >= max_rows:
            return mismatches

    only_in_a = k_a.join(k_b, on=key_cols, how="anti")
    for row in only_in_a.head(max_rows - len(mismatches)).iter_rows(named=True):
        mismatches.append({"type": "added_row", "key": row})
        if len(mismatches) >= max_rows:
            return mismatches

    common_cols = [c for c in df_b.columns if c in df_a.columns and c not in key_cols]
    if common_cols:
        joined = df_b.join(df_a, on=key_cols, suffix="_after")
        diff_conditions = []
        for c in common_cols:
            cond = (pl.col(c) != pl.col(f"{c}_after")) | (pl.col(c).is_null() != pl.col(f"{c}_after").is_null())
            if df_b.schema[c].is_float():
                cond = cond | (pl.col(c).is_nan() != pl.col(f"{c}_after").is_nan())
            diff_conditions.append(cond)
        or_filter = diff_conditions[0]
        for cond in diff_conditions[1:]:
            or_filter = or_filter | cond

        diff_df = joined.filter(or_filter)
        for row in diff_df.head(max_rows - len(mismatches)).iter_rows(named=True):
            key_val = {k: row[k] for k in key_cols}
            diff_cols = {}
            for c in common_cols:
                v_b = row[c]
                v_a = row[f"{c}_after"]
                is_nan_both = False
                if isinstance(v_b, float) and isinstance(v_a, float) and math.isnan(v_b) and math.isnan(v_a):
                    is_nan_both = True
                if v_b != v_a and not is_nan_both:
                    diff_cols[c] = {"before": v_b, "after": v_a}
            mismatches.append({"type": "column_mismatch", "key": key_val, "diffs": diff_cols})
            if len(mismatches) >= max_rows:
                return mismatches

    return mismatches


def check_column_invariant(
    table: Any,
    table_name: str,
    before_snapshot_id: int,
    after_snapshot_id: int,
    changed_columns: list[str],
    key_cols: list[str] | None = None,
    years: list[int] | None = None,
) -> dict[str, Any]:
    keys = key_cols or (
        ["date", "security_id"]
        if "security_id" in [f.name for f in table.schema().fields]
        else ["date"]
    )

    years_to_scan: list[int | None] = (
        [int(y) for y in years]
        if years is not None
        else get_table_years(table, snapshot_ids=[before_snapshot_id, after_snapshot_id])  # type: ignore[list-item]
    )
    if not years_to_scan:
        years_to_scan = [None]

    total_rows_before = 0
    total_rows_after = 0
    total_key_diff = 0
    total_col_diff = 0
    year_summaries: list[dict[str, Any]] = []
    all_mismatches: list[dict[str, Any]] = []

    for yr in years_to_scan:
        if yr is None:
            scan_b = table.scan(snapshot_id=before_snapshot_id)
            scan_a = table.scan(snapshot_id=after_snapshot_id)
            yr_label = "all"
        else:
            start_d = dt.date(yr, 1, 1)
            end_d = dt.date(yr + 1, 1, 1)
            date_filter = And(GreaterThanOrEqual("date", start_d), LessThan("date", end_d))
            scan_b = table.scan(snapshot_id=before_snapshot_id, row_filter=date_filter)
            scan_a = table.scan(snapshot_id=after_snapshot_id, row_filter=date_filter)
            yr_label = str(yr)

        df_b = pl.from_arrow(scan_b.to_arrow())
        df_a = pl.from_arrow(scan_a.to_arrow())

        rows_b = len(df_b)
        rows_a = len(df_a)
        total_rows_before += rows_b
        total_rows_after += rows_a

        k_b = df_b.select(keys).sort(keys)
        k_a = df_a.select(keys).sort(keys)

        key_diff_count = 0
        if not k_b.equals(k_a):
            k_diff = compare_polars_dataframes(k_b, k_a)
            key_diff_count = k_diff["only_before"] + k_diff["only_after"]
            if key_diff_count == 0 and rows_b != rows_a:
                key_diff_count = abs(rows_b - rows_a)
            total_key_diff += key_diff_count
        elif rows_b != rows_a:
            key_diff_count = abs(rows_b - rows_a)
            total_key_diff += key_diff_count

        b_drop = [c for c in changed_columns if c in df_b.columns]
        a_drop = [c for c in changed_columns if c in df_a.columns]
        df_b_filtered = df_b.drop(b_drop)
        df_a_filtered = df_a.drop(a_drop)

        col_diff = compare_polars_dataframes(df_b_filtered, df_a_filtered)
        col_diff_count = col_diff["only_before"] + col_diff["only_after"]
        total_col_diff += col_diff_count

        if (key_diff_count > 0 or col_diff_count > 0) and len(all_mismatches) < 20:
            mismatches = find_mismatched_rows(
                df_b_filtered,
                df_a_filtered,
                key_cols=keys,
                max_rows=20 - len(all_mismatches),
            )
            all_mismatches.extend(mismatches)

        year_summaries.append({
            "year": yr_label,
            "rows_before": rows_b,
            "rows_after": rows_a,
            "key_diff": key_diff_count,
            "col_diff": col_diff_count,
            "ok": (key_diff_count == 0 and col_diff_count == 0 and rows_b == rows_a),
        })

    invariant_ok = (total_key_diff == 0 and total_col_diff == 0 and total_rows_before == total_rows_after)
    return {
        "table": table_name,
        "rows_before": total_rows_before,
        "rows_after": total_rows_after,
        "key_diff": total_key_diff,
        "col_diff": total_col_diff,
        "invariant_ok": invariant_ok,
        "year_summaries": year_summaries,
        "mismatched_sample": all_mismatches[:20],
    }


def main(argv: list[str] | None = None, catalog: Any | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Kiểm tra bất biến I3-cột giữa hai snapshot Iceberg sau thao tác cột."
    )
    parser.add_argument("--table", required=True, help="Tên bảng kèm namespace (vd: curated.curated_fields_price_daily)")
    parser.add_argument("--before-snapshot", type=int, required=True, help="Snapshot ID trước thao tác")
    parser.add_argument("--after-snapshot", type=int, required=True, help="Snapshot ID sau thao tác")
    parser.add_argument("--changed-columns", required=True, help="Danh sách cột thay đổi phân cách bởi dấu phẩy")
    parser.add_argument("--key", default="date,security_id", help="Các cột khoá phân cách bằng dấu phẩy (mặc định: date,security_id)")
    parser.add_argument("--years", help="Danh sách năm cần kiểm tra phân cách bằng dấu phẩy (tuỳ chọn)")
    parser.add_argument("--catalog", default="default", help="Tên catalog (mặc định: default)")

    args = parser.parse_args(argv)

    changed_cols = [c.strip() for c in args.changed_columns.split(",") if c.strip()]
    key_cols = [k.strip() for k in args.key.split(",") if k.strip()]
    years_list = [int(y.strip()) for y in args.years.split(",") if y.strip()] if args.years else None

    cat = catalog or load_catalog(args.catalog)
    tbl = cat.load_table(args.table)

    res = check_column_invariant(
        table=tbl,
        table_name=args.table,
        before_snapshot_id=args.before_snapshot,
        after_snapshot_id=args.after_snapshot,
        changed_columns=changed_cols,
        key_cols=key_cols,
        years=years_list,
    )

    print("\n" + "=" * 80)
    print(f"I3-COLUMN INVARIANT CHECK SUMMARY: {args.table}")
    print(f"Snapshot before: {args.before_snapshot} | Snapshot after: {args.after_snapshot}")
    print(f"Changed columns: {changed_cols} | Key columns: {key_cols}")
    print("-" * 80)
    print(f"{'Year':<8} | {'Rows Before':<12} | {'Rows After':<12} | {'Key Diff':<10} | {'Col Diff':<10} | {'Status'}")
    print("-" * 80)
    for ys in res["year_summaries"]:
        status = "OK" if ys["ok"] else "FAIL"
        print(f"{ys['year']:<8} | {ys['rows_before']:<12} | {ys['rows_after']:<12} | {ys['key_diff']:<10} | {ys['col_diff']:<10} | {status}")
    print("-" * 80)
    print(f"TOTAL: Rows before={res['rows_before']}, Rows after={res['rows_after']}, Key diff={res['key_diff']}, Col diff={res['col_diff']}")
    print("=" * 80)

    if not res["invariant_ok"]:
        print("\n❌ INVARIANT VIOLATION DETECTED! First mismatched rows (max 20):")
        for idx, m in enumerate(res["mismatched_sample"], 1):
            print(f"[{idx}] {json.dumps(m, default=str)}")
        return 1

    print("\n✅ Invariant check PASSED: all unchanged columns and keys preserved exactly.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
