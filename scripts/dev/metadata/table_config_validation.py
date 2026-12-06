from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol


REQUIRED_TABLE_FIELDS = {
    "table",
    "layer",
    "format",
    "contract",
    "write",
    "partition_strategy",
}

SUPPORTED_PARTITION_TRANSFORMS = {
    "identity",
    "years",
    "month",
    "months",
    "days",
    "hours",
    "bucket",
}

SUPPORTED_WRITE_MODES = {
    "overwrite-partitions",
    "append",
    "replace-table",
    "scd2-merge",
}


class ErrorReport(Protocol):
    table_config_count: int

    def add_error(self, path: Path, message: str) -> None: ...


def discover_table_config_paths(tables_root: Path) -> list[Path]:
    return sorted(tables_root.glob("**/*.yaml"))


def validate_partition_spec(
    table_config: dict[str, Any],
    table_path: Path,
    column_names: set[str],
    report: ErrorReport,
) -> None:
    strategy = table_config.get("partition_strategy")
    if not isinstance(strategy, dict):
        report.add_error(table_path, "partition_strategy must be a mapping")
        return

    if strategy.get("mode") not in {"manual", "auto"}:
        report.add_error(table_path, "partition_strategy.mode must be manual or auto")

    write = table_config.get("write")
    write_mode = write.get("mode") if isinstance(write, dict) else None
    is_scd2_merge = write_mode == "scd2-merge"

    spec = strategy.get("spec")
    if is_scd2_merge:
        if not isinstance(spec, list):
            report.add_error(table_path, "partition_strategy.spec must be a list")
            return
        if not spec:
            return
    else:
        if not isinstance(spec, list) or not spec:
            report.add_error(table_path, "partition_strategy.spec must be a non-empty list")
            return

    allowed_columns = {"origin_date"} if is_scd2_merge else column_names

    seen: set[tuple[str, str]] = set()
    for index, partition in enumerate(spec):
        if not isinstance(partition, dict):
            report.add_error(table_path, f"partition_strategy.spec[{index}] must be a mapping")
            continue

        transform = partition.get("transform")
        column = partition.get("column")
        if transform not in SUPPORTED_PARTITION_TRANSFORMS:
            report.add_error(table_path, f"unsupported partition transform: {transform}")
        if not column:
            report.add_error(table_path, f"partition_strategy.spec[{index}] missing required key: column")
        elif column not in allowed_columns:
            report.add_error(table_path, f"partition spec references missing contract column: {column}")

        field_key = (str(transform), str(column))
        if field_key in seen:
            report.add_error(table_path, f"duplicate partition field: {transform}({column})")
        seen.add(field_key)

        if transform == "bucket" and not isinstance(partition.get("buckets"), int):
            report.add_error(table_path, f"bucket partition for {column} requires integer buckets")
        if transform == "truncate" and not isinstance(partition.get("width"), int):
            report.add_error(table_path, f"truncate partition for {column} requires integer width")


def validate_table_config(
    table_config: Any,
    table_path: Path,
    target_tables: dict[str, Path],
    contract_columns: dict[str, set[str]],
    configured_tables: dict[str, Path],
    report: ErrorReport,
) -> None:
    if not isinstance(table_config, dict):
        report.add_error(table_path, "table config root must be a mapping")
        return

    missing = sorted(REQUIRED_TABLE_FIELDS - set(table_config))
    if missing:
        report.add_error(table_path, f"missing required key(s): {missing}")

    table_name = table_config.get("table")
    if not table_name:
        return

    if table_name in configured_tables:
        report.add_error(
            table_path,
            f"duplicate table config for {table_name}; first defined in {configured_tables[table_name]}",
        )
    else:
        configured_tables[table_name] = table_path

    contract_path = target_tables.get(table_name)
    if contract_path is None:
        report.add_error(table_path, f"table does not match any raw contract target_table: {table_name}")
        column_names: set[str] = set()
    else:
        column_names = contract_columns.get(table_name, set())
        contract_ref = table_config.get("contract")
        if not isinstance(contract_ref, str) or not Path(contract_path).as_posix().endswith(contract_ref):
            report.add_error(table_path, f"contract reference does not match target_table contract: {contract_ref}")

    write = table_config.get("write")
    if not isinstance(write, dict):
        report.add_error(table_path, "write must be a mapping")
    elif write.get("mode") not in SUPPORTED_WRITE_MODES:
        report.add_error(table_path, f"unsupported write.mode: {write.get('mode')}")

    data_profile = table_config.get("data_profile", {})
    if not isinstance(data_profile, dict):
        report.add_error(table_path, "data_profile must be a mapping when present")
    else:
        primary_time_column = data_profile.get("primary_time_column")
        if primary_time_column and primary_time_column not in column_names:
            report.add_error(table_path, f"primary_time_column references missing contract column: {primary_time_column}")

        entity_keys = data_profile.get("entity_keys", [])
        if not isinstance(entity_keys, list):
            report.add_error(table_path, "data_profile.entity_keys must be a list")
        else:
            for entity_key in entity_keys:
                if entity_key not in column_names:
                    report.add_error(table_path, f"entity_keys references missing contract column: {entity_key}")

    validate_partition_spec(
        table_config=table_config,
        table_path=table_path,
        column_names=column_names,
        report=report,
    )
