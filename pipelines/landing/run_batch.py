import argparse
import copy
import os
from datetime import date, datetime, timezone
from typing import Any

from dotenv import load_dotenv

from packages.common.run_manifest import RunManifest, resolve_manifest_path
from pipelines.landing.config import (
    get_endpoint_config,
    get_landing_defaults,
    get_window,
    load_yaml,
)
from pipelines.landing.envelope import build_object_key, build_partition_key
from pipelines.landing.error_classifier import classify_error
from pipelines.landing.fetchers.cursor import load_success_markers, previous_run_date, window_floor
from pipelines.landing.fetchers.runner import run_mode_endpoint
from pipelines.landing.files import put_json
from pipelines.landing.fred_vintages import ingest_series_with_vintage_windows
from pipelines.landing.http_client import ApiResponse
from pipelines.landing.ingest import build_runtime_values, ingest_one_with_payload
from pipelines.landing.object_store import object_exists


def write_plain_success_marker(
    write_target: str,
    landing_root: str,
    bucket: str,
    prefix: str,
    source: str,
    endpoint: str,
    run_date: str,
    mode: str,
    series_count: int,
    window_floor: str | None,
    slot_id: str | None = None,
    scope_keys: list[str] | None = None,
    pulled_at: str | None = None,
) -> str:
    marker = {
        "source": source,
        "endpoint": endpoint,
        "run_date": run_date,
        "mode": mode,
        "slot_id": slot_id or "manual",
        "scope_keys": sorted(scope_keys or []),
        "pulled_at": pulled_at or datetime.now(timezone.utc).isoformat(),
        "series_count": series_count,
        "window_floor": window_floor,
        "finished_at": datetime.now(timezone.utc).isoformat(),
    }
    if slot_id:
        key = f"{prefix}/{source}/{endpoint}/dt={run_date}/slot={slot_id}/_SUCCESS.json"
    else:
        key = f"{prefix}/{source}/{endpoint}/dt={run_date}/_SUCCESS.json"
    return put_json(write_target, landing_root, bucket, key, marker)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run landing ingestion for multiple configured endpoints.")
    parser.add_argument("--config", default="configs/sources/data_sources.yaml")
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--endpoint", action="append", default=[])
    parser.add_argument("--series-id", action="append", default=[])
    parser.add_argument("--use-runtime-set", default="fred_macro_series")
    parser.add_argument("--run-date")
    parser.add_argument("--slot-id", default="manual", help="Khung giờ kéo (slot_id), mặc định 'manual' (spec 2026-10-17 §3.1a).")
    parser.add_argument("--write-target", choices=["local", "minio", "both"], default="minio")
    parser.add_argument("--landing-root", default="/tmp/lakehouse-landing")
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Bỏ qua (không gọi API) mọi object 2xx đã có cho run-date này -- chạy lại sau khi "
             "đứt mà không đốt băng thông lần hai. Object non-2xx nằm ở dt=...__non_2xx nên vẫn "
             "được gọi lại.",
    )
    parser.add_argument("--include-disabled", action="store_true")
    parser.add_argument("--continue-on-error", action="store_true")
    parser.add_argument("--manifest-path")
    parser.add_argument("--manifest-root", default=os.getenv("RUN_MANIFEST_ROOT", "artifacts/run-manifests"))
    parser.add_argument(
        "--mode",
        choices=["backfill", "incremental"],
        default="incremental",
        help="Chế độ cho endpoint có `modes`: backfill (file bulk đầy đủ) hoặc incremental (delta). "
             "Endpoint không có `modes` chạy như cũ ở incremental và bị bỏ qua ở backfill.",
    )
    return parser.parse_args()


def selected_sources(config: dict[str, Any], source_names: list[str]) -> list[str]:
    configured_sources = config.get("sources", {})
    if source_names:
        missing = sorted(set(source_names) - set(configured_sources))
        if missing:
            raise ValueError(f"unknown source(s): {', '.join(missing)}")
        return source_names
    return list(configured_sources.keys())


def selected_endpoints(source_config: dict[str, Any], endpoint_names: list[str]) -> list[str]:
    configured_endpoints = source_config.get("endpoints", {})
    if endpoint_names:
        return [name for name in endpoint_names if name in configured_endpoints]
    return list(configured_endpoints.keys())


def build_selection(
    config: dict[str, Any],
    source_names: list[str],
    endpoint_names: list[str],
) -> list[tuple[str, list[str]]]:
    selection = [
        (source_name, selected_endpoints(config["sources"][source_name], endpoint_names))
        for source_name in selected_sources(config, source_names)
    ]
    if endpoint_names:
        matched = {endpoint for _, endpoints in selection for endpoint in endpoints}
        missing = sorted(set(endpoint_names) - matched)
        if missing:
            raise ValueError(f"unknown endpoint(s): {', '.join(missing)}")
    return [(source_name, endpoints) for source_name, endpoints in selection if endpoints]


def runtime_values_for_endpoint(
    config: dict[str, Any],
    endpoint_config: dict[str, Any],
    series_ids: list[str] | None = None,
    runtime_set: str = "fred_macro_series",
    **kwargs: Any,
) -> list[dict[str, Any]]:
    scope = endpoint_config.get("scope")

    if scope == "macro_series":
        set_name = endpoint_config.get("runtime_set") or runtime_set
        raw_series = (series_ids or []) or config.get("runtime_sets", {}).get(set_name, [])
        selected_series = [
            s.strip()
            for item in raw_series
            for s in (item.split(",") if isinstance(item, str) else [item])
            if s and str(s).strip()
        ]
        if not selected_series:
            raise ValueError("macro_series endpoint requires --series-id or a configured runtime set")
        return [
            values for series_id in selected_series for values in build_runtime_values(endpoint_config, series_id=series_id)
        ]

    return build_runtime_values(endpoint_config)


def record_output(
    manifest: RunManifest,
    source_name: str,
    endpoint_name: str,
    endpoint_config: dict[str, Any],
    values: dict[str, Any],
    written_path: str,
    response: ApiResponse,
) -> tuple[bool, str | None]:
    is_ok = 200 <= response.status < 300
    status = "written" if is_ok else "non_2xx"
    manifest.add_output(
        source=source_name,
        endpoint=endpoint_name,
        values=values,
        path=written_path,
        status=status,
        response_status=response.status,
        response_bytes=response.size_bytes,
    )
    error_class = None
    if not is_ok:
        error_class = classify_error(response.status, response.payload)
        manifest.add_failure(
            source=source_name,
            endpoint=endpoint_name,
            error=f"HTTP {response.status}",
            error_class=error_class,
            values=values,
        )
    return is_ok, error_class


def finalize_manifest(manifest: RunManifest, manifest_path: str | None, manifest_root: str) -> None:
    manifest.metrics["written_objects"] = sum(1 for output in manifest.outputs if output["status"] == "written")
    manifest.metrics["non_2xx_objects"] = sum(1 for output in manifest.outputs if output["status"] == "non_2xx")
    manifest.metrics["existing_objects"] = sum(1 for output in manifest.outputs if output["status"] == "exists")
    manifest.metrics["skipped_endpoints"] = sum(1 for output in manifest.outputs if output["status"] == "skipped")
    manifest.metrics["failed_endpoints"] = len(manifest.failures)
    manifest.finish()
    written_path = manifest.write(resolve_manifest_path(manifest, manifest_path, manifest_root))
    print(f"manifest: {written_path}")


def ingest_mode_endpoint(
    args: argparse.Namespace,
    config: dict[str, Any],
    manifest: RunManifest,
    source_name: str,
    endpoint_name: str,
    run_date: str,
) -> list[str]:
    if args.skip_existing:
        raise ValueError(
            f"--skip-existing does not apply to {source_name}.{endpoint_name}: endpoints with `modes` "
            "replace the whole (run_date, mode) on a re-run"
        )
    slot_id = getattr(args, "slot_id", "manual")
    marker, landed = run_mode_endpoint(
        config=config,
        source_name=source_name,
        endpoint_name=endpoint_name,
        mode=args.mode,
        run_date=run_date,
        write_target=args.write_target,
        landing_root=args.landing_root,
        slot_id=slot_id,
    )
    for item in landed:
        manifest.add_output(
            source=source_name,
            endpoint=endpoint_name,
            values={"mode": args.mode, "key": item.key},
            path=item.path,
            status="written",
            response_status=200,
            response_bytes=item.content_bytes,
            row_count=item.row_count,
        )
    manifest.add_output(
        source=source_name,
        endpoint=endpoint_name,
        status="success_marker",
        mode=args.mode,
        row_count=marker["row_count"],
        window_floor=marker.get("window_floor"),
    )
    return [item.path for item in landed]


def main() -> None:
    load_dotenv()
    args = parse_args()
    config = load_yaml(args.config)
    run_date = args.run_date or datetime.now(timezone.utc).date().isoformat()
    manifest = RunManifest(
        run_type="landing_batch",
        run_date=run_date,
        inputs={
            "config": args.config,
            "sources": args.source,
            "endpoints": args.endpoint,
            "series_ids": args.series_id,
            "write_target": args.write_target,
            "skip_existing": args.skip_existing,
            "mode": args.mode,
            "slot_id": args.slot_id,
        },
    )
    manifest.metrics["response_bytes_total"] = 0
    manifest.metrics["requests_total"] = 0
    requested_sources = args.source or list(config.get("sources", {}).keys())
    try:
        selection = build_selection(config, requested_sources, args.endpoint)
    except ValueError as exc:
        manifest.add_failure(stage="selection", error=str(exc))
        finalize_manifest(manifest, args.manifest_path, args.manifest_root)
        raise SystemExit(f"error: {exc}") from None

    written_paths: list[str] = []
    failures: list[tuple[str, str, str]] = []
    for source_name, endpoint_names in selection:
        for endpoint_name in endpoint_names:
            endpoint_config = get_endpoint_config(config, source_name, endpoint_name)

            if not endpoint_config.get("enabled", True) and not args.include_disabled:
                manifest.add_output(source=source_name, endpoint=endpoint_name, status="skipped", reason="disabled")
                print(f"skipped disabled endpoint: {source_name}.{endpoint_name}")
                continue

            if endpoint_config.get("modes"):
                try:
                    mode_paths = ingest_mode_endpoint(args, config, manifest, source_name, endpoint_name, run_date)
                    written_paths.extend(mode_paths)
                    print(f"wrote: {source_name}.{endpoint_name} [{args.mode}] {len(mode_paths)} file(s)")
                except Exception as exc:
                    failures.append((source_name, endpoint_name, str(exc)))
                    manifest.add_failure(source=source_name, endpoint=endpoint_name, error=str(exc))
                    print(f"failed: {source_name}.{endpoint_name}: {exc}")
                    if not args.continue_on_error:
                        finalize_manifest(manifest, args.manifest_path, args.manifest_root)
                        raise
                continue

            if args.mode == "backfill":
                manifest.add_output(source=source_name, endpoint=endpoint_name, status="skipped", reason="no backfill mode")
                print(f"skipped endpoint without a backfill mode: {source_name}.{endpoint_name}")
                continue

            try:
                window = get_window(endpoint_config, args.mode)
                effective_endpoint_config = dict(endpoint_config)
                window_floor_val: str | None = None
                if window is not None:
                    landing_defs = get_landing_defaults(config)
                    markers = load_success_markers(
                        args.write_target,
                        args.landing_root,
                        landing_defs["bucket"],
                        landing_defs["prefix"],
                        source_name,
                        endpoint_name,
                    )
                    prev_date = previous_run_date(markers, run_date)
                    if prev_date is not None:
                        window_floor_val = window_floor(prev_date, window.settle_window_days)
                        if window.request_floor != "full_history":
                            effective_params = dict(effective_endpoint_config.get("params", {}))
                            effective_params[window.param] = window_floor_val
                            effective_endpoint_config["params"] = effective_params

                effective_config = copy.deepcopy(config)
                if "params" in effective_endpoint_config:
                    effective_config.setdefault("sources", {}).setdefault(source_name, {}).setdefault("endpoints", {}).setdefault(endpoint_name, {})["params"] = dict(
                        effective_endpoint_config["params"]
                    )

                values_list = runtime_values_for_endpoint(
                    config=effective_config,
                    endpoint_config=effective_endpoint_config,
                    series_ids=args.series_id,
                    runtime_set=args.use_runtime_set,
                )

                pulled_at = datetime.now(timezone.utc).isoformat()
                series_success_count = 0
                for values in values_list:
                    if args.skip_existing:
                        existing_key = build_object_key(
                            landing_defaults=get_landing_defaults(config),
                            source_name=source_name,
                            endpoint_name=endpoint_name,
                            run_date=run_date,
                            partition_key=build_partition_key(effective_endpoint_config, values),
                            slot_id=args.slot_id,
                            object_template=effective_endpoint_config.get("landing", {}).get("object_template"),
                        )
                        if object_exists(
                            args.write_target, args.landing_root,
                            get_landing_defaults(config)["bucket"], existing_key,
                        ):
                            manifest.add_output(
                                source=source_name, endpoint=endpoint_name, values=values,
                                path=existing_key, status="exists",
                            )
                            series_success_count += 1
                            continue

                    ingest_fn = ingest_series_with_vintage_windows if effective_endpoint_config.get("vintage_windows") else ingest_one_with_payload
                    written_path, response = ingest_fn(
                        config=effective_config,
                        source_name=source_name,
                        endpoint_name=endpoint_name,
                        values=values,
                        run_date=run_date,
                        write_target=args.write_target,
                        landing_root=args.landing_root,
                        quarantine_non_2xx=True,
                        slot_id=args.slot_id,
                    )
                    written_paths.append(written_path)
                    is_ok, _ = record_output(
                        manifest, source_name, endpoint_name, effective_endpoint_config, values, written_path, response
                    )
                    if is_ok:
                        series_success_count += 1
                    print(f"wrote: {written_path}")

                endpoint_failures = [
                    f for f in manifest.failures
                    if f.get("source") == source_name and f.get("endpoint") == endpoint_name
                ]
                if not endpoint_failures and not any(f[0] == source_name and f[1] == endpoint_name for f in failures):
                    landing_defs = get_landing_defaults(config)
                    endpoint_series = args.series_id or [v.get("series_id") for v in values_list if "series_id" in v]
                    write_plain_success_marker(
                        write_target=args.write_target,
                        landing_root=args.landing_root,
                        bucket=landing_defs["bucket"],
                        prefix=landing_defs["prefix"],
                        source=source_name,
                        endpoint=endpoint_name,
                        run_date=run_date,
                        mode=args.mode,
                        series_count=series_success_count,
                        window_floor=window_floor_val,
                        slot_id=args.slot_id,
                        scope_keys=endpoint_series,
                        pulled_at=pulled_at,
                    )
            except Exception as exc:
                failures.append((source_name, endpoint_name, str(exc)))
                manifest.add_failure(source=source_name, endpoint=endpoint_name, error=str(exc))
                print(f"failed: {source_name}.{endpoint_name}: {exc}")
                if not args.continue_on_error:
                    finalize_manifest(manifest, args.manifest_path, args.manifest_root)
                    raise

    finalize_manifest(manifest, args.manifest_path, args.manifest_root)
    print(
        f"completed: {len(written_paths)} object(s), "
        f"existing: {manifest.metrics.get('existing_objects', 0)} object(s), "
        f"failed: {len(failures)} endpoint(s), "
        f"non-2xx: {manifest.metrics.get('non_2xx_objects', 0)} object(s), "
        f"skipped endpoints: {manifest.metrics.get('skipped_endpoints', 0)}, "
        f"manifest status: {manifest.status}"
    )
    if failures:
        for source_name, endpoint_name, error in failures:
            print(f"failure: {source_name}.{endpoint_name}: {error}")
        raise SystemExit(1)
    if manifest.failures:
        print(
            f"partial run: {len(manifest.failures)} object-level failure(s) recorded in "
            "the manifest -- exit code stays 0, see manifest for detail"
        )


if __name__ == "__main__":
    main()
