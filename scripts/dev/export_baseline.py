#!/usr/bin/env python
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

MART_COMPARE_COLUMNS: tuple[str, ...] = (
    "date",
    "security_id",
    "symbol",
    "returns",
    "log_return",
    "amplitude",
    "gap_pct",
    "dollar_volume",
    "raw_open",
    "raw_high",
    "raw_low",
    "raw_close",
    "raw_volume",
    "raw_vwap",
    "split",
    "dividend",
    "revenue",
    "net_income",
    "eps_diluted",
    "total_assets",
    "market_cap",
    "pe_ratio",
    "roe",
    "shares_outstanding",
    "standardized_unexpected_earnings",
    "free_cash_flow",
    "price_basis_factor",
    "close",
    "low",
    "typical_price",
    "adj_factor",
    "prev_close",
    "volume",
    "adv20",
    "vendor_sector",
)

DEFAULT_TABLES_TO_EXPORT = (
    "curated.zz_old_basis_alpha_fields",
    "curated.curated_fields_price_daily",
)


def measure_bucket_usage(
    container: str = "minio",
    bucket: str = "lakehouse",
    prefixes: tuple[str, ...] = ("landing/", "warehouse/"),
) -> dict[str, str]:
    usage: dict[str, str] = {}
    for prefix in prefixes:
        cmd = ["docker", "exec", container, "mc", "du", f"local/{bucket}/{prefix}"]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(
                f"mc du thất bại cho {prefix} (exit {res.returncode}): {res.stderr.strip()}"
            )
        usage[prefix] = res.stdout.strip()
    return usage


def build_inventory(
    catalog: Any,
    bucket_usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    tables_info: dict[str, dict[str, Any]] = {}

    namespaces = catalog.list_namespaces()
    for ns in namespaces:
        tables = catalog.list_tables(ns)
        for tbl_ident in tables:
            if isinstance(tbl_ident, (tuple, list)):
                tbl_name = ".".join(tbl_ident)
            else:
                tbl_name = str(tbl_ident)

            try:
                table = catalog.load_table(tbl_ident)
            except Exception as e:
                tables_info[tbl_name] = {
                    "location": None,
                    "snapshot": None,
                    "total-records": None,
                    "data_build_id": None,
                    "raw_log_applied_through": None,
                    "error": str(e),
                }
                continue

            location = table.location() if callable(getattr(table, "location", None)) else getattr(table, "location", None)

            snapshot = table.current_snapshot()
            snapshot_id = snapshot.snapshot_id if snapshot is not None else None

            summary = getattr(snapshot, "summary", None) if snapshot is not None else None

            total_records = None
            data_build_id = None
            raw_log_applied_through = None

            if summary is not None:
                tr_val = summary.get("total-records") if hasattr(summary, "get") else getattr(summary, "total_records", None)
                if tr_val is not None:
                    try:
                        total_records = int(tr_val)
                    except (ValueError, TypeError):
                        total_records = tr_val

                data_build_id = summary.get("data_build_id") if hasattr(summary, "get") else getattr(summary, "data_build_id", None)
                raw_log_applied_through = summary.get("raw_log_applied_through") if hasattr(summary, "get") else getattr(summary, "raw_log_applied_through", None)

            tables_info[tbl_name] = {
                "location": location,
                "snapshot": snapshot_id,
                "total-records": total_records,
                "data_build_id": data_build_id,
                "raw_log_applied_through": raw_log_applied_through,
            }

    inventory: dict[str, Any] = {
        "tables": tables_info,
        "bucket_usage": bucket_usage or {},
    }
    return inventory


def _extract_years(date_array: pa.Array | pa.ChunkedArray) -> list[int]:
    if len(date_array) == 0:
        return []
    try:
        years_arr = pc.year(date_array)
    except Exception:
        d32 = pc.cast(date_array, pa.date32())
        years_arr = pc.year(d32)
    unique_years = pc.unique(years_arr).drop_null().to_pylist()
    return sorted(int(y) for y in unique_years)


def export_table_by_year(
    table: Any,
    out_dir: Path,
    table_name: str | None = None,
    allowed_columns: tuple[str, ...] = MART_COMPARE_COLUMNS,
) -> dict[int, int]:
    if table_name is None:
        table_name = ".".join(table.name()) if isinstance(table.name(), (tuple, list)) else str(table.name())

    schema_obj = table.schema()
    if hasattr(schema_obj, "columns"):
        available_cols = [c.name for c in schema_obj.columns]
    elif hasattr(schema_obj, "names"):
        available_cols = list(schema_obj.names)
    else:
        available_cols = []

    cols_to_export = [col for col in allowed_columns if col in available_cols]
    if "date" not in cols_to_export:
        raise ValueError(f"Bảng {table_name} không có cột 'date' bắt buộc để chia năm")

    date_scan = table.scan(selected_fields=("date",))
    date_tbl = date_scan.to_arrow()
    date_col = date_tbl["date"]
    null_date_count = date_col.null_count

    try:
        years_arr = pc.year(date_col)
    except Exception:
        d32 = pc.cast(date_col, pa.date32())
        years_arr = pc.year(d32)

    counts_struct = pc.value_counts(years_arr)
    expected_counts_by_year: dict[int, int] = {}
    for entry in counts_struct.to_pylist():
        y_val = entry["values"]
        cnt = entry["counts"]
        if y_val is not None:
            expected_counts_by_year[int(y_val)] = cnt

    years = sorted(expected_counts_by_year.keys())

    snapshot = table.current_snapshot()
    expected_total_records: int | None = None
    if snapshot is not None and getattr(snapshot, "summary", None) is not None:
        summary = snapshot.summary
        tr_val = summary.get("total-records") if hasattr(summary, "get") else getattr(summary, "total_records", None)
        if tr_val is not None:
            try:
                expected_total_records = int(tr_val)
            except (ValueError, TypeError):
                expected_total_records = None

    source_total_from_date = sum(expected_counts_by_year.values()) + null_date_count
    if expected_total_records is not None and source_total_from_date != expected_total_records:
        sys.stderr.write(
            f"LỖI: Tổng số dòng quét từ bảng nguồn ({source_total_from_date} "
            f"gồm {sum(expected_counts_by_year.values())} dòng có năm và {null_date_count} dòng date null) "
            f"không khớp snapshot total-records ({expected_total_records}) của bảng {table_name}\n"
        )
        sys.exit(1)

    target_tbl_dir = out_dir / table_name
    row_counts: dict[int, int] = {}

    for year in years:
        expected_year_count = expected_counts_by_year[year]
        row_filter = f"date >= '{year}-01-01' and date <= '{year}-12-31'"
        scan = table.scan(row_filter=row_filter, selected_fields=tuple(cols_to_export))
        arrow_batch = scan.to_arrow()

        if arrow_batch.num_rows != expected_year_count:
            sys.stderr.write(
                f"LỖI: Lệch số dòng khi trích xuất bảng {table_name} năm {year}: "
                f"nguồn={expected_year_count}, scan={arrow_batch.num_rows}\n"
            )
            sys.exit(1)

        year_dir = target_tbl_dir / f"year={year}"
        year_dir.mkdir(parents=True, exist_ok=True)
        part_file = year_dir / "part.parquet"

        pq.write_table(arrow_batch, part_file)

        read_back = pq.read_table(part_file)
        if read_back.num_rows != expected_year_count:
            sys.stderr.write(
                f"LỖI: Lệch số dòng sau khi ghi Parquet cho bảng {table_name} năm {year}: "
                f"nguồn={expected_year_count}, parquet={read_back.num_rows}\n"
            )
            sys.exit(1)

        row_counts[year] = read_back.num_rows

    total_exported_rows = sum(row_counts.values())
    if expected_total_records is not None and (total_exported_rows + null_date_count) != expected_total_records:
        sys.stderr.write(
            f"LỖI: Tổng dòng xuất ({total_exported_rows}) + date null ({null_date_count}) "
            f"không khớp snapshot total-records ({expected_total_records}) của bảng {table_name}\n"
        )
        sys.exit(1)

    return row_counts


def load_catalog(name: str = "default") -> Any:
    from pyiceberg.catalog import load_catalog as _load_catalog

    return _load_catalog(name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Xuất mốc so Parquet theo năm và ghi inventory.json cho lakehouse."
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Thư mục xuất baseline (ví dụ: /data/sc/baseline-2026-10-15)",
    )
    parser.add_argument(
        "--catalog",
        default="default",
        help="Tên catalog PyIceberg (mặc định: default)",
    )
    parser.add_argument(
        "--tables",
        default=",".join(DEFAULT_TABLES_TO_EXPORT),
        help="Danh sách bảng cần xuất Parquet, phân tách bởi dấu phẩy",
    )
    parser.add_argument(
        "--bucket",
        default="lakehouse",
        help="Bucket MinIO (mặc định: lakehouse)",
    )
    parser.add_argument(
        "--minio-container",
        default="minio",
        help="Tên container MinIO (mặc định: minio)",
    )
    parser.add_argument(
        "--skip-mc",
        action="store_true",
        help="Bỏ qua đo bucket MinIO qua mc du (cho môi trường test hoặc không có docker)",
    )

    args = parser.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)

    if args.skip_mc:
        bucket_usage = {
            "landing/": "skipped",
            "warehouse/": "skipped",
        }
    else:
        bucket_usage = measure_bucket_usage(
            container=args.minio_container,
            bucket=args.bucket,
            prefixes=("landing/", "warehouse/"),
        )

    catalog = load_catalog(args.catalog)

    inventory = build_inventory(catalog, bucket_usage=bucket_usage)
    inv_file = args.out / "inventory.json"
    with open(inv_file, "w", encoding="utf-8") as f:
        json.dump(inventory, f, indent=2)

    tables_to_export = [t.strip() for t in args.tables.split(",") if t.strip()]
    for tbl_name in tables_to_export:
        tbl = catalog.load_table(tbl_name)
        export_table_by_year(tbl, out_dir=args.out, table_name=tbl_name)

    return 0


if __name__ == "__main__":
    sys.exit(main())
