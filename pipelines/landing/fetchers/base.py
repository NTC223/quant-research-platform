from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

from pipelines.landing.csv_summary import summarize_csv
from pipelines.landing.envelope import mask_secret_query_params, validate_landing_meta
from pipelines.landing.files import build_file_key, put_file, put_json
from pipelines.landing.http_client import (
    ApiResponse,
    DownloadResult,
    apply_header_auth,
    apply_query_param_auth,
    download_to_file,
    retry_decision,
)


class FetchError(RuntimeError):
    pass


def _no_wait() -> None:
    return None


@dataclass(frozen=True)
class FetchContext:
    source_name: str
    endpoint_name: str
    source_config: dict[str, Any]
    endpoint: dict[str, Any]
    request_defaults: dict[str, Any]
    landing_defaults: dict[str, Any]
    run_date: str
    mode: str
    write_target: str
    landing_root: str
    cursor: str | None = None
    wait: Callable[[], None] = _no_wait
    sleep: Callable[[float], None] = time.sleep
    slot_id: str | None = None


@dataclass(frozen=True)
class LandedFile:
    key: str
    path: str
    row_count: int
    content_bytes: int
    last_row: dict[str, str] = field(default_factory=dict)


def build_request(ctx: FetchContext, params: dict[str, Any]) -> tuple[str, str, dict[str, Any], dict[str, str]]:
    auth = ctx.source_config.get("auth", {})
    authed_params, safe_params = apply_query_param_auth(params=dict(params), auth_config=auth)
    headers = apply_header_auth(auth)
    base = ctx.source_config["base_url"].rstrip("/") + ctx.endpoint["path"]
    url = f"{base}?{urlencode(authed_params)}"
    safe_url = mask_secret_query_params(url=url, secret_param_names={auth.get("param_name", "")})
    return url, safe_url, safe_params, headers


def download_with_retry(ctx: FetchContext, url: str, dest_path: str, headers: dict[str, str]) -> DownloadResult:
    defaults = ctx.request_defaults
    max_retries = int(defaults.get("max_retries", 0))
    backoff_factor = float(defaults.get("retry_backoff_factor", 2))
    rate_limit_backoff = float(defaults.get("rate_limit_backoff_seconds", 60))
    timeout_seconds = int(defaults.get("timeout_seconds", 30))
    attempt = 0
    while True:
        ctx.wait()
        result = download_to_file(url, dest_path, timeout_seconds=timeout_seconds, headers=headers)
        attempt += 1
        decision = retry_decision(
            ApiResponse(status=result.status, payload=None), attempt, backoff_factor, rate_limit_backoff
        )
        if not decision.retry or attempt > max_retries:
            return result
        print(f"retry {attempt}/{max_retries} after HTTP {result.status}: sleeping {decision.wait_seconds:.0f}s")
        ctx.sleep(decision.wait_seconds)


def require_ok(ctx: FetchContext, result: DownloadResult, safe_url: str) -> None:
    if result.status != 200:
        detail = f": {result.error_body}" if result.error_body else ""
        raise FetchError(f"{ctx.source_name}.{ctx.endpoint_name}: HTTP {result.status} from {safe_url}{detail}")


def land_csv(
    ctx: FetchContext,
    local_csv: str,
    part: str,
    safe_url: str,
    safe_params: dict[str, Any],
    response_status: int,
    cursor_used: str | None = None,
    group_column: str | None = None,
    last_row: dict[str, str] | None = None,
) -> LandedFile:
    summary = summarize_csv(local_csv, group_column=group_column)
    if summary.grouped is False:
        raise FetchError(
            f"{ctx.source_name}.{ctx.endpoint_name}: response is not grouped by {group_column!r} -- "
            "the server ignored the sort, so keyset paging would skip rows"
        )
    prefix = ctx.landing_defaults["prefix"]
    bucket = ctx.landing_defaults["bucket"]
    csv_key = build_file_key(prefix, ctx.source_name, ctx.endpoint_name, ctx.run_date, ctx.mode, f"{part}.csv", slot_id=ctx.slot_id)
    meta_key = build_file_key(prefix, ctx.source_name, ctx.endpoint_name, ctx.run_date, ctx.mode, f"{part}.meta.json", slot_id=ctx.slot_id)
    meta = {
        "source": ctx.source_name,
        "endpoint": ctx.endpoint_name,
        "run_date": ctx.run_date,
        "mode": ctx.mode,
        "partition_key": f"{ctx.mode}/{part}",
        "requested_at": datetime.now(timezone.utc).isoformat(),
        "request_url": safe_url,
        "request_params": safe_params,
        "response_status": response_status,
        "content_sha256": summary.content_sha256,
        "content_bytes": summary.content_bytes,
        "row_count": summary.row_count,
        "header": summary.header,
    }
    validate_landing_meta(meta)
    path = put_file(ctx.write_target, ctx.landing_root, bucket, csv_key, local_csv, "text/csv")
    put_json(ctx.write_target, ctx.landing_root, bucket, meta_key, meta)
    return LandedFile(
        key=csv_key,
        path=path,
        row_count=summary.row_count,
        content_bytes=summary.content_bytes,
        last_row=last_row if last_row is not None else summary.last_row,
    )
