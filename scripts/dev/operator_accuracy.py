#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import time

repo_root = Path(__file__).resolve().parents[2]
pkg_dir = str(repo_root / "packages")
script_dir = str(Path(__file__).resolve().parent)
if sys.path and sys.path[0] == script_dir:
    sys.path.pop(0)
if pkg_dir not in sys.path:
    sys.path.insert(0, pkg_dir)

from operator_accuracy.cases import all_cases, in_scope_operators, smoke_cases
from operator_accuracy.datasets.curated import (
    curated_scenarios,
    freeze,
    load_curated,
    thaw,
)
from operator_accuracy.datasets.synthetic import SCENARIOS, build_scenario
from operator_accuracy.panel import Panel
from operator_accuracy.report import run_id, update_catalog, write_report
from operator_accuracy.runner import run_benchmark
from operator_accuracy.sources import all_sources


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Harness đo độ chính xác operator so với các thư viện chuẩn và định nghĩa."
    )
    parser.add_argument(
        "--synthetic",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Chạy trên 8 kịch bản dữ liệu tổng hợp (mặc định: True)",
    )
    parser.add_argument(
        "--curated",
        action="store_true",
        default=False,
        help="Nạp dữ liệu curated thật từ Iceberg (cần biến PYICEBERG_CATALOG__DEFAULT__*)",
    )
    parser.add_argument(
        "--inputs",
        type=Path,
        default=None,
        help="Nạp dữ liệu curated từ file Parquet đóng băng sẵn (qua thaw)",
    )
    parser.add_argument(
        "--freeze-inputs",
        type=Path,
        default=None,
        help="Đóng băng dữ liệu curated nạp được ra file Parquet + JSON metadata (qua freeze)",
    )
    parser.add_argument(
        "--build-id",
        type=str,
        default=None,
        help="Ghim build_id cụ thể khi đọc curated từ Iceberg",
    )
    parser.add_argument(
        "--fields",
        type=str,
        default=None,
        help="Danh sách trường số phân tách bằng dấu phẩy cho curated (ví dụ: close,volume,returns)",
    )
    parser.add_argument(
        "--group-field",
        type=str,
        default=None,
        help="Tên trường phân nhóm cho curated (mặc định: sector)",
    )
    parser.add_argument(
        "--sources",
        type=str,
        default=None,
        help="Danh sách nguồn tham chiếu phân tách bằng dấu phẩy (ví dụ: definition,numpy,pandas)",
    )
    parser.add_argument(
        "--operators",
        type=str,
        default=None,
        help="Danh sách toán tử phân tách bằng dấu phẩy (ví dụ: ts_mean,rank)",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        default=False,
        help="Chỉ chạy smoke cases (1 case tiêu biểu mỗi toán tử) để chạy nhanh",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("reports/operator_accuracy"),
        help="Thư mục cơ sở để ghi báo cáo (mặc định: reports/operator_accuracy)",
    )
    default_workers = max(1, (os.cpu_count() or 1) - 1)
    parser.add_argument(
        "--workers",
        type=int,
        default=default_workers,
        help=f"Số tiến trình chạy song song (mặc định: {default_workers})",
    )
    parser.add_argument(
        "--update-catalog",
        action="store_true",
        default=False,
        help="Cập nhật kết quả đo vào docs/operator-audit/operators.csv",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    available_sources = all_sources()
    avail_map = {s.id: s for s in available_sources}

    if args.sources:
        req_sources = [s.strip() for s in args.sources.split(",") if s.strip()]
        unknown_srcs = [s for s in req_sources if s not in avail_map]
        if unknown_srcs:
            print(
                f"Lỗi cấu hình: Các nguồn tham chiếu sau không tồn tại: {unknown_srcs}. "
                f"Các nguồn hợp lệ: {list(avail_map.keys())}",
                file=sys.stderr,
            )
            return 2
        sources = [avail_map[s] for s in req_sources]
    else:
        sources = available_sources

    in_scope = set(in_scope_operators())
    filter_ops: set[str] | None = None
    if args.operators:
        req_ops = [op.strip() for op in args.operators.split(",") if op.strip()]
        unknown_ops = [op for op in req_ops if op not in in_scope]
        if unknown_ops:
            print(
                f"Lỗi cấu hình: Các toán tử sau không hợp lệ hoặc ngoài phạm vi: {unknown_ops}.",
                file=sys.stderr,
            )
            return 2
        filter_ops = set(req_ops)

    raw_cases = smoke_cases() if args.smoke else all_cases()
    if filter_ops is not None:
        cases = [c for c in raw_cases if c.operator in filter_ops]
    else:
        cases = raw_cases

    if not cases:
        print("Lỗi cấu hình: Không có ca kiểm thử nào được chọn.", file=sys.stderr)
        return 2

    scenarios: list[tuple[str, Panel]] = []

    if args.synthetic:
        for name in SCENARIOS:
            scenarios.append((name, build_scenario(name)))

    if args.inputs:
        if not args.inputs.exists():
            print(f"Lỗi cấu hình: File inputs không tồn tại: {args.inputs}", file=sys.stderr)
            return 2
        try:
            cur_load = thaw(args.inputs)
        except Exception as e:
            print(f"Lỗi khi nạp dữ liệu từ file {args.inputs}: {e}", file=sys.stderr)
            return 2
        scenarios.extend(curated_scenarios(cur_load))

    if args.curated:
        has_iceberg_env = any(k.startswith("PYICEBERG_CATALOG__DEFAULT__") for k in os.environ)
        if not has_iceberg_env:
            print(
                "Lỗi cấu hình: Chế độ --curated yêu cầu các biến môi trường cấu hình PyIceberg "
                "(PYICEBERG_CATALOG__DEFAULT__*). Hạ tầng hiện tại có thể đang tắt.",
                file=sys.stderr,
            )
            return 2

        fields_list = [f.strip() for f in args.fields.split(",") if f.strip()] if args.fields else None
        try:
            cur_load = load_curated(
                fields=fields_list,
                group_field=args.group_field,
                build_id=args.build_id,
            )
        except Exception as e:
            print(
                f"Lỗi khi kết nối hoặc nạp dữ liệu từ Iceberg catalog: {e}\n"
                "Vui lòng kiểm tra hạ tầng Hive metastore / MinIO.",
                file=sys.stderr,
            )
            return 2

        if args.freeze_inputs:
            freeze(cur_load, args.freeze_inputs)
        scenarios.extend(curated_scenarios(cur_load))

    if not scenarios:
        print("Lỗi cấu hình: Không có kịch bản nào được chọn để đo.", file=sys.stderr)
        return 2

    start_time = time.perf_counter()
    result = run_benchmark(
        scenarios=scenarios,
        sources=sources,
        cases=cases,
        workers=args.workers,
    )
    elapsed_time = time.perf_counter() - start_time

    rid = run_id(result)
    out_dir = args.out / rid
    paths = write_report(result, out_dir)

    if args.update_catalog:
        catalog_path = Path("docs/operator-audit/operators.csv")
        if catalog_path.exists():
            update_catalog(result, catalog_path)
            print(f"Đã cập nhật catalog: {catalog_path}")

    print(f"\nBáo cáo đã xuất thành công ra: {paths['md']}")
    print(f"File dữ liệu chi tiết CSV:   {paths['csv']}")
    print(f"File dữ liệu chi tiết JSON:  {paths['json']}\n")

    label_counts: dict[str, int] = {}
    for r in result.rows:
        label_counts[r.label] = label_counts.get(r.label, 0) + 1

    print("=" * 40)
    print("BẢNG ĐẾM NHÃN KẾT QUẢ ĐO LƯỜNG")
    print("=" * 40)
    for lbl in (
        "MATCH", "MATCH_WITH_SHIM", "MISMATCH", "KNOWN_DIVERGENCE",
        "GATE_FAILED", "INSUFFICIENT_DATA", "NOT_APPLICABLE", "NOT_INSTALLED"
    ):
        cnt = label_counts.get(lbl, 0)
        print(f"  {lbl:<20}: {cnt:>6}")
    print("=" * 40)
    print(f"  TỔNG SỐ PHÉP SO     : {len(result.rows):>6}")
    print(f"  TỔNG THỜI GIAN CHẠY : {elapsed_time:.2f}s ({elapsed_time / 60:.2f} phút)\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
