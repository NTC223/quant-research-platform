from pathlib import Path
from typing import Any

import yaml

def load_yaml(path: str | Path) -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as f:
        return yaml.safe_load(f)

def get_source_config(config: dict[str, Any], source_name: str) -> dict[str, Any]:
    return config["sources"][source_name]

def get_endpoint_config(
    config: dict[str, Any],
    source_name: str,
    endpoint_name: str,
) -> dict[str, Any]:
    return config["sources"][source_name]["endpoints"][endpoint_name]

def get_landing_defaults(config: dict[str, Any]) -> dict[str, Any]:
    return config["defaults"]["landing"]

def get_request_defaults(config: dict[str, Any]) -> dict[str, Any]:
    return config["defaults"]["request"]

def get_rate_limit_delay(source_config: dict[str, Any]) -> float:
    rate_limit = source_config.get("rate_limit", None)
    if rate_limit is None:
        return 0.0
    return rate_limit.get("request_delay_seconds", 0.0)