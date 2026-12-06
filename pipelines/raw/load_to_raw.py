import argparse
import json
from pathlib import Path
import re
from typing import Any

try:
    from pyspark import StorageLevel
    from pyspark.sql import DataFrame, SparkSession
    from pyspark.sql.functions import lit as spark_lit
except ImportError:
    StorageLevel = None
    DataFrame = Any  # type: ignore
    SparkSession = Any  # type: ignore
    spark_lit = None
import yaml

from pipelines.landing.config import get_endpoint_config, get_window, resolve_endpoint
from pipelines.raw.contract import (
    contract_schema_ddl,
    get_source,
    get_source_endpoint,
    get_target_table,
    load_contract,
)
from pipelines.raw.csv_landing import (
    check_header,
    csv_source_columns,
    expected_rows,
    meta_paths_for,
    parse_landing_path,
    select_csv_files,
)
try:
    from pipelines.raw.landing_reader import (
        landing_path_exists,
        list_landing_objects,
        read_json_objects,
        read_landing_csv,
        read_landing_envelopes,
    )
    from pipelines.raw.mapper import build_raw_dataframe, build_raw_dataframe_from_csv, cast_loss_counts
    from pipelines.raw.scd2.job import (
        IcebergIO,
        TableIO,
        create_empty_scd2_tables,
        effective_from_date,
        load_contract_scd2,
    )
    from pipelines.raw.scd2.intents import pending_intent
    from pipelines.raw.scd2.resolve_cutoff import (
        dependent_tables,
        load_slot_descriptors,
        unit_cutoff,
    )
    from pipelines.raw.scd2.units import Delivery, first_changed_date, group_units
except ImportError:
    TableIO = Any  # type: ignore
    IcebergIO = None  # type: ignore
    landing_path_exists = list_landing_objects = read_json_objects = read_landing_csv = read_landing_envelopes = None  # type: ignore
    build_raw_dataframe = build_raw_dataframe_from_csv = cast_loss_counts = None  # type: ignore
    create_empty_scd2_tables = effective_from_date = load_contract_scd2 = None  # type: ignore
    pending_intent = None  # type: ignore
    dependent_tables = load_slot_descriptors = unit_cutoff = None  # type: ignore
    Delivery = first_changed_date = group_units = None  # type: ignore
from pipelines.raw.scd2.load_log import LOG_TABLE_NAME, logged_fingerprints
from pipelines.raw.table_config import ensure_table_config_matches, get_write_mode, load_table_config
from pipelines.raw.validation import contract_format, validate_contract, validate_raw_dataframe


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Load landing API envelopes into raw Iceberg tables.")
    parser.add_argument("--contract", required=True)
    parser.add_argument("--table-config")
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
    return (
        SparkSession.builder
        .appName("landing_to_raw")
        .getOrCreate()
    )


def _create_empty_if_absent(
    spark: SparkSession,
    contract: dict[str, Any],
    table_config: dict[str, Any] | None,
    io: TableIO,
    resolved_target_table: str,
    target_namespace: str | None,
    run_date: str,
    create_missing_as_empty: bool,
    message: str,
) -> bool:
    if create_missing_as_empty and io.read(resolved_target_table) is None:
        create_empty_scd2_tables(
            spark=spark,
            contract=contract,
            table_config=table_config,
            io=io,
            namespace=target_namespace,
            run_date=run_date,
        )
        print(f"created empty: {resolved_target_table} ({message})")
        return True
    return False

def resolve_window_days(
    sources_config: dict[str, Any] | None,
    source: str,
    endpoint: str,
) -> int | None:
    if not sources_config:
        return None
    ep_cfg = get_endpoint_config(sources_config, source, endpoint)
    resolved_ep = resolve_endpoint(ep_cfg, "incremental")
    win = get_window(resolved_ep, "incremental")
    if win:
        return win.settle_window_days
    return None


def resolve_json_landing_mode(path: str, meta: dict[str, Any] | None = None) -> str:
    if isinstance(meta, dict) and meta.get("mode"):
        return str(meta["mode"])
    match = re.search(
        r"/dt=(?P<run_date>\d{4}-\d{2}-\d{2})(?:/slot=(?P<slot_id>[^/]+))?/(?:(?P<mode>[a-z_]+)/)?_SUCCESS\.json$",
        path,
    )
    if match and match.group("mode"):
        return match.group("mode")
    return "incremental"


def load_csv_contract_scd2(
    spark: SparkSession,
    contract: dict,
    table_config: dict | None,
    run_date: str,
    target_namespace: str = "raw",
    sources_config: dict | None = None,
    skip_missing_landing: bool = False,
    landing_root: str = "s3a://lakehouse/landing",
    io: TableIO | None = None,
    create_missing_as_empty: bool = False,
    slot_id: str | None = None,
    rebuild_endpoint: bool = False,
    deliveries_file: str | Path | None = None,
    contracts_root: str | Path | None = None,
) -> tuple[int | None, list[dict[str, Any]]]:
    source = get_source(contract)
    endpoint = get_source_endpoint(contract)
    target_table = get_target_table(contract)
    label = f"{source}.{endpoint}"

    io = io or IcebergIO(spark)
    log_table = f"{target_namespace}.{LOG_TABLE_NAME}" if target_namespace else LOG_TABLE_NAME
    log_df = io.read(log_table)
    table_short = target_table.split(".")[-1]
    resolved_target_table = f"{target_namespace}.{table_short}" if target_namespace else target_table

    persisted: list[DataFrame] = []

    mtimes = list_landing_objects(spark, source=source, endpoint=endpoint, landing_root=landing_root)
    paths = sorted(mtimes)
    success_paths = [sp for sp in paths if sp.endswith("/_SUCCESS.json")]
    if not success_paths:
        message = f"no completed landing run (_SUCCESS.json) for {label}"
        if _create_empty_if_absent(
            spark=spark,
            contract=contract,
            table_config=table_config,
            io=io,
            resolved_target_table=resolved_target_table,
            target_namespace=target_namespace,
            run_date=run_date,
            create_missing_as_empty=create_missing_as_empty,
            message=message,
        ):
            return 0, []
        if skip_missing_landing:
            print(f"skipped: {message}")
            return None, []
        raise FileNotFoundError(message)

    is_csv = contract_format(contract) == "csv"
    success_metas = read_json_objects(spark, success_paths)
    all_deliveries: list[Delivery] = []

    for sp in success_paths:
        sm = success_metas.get(sp)
        if not isinstance(sm, dict):
            raise ValueError(f"Corrupted _SUCCESS.json for landing run: {sp}")

        marker_dict = dict(sm)
        if is_csv:
            parsed_obj = parse_landing_path(sp)
            parsed_run_date = parsed_obj.run_date if parsed_obj else None
            parsed_slot_id = parsed_obj.slot_id if parsed_obj else "manual"
            parsed_mode = parsed_obj.mode if parsed_obj else None
        else:
            match = re.search(
                r"/dt=(?P<run_date>\d{4}-\d{2}-\d{2})(?:/slot=(?P<slot_id>[^/]+))?/(?:(?P<mode>[a-z_]+)/)?_SUCCESS\.json$",
                sp,
            )
            parsed_run_date = match.group("run_date") if match else None
            parsed_slot_id = match.group("slot_id") if (match and match.group("slot_id")) else "manual"
            parsed_mode = resolve_json_landing_mode(sp, sm)

        if not marker_dict.get("run_date") and parsed_run_date:
            marker_dict["run_date"] = parsed_run_date
        if not marker_dict.get("slot_id") and parsed_slot_id:
            marker_dict["slot_id"] = parsed_slot_id
        if not marker_dict.get("mode") and parsed_mode:
            marker_dict["mode"] = parsed_mode

        delivery = Delivery.from_marker(marker_dict, sp)
        all_deliveries.append(delivery)

    deliveries = all_deliveries
    if deliveries_file:
        deliveries_filter = None
        if isinstance(deliveries_file, dict):
            deliveries_filter = deliveries_file
        else:
            df_path = Path(deliveries_file)
            if df_path.is_file():
                with df_path.open("r", encoding="utf-8") as f:
                    deliveries_filter = json.load(f)
            else:
                raise FileNotFoundError(f"deliveries file not found: {deliveries_file}")

        if deliveries_filter is not None:
            allowed_dates_map = (
                deliveries_filter.get(target_table)
                or deliveries_filter.get(table_short)
                or deliveries_filter.get(resolved_target_table)
            )
            if allowed_dates_map is None:
                deliveries = []
            else:
                filtered_deliveries = []
                for d in deliveries:
                    d_date_str = str(d.run_date)
                    d_key = f"{d.slot_id}|{d.mode}"
                    if d_date_str in allowed_dates_map and d_key in allowed_dates_map[d_date_str]:
                        filtered_deliveries.append(d)
                deliveries = filtered_deliveries

    if not deliveries:
        print(f"skipped: {resolved_target_table} already holds every completed landing run of {label}")
        return None, []

    landing_units = group_units(deliveries)
    logged = logged_fingerprints(log_df, resolved_target_table)
    ns = target_namespace or (contract["target_table"].rsplit(".", 1)[0] if "." in contract["target_table"] else "raw")
    intent = pending_intent(io, ns, resolved_target_table)

    first_changed = first_changed_date(landing_units, logged)
    from_date = effective_from_date(first_changed, intent)

    if rebuild_endpoint:
        from_date = min(landing_units.keys()) if landing_units else None

    if from_date is None:
        print(f"skipped: {resolved_target_table} already holds every completed landing run of {label}")
        return None, []

    deliveries_for_scd2: dict[date, list[tuple[Delivery, DataFrame]]] = {}
    deliveries_to_read = [d for d in deliveries if d.run_date >= from_date]

    if is_csv:
        required = csv_source_columns(contract)
        for d in deliveries_to_read:
            pair = (str(d.run_date), d.slot_id, d.mode)
            metas = read_json_objects(spark, meta_paths_for(paths, pair))
            files, warnings = select_csv_files(paths, metas, pair)
            for warning in warnings:
                print(f"warning: {label} {pair}: {warning}")
            for item in files:
                missing, extra = check_header(item.header, required)
                if missing:
                    raise ValueError(f"{label} {pair}: {item.path} is missing contract column(s): {missing}")
                if extra:
                    print(f"warning: {label} {pair}: {item.path} has column(s) not in the contract: {extra}")
            data_files = [item for item in files if item.row_count > 0]
            if not data_files:
                empty_df = (
                    spark.createDataFrame([], contract_schema_ddl(contract))
                    .withColumn("_delivery_mode", spark_lit(d.mode))
                )
                deliveries_for_scd2.setdefault(d.run_date, []).append((d, empty_df))
                continue

            multiline = bool((contract.get("payload") or {}).get("csv_multiline", True))
            csv_df = read_landing_csv(spark, [item.path for item in data_files], multiline=multiline)
            lost = cast_loss_counts(csv_df, contract)
            if lost:
                raise ValueError(f"{label} {pair}: values lost when casting to the contract types: {lost}")
            requested_at_map = {}
            for item in data_files:
                requested_at_map[item.path] = item.requested_at
                if item.path.startswith("file:/") and not item.path.startswith("file:///"):
                    requested_at_map["file:///" + item.path[6:]] = item.requested_at

            raw_df = build_raw_dataframe_from_csv(
                csv_df, contract, requested_at_map
            ).repartition(int(spark.conf.get("spark.sql.shuffle.partitions"))).persist(StorageLevel.MEMORY_AND_DISK)
            persisted.append(raw_df)
            row_count = validate_raw_dataframe(df=raw_df, contract=contract, fail_on_empty=False)
            expected = expected_rows(data_files)
            if row_count != expected:
                raise ValueError(
                    f"{label} {pair}: Spark read {row_count} rows but landing recorded {expected} "
                    "-- the CSV parser and the landing counter disagree, refusing to load"
                )
            cols_to_drop = [c for c in ("run_date", "mode", "partition_key", "ingested_at") if c in raw_df.columns]
            clean_df = raw_df.drop(*cols_to_drop).withColumn("_delivery_mode", spark_lit(d.mode))
            deliveries_for_scd2.setdefault(d.run_date, []).append((d, clean_df))
    else:
        for d in deliveries_to_read:
            has_data_files = landing_path_exists(
                spark, source=source, endpoint=endpoint, run_date=str(d.run_date), landing_root=landing_root, slot_id=d.slot_id
            )
            if not has_data_files:
                empty_df = (
                    spark.createDataFrame([], contract_schema_ddl(contract))
                    .withColumn("_delivery_mode", spark_lit(d.mode))
                )
                deliveries_for_scd2.setdefault(d.run_date, []).append((d, empty_df))
                continue

            landing_df = read_landing_envelopes(
                spark, source=source, endpoint=endpoint, run_date=str(d.run_date), landing_root=landing_root, slot_id=d.slot_id
            )
            raw_df = build_raw_dataframe(landing_df=landing_df, contract=contract)
            validate_raw_dataframe(df=raw_df, contract=contract, fail_on_empty=False)
            cols_to_drop = [c for c in ("run_date", "mode", "partition_key", "ingested_at") if c in raw_df.columns]
            clean_df = raw_df.drop(*cols_to_drop).withColumn("_delivery_mode", spark_lit(d.mode))
            deliveries_for_scd2.setdefault(d.run_date, []).append((d, clean_df))

    if sources_config is None:
        for p in ("/workspace/configs/sources/data_sources.yaml", "configs/sources/data_sources.yaml"):
            candidate = Path(p)
            if candidate.exists():
                with candidate.open("r", encoding="utf-8") as f:
                    sources_config = yaml.safe_load(f)
                break

    window_days = resolve_window_days(sources_config, source, endpoint)

    has_resolve = bool(contract.get("resolve") or contract.get("scd2", {}).get("resolve"))
    if has_resolve:
        slots = load_slot_descriptors()
        resolve_as_of = lambda unit: unit_cutoff(unit, slots)
    else:
        resolve_as_of = None

    if table_short == "raw_sharadar_tickers":
        root_dir = contracts_root or "contracts/raw"
        dependents = dependent_tables(root_dir)
    else:
        dependents = None

    try:
        logs = load_contract_scd2(
            spark=spark,
            contract=contract,
            table_config=table_config,
            io=io,
            namespace=target_namespace,
            window_days=window_days,
            deliveries=deliveries_for_scd2,
            from_date=from_date,
            resolve_as_of=resolve_as_of,
            dependents=dependents,
        )
    finally:
        for df_cached in persisted:
            df_cached.unpersist()
    total_rows = sum(int(l["rows_delivered"]) for l in logs)
    for l in logs:
        print(f"loaded: {label} ({l['run_date']}, {l['mode']}): delivered={l['rows_delivered']}, new={l['rows_new']}, changed={l['rows_changed']}, removed={l['rows_removed']}, refused={l['rows_refused']}")
    return total_rows, logs


def load_contract_to_raw(
    spark: SparkSession,
    contract_path: str,
    run_date: str,
    skip_missing_landing: bool = False,
    allow_empty: bool = False,
    write_mode: str | None = None,
    table_config_path: str | None = None,
    create_missing_as_empty: bool = False,
    target_namespace: str = "raw",
    sources_config: dict | None = None,
    return_logs: bool = False,
    landing_root: str = "s3a://lakehouse/landing",
    io: TableIO | None = None,
    slot_id: str | None = None,
    rebuild_endpoint: bool = False,
    deliveries_file: str | Path | None = None,
    contracts_root: str | Path | None = None,
) -> int | None | tuple[int | None, list[dict[str, Any]]]:
    contract = load_contract(contract_path)
    validate_contract(contract)

    source = get_source(contract)
    endpoint = get_source_endpoint(contract)
    target_table = get_target_table(contract)
    table_config = load_table_config(table_config_path) if table_config_path else None
    if table_config:
        ensure_table_config_matches(table_config, target_table)
    resolved_write_mode = get_write_mode(table_config, override=write_mode)

    if contracts_root is None:
        try:
            contracts_root = Path(contract_path).resolve().parent.parent
            if not contracts_root.is_dir():
                contracts_root = Path("contracts/raw")
        except Exception:
            contracts_root = Path("contracts/raw")

    if resolved_write_mode == "scd2-merge":
        total_rows, logs = load_csv_contract_scd2(
            spark=spark,
            contract=contract,
            table_config=table_config,
            run_date=run_date,
            target_namespace=target_namespace,
            sources_config=sources_config,
            skip_missing_landing=skip_missing_landing,
            landing_root=landing_root,
            io=io,
            create_missing_as_empty=create_missing_as_empty,
            slot_id=slot_id,
            rebuild_endpoint=rebuild_endpoint,
            deliveries_file=deliveries_file,
            contracts_root=contracts_root,
        )
        if return_logs:
            return total_rows, logs
        return total_rows

    raise ValueError(
        f"{target_table}: write mode {resolved_write_mode!r} is not supported -- raw only loads via scd2-merge"
    )


def main() -> None:
    args = parse_args()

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

    try:
        load_contract_to_raw(
            spark=spark,
            contract_path=args.contract,
            run_date=args.run_date,
            skip_missing_landing=args.skip_missing_landing,
            allow_empty=args.allow_empty,
            write_mode=args.write_mode,
            create_missing_as_empty=args.create_missing_as_empty,
            table_config_path=args.table_config,
            target_namespace=args.target_namespace,
            sources_config=sources_config,
            landing_root=args.landing_root,
            slot_id=args.slot_id,
            rebuild_endpoint=args.rebuild_endpoint,
            deliveries_file=args.deliveries_file,
        )
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
