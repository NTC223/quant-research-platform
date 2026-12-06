from pathlib import Path

import yaml

from pipelines.raw.table_config import (
    DEFAULT_PARTITION_SPEC,
    discover_table_configs,
    ensure_table_config_matches,
    get_partition_spec,
    get_table_properties,
    get_write_mode,
    load_table_config,
)


def write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def table_config() -> dict:
    return {
        "table": "lakehouse.raw.raw_sharadar_stocks",
        "write": {"mode": "append"},
        "partition_strategy": {
            "spec": [
                {
                    "transform": "months",
                    "column": "price_date",
                }
            ]
        },
        "table_properties": {
            "write.target-file-size-bytes": "134217728",
        },
    }


def test_load_and_discover_table_config(tmp_path: Path):
    path = tmp_path / "raw" / "ohlcv.yaml"
    write_yaml(path, table_config())

    loaded = load_table_config(path)
    discovered = discover_table_configs(tmp_path)

    assert loaded["table"] == "lakehouse.raw.raw_sharadar_stocks"
    assert discovered == {"lakehouse.raw.raw_sharadar_stocks": str(path)}


def test_defaults_preserve_existing_writer_behavior():
    assert get_partition_spec(None) == DEFAULT_PARTITION_SPEC
    assert get_table_properties(None) == {"format-version": "2"}
    assert get_write_mode(None) == "overwrite-partitions"


def test_table_config_values_and_cli_write_mode_override():
    config = table_config()

    assert get_partition_spec(config) == [{"transform": "months", "column": "price_date"}]
    assert get_write_mode(config) == "append"
    assert get_write_mode(config, override="replace-table") == "replace-table"
    assert get_table_properties(config) == {
        "format-version": "2",
        "write.target-file-size-bytes": "134217728",
    }


def test_table_config_must_match_contract_target_table():
    config = table_config()

    try:
        ensure_table_config_matches(config, "lakehouse.raw.other")
    except ValueError as exc:
        assert "raw contract targets lakehouse.raw.other" in str(exc)
    else:
        raise AssertionError("Expected mismatched table config to fail")



def test_discovery_rejects_duplicate_table_configs(tmp_path: Path):
    write_yaml(tmp_path / "one.yaml", table_config())
    write_yaml(tmp_path / "two.yaml", table_config())

    try:
        discover_table_configs(tmp_path)
    except ValueError as exc:
        assert "Duplicate table config" in str(exc)
    else:
        raise AssertionError("Expected duplicate table configs to fail")
