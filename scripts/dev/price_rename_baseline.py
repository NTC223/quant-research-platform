"""Bản đối chứng cho đợt đổi tên field giá (spec 2026-10-13-price-field-basis-rename §5 mục 3, D10).

    python scripts/dev/price_rename_baseline.py capture --label before
    python scripts/dev/price_rename_baseline.py compare --before before --after after --mapping <file.json>

`capture` ghi cho từng cột của từng bảng: số dòng, số non-null, checksum của Trino và tổng (cột số). `compare` so hai bản theo ánh xạ
tên cột và thoát khác 0 khi có cột lệch ngoài danh sách cho phép. Checksum lệch mà tổng khớp trong dung sai thì coi là khớp (số thực
tính lại có thể lệch ở bit cuối).

File ánh xạ (JSON): {"rename": {"<schema.table>": {"<cột cũ>": "<cột mới>"}}, "allow_changed": {"<schema.table>": ["<cột mới>"]},
"dropped": {"<schema.table>": ["<cột cũ>"]}}.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import subprocess
import sys
from pathlib import Path

OUT_ROOT = Path("/data/sc/price-rename-baseline")
CATALOG = "lakehouse"
RAW_TABLES = ("raw_sharadar_stocks", "raw_alpaca_daily_bars")
SCHEMAS = ("raw", "standardize", "curated")
SKIP_COLUMNS = {"loaded_at"}
NUMERIC = ("tinyint", "smallint", "integer", "bigint", "real", "double", "decimal")
REL_TOL = 1e-9
COLUMNS_PER_QUERY = 6
TRINO = ["docker", "compose", "--env-file", ".env", "-f", "infra/docker-compose.yml", "exec", "-T", "trino", "trino"]


def query(sql: str) -> list[list[str]]:
    done = subprocess.run([*TRINO, "--output-format", "CSV", "--execute", sql], capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"Trino lỗi: {done.stderr.strip()[-400:]}\nSQL: {sql[:300]}")
    return list(csv.reader(io.StringIO(done.stdout)))


def tables_of(schema: str) -> list[str]:
    rows = query(f"select table_name from {CATALOG}.information_schema.tables where table_schema = '{schema}' order by 1")
    names = [row[0] for row in rows]
    return [name for name in names if name in RAW_TABLES] if schema == "raw" else names


def capture_table(schema: str, table: str) -> dict:
    columns = query(
        f"select column_name, data_type from {CATALOG}.information_schema.columns "
        f"where table_schema = '{schema}' and table_name = '{table}' order by ordinal_position"
    )
    columns = [(name, dtype) for name, dtype in columns if name not in SKIP_COLUMNS]
    result: dict = {"__rows": None, "columns": {}}
    for start in range(0, len(columns), COLUMNS_PER_QUERY):
        batch = columns[start : start + COLUMNS_PER_QUERY]
        parts = ["count(*)"]
        for name, dtype in batch:
            parts.append(f'count("{name}")')
            parts.append(f'to_hex(checksum("{name}"))')
            parts.append(f'sum(cast("{name}" as double))' if dtype.startswith(NUMERIC) else "cast(null as double)")
        row = query(f'select {", ".join(parts)} from {CATALOG}.{schema}."{table}"')[0]
        result["__rows"] = int(row[0])
        for index, (name, dtype) in enumerate(batch):
            nonnull, checksum, total = row[1 + 3 * index : 4 + 3 * index]
            result["columns"][name] = {
                "type": dtype,
                "nonnull": int(nonnull),
                "checksum": checksum,
                "sum": float(total) if total not in ("", "NULL") else None,
            }
    return result


def cmd_capture(args: argparse.Namespace) -> int:
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    path = OUT_ROOT / f"{args.label}.json"
    out: dict = json.loads(path.read_text(encoding="utf-8")) if args.resume and path.exists() else {}
    for schema in args.schemas or SCHEMAS:
        for table in tables_of(schema):
            key = f"{schema}.{table}"
            if key in out and "__error" not in out[key]:
                continue
            try:
                out[key] = capture_table(schema, table)
            except RuntimeError as exc:
                out[key] = {"__error": str(exc)[:300]}
            print(key, out[key].get("__rows", out[key].get("__error")), flush=True)
            path.write_text(json.dumps(out, indent=1, sort_keys=True), encoding="utf-8")
    failed = sorted(key for key, value in out.items() if "__error" in value)
    print(f"ghi {path}: {len(out)} bảng, {len(failed)} bảng lỗi")
    for key in failed:
        print("LỖI", key)
    return 1 if failed else 0


def _same(before: dict, after: dict) -> str | None:
    if before["nonnull"] != after["nonnull"]:
        return f"non-null {before['nonnull']} -> {after['nonnull']}"
    if before["checksum"] == after["checksum"]:
        return None
    if before["sum"] is None or after["sum"] is None:
        return "checksum khác (cột không phải số)"
    scale = max(abs(before["sum"]), abs(after["sum"]), 1e-300)
    if abs(before["sum"] - after["sum"]) <= REL_TOL * scale:
        return "sum_tolerance"
    return f"tổng {before['sum']!r} -> {after['sum']!r}"


def cmd_compare(args: argparse.Namespace) -> int:
    before = json.loads((OUT_ROOT / f"{args.before}.json").read_text(encoding="utf-8"))
    after = json.loads((OUT_ROOT / f"{args.after}.json").read_text(encoding="utf-8"))
    mapping = json.loads(Path(args.mapping).read_text(encoding="utf-8")) if args.mapping else {}
    rename, allowed, dropped = mapping.get("rename", {}), mapping.get("allow_changed", {}), mapping.get("dropped", {})
    only = set(args.only) if args.only else None
    problems: list[str] = []
    tol_matched: list[str] = []
    checked = 0
    for key, old in sorted(before.items()):
        if only is not None and key.split(".")[0] not in only and key not in only:
            continue
        if "__error" in old:
            problems.append(f"{key}: bản trước không chụp được bảng này")
            continue
        new = after.get(key)
        if new is None or "__error" in new:
            problems.append(f"{key}: bảng thiếu ở bản sau")
            continue
        if old["__rows"] != new["__rows"]:
            problems.append(f"{key}: số dòng {old['__rows']} -> {new['__rows']}")
        for column, stats in old["columns"].items():
            if column in dropped.get(key, []):
                continue
            target = rename.get(key, {}).get(column, column)
            if target not in new["columns"]:
                problems.append(f"{key}.{column}: thiếu cột {target} ở bản sau")
                continue
            if target in allowed.get(key, []):
                continue
            checked += 1
            difference = _same(stats, new["columns"][target])
            if difference == "sum_tolerance":
                tol_matched.append(f"  {key}.{column} -> {target}")
            elif difference:
                label = column if target == column else f"{column} -> {target}"
                problems.append(f"{key}.{label}: {difference}")
    print(f"đã so {checked} cột")
    print(f"{len(tol_matched)} cột khớp nhờ dung sai tổng (checksum khác)")
    for line in tol_matched:
        print(line)
    for line in problems:
        print("LỆCH", line)
    print(f"{len(problems)} chỗ lệch")
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    capture = sub.add_parser("capture")
    capture.add_argument("--label", required=True)
    capture.add_argument("--schemas", nargs="+", choices=SCHEMAS, help="chỉ chụp các schema này")
    capture.add_argument("--resume", action="store_true", help="chỉ chụp lại bảng thiếu hoặc lỗi của nhãn này")
    capture.set_defaults(func=cmd_capture)
    compare = sub.add_parser("compare")
    compare.add_argument("--before", required=True)
    compare.add_argument("--after", required=True)
    compare.add_argument("--mapping")
    compare.add_argument("--only", nargs="+", help="chỉ so các schema hoặc bảng này")
    compare.set_defaults(func=cmd_compare)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
