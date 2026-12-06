import argparse
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
import time
from typing import Any

from dotenv import load_dotenv

from pipelines.landing.config import (
    get_endpoint_config,
    get_landing_defaults,
    get_rate_limit_delay,
    get_request_defaults,
    get_source_config,
    load_yaml,
)
from pipelines.landing.http_client import ApiResponse, apply_header_auth, fetch_json, prepare_request, retry_decision
from pipelines.landing.envelope import (
    build_landing_envelope,
    build_object_key,
    build_partition_key,
    mask_secret_query_params,
    validate_landing_envelope,
)
from pipelines.landing.object_store import write_local_json, write_minio_json
from pipelines.landing.rate_limiter import RateLimiter

_RATE_LIMITERS: dict[str, RateLimiter] = {}
_sleep = time.sleep


def fetch_with_retry(
    url: str,
    timeout_seconds: int,
    request_defaults: dict[str, Any],
    before_attempt: Callable[[], None] | None = None,
    **fetch_kwargs: Any,
) -> ApiResponse:
    max_retries = int(request_defaults.get("max_retries", 0))
    backoff_factor = float(request_defaults.get("retry_backoff_factor", 2))
    rate_limit_backoff = float(request_defaults.get("rate_limit_backoff_seconds", 60))
    attempt = 0
    while True:
        if before_attempt is not None:
            before_attempt()
        response = fetch_json(url=url, timeout_seconds=timeout_seconds, **fetch_kwargs)
        attempt += 1
        decision = retry_decision(response, attempt, backoff_factor, rate_limit_backoff)
        if not decision.retry or attempt > max_retries:
            return response
        print(
            f"retry {attempt}/{max_retries} after HTTP {response.status}: "
            f"sleeping {decision.wait_seconds:.0f}s"
        )
        _sleep(decision.wait_seconds)


def get_rate_limiter(source_name: str, source_config: dict[str, Any]) -> RateLimiter:
    if source_name not in _RATE_LIMITERS:
        _RATE_LIMITERS[source_name] = RateLimiter(get_rate_limit_delay(source_config))
    return _RATE_LIMITERS[source_name]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest raw API payloads into the landing zone")

    parser.add_argument("--config", default="configs/sources/data_sources.yaml")
    parser.add_argument("--source", required=True)
    parser.add_argument("--endpoint", required=True)

    parser.add_argument("--run-date")
    parser.add_argument("--write-target", choices=["local", "minio", "both"], default="local")
    parser.add_argument("--landing-root", default="/tmp/lakehouse-landing")

    parser.add_argument("--include-disabled", action="store_true")
    parser.add_argument("--series-id", action="append", default=[])

    return parser.parse_args()


def build_runtime_values(
    endpoint_config: dict[str, Any],
    series_id: str | None = None,
    **kwargs: Any,
) -> list[dict[str, Any]]:
    scope = endpoint_config.get("scope")

    if scope == "macro_series":
        if not series_id:
            raise ValueError("Endpoint scope macro_series requires --series-id")
        return [{"series_id": series_id}]

    if scope in {"reference", "market_wide"} or not scope:
        return [{}]

    raise ValueError(f"Unsupported endpoint scope: {scope}")


def write_envelope(
    write_target: str,
    landing_root: str,
    bucket: str,
    object_key: str,
    envelope: dict[str, Any],
) -> str:
    if write_target == "local":
        return write_local_json(
            root=landing_root,
            object_key=object_key,
            data=envelope,
        )

    if write_target == "minio":
        return write_minio_json(
            bucket=bucket,
            object_key=object_key,
            data=envelope,
        )

    if write_target == "both":
        write_local_json(root=landing_root, object_key=object_key, data=envelope)
        return write_minio_json(bucket=bucket, object_key=object_key, data=envelope)

    raise ValueError(f"Unsupported write target: {write_target}")


def _build_and_write_envelope(
    source_name: str,
    endpoint_name: str,
    landing_defaults: dict[str, Any],
    run_date: str,
    partition_key: str,
    request_url: str,
    request_params: dict[str, Any],
    response: ApiResponse,
    payload: Any,
    write_target: str,
    landing_root: str,
    quarantine_non_2xx: bool = False,
    slot_id: str | None = None,
    object_template: str | None = None,
) -> str:
    requested_at = datetime.now(timezone.utc).isoformat()

    envelope = build_landing_envelope(
        source_name=source_name,
        endpoint_name=endpoint_name,
        run_date=run_date,
        partition_key=partition_key,
        requested_at=requested_at,
        request_url=request_url,
        request_params=request_params,
        response_status=response.status,
        payload=payload,
    )
    validate_landing_envelope(envelope)

    is_ok = 200 <= response.status < 300
    object_key_run_date = run_date if is_ok or not quarantine_non_2xx else f"{run_date}__non_2xx"
    object_key = build_object_key(
        landing_defaults=landing_defaults,
        source_name=source_name,
        endpoint_name=endpoint_name,
        run_date=object_key_run_date,
        partition_key=partition_key,
        slot_id=slot_id,
        object_template=object_template,
    )

    return write_envelope(
        write_target=write_target,
        landing_root=landing_root,
        bucket=landing_defaults["bucket"],
        object_key=object_key,
        envelope=envelope,
    )


def ingest_one_with_payload(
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

    prepared_request = prepare_request(
        source_config=source_config,
        endpoint_config=endpoint_config,
        values=values,
    )

    response = fetch_with_retry(
        url=prepared_request.url,
        timeout_seconds=int(request_defaults.get("timeout_seconds", request_defaults.get("timeout", 30))),
        request_defaults=request_defaults,
        before_attempt=get_rate_limiter(source_name, source_config).wait,
    )

    partition_key = build_partition_key(endpoint_config=endpoint_config, values=values)

    safe_url = mask_secret_query_params(
        url=prepared_request.url,
        secret_param_names={source_config.get("auth", {}).get("param_name", "")},
    )

    object_template = endpoint_config.get("landing", {}).get("object_template")

    written_path = _build_and_write_envelope(
        source_name=source_name,
        endpoint_name=endpoint_name,
        landing_defaults=landing_defaults,
        run_date=run_date,
        partition_key=partition_key,
        request_url=safe_url,
        request_params=prepared_request.safe_params,
        response=response,
        payload=response.payload,
        write_target=write_target,
        landing_root=landing_root,
        quarantine_non_2xx=quarantine_non_2xx,
        slot_id=slot_id,
        object_template=object_template,
    )

    return written_path, response


def ingest_one(
    config: dict[str, Any],
    source_name: str,
    endpoint_name: str,
    values: dict[str, Any],
    run_date: str,
    write_target: str,
    landing_root: str,
    slot_id: str | None = None,
) -> str:
    written_path, _response = ingest_one_with_payload(
        config=config,
        source_name=source_name,
        endpoint_name=endpoint_name,
        values=values,
        run_date=run_date,
        write_target=write_target,
        landing_root=landing_root,
        slot_id=slot_id,
    )
    return written_path


def main() -> None:
    load_dotenv()

    args = parse_args()
    config = load_yaml(args.config)

    endpoint_config = get_endpoint_config(config=config, source_name=args.source, endpoint_name=args.endpoint)

    if not endpoint_config.get("enabled", True) and not args.include_disabled:
        raise ValueError(
            f"Endpoint {args.source}.{args.endpoint} is disabled. "
            "Use --include-disabled to run it explicitly"
        )

    run_date = args.run_date
    if not run_date:
        run_date = datetime.now(timezone.utc).date().isoformat()

    written_paths = []

    if endpoint_config.get("scope") == "macro_series":
        runtime_inputs = args.series_id or [None]
        for series_id in runtime_inputs:
            runtime_values_list = build_runtime_values(endpoint_config=endpoint_config, series_id=series_id)

            for values in runtime_values_list:
                written_path = ingest_one(
                    config=config,
                    source_name=args.source,
                    endpoint_name=args.endpoint,
                    values=values,
                    run_date=run_date,
                    write_target=args.write_target,
                    landing_root=args.landing_root,
                )

                written_paths.append(written_path)
                print(f"wrote: {written_path}")

        print(f"completed: {len(written_paths)} object(s)")

    else:
        runtime_values_list = build_runtime_values(endpoint_config=endpoint_config)

        for values in runtime_values_list:
            written_path = ingest_one(
                config=config,
                source_name=args.source,
                endpoint_name=args.endpoint,
                values=values,
                run_date=run_date,
                write_target=args.write_target,
                landing_root=args.landing_root,
            )

            written_paths.append(written_path)
            print(f"wrote: {written_path}")

        print(f"completed: {len(written_paths)} object(s)")


if __name__ == "__main__":
    main()
