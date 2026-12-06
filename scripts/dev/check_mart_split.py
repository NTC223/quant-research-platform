#!/usr/bin/env python3
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALPHA_DIR = ROOT / "analytics" / "dbt" / "models" / "curated" / "alpha_fields"

MARTS = [
    "curated_fields_price_daily",
    "curated_fields_vwap_daily",
    "curated_fields_fundamental_daily",
    "curated_fields_group_daily",
    "curated_fields_ratios_daily",
]


def extract_columns(sql: str) -> list[str]:
    clean = re.sub(r"\{#.*?#\}", "", sql, flags=re.S)
    lines = [line.split("--")[0].strip() for line in clean.splitlines()]
    cols = set()
    in_select = False
    for line in lines:
        if re.match(r"^select\b", line, re.I):
            in_select = True
            continue
        if re.match(r"^from\b", line, re.I) and in_select:
            break
        if not in_select:
            continue
        m_as = re.search(r"\bas\s+([a-z_0-9]+),?$", line, re.I)
        if m_as:
            cols.add(m_as.group(1).lower())
            continue
        m_col = re.search(r"(?:[a-z_0-9]+\.)?([a-z_0-9]+),?$", line, re.I)
        if m_col:
            cols.add(m_col.group(1).lower())
    cols.discard("loaded_at")
    return sorted(cols)


def run_sql_count(sql: str) -> int:
    cmd = [
        "docker", "exec", "spark-thriftserver", "beeline",
        "-u", "jdbc:hive2://localhost:10000",
        "--silent=true",
        "--showHeader=false",
        "--outputformat=tsv2",
        "-e", sql,
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Beeline query failed (exit {proc.returncode}):\n{proc.stderr}\nSQL: {sql}")

    for line in proc.stdout.strip().splitlines():
        line = line.strip()
        if ">" in line:
            line = line.split(">", 1)[1].strip()
        if line.isdigit():
            return int(line)
    raise ValueError(f"Could not parse count from beeline output: {proc.stdout!r}")


def main() -> int:
    results: list[tuple[str, int, int]] = []
    has_diff = False

    for mart in MARTS:
        sql_path = ALPHA_DIR / f"{mart}.sql"
        if not sql_path.exists():
            print(f"ERROR: Model file not found: {sql_path}", file=sys.stderr)
            return 1
        cols = extract_columns(sql_path.read_text(encoding="utf-8"))
        cols_str = ", ".join(cols)

        sql_new_except_wide = (
            f"SELECT count(*) FROM ("
            f"(SELECT {cols_str} FROM lakehouse.curated.{mart}) "
            f"EXCEPT ALL "
            f"(SELECT {cols_str} FROM lakehouse.curated.curated_alpha_fields_daily)"
            f")"
        )
        new_except_wide = run_sql_count(sql_new_except_wide)

        sql_wide_except_new = (
            f"SELECT count(*) FROM ("
            f"(SELECT {cols_str} FROM lakehouse.curated.curated_alpha_fields_daily) "
            f"EXCEPT ALL "
            f"(SELECT {cols_str} FROM lakehouse.curated.{mart})"
            f")"
        )
        wide_except_new = run_sql_count(sql_wide_except_new)

        results.append((mart, new_except_wide, wide_except_new))
        print(f"{mart}: new EXCEPT wide = {new_except_wide}, wide EXCEPT new = {wide_except_new}")
        if new_except_wide != 0 or wide_except_new != 0:
            has_diff = True

    counts = [f"{new_exc}/{wide_exc}" for _, new_exc, wide_exc in results]
    print(f"Summary (new/wide diffs): {', '.join(counts)}")

    if has_diff:
        print("FAIL: Có sai lệch giữa mart mới và mart rộng!", file=sys.stderr)
        return 1

    print("PASS: Tất cả 10 kiểm tra EXCEPT ALL đều bằng 0.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
