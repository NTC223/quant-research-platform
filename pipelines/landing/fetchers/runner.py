from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from pipelines.landing.config import (
    get_endpoint_config,
    get_landing_defaults,
    get_request_defaults,
    get_source_config,
    get_window,
    resolve_endpoint,
)
from pipelines.landing.fetchers import bulk_file, filtered_pages, symbol_bars
from pipelines.landing.fetchers.base import FetchContext, LandedFile
from pipelines.landing.fetchers.cursor import NoCursorError, load_success_markers, previous_run_date, window_floor
from pipelines.landing.files import SUCCESS_NAME, build_file_key, delete_prefix, mode_prefix, put_json, read_json
from pipelines.landing.ingest import get_rate_limiter
from pipelines.landing.object_store import object_exists

FETCHERS: dict[str, Callable[[FetchContext], list[LandedFile]]] = {
    "bulk_file": bulk_file.fetch,
    "filtered_pages": filtered_pages.fetch,
    "symbol_bars": symbol_bars.fetch,
}


def run_mode_endpoint(
    config: dict[str, Any],
    source_name: str,
    endpoint_name: str,
    mode: str,
    run_date: str,
    write_target: str,
    landing_root: str,
    slot_id: str | None = None,
) -> tuple[dict[str, Any], list[LandedFile]]:
    pulled_at = datetime.now(timezone.utc).isoformat()
    source_config = get_source_config(config, source_name)
    endpoint_config = get_endpoint_config(config, source_name, endpoint_name)
    if not endpoint_config.get("modes"):
        raise ValueError(f"{source_name}.{endpoint_name} has no `modes`; there is no file fetcher for it")
    endpoint = resolve_endpoint(endpoint_config, mode)
    scope = endpoint["scope"]
    if scope not in FETCHERS:
        raise ValueError(f"{source_name}.{endpoint_name}: no file fetcher for scope {scope!r}")
    landing_defaults = get_landing_defaults(config)
    prefix = landing_defaults["prefix"]
    bucket = landing_defaults["bucket"]

    window = get_window(endpoint, mode)
    cursor: str | None = None
    if window is not None:
        markers = load_success_markers(write_target, landing_root, bucket, prefix, source_name, endpoint_name)
        previous = previous_run_date(markers, run_date, slot_id=slot_id, exclude=(run_date, mode, slot_id))
        if previous is None:
            raise NoCursorError(
                f"{source_name}.{endpoint_name}: no successful landing before {run_date}; "
                "run `--mode backfill` first"
            )
        cursor = window_floor(previous, window.settle_window_days)

    delete_prefix(write_target, landing_root, bucket, mode_prefix(prefix, source_name, endpoint_name, run_date, mode, slot_id=slot_id))

    ctx = FetchContext(
        source_name=source_name,
        endpoint_name=endpoint_name,
        source_config=source_config,
        endpoint=endpoint,
        request_defaults=get_request_defaults(config),
        landing_defaults=landing_defaults,
        run_date=run_date,
        mode=mode,
        write_target=write_target,
        landing_root=landing_root,
        cursor=cursor,
        wait=get_rate_limiter(source_name, source_config).wait,
        slot_id=slot_id,
    )
    landed = FETCHERS[scope](ctx)

    marker = {
        "source": source_name,
        "endpoint": endpoint_name,
        "run_date": run_date,
        "mode": mode,
        "slot_id": slot_id or "manual",
        "scope_keys": [],
        "pulled_at": pulled_at,
        "file_count": len(landed),
        "row_count": sum(item.row_count for item in landed),
        "window_floor": cursor,
        "finished_at": datetime.now(timezone.utc).isoformat(),
    }
    rejected_key = build_file_key(prefix, source_name, endpoint_name, run_date, mode, "rejected_symbols.json", slot_id=slot_id)
    if object_exists(write_target, landing_root, bucket, rejected_key):
        rejected_info = read_json(write_target, landing_root, bucket, rejected_key)
        marker["rejected_symbols"] = rejected_info.get("rejected_symbols", [])
        marker["rejected_count"] = rejected_info.get("count", len(marker["rejected_symbols"]))
        if "call_count" in rejected_info:
            marker["call_count"] = rejected_info["call_count"]
    put_json(
        write_target, landing_root, bucket,
        build_file_key(prefix, source_name, endpoint_name, run_date, mode, SUCCESS_NAME, slot_id=slot_id), marker,
    )
    return marker, landed
