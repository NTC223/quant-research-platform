#!/usr/bin/env python
"""Sinh kho field của Sharadar (contracts/vocabulary/raw_fields/sharadar.yaml) từ DDL và descriptions.csv.

Nguồn DDL: ~/sharadar-original/schema/{table}.sql
Nguồn mô tả: ~/sharadar-original/descriptions/descriptions.csv

Chạy:
    python scripts/dev/metadata/gen_vocabulary_raw_fields.py
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import yaml

from scripts.dev.metadata.gen_sharadar_contracts import (
    TABLES,
    TYPE_MAP,
    TYPE_OVERRIDES,
    parse_schema,
)


ENDPOINT_TO_SHARADAR_TABLE = {
    "tickers": "TICKERS",
    "stocks": "SEP",
    "funds": "SFP",
    "daily": "DAILY",
    "fundamentals": "SF1",
    "actions": "ACTIONS",
    "events": "EVENTS",
    "sp500": "SP500",
    "insiders": "SF2",
    "holdings_ticker": "SF3A",
}

GENERATED_HEADER = (
    "# Sinh bởi scripts/dev/metadata/gen_vocabulary_raw_fields.py từ DDL do Sharadar công bố -- sửa generator, không sửa tay.\n"
)


def load_descriptions(descriptions_file: Path) -> dict[tuple[str, str], str]:
    if not descriptions_file.exists():
        raise FileNotFoundError(f"descriptions file not found: {descriptions_file}")
    descriptions: dict[tuple[str, str], str] = {}
    with descriptions_file.open("r", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            table = row["table"].strip()
            indicator = row["indicator"].strip()
            title = row["title"].strip()
            description = row["description"].strip()
            if title and description:
                meaning = f"{title}: {description}"
            elif title:
                meaning = title
            elif description:
                meaning = description
            else:
                meaning = ""
            descriptions[(table, indicator)] = meaning
    return descriptions


def build_sharadar_inventory(
    schema_dir: Path,
    descriptions: dict[tuple[str, str], str],
) -> tuple[dict[str, Any], dict[str, int]]:
    fields: list[dict[str, str]] = []
    empty_meanings_per_endpoint: dict[str, int] = {}

    for table in TABLES:
        sql_path = schema_dir / f"{table}.sql"
        if not sql_path.exists():
            raise FileNotFoundError(f"schema file not found: {sql_path}")
        sql = sql_path.read_text(encoding="utf-8")
        columns, _ = parse_schema(sql)

        sharadar_table = ENDPOINT_TO_SHARADAR_TABLE[table]
        empty_count = 0

        for col_name, sql_type in columns:
            col_type = TYPE_OVERRIDES.get((table, col_name), TYPE_MAP[sql_type])
            meaning = descriptions.get((sharadar_table, col_name), "")
            if not meaning.strip():
                empty_count += 1
            fields.append(
                {
                    "api": sharadar_table,
                    "endpoint": table,
                    "field": col_name,
                    "type": col_type,
                    "meaning": meaning,
                }
            )

        empty_meanings_per_endpoint[table] = empty_count

    data = {
        "version": 1,
        "source": "sharadar",
        "generated_by": "scripts/dev/metadata/gen_vocabulary_raw_fields.py",
        "fields": fields,
    }
    return data, empty_meanings_per_endpoint


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--schema-dir",
        default=str(Path.home() / "sharadar-original" / "schema"),
        help="Thư mục chứa file DDL SQL của Sharadar",
    )
    parser.add_argument(
        "--descriptions-file",
        default=str(Path.home() / "sharadar-original" / "descriptions" / "descriptions.csv"),
        help="File descriptions.csv do Sharadar công bố",
    )
    parser.add_argument(
        "--repo-root",
        default=str(Path(__file__).resolve().parents[3]),
        help="Đường dẫn repo root",
    )
    args = parser.parse_args()

    schema_dir = Path(args.schema_dir).expanduser()
    if not schema_dir.exists():
        print(f"BLOCKED: Thư mục schema DDL không tồn tại: {schema_dir}", file=sys.stderr)
        sys.exit(1)

    descriptions_file = Path(args.descriptions_file).expanduser()
    if not descriptions_file.exists():
        print(f"BLOCKED: File descriptions không tồn tại: {descriptions_file}", file=sys.stderr)
        sys.exit(1)

    descriptions = load_descriptions(descriptions_file)
    inventory_data, empty_stats = build_sharadar_inventory(schema_dir, descriptions)

    repo_root = Path(args.repo_root)
    output_path = repo_root / "contracts" / "vocabulary" / "raw_fields" / "sharadar.yaml"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    yaml_text = GENERATED_HEADER + yaml.safe_dump(
        inventory_data,
        sort_keys=False,
        allow_unicode=True,
    )
    output_path.write_text(yaml_text, encoding="utf-8")

    total_fields = len(inventory_data["fields"])
    print(f"Đã sinh {output_path} ({total_fields} fields).")
    print("Số field có meaning rỗng theo từng endpoint:")
    for ep, cnt in empty_stats.items():
        print(f"  {ep}: {cnt}")


if __name__ == "__main__":
    main()
