from dataclasses import dataclass
from pathlib import Path
from typing import Any
import yaml


@dataclass(frozen=True)
class Window:
    param: str
    origin_column: str
    settle_window_days: int
    request_floor: str = "window_floor"


def get_window(resolved_endpoint: dict[str, Any], mode: str) -> Window | None:
    if mode == "backfill":
        return None
    block = resolved_endpoint.get("window")
    if not block:
        return None
    return Window(
        param=str(block["param"]),
        origin_column=str(block["origin_column"]),
        settle_window_days=int(block["settle_window_days"]),
        request_floor=str(block.get("request_floor", "window_floor")),
    )


def load_yaml(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as file:
        return yaml.safe_load(file)

def get_source_config(config: dict[str, Any], source_name: str) -> dict[str, Any]:
    return config["sources"][source_name]

def get_endpoint_config(
    config: dict[str, Any],
    source_name: str,
    endpoint_name: str,
) -> dict[str, Any]:
    source = get_source_config(config, source_name=source_name)
    return source["endpoints"][endpoint_name]

def get_landing_defaults(config: dict[str, Any]) -> dict[str, Any]:
    return config["defaults"]["landing"]

def get_request_defaults(config: dict[str, Any]) -> dict[str, Any]:
    return config["defaults"]["request"]

def get_rate_limit_delay(source_config: dict[str, Any]) -> float:
    rate_limit = source_config.get("rate_limit") or {}
    return float(rate_limit.get("request_delay_seconds") or 0.0)


def resolve_endpoint(endpoint_config: dict[str, Any], mode: str) -> dict[str, Any]:
    modes = endpoint_config.get("modes")
    if not modes:
        if mode == "backfill":
            raise ValueError("endpoint has no `modes`; --mode backfill is not supported for it")
        return endpoint_config
    clashing = sorted({"scope", "params"} & set(endpoint_config))
    if clashing:
        raise ValueError(f"endpoint declares {clashing} at both the endpoint level and inside `modes`")
    if mode not in modes:
        raise ValueError(f"endpoint does not declare mode {mode!r} (has: {sorted(modes)})")
    resolved = {key: value for key, value in endpoint_config.items() if key != "modes"}
    resolved.update(modes[mode])
    resolved["mode"] = mode
    return resolved

