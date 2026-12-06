"""Nghiệm thu số dòng 27 dataset (spec 2026-11-15 §7 mục 4, handoff 2026-11-14 §7 mục 4).

Với mỗi dataset: count(*) của SQL dataset phải bằng reference_count_sql (fact WHERE is_current,
cộng period với báo cáo). Bằng nhau nghĩa là các phép nối dim không nhân dòng và LEFT JOIN không
làm mất dòng.

    python acceptance.py --host H --port 8080 --user superset

In bảng `name | dataset_count | reference_count | OK/LỆCH`, exit 1 nếu có dòng lệch hoặc lỗi.
Đọc cùng datasets.yaml + datasets/*.sql với bootstrap (qua dataset_spec), nên kiểm đúng thứ đã nạp.
Cần gói `trino` (có sẵn trong image Superset) và Trino đang thức (make -C k8s wake-trino).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from dataset_spec import load_specs  # noqa: E402

_REPORT_TO_DEV = {"ds_institutional_holding_summary"}


def _count(cursor, sql: str) -> int:
    cursor.execute(sql)
    return int(cursor.fetchone()[0])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--user", default="superset")
    parser.add_argument("--catalog", default="lakehouse_ro")
    parser.add_argument("--schema", default="curated")
    parser.add_argument("--only", nargs="*", help="chỉ kiểm các dataset này")
    args = parser.parse_args(argv)

    import trino

    specs = load_specs(HERE)
    if args.only:
        unknown = sorted(set(args.only) - {s.name for s in specs})
        if unknown:
            parser.error(f"không có dataset: {unknown}")
        specs = [s for s in specs if s.name in set(args.only)]

    conn = trino.dbapi.connect(
        host=args.host,
        port=args.port,
        user=args.user,
        catalog=args.catalog,
        schema=args.schema,
    )
    cursor = conn.cursor()

    width = max(len(s.name) for s in specs)
    print(f"{'name':<{width}} | {'dataset_count':>13} | {'reference_count':>15} | kết quả")
    bad = 0
    notes: list[str] = []
    for spec in specs:
        try:
            ds_count = _count(cursor, f"WITH ds AS (\n{spec.sql}\n)\nSELECT count(*) FROM ds")
            ref_count = _count(cursor, spec.reference_count_sql)
        except Exception as exc:  # noqa: BLE001 - một dataset lỗi không chặn phần còn lại
            bad += 1
            print(f"{spec.name:<{width}} | {'-':>13} | {'-':>15} | LỖI: {exc}")
            continue
        verdict = "OK" if ds_count == ref_count else "LỆCH"
        if verdict != "OK":
            bad += 1
        print(f"{spec.name:<{width}} | {ds_count:>13} | {ref_count:>15} | {verdict}")
        if spec.name in _REPORT_TO_DEV:
            notes.append(f"{spec.name} = {ds_count} dòng (báo dev: tăng 62% so kho cũ, chưa giải thích)")

    for note in notes:
        print(f"ghi chú: {note}")
    print(f"tổng: {len(specs)} dataset, {bad} lệch/lỗi")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
