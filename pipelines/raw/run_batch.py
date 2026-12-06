import argparse
import os
from pathlib import Path

from pyspark.sql import SparkSession

from typing import Any
import yaml

from packages.common.run_manifest import RunManifest, resolve_manifest_path
from pipelines.raw.contract import get_target_table, load_contract, select_contract_paths
from pipelines.raw.load_to_raw import load_contract_to_raw
from pipelines.raw.table_config import discover_table_configs
from pipelines.raw.table_lock import table_lock


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run multiple raw contracts in one Spark application.")
    parser.add_argument("--contracts-root", default="/workspace/contracts/raw")
    parser.add_argument("--tables-root", default="/workspace/configs/tables")
    parser.add_argument("--contract", action="append", default=[])
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--endpoint", action="append", default=[])
    parser.add_argument("--run-date", required=True)
    parser.add_argument("--skip-missing-landing", action="store_true")
    parser.add_argument("--allow-empty", action="store_true")
    parser.add_argument(
        "--create-missing-as-empty",
        action="store_true",
        help="Landing thiếu và bảng chưa tồn tại thì dựng bảng rỗng từ schema contract.",
    )
    parser.add_argument(
        "--write-mode",
        choices=["overwrite-partitions", "append", "replace-table", "scd2-merge"],
        default=None,
    )
    parser.add_argument("--continue-on-error", action="store_true")
    parser.add_argument("--manifest-path")
    parser.add_argument("--manifest-root", default=os.getenv("RUN_MANIFEST_ROOT", "/workspace/artifacts/run-manifests"))
    parser.add_argument(
        "--rebuild-endpoint",
        action="store_true",
        help="Dựng lại endpoint từ ngày nhỏ nhất trên landing (spec §4.1).",
    )
    parser.add_argument(
        "--deliveries-file",
        default=None,
        help="File JSON giới hạn tập lượt giao được phép áp (spec §4.8).",
    )
    parser.add_argument(
        "--target-namespace",
        default="raw",
        help="Namespace đích cho bảng raw (mặc định 'raw').",
    )
    parser.add_argument(
        "--sources-config",
        default="/workspace/configs/sources/data_sources.yaml",
        help="Đường dẫn file cấu hình sources để đọc window_days.",
    )
    parser.add_argument(
        "--landing-root",
        default="s3a://lakehouse/landing",
        help="URI gốc của landing (mặc định 's3a://lakehouse/landing').",
    )
    parser.add_argument(
        "--slot-id",
        default=None,
        help="Slot ID của lượt nạp (mặc định None).",
    )
    return parser.parse_args()


def build_spark() -> SparkSession:
    spark = (
        SparkSession.builder.appName("landing_to_raw_batch")
        .config("spark.sql.shuffle.partitions", "64")
        .config("spark.sql.adaptive.enabled", "true")
        .config("spark.sql.adaptive.coalescePartitions.enabled", "true")
        .getOrCreate()
    )
    spark.conf.set("spark.sql.shuffle.partitions", "64")
    spark.conf.set("spark.sql.adaptive.enabled", "true")
    spark.conf.set("spark.sql.adaptive.coalescePartitions.enabled", "true")
    spark.conf.set("spark.sql.iceberg.advisory-partition-size", str(32 * 1024 * 1024))
    return spark


def discover_contract_paths(root: str, explicit_contracts: list[str]) -> list[str]:
    if explicit_contracts:
        return explicit_contracts
    return [str(path) for path in sorted(Path(root).glob("*/*.schema.yaml"))]


def is_reference_contract(contract_path: str) -> bool:
    try:
        c = load_contract(contract_path)
        return bool(c.get("scd2", {}).get("reference", False))
    except Exception:
        return False


def finalize_manifest(manifest: RunManifest, manifest_path: str | None, manifest_root: str) -> None:
    manifest.metrics["loaded_contracts"] = sum(1 for output in manifest.outputs if output["status"] == "loaded")
    manifest.metrics["skipped_contracts"] = sum(1 for output in manifest.outputs if output["status"] == "skipped")
    manifest.metrics["total_rows"] = sum(int(output.get("row_count", 0)) for output in manifest.outputs)
    manifest.metrics["failed_contracts"] = len(manifest.failures)
    manifest.finish()
    written_path = manifest.write(resolve_manifest_path(manifest, manifest_path, manifest_root))
    print(f"manifest: {written_path}")


def main() -> None:
    args = parse_args()
    manifest = RunManifest(
        run_type="raw_batch",
        run_date=args.run_date,
        inputs={
            "contracts_root": args.contracts_root,
            "tables_root": args.tables_root,
            "contracts": args.contract,
            "sources": args.source,
            "endpoints": args.endpoint,
            "write_mode_override": args.write_mode,
            "target_namespace": args.target_namespace,
            "landing_root": args.landing_root,
            "slot_id": args.slot_id,
            "rebuild_endpoint": args.rebuild_endpoint,
            "deliveries_file": args.deliveries_file,
        },
    )
    try:
        contract_paths = select_contract_paths(
            discover_contract_paths(args.contracts_root, args.contract),
            args.source,
            args.endpoint,
        )
        contract_paths = sorted(
            contract_paths,
            key=lambda cp: (0 if is_reference_contract(cp) else 1, cp),
        )
    except ValueError as exc:
        manifest.add_failure(stage="selection", error=str(exc))
        finalize_manifest(manifest, args.manifest_path, args.manifest_root)
        raise SystemExit(f"error: {exc}") from None
    spark = build_spark()
    spark.sparkContext.setLogLevel("WARN")

    sources_config = None
    if args.sources_config:
        sc_path = Path(args.sources_config)
        if not sc_path.exists():
            sc_path = Path("configs/sources/data_sources.yaml")
        if sc_path.exists():
            with open(sc_path, "r", encoding="utf-8") as f:
                sources_config = yaml.safe_load(f)

    loaded = 0
    skipped = 0
    failures: list[tuple[str, str]] = []
    table_configs = discover_table_configs(args.tables_root)
    try:
        for contract_path in contract_paths:
            contract = load_contract(contract_path)
            target_table = get_target_table(contract)
            table_fqn = f"{args.target_namespace}.{target_table.rsplit('.', 1)[-1]}"
            try:
                with table_lock(os.getenv("RAW_LOCK_DSN"), table_fqn):
                    row_count, scd2_logs = load_contract_to_raw(
                        spark=spark,
                        contract_path=contract_path,
                        run_date=args.run_date,
                        skip_missing_landing=args.skip_missing_landing,
                        allow_empty=args.allow_empty,
                        write_mode=args.write_mode,
                        create_missing_as_empty=args.create_missing_as_empty,
                        table_config_path=table_configs.get(target_table),
                        target_namespace=args.target_namespace,
                        sources_config=sources_config,
                        return_logs=True,
                        landing_root=args.landing_root,
                        slot_id=args.slot_id,
                        rebuild_endpoint=args.rebuild_endpoint,
                        deliveries_file=args.deliveries_file,
                    )
                    if row_count is None:
                        skipped += 1
                        manifest.add_output(
                            contract=contract_path,
                            target_table=target_table,
                            status="skipped",
                        )
                    else:
                        loaded += 1
                        output_kwargs: dict[str, Any] = {
                            "contract": contract_path,
                            "target_table": target_table,
                            "status": "loaded",
                            "row_count": row_count,
                        }
                        if scd2_logs:
                            output_kwargs["logs"] = scd2_logs
                        manifest.add_output(**output_kwargs)
            except Exception as exc:
                failures.append((contract_path, str(exc)))
                manifest.add_failure(contract=contract_path, error=str(exc))
                print(f"failed: {contract_path}: {exc}")
                if not args.continue_on_error:
                    finalize_manifest(manifest, args.manifest_path, args.manifest_root)
                    raise
    finally:
        spark.stop()

    finalize_manifest(manifest, args.manifest_path, args.manifest_root)
    print(f"completed: loaded={loaded}, skipped={skipped}, failed={len(failures)}")
    if failures:
        for contract_path, error in failures:
            print(f"failure: {contract_path}: {error}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
