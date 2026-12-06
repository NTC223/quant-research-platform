from typing import Any

from pipelines.landing.config import (
    get_endpoint_config,
    get_landing_defaults,
    get_request_defaults,
    get_source_config,
)
from pipelines.landing.envelope import (
    build_partition_key,
    mask_secret_query_params,
)
from pipelines.landing.http_client import ApiResponse, prepare_request
from pipelines.landing.ingest import (
    _build_and_write_envelope,
    fetch_with_retry,
    get_rate_limiter,
)


def plan_windows(
    vintage_dates: list[str],
    max_per_request: int,
    open_start: str,
    open_end: str,
) -> list[tuple[str, str]]:
    n = len(vintage_dates)
    if n <= max_per_request:
        return [(open_start, open_end)]

    windows: list[tuple[str, str]] = []
    chunks = [vintage_dates[i : i + max_per_request] for i in range(0, n, max_per_request)]
    num_chunks = len(chunks)

    for i, chunk in enumerate(chunks):
        start = open_start if i == 0 else chunk[0]
        end = open_end if i == num_chunks - 1 else chunk[-1]
        windows.append((start, end))

    return windows


def merge_payloads(
    payloads: list[dict[str, Any]],
    windows: list[tuple[str, str]],
    vintage_count: int,
) -> dict[str, Any]:
    if not payloads:
        return {
            "observations": [],
            "count": 0,
            "vintage_windows": [list(w) for w in windows],
            "vintage_count": vintage_count,
        }

    merged = dict(payloads[0])
    all_observations: list[Any] = []
    total_count = 0

    for p in payloads:
        obs = p.get("observations") or []
        all_observations.extend(obs)
        total_count += p.get("count", len(obs))

    merged["observations"] = all_observations
    merged["count"] = total_count
    merged["vintage_windows"] = [list(w) for w in windows]
    merged["vintage_count"] = vintage_count

    return merged


def ingest_series_with_vintage_windows(
    config: dict[str, Any],
    source_name: str,
    endpoint_name: str,
    values: dict[str, Any],
    run_date: str,
    write_target: str,
    landing_root: str,
    quarantine_non_2xx: bool = False,
    slot_id: str | None = None,
) -> tuple[str, ApiResponse]:
    source_config = get_source_config(config=config, source_name=source_name)
    endpoint_config = get_endpoint_config(config=config, source_name=source_name, endpoint_name=endpoint_name)
    request_defaults = get_request_defaults(config=config)
    landing_defaults = get_landing_defaults(config=config)
    timeout_seconds = int(request_defaults.get("timeout_seconds", request_defaults.get("timeout", 30)))
    rate_limiter = get_rate_limiter(source_name, source_config)

    series_id = values["series_id"]
    vintage_windows_cfg = endpoint_config.get("vintage_windows", {})
    no_vintage_series = vintage_windows_cfg.get("no_vintage_series", [])
    partition_key = build_partition_key(endpoint_config=endpoint_config, values=values)
    secret_param_names = {source_config.get("auth", {}).get("param_name", "")}
    object_template = endpoint_config.get("landing", {}).get("object_template")

    if series_id in no_vintage_series:
        clean_params = dict(endpoint_config.get("params", {}))
        realtime_start = clean_params.get("realtime_start")
        if realtime_start and realtime_start != "1776-07-04":
            clean_params["observation_start"] = realtime_start
        clean_params.pop("realtime_start", None)
        clean_params.pop("realtime_end", None)

        modified_endpoint_config = {
            **endpoint_config,
            "params": clean_params,
        }

        prepared = prepare_request(
            source_config=source_config,
            endpoint_config=modified_endpoint_config,
            values=values,
        )

        response = fetch_with_retry(
            url=prepared.url,
            timeout_seconds=timeout_seconds,
            request_defaults=request_defaults,
            before_attempt=rate_limiter.wait,
        )

        safe_url = mask_secret_query_params(url=prepared.url, secret_param_names=secret_param_names)

        is_ok = 200 <= response.status < 300
        if not is_ok:
            written_path = _build_and_write_envelope(
                source_name=source_name,
                endpoint_name=endpoint_name,
                landing_defaults=landing_defaults,
                run_date=run_date,
                partition_key=partition_key,
                request_url=safe_url,
                request_params=prepared.safe_params,
                response=response,
                payload=response.payload,
                write_target=write_target,
                landing_root=landing_root,
                quarantine_non_2xx=quarantine_non_2xx,
                slot_id=slot_id,
                object_template=object_template,
            )
            return written_path, response

        payload_dict = response.payload if isinstance(response.payload, dict) else {}
        merged_payload = merge_payloads(
            payloads=[payload_dict],
            windows=[],
            vintage_count=0,
        )

        safe_params_with_windows = {
            **prepared.safe_params,
            "vintage_windows": [],
        }

        merged_response = ApiResponse(
            status=200,
            payload=merged_payload,
            size_bytes=response.size_bytes,
        )

        written_path = _build_and_write_envelope(
            source_name=source_name,
            endpoint_name=endpoint_name,
            landing_defaults=landing_defaults,
            run_date=run_date,
            partition_key=partition_key,
            request_url=safe_url,
            request_params=safe_params_with_windows,
            response=merged_response,
            payload=merged_payload,
            write_target=write_target,
            landing_root=landing_root,
            quarantine_non_2xx=quarantine_non_2xx,
            slot_id=slot_id,
            object_template=object_template,
        )
        return written_path, merged_response

    vintage_dates_path = vintage_windows_cfg.get("vintage_dates_path", "/series/vintagedates")
    vintage_endpoint_cfg = {
        **endpoint_config,
        "path": vintage_dates_path,
        "params": {
            "series_id": "{series_id}",
            "file_type": "json",
        },
    }

    vintage_prepared = prepare_request(
        source_config=source_config,
        endpoint_config=vintage_endpoint_cfg,
        values=values,
    )

    vintage_response = fetch_with_retry(
        url=vintage_prepared.url,
        timeout_seconds=timeout_seconds,
        request_defaults=request_defaults,
        before_attempt=rate_limiter.wait,
    )

    is_vintage_ok = 200 <= vintage_response.status < 300
    if not is_vintage_ok:
        vintage_safe_url = mask_secret_query_params(url=vintage_prepared.url, secret_param_names=secret_param_names)
        written_path = _build_and_write_envelope(
            source_name=source_name,
            endpoint_name=endpoint_name,
            landing_defaults=landing_defaults,
            run_date=run_date,
            partition_key=partition_key,
            request_url=vintage_safe_url,
            request_params=vintage_prepared.safe_params,
            response=vintage_response,
            payload=vintage_response.payload,
            write_target=write_target,
            landing_root=landing_root,
            quarantine_non_2xx=quarantine_non_2xx,
            slot_id=slot_id,
            object_template=object_template,
        )
        return written_path, vintage_response

    vintage_payload = vintage_response.payload if isinstance(vintage_response.payload, dict) else {}
    vintage_dates = vintage_payload.get("vintage_dates", [])
    count = vintage_payload.get("count", len(vintage_dates))
    if count > len(vintage_dates):
        raise ValueError(
            f"FRED vintagedates reported count ({count}) greater than returned items ({len(vintage_dates)})"
        )

    endpoint_params = endpoint_config.get("params", {})
    open_start = endpoint_params.get("realtime_start", "1776-07-04")
    open_end = endpoint_params.get("realtime_end", "9999-12-31")
    max_per_request = int(vintage_windows_cfg.get("max_vintages_per_request", 1500))

    if open_start != "1776-07-04":
        vintage_dates = [d for d in vintage_dates if d >= open_start]

    windows = plan_windows(
        vintage_dates=vintage_dates,
        max_per_request=max_per_request,
        open_start=open_start,
        open_end=open_end,
    )

    payloads: list[dict[str, Any]] = []
    total_size_bytes = 0
    first_prepared_safe_url: str | None = None
    first_prepared_safe_params: dict[str, Any] | None = None

    for start, end in windows:
        window_params = dict(endpoint_params)
        window_params["realtime_start"] = start
        window_params["realtime_end"] = end

        window_endpoint_cfg = {
            **endpoint_config,
            "params": window_params,
        }

        window_prepared = prepare_request(
            source_config=source_config,
            endpoint_config=window_endpoint_cfg,
            values=values,
        )

        window_safe_url = mask_secret_query_params(url=window_prepared.url, secret_param_names=secret_param_names)

        if first_prepared_safe_url is None:
            first_prepared_safe_url = window_safe_url
            first_prepared_safe_params = window_prepared.safe_params

        obs_response = fetch_with_retry(
            url=window_prepared.url,
            timeout_seconds=timeout_seconds,
            request_defaults=request_defaults,
            before_attempt=rate_limiter.wait,
        )

        is_obs_ok = 200 <= obs_response.status < 300
        if not is_obs_ok:
            written_path = _build_and_write_envelope(
                source_name=source_name,
                endpoint_name=endpoint_name,
                landing_defaults=landing_defaults,
                run_date=run_date,
                partition_key=partition_key,
                request_url=window_safe_url,
                request_params=window_prepared.safe_params,
                response=obs_response,
                payload=obs_response.payload,
                write_target=write_target,
                landing_root=landing_root,
                quarantine_non_2xx=quarantine_non_2xx,
                slot_id=slot_id,
                object_template=object_template,
            )
            return written_path, obs_response

        obs_payload = obs_response.payload if isinstance(obs_response.payload, dict) else {}
        payloads.append(obs_payload)
        total_size_bytes += obs_response.size_bytes

    merged_payload = merge_payloads(
        payloads=payloads,
        windows=windows,
        vintage_count=len(vintage_dates),
    )

    windows_list = [list(w) for w in windows]
    merged_safe_params = {
        **(first_prepared_safe_params or {}),
        "vintage_windows": windows_list,
    }

    merged_response = ApiResponse(
        status=200,
        payload=merged_payload,
        size_bytes=total_size_bytes,
    )

    written_path = _build_and_write_envelope(
        source_name=source_name,
        endpoint_name=endpoint_name,
        landing_defaults=landing_defaults,
        run_date=run_date,
        partition_key=partition_key,
        request_url=first_prepared_safe_url or "",
        request_params=merged_safe_params,
        response=merged_response,
        payload=merged_payload,
        write_target=write_target,
        landing_root=landing_root,
        quarantine_non_2xx=quarantine_non_2xx,
        slot_id=slot_id,
        object_template=object_template,
    )

    return written_path, merged_response
