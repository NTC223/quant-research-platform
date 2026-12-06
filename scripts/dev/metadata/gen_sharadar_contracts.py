#!/usr/bin/env python
"""Sinh contract raw + config bảng cho 9 bảng Sharadar từ DDL do Sharadar công bố.

Nguồn: `GET /schema/{table}?format=postgres`, lưu ở ~/sharadar-original/schema/{table}.sql.
Contract chép schema nguồn 1:1 (spec 2026-10-05 §5.2), nên sinh từ DDL thay vì gõ tay 229 cột.
Chạy lại script khi Sharadar đổi schema; KHÔNG sửa tay file sinh ra.

    python scripts/dev/metadata/gen_sharadar_contracts.py --schema-dir ~/sharadar-original/schema
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

import yaml

TABLES = ["tickers", "stocks", "funds", "daily", "fundamentals", "actions", "events", "sp500", "insiders", "holdings_ticker"]

TYPE_MAP = {"text": "string", "bigint": "bigint", "double precision": "double", "date": "date"}

RENAMES = {
    ("tickers", "table"): "source_table",
    ("stocks", "closeunadj"): "raw_close",
    ("stocks", "open"): "split_adj_open",
    ("stocks", "high"): "split_adj_high",
    ("stocks", "low"): "split_adj_low",
    ("stocks", "close"): "split_adj_close",
    ("stocks", "closeadj"): "close",
    ("stocks", "volume"): "split_adj_volume",
    ("funds", "closeunadj"): "raw_close",
    ("funds", "open"): "split_adj_open",
    ("funds", "high"): "split_adj_high",
    ("funds", "low"): "split_adj_low",
    ("funds", "close"): "split_adj_close",
    ("funds", "closeadj"): "close",
    ("funds", "volume"): "split_adj_volume",
}

TYPE_OVERRIDES = {("holdings_ticker", "date"): "date"}

PRIMARY_TIME_COLUMN = {table: "date" for table in TABLES} | {"tickers": "lastupdated"}

SCD2 = {
    "tickers": {
        "key": ["source_table", "permaticker"],
        "origin_column": None,
        "volatile_columns": ["lastupdated"],
        "reference": True,
    },
    "stocks": {
        "key": ["permaticker", "date"],
        "origin_column": "date",
        "volatile_columns": ["ticker", "lastupdated"],
        "resolve": {"source_table": "SEP", "date_column": "date", "window": "price"},
    },
    "funds": {
        "key": ["permaticker", "date"],
        "origin_column": "date",
        "volatile_columns": ["ticker", "lastupdated"],
        "resolve": {"source_table": ["SFP"], "date_column": "date", "window": "price"},
    },
    "daily": {
        "key": ["permaticker", "date"],
        "origin_column": "date",
        "volatile_columns": ["ticker", "lastupdated"],
        "resolve": {"source_table": "SEP", "date_column": "date", "window": "price"},
    },
    "fundamentals": {
        "key": ["permaticker", "dimension", "date", "reportperiod"],
        "origin_column": "date",
        "volatile_columns": ["ticker", "lastupdated"],
        "resolve": {"source_table": "SF1", "date_column": "reportperiod", "window": "fundamentals"},
    },
    "actions": {
        "key": ["permaticker", "date", "action", "contraticker", "contraname"],
        "origin_column": "date",
        "volatile_columns": ["ticker", "name"],
        "resolve": {"source_table": ["SEP", "SFP", "SF3B", "SF2", "SF1"], "date_column": "date", "window": "price"},
    },
    "events": {
        "key": ["permaticker", "date"],
        "origin_column": "date",
        "volatile_columns": ["ticker"],
        "resolve": {"source_table": ["SEP", "SFP", "SF3B", "SF2", "SF1"], "date_column": "date", "window": "filing"},
    },
    "sp500": {
        "key": ["permaticker", "date", "action"],
        "origin_column": "date",
        "volatile_columns": ["ticker", "name"],
        "resolve": {"source_table": ["SEP", "SFP", "SF3B", "SF2", "SF1"], "date_column": "date", "window": "filing"},
    },
    "insiders": {
        "key": ["permaticker", "date", "formtype", "ownername", "rownum"],
        "origin_column": "date",
        "volatile_columns": ["ticker"],
        "resolve": {"source_table": ["SEP", "SFP", "SF3B", "SF2", "SF1"], "date_column": "date", "window": "filing"},
    },
    "holdings_ticker": {
        "key": ["permaticker", "date"],
        "origin_column": "date",
        "volatile_columns": ["ticker", "name"],
        "resolve": {"source_table": ["SEP", "SFP", "SF3B", "SF2", "SF1"], "date_column": "date", "window": "filing"},
    },
}

METADATA_COLUMNS = [
    ("source", "string", False),
    ("source_endpoint", "string", False),
    ("requested_at", "timestamp", False),
    ("landing_key", "string", False),
    ("origin_date", "date", False),
    ("permaticker", "bigint", False),
    ("attr_hash", "bigint", False),
    ("load_mode", "string", False),
    ("valid_from_run", "date", False),
    ("valid_to_run", "date", True),
]

METADATA_COLUMNS_TICKERS = [
    ("source", "string", False),
    ("source_endpoint", "string", False),
    ("requested_at", "timestamp", False),
    ("landing_key", "string", False),
    ("origin_date", "date", False),
    ("attr_hash", "bigint", False),
    ("load_mode", "string", False),
    ("valid_from_run", "date", False),
    ("valid_to_run", "date", True),
]

GENERATED_HEADER = "# Sinh bởi scripts/dev/metadata/gen_sharadar_contracts.py -- sửa generator, không sửa tay.\n"

_COLUMN = re.compile(r'^\s+"?(?P<name>[A-Za-z0-9_]+)"?\s+(?P<type>text|bigint|double precision|date)\b')
_PRIMARY_KEY = re.compile(r"PRIMARY KEY \((?P<columns>[^)]*)\)")


def parse_schema(sql: str) -> tuple[list[tuple[str, str]], list[str]]:
    columns: list[tuple[str, str]] = []
    primary_key: list[str] = []
    inside_table = False
    for line in sql.splitlines():
        if line.startswith("CREATE TABLE"):
            inside_table = True
            continue
        if not inside_table:
            continue
        if line.startswith(")"):
            break
        key_match = _PRIMARY_KEY.search(line)
        if key_match:
            primary_key = [name.strip().strip('"') for name in key_match.group("columns").split(",")]
            continue
        column_match = _COLUMN.match(line)
        if column_match:
            columns.append((column_match.group("name"), column_match.group("type")))
    if not columns:
        raise ValueError("schema has no columns")
    if not primary_key:
        raise ValueError("schema has no PRIMARY KEY")
    return columns, primary_key


def _output_name(table: str, name: str) -> str:
    return RENAMES.get((table, name), name)


CSV_SINGLE_LINE = {"stocks", "daily"}


def build_contract(table: str, columns: list[tuple[str, str]], primary_key: list[str]) -> dict[str, Any]:
    key_names = [_output_name(table, name) for name in primary_key]
    scd2 = SCD2[table]
    meta = METADATA_COLUMNS_TICKERS if table == "tickers" else METADATA_COLUMNS
    return {
        "dataset": f"raw_sharadar_{table}",
        "layer": "raw",
        "source": "sharadar",
        "source_endpoint": table,
        "target_table": f"lakehouse.raw.raw_sharadar_{table}",
        "grain": f"one row per ({', '.join(scd2['key'])}) per version (valid_from_run, valid_to_run)",
        "payload": {"format": "csv", **({"csv_multiline": False} if table in CSV_SINGLE_LINE else {})},
        "columns": [
            {
                "name": _output_name(table, name),
                "source": name,
                "type": TYPE_OVERRIDES.get((table, name), TYPE_MAP[sql_type]),
                "nullable": _output_name(table, name) not in key_names,
            }
            for name, sql_type in columns
        ],
        "metadata_columns": [{"name": name, "type": kind, "nullable": nullable} for name, kind, nullable in meta],
        "primary_key": key_names,
        "scd2": scd2,
    }


def build_table_config(table: str, primary_key: list[str]) -> dict[str, Any]:
    key_names = [_output_name(table, name) for name in primary_key]
    time_column = PRIMARY_TIME_COLUMN[table]
    return {
        "version": 1,
        "table": f"lakehouse.raw.raw_sharadar_{table}",
        "layer": "raw",
        "format": "iceberg",
        "contract": f"contracts/raw/sharadar/raw_sharadar_{table}.schema.yaml",
        "ownership": {"owner": "data-platform"},
        "data_profile": {
            "primary_time_column": time_column,
            "entity_keys": [name for name in key_names if name != time_column],
        },
        "write": {"mode": "scd2-merge"},
        "partition_strategy": {
            "mode": "manual",
            "spec": [] if table == "tickers" else [{"transform": "month", "column": "origin_date"}],
        },
        "table_properties": {"format-version": "2"},
    }


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(GENERATED_HEADER + yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--schema-dir", default=str(Path.home() / "sharadar-original" / "schema"))
    parser.add_argument("--repo-root", default=str(Path(__file__).resolve().parents[3]))
    args = parser.parse_args()
    repo_root = Path(args.repo_root)
    for table in TABLES:
        sql = (Path(args.schema_dir).expanduser() / f"{table}.sql").read_text(encoding="utf-8")
        columns, primary_key = parse_schema(sql)
        _write_yaml(
            repo_root / "contracts" / "raw" / "sharadar" / f"raw_sharadar_{table}.schema.yaml",
            build_contract(table, columns, primary_key),
        )
        _write_yaml(
            repo_root / "configs" / "tables" / "raw" / f"raw_sharadar_{table}.yaml",
            build_table_config(table, primary_key),
        )
        print(f"{table}: {len(columns)} columns, primary key {primary_key}")


if __name__ == "__main__":
    main()
