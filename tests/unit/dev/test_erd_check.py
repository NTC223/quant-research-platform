from __future__ import annotations

import json
from pathlib import Path
import re
import pytest

from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import (
    BooleanType,
    DateType,
    DecimalType,
    DoubleType,
    IntegerType,
    LongType,
    NestedField,
    StringType,
    TimestampType,
)

from scripts.dev.erd_check import (
    parse_dbml,
    normalize_type,
    compare_schemas,
    check_erd_against_catalog,
    check_erd_against_manifest,
)


def test_normalize_type():
    assert normalize_type("varchar") == "string"
    assert normalize_type("varchar(255)") == "string"
    assert normalize_type("string") == "string"
    assert normalize_type("int") == "integer"
    assert normalize_type("integer") == "integer"
    assert normalize_type("bigint") == "long"
    assert normalize_type("long") == "long"
    assert normalize_type("double") == "double"
    assert normalize_type("float") == "float"
    assert normalize_type("date") == "date"
    assert normalize_type("timestamp") == "timestamp"
    assert normalize_type("timestamptz") == "timestamp"
    assert normalize_type("boolean") == "boolean"
    assert normalize_type("decimal(28,4)") == "decimal(28, 4)"
    assert normalize_type("decimal(28, 4)") == "decimal(28, 4)"
    assert normalize_type("array<string>") == "list<string>"
    assert normalize_type("array<varchar>") == "list<string>"
    assert normalize_type('"array<string>"') == "list<string>"
    assert normalize_type('"array<varchar>"') == "list<string>"
    assert normalize_type("list<string>") == "list<string>"
    assert normalize_type("list<varchar>") == "list<string>"
    assert normalize_type("array<array<varchar>>") == "list<list<string>>"
    assert normalize_type('"list<array<string>>"') == "list<list<string>>"
    assert normalize_type("array<array<int>>") == "list<list<integer>>"
    assert normalize_type("array") != "list<string>"
    assert normalize_type("array") == "array"


def test_parse_dbml_quoted_types():
    dbml_content = """
    Table raw.raw_load_log {
      slot_id varchar
      scope_keys "array<string>" [note: 'test note']
      pulled_at timestamp
    }
    """
    tables = parse_dbml(dbml_content)
    assert "raw_load_log" in tables
    assert tables["raw_load_log"]["columns"]["scope_keys"] == "array<string>"


def test_parse_dbml_simple():
    dbml_content = """
    // Comment
    Table standardize.std_test_table {
      id varchar [pk]
      trade_date date
      amount decimal(28,4)
      count bigint
      indexes {
        (id, trade_date) [pk]
      }
      Note: 'Test note'
    }

    Table std_second_table {
      symbol varchar
      is_active boolean
    }
    """
    tables = parse_dbml(dbml_content)
    assert "std_test_table" in tables
    assert "std_second_table" in tables

    t1 = tables["std_test_table"]
    assert t1["columns"] == {
        "id": "varchar",
        "trade_date": "date",
        "amount": "decimal(28,4)",
        "count": "bigint",
    }
    assert t1["pk"] == ["id", "trade_date"]

    t2 = tables["std_second_table"]
    assert t2["columns"] == {
        "symbol": "varchar",
        "is_active": "boolean",
    }


def test_compare_schemas_matches_and_mismatches():
    dbml_tables = {
        "tbl_matched": {
            "columns": {
                "id": "varchar",
                "val": "bigint",
                "date_col": "date",
            }
        },
        "tbl_missing_in_cat": {
            "columns": {"id": "varchar"}
        },
        "tbl_mismatch": {
            "columns": {
                "col_type_diff": "varchar",
                "col_missing": "date",
            }
        }
    }

    cat_tables = {
        "tbl_matched": {
            "columns": {
                "id": "string",
                "val": "long",
                "date_col": "date",
            }
        },
        "tbl_extra_in_cat": {
            "columns": {"id": "string"}
        },
        "tbl_mismatch": {
            "columns": {
                "col_type_diff": "integer",
                "col_extra": "double",
            }
        }
    }

    diffs = compare_schemas(dbml_tables, cat_tables)

    assert "tbl_missing_in_cat" in diffs["missing_tables"]
    assert "tbl_extra_in_cat" in diffs["extra_tables"]

    mismatch = diffs["table_diffs"]["tbl_mismatch"]
    assert "col_missing" in mismatch["missing_columns"]
    assert "col_extra" in mismatch["extra_columns"]
    assert ("col_type_diff", "varchar", "integer") in mismatch["type_mismatches"]

    assert "tbl_matched" not in diffs["table_diffs"]


def test_check_erd_against_catalog_pyiceberg(tmp_path: Path):
    db_path = tmp_path / "test_cat.db"
    wh_path = tmp_path / "wh"
    cat = SqlCatalog("test_cat", uri=f"sqlite:///{db_path}", warehouse=f"file://{wh_path}")
    cat.create_namespace("rpb_std")

    schema1 = Schema(
        NestedField(1, "id", StringType(), required=True),
        NestedField(2, "created_date", DateType(), required=True),
        NestedField(3, "val", LongType(), required=False),
    )
    cat.create_table(("rpb_std", "std_demo"), schema=schema1)

    dbml_content = """
    Table standardize.std_demo {
      id varchar [pk]
      created_date date
      val bigint
    }
    """
    diffs = check_erd_against_catalog(dbml_content, cat, namespace="rpb_std")
    assert diffs["has_diff"] is False
    assert len(diffs["missing_tables"]) == 0
    assert len(diffs["extra_tables"]) == 0
    assert len(diffs["table_diffs"]) == 0


def test_cli_main_compiled_and_ignore_pending(tmp_path: Path, monkeypatch):
    import sys
    from scripts.dev.erd_check import main

    dbml_file = tmp_path / "test.dbml"
    dbml_file.write_text(
        """
        Table standardize.std_test {
          col1 varchar [pk]
          col2 bigint
        }
        """,
        encoding="utf-8",
    )

    manifest_file = tmp_path / "manifest.json"
    manifest_data = {
        "nodes": {
            "model.alpha_lakehouse_dbt.std_test": {
                "resource_type": "model",
                "schema": "standardize",
                "alias": "std_test",
                "columns": {
                    "col1": {"data_type": "string"},
                    "col2": {"data_type": "bigint"},
                },
            }
        }
    }
    manifest_file.write_text(json.dumps(manifest_data), encoding="utf-8")

    test_args = [
        "erd_check.py",
        "--dbml", str(dbml_file),
        "--compiled",
        "--manifest", str(manifest_file),
        "--namespace", "standardize",
    ]
    monkeypatch.setattr(sys, "argv", test_args)
    assert main() == 0

    dbml_file_mismatch = tmp_path / "test_mismatch.dbml"
    dbml_file_mismatch.write_text(
        """
        Table standardize.std_test {
          col1 varchar [pk]
          missing_col date
        }
        """,
        encoding="utf-8",
    )
    test_args_mismatch = [
        "erd_check.py",
        "--dbml", str(dbml_file_mismatch),
        "--compiled",
        "--manifest", str(manifest_file),
        "--namespace", "standardize",
    ]
    monkeypatch.setattr(sys, "argv", test_args_mismatch)
    assert main() == 1
def test_every_raw_column_is_modeled_or_not_modeled():
    from scripts.dev.erd_check import check_every_raw_column_modeled

    res = check_every_raw_column_modeled()
    print("\ncheck_every_raw_column_modeled result:")
    print("total raw columns:", res["total_raw_columns"])
    print("modeled columns:", len(res["modeled_columns"]))
    print("not_modeled columns:", len(res["not_modeled_columns"]))
    print("unmodeled columns:", res["unmodeled_columns"])

    checked_9 = [
        ("alpaca", "daily_bars", "open"),
        ("alpaca", "daily_bars", "high"),
        ("alpaca", "daily_bars", "low"),
        ("alpaca", "daily_bars", "volume"),
        ("alpaca", "daily_bars", "trade_count"),
        ("sharadar", "daily", "ticker"),
        ("sharadar", "holdings_ticker", "ticker"),
        ("sharadar", "insiders", "ticker"),
        ("sharadar", "tickers", "firstquarter"),
    ]
    for src, ep, fld in checked_9:
        assert (src, ep, fld) not in res["unmodeled_columns"], f"Cột {src}.{ep}.{fld} vẫn bị thiếu!"

    assert len(res["unmodeled_columns"]) == 0, f"Các cột raw chưa được mô hình hoá: {res['unmodeled_columns']}"


def test_erd_check_group_bi():
    from scripts.dev.erd_check import check_erd_against_catalog

    dbml_content = """
    Table curated.curated_dim_test_bi {
      id varchar [pk]
      name varchar
      missing_in_target date
      Note: 'nhóm: bi | test table'
    }

    Table curated.curated_engine_test {
      engine_id bigint [pk]
      engine_val double
      Note: 'nhóm: engine | test table'
    }
    """

    class MockIcebergTable:
        def __init__(self, fields):
            self._fields = fields

        def schema(self):
            class S:
                def __init__(self, fields):
                    self.fields = fields
            return S(self._fields)

    class MockCatalog:
        def list_tables(self, namespace):
            return [
                (namespace, "curated_dim_test_bi"),
                (namespace, "curated_engine_test"),
                (namespace, "__fam_internal"),
            ]

        def load_table(self, ident):
            tbl = ident[-1]
            if tbl == "curated_dim_test_bi":
                return MockIcebergTable([
                    NestedField(1, "id", StringType(), True),
                    NestedField(2, "name", StringType(), True),
                ])
            elif tbl == "curated_engine_test":
                return MockIcebergTable([
                    NestedField(1, "engine_id", StringType(), True),
                ])
            elif tbl == "__fam_internal":
                return MockIcebergTable([
                    NestedField(1, "x", LongType(), True),
                ])
            raise KeyError(ident)

    mock_cat = MockCatalog()
    diffs = check_erd_against_catalog(
        dbml_content,
        catalog=mock_cat,
        namespace="curated",
        group="bi",
    )

    assert "curated_dim_test_bi" in diffs["table_diffs"]
    assert diffs["table_diffs"]["curated_dim_test_bi"]["missing_columns"] == ["missing_in_target"]
    assert "curated_engine_test" not in diffs["table_diffs"]
    assert "__fam_internal" not in diffs.get("extra_tables", [])
    assert "curated_engine_test" not in diffs.get("missing_tables", [])


def test_deprecated_files_deleted():
    repo_root = Path(__file__).resolve().parents[3]
    latest_known_macro = repo_root / "analytics" / "dbt" / "macros" / "latest_known_flag.sql"
    latest_known_test = repo_root / "analytics" / "dbt" / "tests" / "curated" / "assert_curated_fact_single_latest_known.sql"
    assert not latest_known_macro.exists()
    assert not latest_known_test.exists()


