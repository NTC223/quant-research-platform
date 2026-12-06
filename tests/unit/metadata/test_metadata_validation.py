from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[3]
SCRIPT_PATH = ROOT / "scripts" / "dev" / "metadata" / "validate_metadata.py"

sys.path.insert(0, str(SCRIPT_PATH.parent))
spec = importlib.util.spec_from_file_location("validate_metadata_cli", SCRIPT_PATH)
validate_metadata_cli = importlib.util.module_from_spec(spec)
assert spec.loader is not None
sys.modules[spec.name] = validate_metadata_cli
spec.loader.exec_module(validate_metadata_cli)


def write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def source_config() -> dict:
    return {
        "sources": {
            "sharadar": {
                "endpoints": {
                    "stocks": {
                        "path": "/data/stocks",
                        "scope": "per_symbol",
                        "params": {"symbol": "{symbol}"},
                        "landing": {"partition_key": "{symbol}"},
                    }
                }
            }
        }
    }


def contract(target_table: str = "lakehouse.raw.raw_sharadar_stocks") -> dict:
    return {
        "source": "sharadar",
        "source_endpoint": "stocks",
        "target_table": target_table,
        "columns": [
            {"name": "symbol", "type": "string"},
            {"name": "price_date", "type": "date"},
        ],
        "metadata_columns": [
            {"name": "run_date", "type": "date"},
        ],
        "primary_key": ["symbol", "price_date", "run_date"],
    }


def table_config(table_name: str = "lakehouse.raw.raw_sharadar_stocks") -> dict:
    return {
        "table": table_name,
        "layer": "raw",
        "format": "iceberg",
        "contract": "contracts/raw/sharadar/raw_sharadar_stocks.schema.yaml",
        "data_profile": {
            "primary_time_column": "price_date",
            "entity_keys": ["symbol"],
        },
        "write": {"mode": "overwrite-partitions"},
        "partition_strategy": {
            "mode": "manual",
            "spec": [{"transform": "identity", "column": "run_date"}],
        },
    }


def validate_tmp_metadata(tmp_path: Path):
    config_path = tmp_path / "configs" / "data_sources.yaml"
    contracts_root = tmp_path / "contracts" / "raw"
    write_yaml(config_path, source_config())
    return config_path, contracts_root


def test_current_repo_metadata_passes():
    report = validate_metadata_cli.validate_metadata(
        config_path=ROOT / "configs" / "sources" / "data_sources.yaml",
        contracts_root=ROOT / "contracts" / "raw",
        tables_root=ROOT / "configs" / "tables",
    )

    assert report.passed, [f"{error.path}: {error.message}" for error in report.errors]
    assert report.source_count >= 1
    assert report.endpoint_count >= 1
    assert report.contract_count >= 1
    assert report.table_config_count >= 1


def test_duplicate_target_table_fails(tmp_path: Path):
    config_path, contracts_root = validate_tmp_metadata(tmp_path)
    write_yaml(contracts_root / "sharadar" / "one.schema.yaml", contract())
    write_yaml(contracts_root / "sharadar" / "two.schema.yaml", contract())

    report = validate_metadata_cli.validate_metadata(config_path, contracts_root)

    assert not report.passed
    assert any("duplicate target_table" in error.message for error in report.errors)


def test_missing_source_endpoint_fails(tmp_path: Path):
    config_path, contracts_root = validate_tmp_metadata(tmp_path)
    bad_contract = contract()
    bad_contract.pop("source_endpoint")
    write_yaml(contracts_root / "sharadar" / "bad.schema.yaml", bad_contract)

    report = validate_metadata_cli.validate_metadata(config_path, contracts_root)

    assert not report.passed
    assert any("source_endpoint" in error.message for error in report.errors)


def test_primary_key_referencing_missing_column_fails(tmp_path: Path):
    config_path, contracts_root = validate_tmp_metadata(tmp_path)
    bad_contract = contract()
    bad_contract["primary_key"] = ["symbol", "missing_column"]
    write_yaml(contracts_root / "sharadar" / "bad.schema.yaml", bad_contract)

    report = validate_metadata_cli.validate_metadata(config_path, contracts_root)

    assert not report.passed
    assert any("primary_key references missing column" in error.message for error in report.errors)


def test_partition_spec_referencing_missing_column_fails(tmp_path: Path):
    config_path, contracts_root = validate_tmp_metadata(tmp_path)
    tables_root = tmp_path / "configs" / "tables"
    write_yaml(contracts_root / "sharadar" / "raw_sharadar_stocks.schema.yaml", contract())
    bad_table_config = table_config()
    bad_table_config["partition_strategy"]["spec"][0]["column"] = "missing_column"
    write_yaml(tables_root / "raw" / "raw_sharadar_stocks.yaml", bad_table_config)

    report = validate_metadata_cli.validate_metadata(config_path, contracts_root, tables_root)

    assert not report.passed
    assert any("partition spec references missing contract column" in error.message for error in report.errors)


def test_table_config_without_matching_contract_fails(tmp_path: Path):
    config_path, contracts_root = validate_tmp_metadata(tmp_path)
    tables_root = tmp_path / "configs" / "tables"
    write_yaml(contracts_root / "sharadar" / "raw_sharadar_stocks.schema.yaml", contract())
    write_yaml(tables_root / "raw" / "unknown.yaml", table_config(table_name="lakehouse.raw.unknown"))

    report = validate_metadata_cli.validate_metadata(config_path, contracts_root, tables_root)

    assert not report.passed
    assert any("does not match any raw contract target_table" in error.message for error in report.errors)


def test_contract_reference_matches_regardless_of_path_separator(tmp_path: Path):
    config_path, contracts_root = validate_tmp_metadata(tmp_path)
    tables_root = tmp_path / "configs" / "tables"
    write_yaml(contracts_root / "sharadar" / "raw_sharadar_stocks.schema.yaml", contract())
    write_yaml(tables_root / "raw" / "raw_sharadar_stocks.yaml", table_config())

    report = validate_metadata_cli.validate_metadata(config_path, contracts_root, tables_root)

    assert report.passed, [f"{error.path}: {error.message}" for error in report.errors]


def modes_endpoint() -> dict:
    return {
        "path": "/data/stocks",
        "landing": {"format": "csv"},
        "modes": {
            "backfill": {"scope": "bulk_file", "params": {"years": 10}},
            "incremental": {
                "scope": "filtered_pages",
                "params": {"format": "csv", "limit": 10000},
                "window": {"param": "date.gte", "origin_column": "date", "settle_window_days": 10},
                "page": {"sort_column": "ticker"},
            },
        },
    }


def sharadar_contract() -> dict:
    return {
        "source": "sharadar",
        "source_endpoint": "stocks",
        "target_table": "lakehouse.raw.raw_sharadar_stocks",
        "payload": {"format": "csv"},
        "columns": [{"name": "ticker", "type": "string"}, {"name": "date", "type": "date"}],
        "metadata_columns": [{"name": "run_date", "type": "date"}],
        "primary_key": ["ticker", "date"],
    }


def validate_modes_config(tmp_path: Path, endpoint: dict):
    config = {"sources": {"sharadar": {"endpoints": {"stocks": endpoint}}}}
    config_path = tmp_path / "configs" / "data_sources.yaml"
    contracts_root = tmp_path / "contracts" / "raw"
    write_yaml(config_path, config)
    write_yaml(contracts_root / "sharadar" / "raw_sharadar_stocks.schema.yaml", sharadar_contract())
    return validate_metadata_cli.validate_metadata(config_path, contracts_root)


def test_endpoint_with_modes_passes_without_endpoint_level_scope(tmp_path: Path):
    report = validate_modes_config(tmp_path, modes_endpoint())

    assert report.passed, [error.message for error in report.errors]


def test_mode_missing_scope_fails(tmp_path: Path):
    endpoint = modes_endpoint()
    del endpoint["modes"]["backfill"]["scope"]

    report = validate_modes_config(tmp_path, endpoint)

    assert any("modes.backfill missing required key(s): ['scope']" in error.message for error in report.errors)


def test_unknown_mode_name_fails(tmp_path: Path):
    endpoint = modes_endpoint()
    endpoint["modes"]["weekly"] = {"scope": "bulk_file", "params": {}}

    report = validate_modes_config(tmp_path, endpoint)

    assert any("unknown mode: weekly" in error.message for error in report.errors)


def test_scope_at_both_levels_fails(tmp_path: Path):
    endpoint = {**modes_endpoint(), "scope": "reference"}

    report = validate_modes_config(tmp_path, endpoint)

    assert any("both the endpoint level and inside modes" in error.message for error in report.errors)


def test_filtered_pages_mode_without_a_window_fails(tmp_path: Path):
    endpoint = modes_endpoint()
    del endpoint["modes"]["incremental"]["window"]

    report = validate_modes_config(tmp_path, endpoint)

    assert any("filtered_pages requires window.param" in error.message for error in report.errors)


def test_filtered_pages_mode_with_invalid_settle_window_days_fails(tmp_path: Path):
    endpoint = modes_endpoint()
    endpoint["modes"]["incremental"]["window"]["settle_window_days"] = 0

    report = validate_modes_config(tmp_path, endpoint)

    assert any("filtered_pages requires window.param" in error.message for error in report.errors)


def test_filtered_pages_mode_without_a_sort_column_fails(tmp_path: Path):
    endpoint = modes_endpoint()
    del endpoint["modes"]["incremental"]["page"]

    report = validate_modes_config(tmp_path, endpoint)

    assert any("filtered_pages requires window.param" in error.message for error in report.errors)


def test_scd2_merge_with_unknown_partition_column_fails(tmp_path: Path):
    config_path, contracts_root = validate_tmp_metadata(tmp_path)
    tables_root = tmp_path / "configs" / "tables"
    write_yaml(contracts_root / "sharadar" / "raw_sharadar_stocks.schema.yaml", contract())
    bad_table_config = table_config()
    bad_table_config["write"] = {"mode": "scd2-merge"}
    bad_table_config["partition_strategy"]["spec"] = [{"transform": "month", "column": "unknown_column"}]
    write_yaml(tables_root / "raw" / "raw_sharadar_stocks.yaml", bad_table_config)

    report = validate_metadata_cli.validate_metadata(config_path, contracts_root, tables_root)

    assert not report.passed
    assert any("partition spec references missing contract column: unknown_column" in error.message for error in report.errors)


def test_overwrite_partitions_with_empty_spec_fails(tmp_path: Path):
    config_path, contracts_root = validate_tmp_metadata(tmp_path)
    tables_root = tmp_path / "configs" / "tables"
    write_yaml(contracts_root / "sharadar" / "raw_sharadar_stocks.schema.yaml", contract())
    bad_table_config = table_config()
    bad_table_config["write"] = {"mode": "overwrite-partitions"}
    bad_table_config["partition_strategy"]["spec"] = []
    write_yaml(tables_root / "raw" / "raw_sharadar_stocks.yaml", bad_table_config)

    report = validate_metadata_cli.validate_metadata(config_path, contracts_root, tables_root)

    assert not report.passed
    assert any("partition_strategy.spec must be a non-empty list" in error.message for error in report.errors)


def test_scd2_merge_with_origin_date_partition_and_empty_spec_pass(tmp_path: Path):
    config_path, contracts_root = validate_tmp_metadata(tmp_path)
    tables_root = tmp_path / "configs" / "tables"
    write_yaml(contracts_root / "sharadar" / "raw_sharadar_stocks.schema.yaml", contract())
    scd2_table_config = table_config()
    scd2_table_config["write"] = {"mode": "scd2-merge"}
    scd2_table_config["partition_strategy"]["spec"] = [{"transform": "month", "column": "origin_date"}]
    write_yaml(tables_root / "raw" / "raw_sharadar_stocks.yaml", scd2_table_config)

    report = validate_metadata_cli.validate_metadata(config_path, contracts_root, tables_root)
    assert report.passed, [f"{error.path}: {error.message}" for error in report.errors]

    scd2_table_config["partition_strategy"]["spec"] = []
    write_yaml(tables_root / "raw" / "raw_sharadar_stocks.yaml", scd2_table_config)

    report = validate_metadata_cli.validate_metadata(config_path, contracts_root, tables_root)
    assert report.passed, [f"{error.path}: {error.message}" for error in report.errors]


def test_scd2_merge_with_contract_column_partition_fails(tmp_path: Path):
    config_path, contracts_root = validate_tmp_metadata(tmp_path)
    tables_root = tmp_path / "configs" / "tables"
    contract_data = contract()
    contract_data["columns"].append({"name": "date", "type": "date"})
    write_yaml(contracts_root / "sharadar" / "raw_sharadar_stocks.schema.yaml", contract_data)
    bad_table_config = table_config()
    bad_table_config["write"] = {"mode": "scd2-merge"}
    bad_table_config["partition_strategy"]["spec"] = [{"transform": "month", "column": "date"}]
    write_yaml(tables_root / "raw" / "raw_sharadar_stocks.yaml", bad_table_config)

    report = validate_metadata_cli.validate_metadata(config_path, contracts_root, tables_root)

    assert not report.passed
    assert any("partition spec references missing contract column: date" in error.message for error in report.errors)


