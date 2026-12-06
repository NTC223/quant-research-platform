#!/usr/bin/env python
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipelines.landing.config import (
    get_request_defaults,
    get_source_config,
    load_yaml,
)
from pipelines.landing.envelope import mask_secret_query_params
from pipelines.landing.http_client import fetch_json, prepare_request
from pipelines.landing.ingest import build_runtime_values, get_rate_limiter
from pipelines.landing.templating import render_mapping


@dataclass(frozen=True)
class ComparisonResult:
    missing_from_response: set[str]
    unmapped_in_response: set[str]


def compare_contract_to_payload(
    contract_sources: set[str],
    payload_keys: set[str],
) -> ComparisonResult:
    mapped_sources = {source for source in contract_sources if not source.startswith("@")}
    return ComparisonResult(
        missing_from_response=mapped_sources - payload_keys,
        unmapped_in_response=payload_keys - mapped_sources,
    )


def load_contract_index(contracts_root: Path) -> dict[tuple[str, str], dict[str, Any]]:
    index: dict[tuple[str, str], dict[str, Any]] = {}
    for path in sorted(contracts_root.glob("*/*.schema.yaml")):
        contract = yaml.safe_load(path.read_text(encoding="utf-8"))
        index[(contract.get("source"), contract.get("source_endpoint"))] = contract
    return index


def enabled_endpoint_targets(
    config: dict[str, Any],
    source_filter: list[str],
    endpoint_filter: list[str],
) -> list[tuple[str, str, dict[str, Any]]]:
    targets = [
        (source_name, endpoint_name, endpoint_config)
        for source_name, source in config.get("sources", {}).items()
        for endpoint_name, endpoint_config in (source.get("endpoints") or {}).items()
        if endpoint_config.get("enabled")
    ]
    if source_filter:
        targets = [t for t in targets if t[0] in source_filter]
    if endpoint_filter:
        targets = [t for t in targets if t[1] in endpoint_filter]
    return targets


def contract_source_fields(contract: dict[str, Any]) -> set[str]:
    return {column["source"] for column in contract.get("columns", []) if "source" in column}


def resolve_payload_root(payload: Any, root: str) -> Any:
    current: Any = {"payload": payload}
    for part in root.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def sample_record_keys(payload: Any, contract: dict[str, Any]) -> set[str] | None:
    payload_config = contract.get("payload", {"root": "payload", "explode": True})
    resolved = resolve_payload_root(payload, payload_config.get("root", "payload"))

    if isinstance(resolved, list):
        if not resolved or not isinstance(resolved[0], dict):
            return None
        return set(resolved[0].keys())

    if isinstance(resolved, dict):
        return set(resolved.keys())

    return None


def build_sample_values(
    config: dict[str, Any],
    endpoint_config: dict[str, Any],
    symbol: str,
    series_id: str | None,
    today: date,
) -> dict[str, Any]:
    scope = endpoint_config["scope"]

    if scope == "per_group":
        set_name = endpoint_config.get("runtime_set")
        groups = config.get("runtime_sets", {}).get(set_name) or []
        if not groups:
            raise ValueError(f"per_group endpoint has no runtime_set values configured (looked for {set_name!r})")
        base_values = build_runtime_values(endpoint_config, group=groups[0])[0]
    elif scope == "macro_series":
        chosen_series_id = series_id or next(iter(config.get("runtime_sets", {}).get("fred_macro_series", [])), None)
        if not chosen_series_id:
            raise ValueError("macro_series endpoint has no --series-id and no fred_macro_series runtime set")
        base_values = build_runtime_values(endpoint_config, series_id=chosen_series_id)[0]
    elif scope == "per_symbol":
        base_values = build_runtime_values(endpoint_config, symbol=symbol)[0]
    else:
        base_values = build_runtime_values(endpoint_config)[0]

    return base_values


def preview_request_url(
    source_config: dict[str, Any],
    endpoint_config: dict[str, Any],
    values: dict[str, Any],
) -> str:
    base_url = source_config["base_url"].rstrip("/")
    path = endpoint_config["path"]
    params = render_mapping(endpoint_config.get("params", {}), values)

    auth_config = source_config.get("auth", {})
    if auth_config.get("type") == "query_param":
        params = {**params, auth_config["param_name"]: "***"}

    return f"{base_url}{path}?{urlencode(params)}"


def run_dry_run(
    config: dict[str, Any],
    targets: list[tuple[str, str, dict[str, Any]]],
    symbol: str,
    series_id: str | None,
    today: date,
) -> int:
    for source_name, endpoint_name, endpoint_config in targets:
        source_config = get_source_config(config, source_name)
        try:
            values = build_sample_values(config, endpoint_config, symbol, series_id, today)
            url = preview_request_url(source_config, endpoint_config, values)
            print(f"[dry-run] {source_name}.{endpoint_name} -> GET {url}")
        except ValueError as exc:
            print(f"[dry-run] {source_name}.{endpoint_name} -> SKIPPED ({exc})")

    print(f"[dry-run] {len(targets)} enabled endpoint(s) would be called; no network request made")
    return 0


def run_live(
    config: dict[str, Any],
    contracts_root: Path,
    targets: list[tuple[str, str, dict[str, Any]]],
    symbol: str,
    series_id: str | None,
    today: date,
) -> int:
    contracts = load_contract_index(contracts_root)
    request_defaults = get_request_defaults(config)
    timeout_seconds = int(request_defaults.get("timeout_seconds", request_defaults.get("timeout", 30)))

    any_missing = False
    any_error = False

    for source_name, endpoint_name, endpoint_config in targets:
        key = (source_name, endpoint_name)
        contract = contracts.get(key)
        if contract is None:
            print(f"==> {source_name}.{endpoint_name}: FAIL -- no matching raw contract found")
            any_error = True
            continue

        source_config = get_source_config(config, source_name)
        try:
            values = build_sample_values(config, endpoint_config, symbol, series_id, today)
        except ValueError as exc:
            print(f"==> {source_name}.{endpoint_name}: FAIL -- {exc}")
            any_error = True
            continue

        prepared_request = prepare_request(source_config, endpoint_config, values)
        get_rate_limiter(source_name, source_config).wait()
        response = fetch_json(url=prepared_request.url, timeout_seconds=timeout_seconds)

        safe_url = mask_secret_query_params(
            url=prepared_request.url,
            secret_param_names={source_config.get("auth", {}).get("param_name", "")},
        )
        print(f"==> {source_name}.{endpoint_name}")
        print(f"    GET {safe_url}")
        print(f"    status: {response.status}")

        if not (200 <= response.status < 300):
            print(f"    FAIL -- non-2xx response ({response.error or response.status})")
            any_error = True
            continue

        payload_keys = sample_record_keys(response.payload, contract)
        if payload_keys is None:
            print("    FAIL -- response has no sample record to compare (empty or unexpected shape)")
            any_error = True
            continue

        result = compare_contract_to_payload(
            contract_sources=contract_source_fields(contract),
            payload_keys=payload_keys,
        )
        if result.missing_from_response:
            any_missing = True
            print(f"    MISSING from response (contract expects, API didn't send): {sorted(result.missing_from_response)}")
        if result.unmapped_in_response:
            print(f"    unmapped in contract (API sent, contract ignores -- warning only): {sorted(result.unmapped_in_response)}")
        if not result.missing_from_response and not result.unmapped_in_response:
            print("    clean -- contract fields match response exactly")

    print(f"\nchecked {len(targets)} endpoint(s)")
    if any_missing or any_error:
        print("RESULT: FAIL")
        return 1
    print("RESULT: clean")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Smoke-test raw contracts against live API responses."
    )
    parser.add_argument("--config", default="configs/sources/data_sources.yaml")
    parser.add_argument("--contracts-root", default="contracts/raw")
    parser.add_argument("--symbol", default="AAPL", help="Sample symbol for per_symbol endpoints.")
    parser.add_argument("--series-id", default=None, help="Sample series id for macro_series endpoints.")
    parser.add_argument("--source", action="append", default=[], help="Restrict to this source (repeatable).")
    parser.add_argument("--endpoint", action="append", default=[], help="Restrict to this endpoint (repeatable).")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the URL that would be called for each enabled endpoint; make no network request.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_yaml(args.config)
    targets = enabled_endpoint_targets(config, args.source, args.endpoint)
    today = date.today()

    if args.dry_run:
        return run_dry_run(config, targets, args.symbol, args.series_id, today)

    return run_live(config, Path(args.contracts_root), targets, args.symbol, args.series_id, today)


if __name__ == "__main__":
    sys.exit(main())
