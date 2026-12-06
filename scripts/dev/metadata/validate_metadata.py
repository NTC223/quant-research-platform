#!/usr/bin/env python
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from table_config_validation import discover_table_config_paths, validate_table_config


REQUIRED_CONTRACT_FIELDS = {
    "source",
    "source_endpoint",
    "target_table",
    "columns",
    "primary_key",
}

REQUIRED_ENDPOINT_FIELDS = {
    "path",
    "landing",
}

REQUIRED_SCOPE_FIELDS = {
    "scope",
    "params",
}

KNOWN_MODES = {"backfill", "incremental"}


@dataclass(frozen=True)
class ValidationError:
    path: Path
    message: str


@dataclass
class ValidationReport:
    source_count: int = 0
    endpoint_count: int = 0
    contract_count: int = 0
    table_config_count: int = 0
    errors: list[ValidationError] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.errors

    def add_error(self, path: Path, message: str) -> None:
        self.errors.append(ValidationError(path=path, message=message))


def load_yaml(path: Path, report: ValidationReport) -> Any:
    try:
        with path.open("r", encoding="utf-8") as file:
            return yaml.safe_load(file)
    except Exception as exc:
        report.add_error(path, f"cannot load YAML: {exc}")
        return None


def validate_data_sources(config: Any, config_path: Path, report: ValidationReport) -> dict[str, Any]:
    if not isinstance(config, dict):
        report.add_error(config_path, "config root must be a mapping")
        return {}

    sources = config.get("sources")
    if not isinstance(sources, dict) or not sources:
        report.add_error(config_path, "missing or empty required key: sources")
        return {}

    report.source_count = len(sources)

    for source_name, source_config in sources.items():
        source_path = f"sources.{source_name}"
        if not isinstance(source_config, dict):
            report.add_error(config_path, f"{source_path} must be a mapping")
            continue

        endpoints = source_config.get("endpoints")
        if not isinstance(endpoints, dict) or not endpoints:
            report.add_error(config_path, f"{source_path} missing or empty endpoints")
            continue

        report.endpoint_count += len(endpoints)
        for endpoint_name, endpoint_config in endpoints.items():
            endpoint_path = f"{source_path}.endpoints.{endpoint_name}"
            if not isinstance(endpoint_config, dict):
                report.add_error(config_path, f"{endpoint_path} must be a mapping")
                continue

            modes = endpoint_config.get("modes")
            required = REQUIRED_ENDPOINT_FIELDS if modes is not None else REQUIRED_ENDPOINT_FIELDS | REQUIRED_SCOPE_FIELDS
            missing = sorted(required - set(endpoint_config))
            if missing:
                report.add_error(config_path, f"{endpoint_path} missing required key(s): {missing}")

            landing = endpoint_config.get("landing")
            if landing is not None and not isinstance(landing, dict):
                report.add_error(config_path, f"{endpoint_path}.landing must be a mapping")
                landing = None

            if modes is None:
                if landing is not None and "partition_key" not in landing:
                    report.add_error(config_path, f"{endpoint_path}.landing missing required key: partition_key")
                continue

            clashing = sorted(REQUIRED_SCOPE_FIELDS & set(endpoint_config))
            if clashing:
                report.add_error(
                    config_path,
                    f"{endpoint_path} declares {clashing} at both the endpoint level and inside modes",
                )
            if not isinstance(modes, dict) or not modes:
                report.add_error(config_path, f"{endpoint_path}.modes must be a non-empty mapping")
                continue
            for mode_name, mode_config in modes.items():
                mode_path = f"{endpoint_path}.modes.{mode_name}"
                if mode_name not in KNOWN_MODES:
                    report.add_error(config_path, f"{endpoint_path}.modes has unknown mode: {mode_name}")
                if not isinstance(mode_config, dict):
                    report.add_error(config_path, f"{mode_path} must be a mapping")
                    continue
                mode_missing = sorted(REQUIRED_SCOPE_FIELDS - set(mode_config))
                if mode_missing:
                    report.add_error(config_path, f"{mode_path} missing required key(s): {mode_missing}")
                if mode_config.get("scope") == "filtered_pages":
                    window_spec = mode_config.get("window")
                    page_spec = mode_config.get("page")
                    settle_days = window_spec.get("settle_window_days") if isinstance(window_spec, dict) else None
                    valid_settle_days = (
                        isinstance(settle_days, int)
                        and not isinstance(settle_days, bool)
                        and settle_days > 0
                    )
                    if (
                        not isinstance(window_spec, dict)
                        or not window_spec.get("param")
                        or not window_spec.get("origin_column")
                        or not valid_settle_days
                        or not isinstance(page_spec, dict)
                        or not page_spec.get("sort_column")
                    ):
                        report.add_error(
                            config_path,
                            f"{mode_path}: filtered_pages requires window.param, window.origin_column, window.settle_window_days and page.sort_column",
                        )
    return sources


def discover_contract_paths(contracts_root: Path) -> list[Path]:
    return sorted(contracts_root.glob("**/*.schema.yaml"))


def validate_columns(
    contract: dict[str, Any],
    contract_path: Path,
    report: ValidationReport,
) -> set[str]:
    columns = contract.get("columns")
    if not isinstance(columns, list) or not columns:
        report.add_error(contract_path, "columns must be a non-empty list")
        columns = []

    metadata_columns = contract.get("metadata_columns", [])
    if metadata_columns is None:
        metadata_columns = []
    if not isinstance(metadata_columns, list):
        report.add_error(contract_path, "metadata_columns must be a list when present")
        metadata_columns = []

    seen: set[str] = set()
    for section_name, section_columns in [
        ("columns", columns),
        ("metadata_columns", metadata_columns),
    ]:
        for index, column in enumerate(section_columns):
            if not isinstance(column, dict):
                report.add_error(contract_path, f"{section_name}[{index}] must be a mapping")
                continue

            column_name = column.get("name")
            if not column_name:
                report.add_error(contract_path, f"{section_name}[{index}] missing required key: name")
            elif column_name in seen:
                report.add_error(contract_path, f"duplicate column name: {column_name}")
            else:
                seen.add(column_name)

            if "type" not in column:
                label = column_name if column_name else f"{section_name}[{index}]"
                report.add_error(contract_path, f"column {label} missing required key: type")

    return seen


def validate_contract(
    contract: Any,
    contract_path: Path,
    sources: dict[str, Any],
    target_tables: dict[str, Path],
    contract_columns: dict[str, set[str]],
    report: ValidationReport,
) -> None:
    if not isinstance(contract, dict):
        report.add_error(contract_path, "contract root must be a mapping")
        return

    missing = sorted(REQUIRED_CONTRACT_FIELDS - set(contract))
    if missing:
        report.add_error(contract_path, f"missing required key(s): {missing}")

    source = contract.get("source")
    source_endpoint = contract.get("source_endpoint")

    if source is not None:
        if source not in sources:
            report.add_error(contract_path, f"source does not exist in data_sources config: {source}")
        elif source_endpoint is not None:
            endpoints = sources.get(source, {}).get("endpoints", {})
            if source_endpoint not in endpoints:
                report.add_error(
                    contract_path,
                    f"source_endpoint does not exist for source {source}: {source_endpoint}",
                )

    target_table = contract.get("target_table")
    if target_table:
        if target_table in target_tables:
            report.add_error(
                contract_path,
                f"duplicate target_table {target_table}; first defined in {target_tables[target_table]}",
            )
        else:
            target_tables[target_table] = contract_path

    column_names = validate_columns(contract=contract, contract_path=contract_path, report=report)
    if target_table and target_table not in contract_columns:
        contract_columns[target_table] = column_names

    primary_key = contract.get("primary_key")
    if not isinstance(primary_key, list) or not primary_key:
        report.add_error(contract_path, "primary_key must be a non-empty list")
        return

    for key_column in primary_key:
        if key_column not in column_names:
            report.add_error(contract_path, f"primary_key references missing column: {key_column}")


def validate_metadata(
    config_path: Path,
    contracts_root: Path,
    tables_root: Path | None = None,
) -> ValidationReport:
    report = ValidationReport()

    config = load_yaml(config_path, report)
    sources = validate_data_sources(config=config, config_path=config_path, report=report)

    contract_paths = discover_contract_paths(contracts_root)
    report.contract_count = len(contract_paths)
    if not contract_paths:
        report.add_error(contracts_root, "no raw contract files found matching **/*.schema.yaml")

    target_tables: dict[str, Path] = {}
    contract_columns: dict[str, set[str]] = {}
    for contract_path in contract_paths:
        contract = load_yaml(contract_path, report)
        if contract is None:
            continue
        validate_contract(
            contract=contract,
            contract_path=contract_path,
            sources=sources,
            target_tables=target_tables,
            contract_columns=contract_columns,
            report=report,
        )

    if tables_root is not None:
        table_paths = discover_table_config_paths(tables_root)
        report.table_config_count = len(table_paths)
        configured_tables: dict[str, Path] = {}
        for table_path in table_paths:
            table_config = load_yaml(table_path, report)
            if table_config is None:
                continue
            validate_table_config(
                table_config=table_config,
                table_path=table_path,
                target_tables=target_tables,
                contract_columns=contract_columns,
                configured_tables=configured_tables,
                report=report,
            )

    return report


def print_report(report: ValidationReport) -> None:
    status = "PASSED" if report.passed else "FAILED"
    print(f"Metadata validation: {status}")
    print(f"Sources: {report.source_count}")
    print(f"Endpoints: {report.endpoint_count}")
    print(f"Contracts: {report.contract_count}")
    print(f"Table configs: {report.table_config_count}")

    if report.passed:
        print("Errors: 0")
        return

    print(f"Errors: {len(report.errors)}")
    for error in report.errors:
        print(f"- {error.path}: {error.message}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate source configs, raw contracts, and table configs.")
    parser.add_argument("--config", default="configs/sources/data_sources.yaml")
    parser.add_argument("--contracts-root", default="contracts/raw")
    parser.add_argument("--tables-root", default="configs/tables")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    report = validate_metadata(
        config_path=Path(args.config),
        contracts_root=Path(args.contracts_root),
        tables_root=Path(args.tables_root),
    )
    print_report(report)
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
