from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import datetime as dt
import math
from pathlib import Path
import sys
from typing import Any, Sequence

import polars as pl

METADATA_COLUMNS = {
    "loaded_at",
    "created_at",
    "updated_at",
    "build_id",
    "run_date",
    "ingested_at",
    "applied_at",
}


@dataclass
class DiscrepancyGroup:
    security_id: str
    min_date: Any
    max_date: Any
    row_count: int

    def __getitem__(self, item: str) -> Any:
        return getattr(self, item)

    def to_dict(self) -> dict[str, Any]:
        return {
            "security_id": self.security_id,
            "min_date": self.min_date,
            "max_date": self.max_date,
            "row_count": self.row_count,
        }


@dataclass
class I2Report:
    common_rows: int
    max_rel_diff: dict[str, float]
    mismatched_columns: list[str]
    only_before: list[DiscrepancyGroup]
    only_after: list[DiscrepancyGroup]
    null_mismatches: dict[str, int] = field(default_factory=dict)


def _group_discrepancies(df: pl.DataFrame, key_cols: list[str]) -> list[DiscrepancyGroup]:
    if len(df) == 0:
        return []

    sec_col = next((c for c in key_cols if "security" in c.lower() or "symbol" in c.lower()), None)
    date_col = next((c for c in key_cols if "date" in c.lower()), None)

    if sec_col is None or sec_col not in df.columns:
        sec_col = key_cols[0] if key_cols and key_cols[0] in df.columns else df.columns[0]
    if date_col is None or date_col not in df.columns:
        date_col = key_cols[1] if len(key_cols) > 1 and key_cols[1] in df.columns else None

    if date_col is not None:
        grouped = (
            df.group_by(sec_col)
            .agg(
                pl.col(date_col).min().alias("min_date"),
                pl.col(date_col).max().alias("max_date"),
                pl.len().alias("row_count"),
            )
            .sort(sec_col)
        )
    else:
        grouped = (
            df.group_by(sec_col)
            .agg(
                pl.lit(None).alias("min_date"),
                pl.lit(None).alias("max_date"),
                pl.len().alias("row_count"),
            )
            .sort(sec_col)
        )

    out: list[DiscrepancyGroup] = []
    for row in grouped.iter_rows(named=True):
        out.append(
            DiscrepancyGroup(
                security_id=str(row[sec_col]),
                min_date=row["min_date"],
                max_date=row["max_date"],
                row_count=int(row["row_count"]),
            )
        )
    return out


def compare_rolling_i2(
    before: pl.DataFrame,
    after: pl.DataFrame,
    key: Sequence[str] | str = ("date", "security_id"),
    rel_tol: float = 1e-9,
) -> I2Report:
    key_cols = list(key) if not isinstance(key, str) else [k.strip() for k in key.split(",")]

    keys_before = before.select(key_cols)
    keys_after = after.select(key_cols)

    diff_before = before.join(keys_after, on=key_cols, how="anti")
    diff_after = after.join(keys_before, on=key_cols, how="anti")

    only_before = _group_discrepancies(diff_before, key_cols)
    only_after = _group_discrepancies(diff_after, key_cols)

    common = before.join(after, on=key_cols, how="inner", suffix="_after")
    common_rows = len(common)

    if common_rows == 0:
        return I2Report(
            common_rows=0,
            max_rel_diff={},
            mismatched_columns=[],
            only_before=only_before,
            only_after=only_after,
            null_mismatches={},
        )

    numeric_cols: list[str] = []
    for col_name in before.columns:
        if col_name in key_cols or col_name in METADATA_COLUMNS or col_name.endswith("_at"):
            continue
        if col_name in after.columns:
            dtype_b = before.schema[col_name]
            dtype_a = after.schema[col_name]
            if dtype_b.is_numeric() and dtype_a.is_numeric():
                numeric_cols.append(col_name)

    max_rel_diff: dict[str, float] = {}
    null_mismatches: dict[str, int] = {}
    mismatched_columns: list[str] = []

    if not numeric_cols:
        return I2Report(
            common_rows=common_rows,
            max_rel_diff={},
            mismatched_columns=[],
            only_before=only_before,
            only_after=only_after,
            null_mismatches={},
        )

    exprs = []
    for c in numeric_cols:
        c_after = f"{c}_after"
        is_null_b = pl.col(c).is_null()
        is_null_a = pl.col(c_after).is_null()

        exprs.append((is_null_b != is_null_a).sum().alias(f"{c}__null_diff"))

        a = pl.col(c).cast(pl.Float64)
        b = pl.col(c_after).cast(pl.Float64)
        abs_diff = (a - b).abs()
        max_abs = pl.max_horizontal(a.abs(), b.abs())

        rel_diff = (
            pl.when(is_null_b | is_null_a)
            .then(None)
            .when(a.is_nan() & b.is_nan())
            .then(0.0)
            .when(a.is_nan() | b.is_nan())
            .then(float("inf"))
            .when(a == b)
            .then(0.0)
            .when(max_abs == 0.0)
            .then(0.0)
            .otherwise(abs_diff / max_abs)
        )
        exprs.append(rel_diff.max().alias(f"{c}__max_rel_diff"))

    computed = common.select(exprs).to_dict(as_series=False)

    for c in numeric_cols:
        n_mismatch = computed[f"{c}__null_diff"][0] or 0
        max_d = computed[f"{c}__max_rel_diff"][0]
        if max_d is None:
            max_d_val = 0.0
        elif math.isnan(max_d):
            max_d_val = float("inf")
        else:
            max_d_val = float(max_d)

        max_rel_diff[c] = max_d_val
        if n_mismatch > 0:
            null_mismatches[c] = int(n_mismatch)

        if max_d_val > rel_tol or n_mismatch > 0:
            mismatched_columns.append(c)

    return I2Report(
        common_rows=common_rows,
        max_rel_diff=max_rel_diff,
        mismatched_columns=mismatched_columns,
        only_before=only_before,
        only_after=only_after,
        null_mismatches=null_mismatches,
    )


def _load_iceberg_table(
    table_id: str,
    catalog_name: str = "default",
    selected_fields: list[str] | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
) -> pl.DataFrame:
    from pyiceberg.catalog import load_catalog
    from pyiceberg.expressions import And, GreaterThanOrEqual, LessThanOrEqual

    catalog = load_catalog(catalog_name)
    table = catalog.load_table(table_id)

    row_filter = None
    if date_from is not None and date_to is not None:
        row_filter = And(GreaterThanOrEqual("date", str(date_from)), LessThanOrEqual("date", str(date_to)))
    elif date_from is not None:
        row_filter = GreaterThanOrEqual("date", str(date_from))
    elif date_to is not None:
        row_filter = LessThanOrEqual("date", str(date_to))

    scan = table.scan(
        selected_fields=tuple(selected_fields) if selected_fields else None,
        row_filter=row_filter,
    )
    return pl.from_arrow(scan.to_arrow())


def _load_parquet(
    file_path: str | Path,
    key_cols: list[str],
    columns: list[str] | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
) -> pl.DataFrame:
    lazy_df = pl.scan_parquet(file_path)
    schema = lazy_df.collect_schema()

    if "date" in schema:
        if date_from is not None:
            lazy_df = lazy_df.filter(pl.col("date") >= date_from)
        if date_to is not None:
            lazy_df = lazy_df.filter(pl.col("date") <= date_to)

    if columns:
        cols_to_scan = list(set(key_cols + columns))
        valid_cols = [c for c in cols_to_scan if c in schema]
        lazy_df = lazy_df.select(valid_cols)

    return lazy_df.collect()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="So sánh I2: độ lệch tương đối các cột số trên dòng chung giữa hai bản dữ liệu."
    )
    parser.add_argument("--before", required=True, help="Đường dẫn file parquet trước khi chuyển kho / tính lại")
    parser.add_argument("--after-table", help="Tên bảng PyIceberg bản sau (vd: curated.curated_fields_rolling_daily)")
    parser.add_argument("--after-parquet", help="Đường dẫn file parquet bản sau (nếu không đọc bảng Iceberg)")
    parser.add_argument("--catalog", default="default", help="Tên catalog PyIceberg (mặc định: default)")
    parser.add_argument("--key", default="date,security_id", help="Các cột khoá phân cách bằng dấu phẩy (mặc định: date,security_id)")
    parser.add_argument("--rel-tol", type=float, default=1e-9, help="Ngưỡng sai số tương đối chấp nhận (mặc định: 1e-9)")
    parser.add_argument("--columns", help="Danh sách cột cần so sánh (mặc định: mọi cột số chung)")
    parser.add_argument("--date-from", help="Lọc ngày bắt đầu YYYY-MM-DD")
    parser.add_argument("--date-to", help="Lọc ngày kết thúc YYYY-MM-DD")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    key_cols = [k.strip() for k in args.key.split(",") if k.strip()]
    d_from = dt.date.fromisoformat(args.date_from) if args.date_from else None
    d_to = dt.date.fromisoformat(args.date_to) if args.date_to else None
    requested_cols = [c.strip() for c in args.columns.split(",") if c.strip()] if args.columns else None

    print(f"Đang đọc before từ parquet: {args.before}...")
    df_before = _load_parquet(
        args.before,
        key_cols=key_cols,
        columns=requested_cols,
        date_from=d_from,
        date_to=d_to,
    )

    if args.after_table:
        print(f"Đang đọc after từ PyIceberg table: {args.after_table} (catalog={args.catalog})...")
        cols_to_scan = list(set(key_cols + requested_cols)) if requested_cols else None
        df_after = _load_iceberg_table(
            table_id=args.after_table,
            catalog_name=args.catalog,
            selected_fields=cols_to_scan,
            date_from=d_from,
            date_to=d_to,
        )
    elif args.after_parquet:
        print(f"Đang đọc after từ parquet: {args.after_parquet}...")
        df_after = _load_parquet(
            args.after_parquet,
            key_cols=key_cols,
            columns=requested_cols,
            date_from=d_from,
            date_to=d_to,
        )
    else:
        print("Lỗi: Phải cung cấp --after-table hoặc --after-parquet", file=sys.stderr)
        return 1

    report = compare_rolling_i2(df_before, df_after, key=key_cols, rel_tol=args.rel_tol)

    print("\n" + "=" * 60)
    print("BÁO CÁO SO SÁNH I2")
    print("=" * 60)
    print(f"Số dòng before      : {len(df_before):,}")
    print(f"Số dòng after       : {len(df_after):,}")
    print(f"Số dòng chung       : {report.common_rows:,}")
    print(f"Số cột số so sánh   : {len(report.max_rel_diff)}")
    print(f"Ngưỡng sai số (tol) : {args.rel_tol}")

    if report.only_before:
        total_ob = sum(g.row_count for g in report.only_before)
        print(f"\nDòng chỉ có ở before: {total_ob:,} dòng trên {len(report.only_before)} mã chứng khoán")
        for g in report.only_before[:5]:
            print(f"  - {g.security_id}: {g.row_count} dòng [{g.min_date} .. {g.max_date}]")
        if len(report.only_before) > 5:
            print(f"  ... và {len(report.only_before) - 5} mã khác.")

    if report.only_after:
        total_oa = sum(g.row_count for g in report.only_after)
        print(f"\nDòng chỉ có ở after : {total_oa:,} dòng trên {len(report.only_after)} mã chứng khoán")
        for g in report.only_after[:5]:
            print(f"  - {g.security_id}: {g.row_count} dòng [{g.min_date} .. {g.max_date}]")
        if len(report.only_after) > 5:
            print(f"  ... và {len(report.only_after) - 5} mã khác.")

    if report.null_mismatches:
        print("\nCác cột có dòng bị lệch null (chỉ một bên null trên dòng chung):")
        for c, count in sorted(report.null_mismatches.items(), key=lambda x: -x[1]):
            print(f"  - {c}: {count:,} dòng lệch null")

    if report.mismatched_columns:
        print(f"\n[FAIL] Có {len(report.mismatched_columns)} cột vượt ngưỡng sai số rel_tol ({args.rel_tol}):")
        for c in report.mismatched_columns:
            diff = report.max_rel_diff.get(c, 0.0)
            null_cnt = report.null_mismatches.get(c, 0)
            print(f"  - {c}: max_rel_diff = {diff:.6e}, null_mismatches = {null_cnt}")
        print("=" * 60)
        return 1
    else:
        print(f"\n[PASS] Mọi cột số chung đều khớp trong ngưỡng rel_tol ({args.rel_tol}).")
        if report.max_rel_diff:
            print("Top 5 độ lệch tương đối lớn nhất (đạt chuẩn):")
            top_cols = sorted(report.max_rel_diff.items(), key=lambda x: -x[1])[:5]
            for c, diff in top_cols:
                print(f"  - {c}: {diff:.6e}")
        print("=" * 60)
        return 0


if __name__ == "__main__":
    sys.exit(main())
