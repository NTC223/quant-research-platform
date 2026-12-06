#!/usr/bin/env python
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pyiceberg.expressions import And, GreaterThanOrEqual, LessThan

STANDARDIZE_INCREMENTAL_MODELS = [
    "std_tx_daily_price_bar",
    "std_tx_alpaca_daily_bar",
    "std_ac_valuation_metric",
]

DATA_BUILD_ID_PROPERTY = "data_build_id"

ENGINE_TABLES = [
    "curated_fields_price_daily",
    "curated_fields_vwap_daily",
    "curated_fields_fundamental_daily",
    "curated_fields_group_daily",
    "curated_fields_ratios_daily",
    "curated_fields_rolling_daily",
    "curated_macro_daily",
    "curated_universe_membership",
    "curated_dim_date",
]


def get_engine_tables(repo_root: Path | None = None) -> list[str]:
    root = repo_root or REPO_ROOT
    cfg_file = root / "configs" / "curated" / "incremental.yaml"
    if cfg_file.exists():
        try:
            import yaml

            data = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "engine_tables" in data:
                tables = data["engine_tables"]
                if isinstance(tables, list) and set(tables) == set(ENGINE_TABLES):
                    return list(tables)
        except Exception:
            pass
    return list(ENGINE_TABLES)

D9_TABLES = [
    "__spine_daily",
    "__fam_price",
    "__fam_vwap",
    "__fam_group",
    "__fam_fundamental",
    "__fam_ratios",
    "__fam_ttm",
    "__fam_earnings",
    "curated_universe_membership",
    "curated_fields_price_daily",
    "curated_fields_vwap_daily",
    "curated_fields_fundamental_daily",
    "curated_fields_group_daily",
    "curated_fields_ratios_daily",
    "curated_fields_rolling_daily",
    "curated_macro_daily",
    "curated_dim_date",
    "__fam_benchmark",
    "__fam_rolling",
    "curated_fact_daily_price",
    "curated_fact_alpaca_daily_bar",
    "curated_fact_valuation_metric",
]

TABLE_DATE_COLUMNS: dict[str, str] = {
    "curated_fact_daily_price": "trade_date",
    "curated_fact_alpaca_daily_bar": "trade_date",
    "curated_fact_valuation_metric": "trade_date",
    "std_tx_daily_price_bar": "trade_date",
    "std_tx_alpaca_daily_bar": "trade_date",
    "std_ac_valuation_metric": "trade_date",
}


def get_table_date_column(table_name: str) -> str:
    short_name = table_name.split(".")[-1]
    return TABLE_DATE_COLUMNS.get(short_name, "date")


def get_d9_tables(repo_root: Path | None = None) -> list[str]:
    root = repo_root or REPO_ROOT
    contract_file = root / "tests" / "unit" / "analytics" / "test_curated_incremental_contract.py"
    if contract_file.exists():
        try:
            import ast
            tree = ast.parse(contract_file.read_text(encoding="utf-8"))
            for node in tree.body:
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Set):
                    if any(isinstance(t, ast.Name) and t.id == "D9" for t in node.targets):
                        d9_set = {elt.value for elt in node.value.elts if isinstance(elt, ast.Constant)}
                        if d9_set:
                            return [t for t in D9_TABLES if t in d9_set] + sorted(d9_set - set(D9_TABLES))
        except Exception:
            pass
    return list(D9_TABLES)


def compare_polars_dataframes(
    df_before: Any,
    df_after: Any,
    recompute_from: dt.date | str | None = None,
    date_col: str | None = None,
) -> dict[str, int]:
    import polars as pl

    if date_col is None:
        if "trade_date" in df_before.columns:
            date_col = "trade_date"
        elif "date" in df_before.columns:
            date_col = "date"
        else:
            date_col = "date"

    if recompute_from is not None:
        rec_date = (
            dt.date.fromisoformat(recompute_from)
            if isinstance(recompute_from, str)
            else recompute_from
        )
        if date_col in df_before.columns:
            if df_before.schema[date_col] == pl.Date:
                df_before = df_before.filter(pl.col(date_col) < rec_date)
            else:
                df_before = df_before.filter(pl.col(date_col) < str(rec_date))
        if date_col in df_after.columns:
            if df_after.schema[date_col] == pl.Date:
                df_after = df_after.filter(pl.col(date_col) < rec_date)
            else:
                df_after = df_after.filter(pl.col(date_col) < str(rec_date))

    rows_before = len(df_before)
    rows_after = len(df_after)

    cols = list(df_before.columns)
    if set(cols) != set(df_after.columns):
        return {
            "rows_before": rows_before,
            "rows_after": rows_after,
            "only_before": rows_before,
            "only_after": rows_after,
        }

    key_cols = (
        [date_col, "security_id"]
        if "security_id" in df_before.columns and date_col in df_before.columns
        else ([date_col] if date_col in df_before.columns else cols)
    )

    df_before = df_before.select(cols).sort(key_cols)
    df_after = df_after.select(cols).sort(key_cols)

    if df_before.equals(df_after):
        return {
            "rows_before": rows_before,
            "rows_after": rows_after,
            "only_before": 0,
            "only_after": 0,
        }

    if rows_before == 0:
        return {
            "rows_before": 0,
            "rows_after": rows_after,
            "only_before": 0,
            "only_after": rows_after,
        }
    if rows_after == 0:
        return {
            "rows_before": rows_before,
            "rows_after": 0,
            "only_before": rows_before,
            "only_after": 0,
        }

    c1 = df_before.group_by(cols).len(name="__cnt1")
    c2 = df_after.group_by(cols).len(name="__cnt2")
    try:
        joined = c1.join(c2, on=cols, how="full", coalesce=True, nulls_equal=True)
    except TypeError:
        joined = c1.join(c2, on=cols, how="full", coalesce=True, join_nulls=True)

    c1_s = pl.col("__cnt1").cast(pl.Int64).fill_null(0)
    c2_s = pl.col("__cnt2").cast(pl.Int64).fill_null(0)
    diff1 = (c1_s - c2_s).clip(lower_bound=0)
    diff2 = (c2_s - c1_s).clip(lower_bound=0)

    only_before = int(joined.select(diff1.sum()).item() or 0)
    only_after = int(joined.select(diff2.sum()).item() or 0)

    return {
        "rows_before": rows_before,
        "rows_after": rows_after,
        "only_before": only_before,
        "only_after": only_after,
    }


def get_stamped_snapshots(table: Any) -> list[Any]:
    snapshots = getattr(getattr(table, "metadata", None), "snapshots", []) or []
    stamped = []
    for s in snapshots:
        summary = getattr(s, "summary", None)
        if summary is None:
            continue
        props = getattr(summary, "additional_properties", {}) or {}
        if isinstance(summary, dict):
            props = summary
        if isinstance(props, dict):
            val = props.get(DATA_BUILD_ID_PROPERTY)
            if isinstance(val, str) and val.strip():
                stamped.append(s)
    return stamped


def get_engine_build_timestamps(engine_table: Any) -> tuple[int, int]:
    stamped = get_stamped_snapshots(engine_table)
    if not stamped:
        raise ValueError(
            f"Bảng engine {getattr(engine_table, 'name', 'engine')} không có snapshot nào được đóng dấu {DATA_BUILD_ID_PROPERTY}"
        )
    if len(stamped) < 2:
        raise ValueError("Bảng chỉ mới có 1 build đóng dấu, chưa có build đóng dấu trước")
    before_snap = stamped[-2]
    after_snap = stamped[-1]

    before_ts = getattr(before_snap, "timestamp_ms", None)
    after_ts = getattr(after_snap, "timestamp_ms", None)

    if before_ts is None or not isinstance(before_ts, (int, float)):
        raise ValueError("Snapshot đóng dấu trước không có timestamp_ms hợp lệ")
    if after_ts is None or not isinstance(after_ts, (int, float)):
        raise ValueError("Snapshot đóng dấu mới nhất không có timestamp_ms hợp lệ")

    return int(before_ts), int(after_ts)


def find_snapshot_as_of_timestamp(table: Any, timestamp_ms: int) -> Any:
    snapshots = getattr(getattr(table, "metadata", None), "snapshots", []) or []
    matching = [
        s
        for s in snapshots
        if isinstance(getattr(s, "timestamp_ms", None), (int, float))
        and s.timestamp_ms <= timestamp_ms
    ]
    if matching:
        return matching[-1]

    fn = getattr(table, "snapshot_as_of_timestamp", None)
    if callable(fn):
        try:
            snap = fn(timestamp_ms)
            if snap is not None and isinstance(getattr(snap, "snapshot_id", None), int):
                return snap
        except Exception:
            pass

    return None


def find_reference_engine_table(catalog: Any, namespace: str) -> tuple[Any, str]:
    candidates = get_engine_tables()
    for t_name in candidates:
        full_name = f"{namespace}.{t_name}"
        try:
            tbl = catalog.load_table(full_name)
            stamped = get_stamped_snapshots(tbl)
            if len(stamped) >= 2:
                return tbl, full_name
        except Exception:
            continue

    for t_name in get_d9_tables():
        full_name = f"{namespace}.{t_name}"
        try:
            tbl = catalog.load_table(full_name)
            stamped = get_stamped_snapshots(tbl)
            if len(stamped) >= 2:
                return tbl, full_name
        except Exception:
            continue

    raise ValueError(
        f"Không tìm thấy bảng engine nào trong namespace '{namespace}' có ít nhất 2 snapshot đóng dấu {DATA_BUILD_ID_PROPERTY}"
    )


def get_earliest_engine_build_timestamps(catalog: Any, namespace: str) -> tuple[int, int]:
    candidates = get_engine_tables()
    before_timestamps: list[int] = []
    after_timestamps: list[int] = []

    for t_name in candidates:
        full_name = f"{namespace}.{t_name}"
        try:
            tbl = catalog.load_table(full_name)
            b_ts, a_ts = get_engine_build_timestamps(tbl)
            before_timestamps.append(b_ts)
            after_timestamps.append(a_ts)
        except Exception:
            continue

    if not before_timestamps:
        for t_name in get_d9_tables():
            full_name = f"{namespace}.{t_name}"
            try:
                tbl = catalog.load_table(full_name)
                b_ts, a_ts = get_engine_build_timestamps(tbl)
                before_timestamps.append(b_ts)
                after_timestamps.append(a_ts)
            except Exception:
                continue

    if not before_timestamps:
        raise ValueError(
            f"Không tìm thấy bảng engine nào trong namespace '{namespace}' có ít nhất 2 snapshot đóng dấu {DATA_BUILD_ID_PROPERTY}"
        )

    return min(before_timestamps), min(after_timestamps)


def resolve_snapshots_for_table(
    table: Any,
    before_timestamp_ms: int | None = None,
    after_timestamp_ms: int | None = None,
    reference_table: Any | None = None,
) -> tuple[int, int]:
    current_snap = table.current_snapshot()
    if current_snap is None:
        raise ValueError("Bảng chưa có snapshot nào")

    snapshots = getattr(getattr(table, "metadata", None), "snapshots", []) or []
    if not snapshots:
        raise ValueError("Bảng không có metadata snapshot")

    stamped_snapshots = get_stamped_snapshots(table)
    if stamped_snapshots:
        if len(stamped_snapshots) < 2:
            raise ValueError("Bảng chỉ mới có 1 build đóng dấu, chưa có build đóng dấu trước")
        before_snap = stamped_snapshots[-2]
        after_snap = stamped_snapshots[-1]
        return before_snap.snapshot_id, after_snap.snapshot_id

    before_ts = before_timestamp_ms
    after_ts = after_timestamp_ms

    if reference_table is not None:
        ref_before_ts, ref_after_ts = get_engine_build_timestamps(reference_table)
        if before_ts is None:
            before_ts = ref_before_ts
        if after_ts is None:
            after_ts = ref_after_ts

    if before_ts is None:
        raise ValueError(
            "Bảng không mang data_build_id; cần truyền before_timestamp_ms hoặc reference_table từ bảng engine để time-travel"
        )

    snap_before = find_snapshot_as_of_timestamp(table, before_ts)
    if snap_before is None:
        raise ValueError(
            f"Không tìm thấy snapshot nào của bảng tại timestamp_ms <= {before_ts}"
        )
    before_snapshot_id = snap_before.snapshot_id

    if after_ts is not None:
        snap_after = find_snapshot_as_of_timestamp(table, after_ts)
        after_snapshot_id = snap_after.snapshot_id if snap_after is not None else current_snap.snapshot_id
    else:
        after_snapshot_id = current_snap.snapshot_id

    return before_snapshot_id, after_snapshot_id


def get_table_years(table: Any, rec_date: dt.date, date_col: str = "date") -> list[int]:
    years: set[int] = set()
    if hasattr(table, "inspect"):
        try:
            p_table = table.inspect.partitions()
            if "partition" in getattr(p_table, "column_names", []):
                for row in p_table.to_pylist():
                    part_dict = row.get("partition") or {}
                    dm = part_dict.get(f"{date_col}_month") or part_dict.get("date_month")
                    if dm is not None and isinstance(dm, int):
                        y = 1970 + dm // 12
                        if y <= rec_date.year:
                            years.add(y)
        except Exception:
            pass

    if not years and hasattr(table, "metadata") and hasattr(table.metadata, "snapshots"):
        if type(table).__name__ == "Table":
            years = set(range(2016, rec_date.year + 1))

    if not years:
        years.add(rec_date.year)

    return sorted(years)


def check_table_invariant_files(
    table: Any,
    table_name: str,
    before_snapshot_id: int,
    after_snapshot_id: int,
    recompute_from: dt.date | str,
) -> dict[str, Any]:
    rec_date = (
        dt.date.fromisoformat(recompute_from)
        if isinstance(recompute_from, str)
        else recompute_from
    )
    date_col = get_table_date_column(table_name)

    scan_before = table.scan(
        snapshot_id=before_snapshot_id,
        row_filter=LessThan(date_col, rec_date),
    )
    files_before = {task.file.file_path for task in scan_before.plan_files()}

    scan_after = table.scan(
        snapshot_id=after_snapshot_id,
        row_filter=LessThan(date_col, rec_date),
    )
    files_after = {task.file.file_path for task in scan_after.plan_files()}

    only_before = len(files_before - files_after)
    only_after = len(files_after - files_before)

    return {
        "table": table_name,
        "mode": "files",
        "files_before": len(files_before),
        "files_after": len(files_after),
        "only_before": only_before,
        "only_after": only_after,
    }


def check_table_invariant(
    table: Any,
    table_name: str,
    before_snapshot_id: int,
    after_snapshot_id: int,
    recompute_from: dt.date | str,
    years: list[int] | None = None,
    mode: str = "rows",
) -> dict[str, Any]:
    if mode == "files":
        return check_table_invariant_files(
            table=table,
            table_name=table_name,
            before_snapshot_id=before_snapshot_id,
            after_snapshot_id=after_snapshot_id,
            recompute_from=recompute_from,
        )

    import polars as pl

    rec_date = (
        dt.date.fromisoformat(recompute_from)
        if isinstance(recompute_from, str)
        else recompute_from
    )
    date_col = get_table_date_column(table_name)

    years_to_scan = years if years is not None else get_table_years(table, rec_date, date_col=date_col)

    rows_before_total = 0
    rows_after_total = 0
    only_before_total = 0
    only_after_total = 0

    for year in years_to_scan:
        start_d = dt.date(year, 1, 1)
        if start_d >= rec_date:
            continue
        end_d = min(dt.date(year + 1, 1, 1), rec_date)

        row_filter_year = And(
            GreaterThanOrEqual(date_col, start_d),
            LessThan(date_col, end_d),
        )

        scan_before = table.scan(
            snapshot_id=before_snapshot_id,
            row_filter=row_filter_year,
        )
        df_before = pl.from_arrow(scan_before.to_arrow())

        scan_after = table.scan(
            snapshot_id=after_snapshot_id,
            row_filter=row_filter_year,
        )
        df_after = pl.from_arrow(scan_after.to_arrow())

        diff_result = compare_polars_dataframes(
            df_before, df_after, recompute_from=rec_date, date_col=date_col
        )

        rows_before_total += diff_result["rows_before"]
        rows_after_total += diff_result["rows_after"]
        only_before_total += diff_result["only_before"]
        only_after_total += diff_result["only_after"]

        del df_before, df_after, scan_before, scan_after, diff_result

    return {
        "table": table_name,
        "rows_before": rows_before_total,
        "rows_after": rows_after_total,
        "only_before": only_before_total,
        "only_after": only_after_total,
    }


def main(argv: list[str] | None = None, catalog: Any = None) -> int:
    parser = argparse.ArgumentParser(
        description="Kiểm tra bất biến I3 giữa hai snapshot Iceberg bằng Polars EXCEPT ALL."
    )
    parser.add_argument("--table", help="Tên bảng kèm namespace (ví dụ: curated.curated_fields_price_daily)")
    parser.add_argument("--reference-table", help="Bảng engine tham chiếu để lấy mốc timestamp_ms cho bảng nội bộ")
    parser.add_argument("--before-snapshot", type=int, help="Snapshot ID trước lượt build")
    parser.add_argument("--after-snapshot", type=int, help="Snapshot ID sau lượt build (mặc định: hiện hành)")
    parser.add_argument("--recompute-from", help="Mốc YYYY-MM-01; chỉ so các dòng có date < recompute_from")
    parser.add_argument("--all-d9", action="store_true", help="Chạy cho toàn bộ 12 bảng D9")
    parser.add_argument("--namespace", default="curated", help="Namespace của các bảng D9 (mặc định: curated)")
    parser.add_argument("--raw-namespace", default="raw", help="Namespace của raw (mặc định: raw)")
    parser.add_argument("--catalog", default="default", help="Tên PyIceberg catalog (mặc định: default)")
    parser.add_argument(
        "--mode",
        choices=["rows", "files"],
        default="rows",
        help="Chế độ kiểm tra: 'rows' (mặc định: so dữ liệu từng lô năm) hoặc 'files' (so tập data file Iceberg partition < recompute_from)",
    )

    args = parser.parse_args(argv)

    if not args.table and not args.all_d9:
        parser.error("Cần truyền --table <ns.table> hoặc --all-d9")

    cat = catalog
    if cat is None:
        from pyiceberg.catalog import load_catalog
        cat = load_catalog(args.catalog)

    recompute_from = args.recompute_from
    if not recompute_from and args.all_d9:
        try:
            from pipelines.modeling.build_inputs import read_watermark, read_load_log, to_runs
            from pipelines.modeling.build_plan import plan_build, load_mart_endpoints
            from pipelines.modeling.universe_vars import build_window_vars
            import yaml

            incremental_config = REPO_ROOT / "configs" / "curated" / "incremental.yaml"
            sources_config = REPO_ROOT / "configs" / "sources" / "data_sources.yaml"
            inc_cfg = yaml.safe_load(incremental_config.read_text(encoding="utf-8"))
            engine_tables = [f"{args.namespace}.{t}" for t in inc_cfg.get("engine_tables", [])]
            watermark = read_watermark(cat, engine_tables)
            if watermark:
                windows = build_window_vars(yaml.safe_load(sources_config.read_text(encoding="utf-8")))
                runs = to_runs(read_load_log(cat, table=f"{args.raw_namespace}.raw_load_log"))
                plan = plan_build(
                    runs,
                    windows,
                    load_mart_endpoints(incremental_config),
                    watermark,
                    watermark.run_date,
                    False,
                )
                if plan.recompute_from:
                    recompute_from = plan.recompute_from.isoformat()
        except Exception:
            pass

    if not recompute_from:
        parser.error("Cần truyền --recompute-from YYYY-MM-01 (không thể tự suy từ catalog)")

    if args.table:
        table_obj = cat.load_table(args.table)
        if args.before_snapshot is not None:
            before_id = args.before_snapshot
            after_id = args.after_snapshot or table_obj.current_snapshot().snapshot_id
        else:
            stamped = get_stamped_snapshots(table_obj)
            if len(stamped) >= 2:
                before_id, after_id = resolve_snapshots_for_table(table_obj)
            else:
                if args.reference_table:
                    ref_table = cat.load_table(args.reference_table)
                    before_id, after_id = resolve_snapshots_for_table(table_obj, reference_table=ref_table)
                else:
                    ns = args.table.split(".")[0] if "." in args.table else args.namespace
                    before_ts, after_ts = get_earliest_engine_build_timestamps(cat, ns)
                    before_id, after_id = resolve_snapshots_for_table(
                        table_obj,
                        before_timestamp_ms=before_ts,
                        after_timestamp_ms=after_ts,
                    )

            if args.after_snapshot is not None:
                after_id = args.after_snapshot

        res = check_table_invariant(
            table=table_obj,
            table_name=args.table,
            before_snapshot_id=before_id,
            after_snapshot_id=after_id,
            recompute_from=recompute_from,
            mode=args.mode,
        )
        print(json.dumps(res, indent=2))
        has_mismatch = (res["only_before"] != 0) or (res["only_after"] != 0)
        return 1 if has_mismatch else 0

    d9_tables = get_d9_tables()
    results = []
    has_mismatch = False

    before_ts, after_ts = get_earliest_engine_build_timestamps(cat, args.namespace)

    for t_name in d9_tables:
        full_name = f"{args.namespace}.{t_name}"
        table_obj = cat.load_table(full_name)
        before_id, after_id = resolve_snapshots_for_table(
            table_obj,
            before_timestamp_ms=before_ts,
            after_timestamp_ms=after_ts,
        )
        res = check_table_invariant(
            table=table_obj,
            table_name=full_name,
            before_snapshot_id=before_id,
            after_snapshot_id=after_id,
            recompute_from=recompute_from,
            mode=args.mode,
        )
        results.append(res)
        if res["only_before"] != 0 or res["only_after"] != 0:
            has_mismatch = True

    print(json.dumps(results, indent=2))
    return 1 if has_mismatch else 0


if __name__ == "__main__":
    sys.exit(main())
