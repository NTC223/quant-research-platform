from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Callable

import polars as pl
import pyarrow as pa
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.replay.scenario import (
    ALLOW_MISSING_BY_RUN,
    RUNS,
    RUN_R4_CORRECTION,
    RUN_R5,
    RUN_R5B,
    RunSpec,
)
from tests.replay.build_landing import build_all_landing
from pipelines.modeling.build_plan import (
    LoadLogRun,
    enabled_endpoints,
    source_gate,
    plan_build,
    load_mart_endpoints,
)
from pipelines.modeling.build_inputs import (
    read_load_log,
    to_runs,
)
from pipelines.modeling.universe_vars import (
    build_publication_vars,
    build_vars,
    build_window_vars,
)
from pipelines.modeling.stamp_build_id import (
    DATA_BUILD_ID_PROPERTY,
    RAW_APPLIED_THROUGH_PROPERTY,
    RAW_RUN_DATE_PROPERTY,
    new_build_id,
    stamp,
)

DEFAULT_LANDING_DIR = REPO_ROOT / "tests" / "replay" / "_landing"
DEFAULT_TIMEOUT_SECONDS = 3600
COMPOSE_FILE = "infra/docker-compose.yml"
ENV_FILE = ".env"

CURATED_SELECT: list[str] = ["curated"]

CURATED_EXCLUDE: list[str] = [
    "curated_pit_test+",
    "assert_known_from_not_in_future",
    "assert_price_returns_match_vendor_adjusted_close",
]


def drop_fixture_namespace(
    catalog: Any,
    namespace: str,
    rm_runner: Callable[[list[str]], None] | None = None,
) -> None:
    if not namespace.startswith("fx"):
        raise ValueError(
            f"Namespace '{namespace}' không bắt đầu bằng 'fx' - từ chối xoá để bảo vệ kho dữ liệu thật!"
        )

    try:
        tables = catalog.list_tables(namespace)
    except Exception:
        tables = []

    for tbl in tables:
        try:
            catalog.drop_table(tbl)
        except Exception:
            pass

    if hasattr(catalog, "_client"):
        try:
            with catalog._client as cl:
                for tbl_name in cl.get_all_tables(db_name=namespace):
                    try:
                        cl.drop_table(dbname=namespace, name=tbl_name, deleteData=False)
                    except Exception as exc:
                        print(f"Cảnh báo: không thể drop table/view '{tbl_name}' trong HMS namespace '{namespace}': {exc}")
        except Exception as exc:
            print(f"Cảnh báo: không thể kết nối hoặc dọn HMS client cho namespace '{namespace}': {exc}")

    try:
        catalog.drop_namespace(namespace)
    except Exception:
        pass

    if rm_runner is not None:
        cmd = [
            "docker", "exec", "minio", "mc", "rm", "--recursive", "--force",
            f"local/lakehouse/warehouse/{namespace}.db",
        ]
        try:
            rm_runner(cmd)
        except Exception:
            pass


def setup_fixture_namespaces(
    catalog: Any,
    prefix: str,
    rm_runner: Callable[[list[str]], None] | None = None,
) -> tuple[str, str, str]:
    if not prefix.startswith("fx"):
        raise ValueError(f"Tiền tố namespace '{prefix}' không bắt đầu bằng 'fx'!")

    raw_ns = f"{prefix}_raw"
    std_ns = f"{prefix}_std"
    cur_ns = f"{prefix}_cur"

    for ns in [raw_ns, std_ns, cur_ns]:
        drop_fixture_namespace(catalog, ns, rm_runner=rm_runner)
        try:
            catalog.create_namespace_if_not_exists(ns)
        except AttributeError:
            try:
                catalog.create_namespace(ns)
            except Exception:
                pass
        except Exception:
            pass

    return raw_ns, std_ns, cur_ns


def record_external_snapshots(catalog: Any) -> dict[str, int | None]:
    snapshots: dict[str, int | None] = {}
    try:
        ns_list = catalog.list_namespaces()
    except Exception:
        return snapshots

    for ns_item in ns_list:
        ns = ns_item[0] if isinstance(ns_item, tuple) else str(ns_item)
        if ns.startswith("fx"):
            continue
        try:
            tables = catalog.list_tables(ns)
        except Exception:
            continue
        for tbl_item in tables:
            full_name = ".".join(tbl_item) if isinstance(tbl_item, tuple) else str(tbl_item)
            try:
                tbl = catalog.load_table(full_name)
                snap = tbl.current_snapshot()
                snapshots[full_name] = snap.snapshot_id if snap else None
            except Exception:
                pass
    return snapshots


def verify_external_snapshots(catalog: Any, baseline: dict[str, int | None]) -> None:
    current = record_external_snapshots(catalog)
    mismatches: list[str] = []

    for tbl, base_snap in baseline.items():
        curr_snap = current.get(tbl)
        if curr_snap != base_snap:
            mismatches.append(f"Bảng '{tbl}': snapshot đổi từ {base_snap} thành {curr_snap}")

    for tbl in current:
        if tbl not in baseline:
            mismatches.append(f"Phát hiện bảng mới ngoài fx* được tạo: '{tbl}'")

    if mismatches:
        raise RuntimeError(
            "HÀNG RÀO REVIEW FOCUS 2 VI PHẠM: Snapshot của bảng ngoài fx* bị thay đổi!\n"
            + "\n".join(mismatches)
        )


def collect_namespace_snapshots(catalog: Any, prefix: str) -> dict[str, int | None]:
    snapshots: dict[str, int | None] = {}
    for layer in ["raw", "std", "cur"]:
        ns = f"{prefix}_{layer}"
        try:
            tables = catalog.list_tables(ns)
        except Exception:
            continue
        for tbl_item in tables:
            full_name = ".".join(tbl_item) if isinstance(tbl_item, tuple) else str(tbl_item)
            try:
                tbl = catalog.load_table(full_name)
                snap = tbl.current_snapshot()
                snapshots[full_name] = snap.snapshot_id if snap else None
            except Exception:
                pass
    return snapshots


DEFAULT_LANDING_BUCKET = os.environ.get("MINIO_BUCKET", "lakehouse")


def get_s3_client() -> Any:
    import boto3

    endpoint_url = os.environ.get("AWS_ENDPOINT_URL", "http://localhost:9000")
    aws_access_key_id = os.environ.get("AWS_ACCESS_KEY_ID", "alpha_minio")
    aws_secret_access_key = os.environ.get("AWS_SECRET_ACCESS_KEY", "alpha_minio_password")
    region_name = os.environ.get("AWS_REGION", "us-east-1")
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=aws_access_key_id,
        aws_secret_access_key=aws_secret_access_key,
        region_name=region_name,
    )


def resolve_s3_landing_root(ns_prefix: str, bucket: str = DEFAULT_LANDING_BUCKET) -> str:
    return f"s3a://{bucket}/fixture-landing/{ns_prefix}"


def delete_fixture_landing_prefix(
    prefix: str,
    bucket: str = DEFAULT_LANDING_BUCKET,
    s3_client: Any = None,
) -> int:
    clean_prefix = prefix.strip() if isinstance(prefix, str) else ""
    if not clean_prefix:
        raise ValueError("Tiền tố không được rỗng - từ chối xoá để bảo vệ kho dữ liệu thật!")

    if clean_prefix in ("landing/", "landing", "warehouse/", "warehouse"):
        raise ValueError(
            f"Tiền tố '{prefix}' thuộc vùng cấm - từ chối xoá để bảo vệ kho dữ liệu thật!"
        )

    if not clean_prefix.startswith("fixture-landing/fx"):
        raise ValueError(
            f"Tiền tố '{prefix}' không bắt đầu bằng 'fixture-landing/fx' - từ chối xoá để bảo vệ kho dữ liệu thật!"
        )

    if s3_client is None:
        s3_client = get_s3_client()

    prefix_key = clean_prefix if clean_prefix.endswith("/") else f"{clean_prefix}/"
    deleted_count = 0

    if hasattr(s3_client, "get_paginator"):
        paginator = s3_client.get_paginator("list_objects_v2")
        delete_batch = []
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix_key):
            for item in page.get("Contents", []):
                delete_batch.append({"Key": item["Key"]})
                if len(delete_batch) >= 1000:
                    s3_client.delete_objects(Bucket=bucket, Delete={"Objects": delete_batch})
                    deleted_count += len(delete_batch)
                    delete_batch = []
        if delete_batch:
            s3_client.delete_objects(Bucket=bucket, Delete={"Objects": delete_batch})
            deleted_count += len(delete_batch)
    elif hasattr(s3_client, "list_objects_v2"):
        resp = s3_client.list_objects_v2(Bucket=bucket, Prefix=prefix_key)
        objs = resp.get("Contents", [])
        if objs and hasattr(s3_client, "delete_objects"):
            s3_client.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": o["Key"]} for o in objs]})
            deleted_count = len(objs)
        elif objs and hasattr(s3_client, "delete_object"):
            for o in objs:
                s3_client.delete_object(Bucket=bucket, Key=o["Key"])
            deleted_count = len(objs)

    return deleted_count


def get_run_landing_files(landing_dir: Path | str, run_spec: RunSpec) -> list[Path]:
    root = Path(landing_dir).resolve()
    files: list[Path] = []
    for (source, endpoint) in run_spec.deliveries.keys():
        if source == "fred" and endpoint == "series_observations":
            run_dir = root / source / endpoint / f"dt={run_spec.run_date}"
        else:
            run_dir = root / source / endpoint / f"dt={run_spec.run_date}" / run_spec.mode
        if run_dir.is_dir():
            for p in run_dir.rglob("*"):
                if p.is_file():
                    files.append(p)
        else:
            fallback_dir = root / source / endpoint / f"dt={run_spec.run_date}"
            if fallback_dir.is_dir():
                for p in fallback_dir.rglob("*"):
                    if p.is_file():
                        files.append(p)
    unique_files = list(dict.fromkeys(files))
    unique_files.sort(key=lambda p: (1 if p.name == "_SUCCESS.json" else 0, p.as_posix()))
    return unique_files


def upload_files_to_minio(
    files: list[Path],
    landing_dir: Path | str,
    s3_prefix: str,
    bucket: str = DEFAULT_LANDING_BUCKET,
    s3_client: Any = None,
) -> list[str]:
    if s3_client is None:
        s3_client = get_s3_client()

    root = Path(landing_dir).resolve()
    clean_prefix = s3_prefix.strip().rstrip("/")
    uploaded_keys: list[str] = []

    for f in files:
        rel = f.resolve().relative_to(root).as_posix()
        key = f"{clean_prefix}/{rel}"
        if hasattr(s3_client, "upload_file"):
            s3_client.upload_file(str(f), bucket, key)
        else:
            s3_client.put_object(Bucket=bucket, Key=key, Body=f.read_bytes())
        uploaded_keys.append(key)

    return uploaded_keys


def upload_run_landing_to_minio(
    landing_dir: Path | str,
    run_spec: RunSpec,
    ns_prefix: str,
    bucket: str = DEFAULT_LANDING_BUCKET,
    s3_client: Any = None,
) -> list[str]:
    files = get_run_landing_files(landing_dir, run_spec)
    s3_prefix = f"fixture-landing/{ns_prefix}"
    return upload_files_to_minio(files, landing_dir, s3_prefix, bucket=bucket, s3_client=s3_client)


def upload_landing_dir_to_minio(
    landing_dir: Path | str,
    s3_prefix: str,
    bucket: str = DEFAULT_LANDING_BUCKET,
    s3_client: Any = None,
) -> list[str]:
    root = Path(landing_dir).resolve()
    files = [p for p in root.rglob("*") if p.is_file()]
    files.sort(key=lambda p: (1 if p.name == "_SUCCESS.json" else 0, p.as_posix()))
    return upload_files_to_minio(files, landing_dir, s3_prefix, bucket=bucket, s3_client=s3_client)


def resolve_landing_root(landing_dir: str | Path) -> str:
    p = Path(landing_dir)
    if not p.is_absolute():
        p = (REPO_ROOT / p).resolve()
    try:
        rel = p.relative_to(REPO_ROOT).as_posix()
        return f"file:///workspace/{rel}"
    except ValueError:
        return f"file://{p.as_posix()}"


def get_run_contracts(run_spec: RunSpec) -> list[str]:
    contracts = []
    for source, endpoint in run_spec.deliveries.keys():
        contracts.append(f"/workspace/contracts/raw/{source}/raw_{source}_{endpoint}.schema.yaml")
    return sorted(contracts)


DEFAULT_RAW_SOURCES = ("sharadar", "fred", "alpaca")


def build_raw_command(
    landing_root: str,
    target_namespace: str,
    run_date: str,
    contracts: list[str] | None = None,
    sources: list[str] | tuple[str, ...] | None = None,
    create_missing_as_empty: bool = True,
    skip_missing_landing: bool = True,
) -> list[str]:
    cmd = [
        "docker", "exec", "spark-master",
        "spark-submit",
        "--master", "spark://spark-master:7077",
        "--executor-memory", "4g",
        "/workspace/pipelines/raw/run_batch.py",
        "--contracts-root", "/workspace/contracts/raw",
        "--target-namespace", target_namespace,
        "--landing-root", landing_root,
        "--run-date", run_date,
    ]
    if create_missing_as_empty:
        cmd.append("--create-missing-as-empty")
    if skip_missing_landing:
        cmd.append("--skip-missing-landing")
    if contracts:
        for c in contracts:
            cmd.extend(["--contract", c])
    else:
        effective_sources = sources if sources is not None else DEFAULT_RAW_SOURCES
        for s in effective_sources:
            cmd.extend(["--source", s])
    return cmd


def compute_dbt_vars(
    prefix: str,
    extra_vars: dict[str, Any] | None = None,
    universe_config_path: Path | str = REPO_ROOT / "tests" / "replay" / "universe.yaml",
    sources_config_path: Path | str = REPO_ROOT / "configs" / "sources" / "data_sources.yaml",
) -> dict[str, Any]:
    universe = yaml.safe_load(Path(universe_config_path).read_text(encoding="utf-8"))
    sources = yaml.safe_load(Path(sources_config_path).read_text(encoding="utf-8"))

    v = build_vars(universe)
    v["settle_window_days"] = build_window_vars(sources)
    v["publication"] = build_publication_vars(sources)
    if extra_vars:
        if "recompute_from" in extra_vars and extra_vars["recompute_from"]:
            v["recompute_from"] = str(extra_vars["recompute_from"])
        if "rewrite_floors" in extra_vars and extra_vars["rewrite_floors"]:
            v["rewrite_floors"] = extra_vars["rewrite_floors"]

    v["env_raw"] = f"{prefix}_raw"
    v["env_standardize"] = f"{prefix}_std"
    v["env_curated"] = f"{prefix}_cur"
    return v


def build_dbt_command(
    prefix: str,
    select: list[str],
    exclude: list[str] | None = None,
    vars_json: str = "{}",
    compose_file: str = COMPOSE_FILE,
    env_file: str = ENV_FILE,
) -> list[str]:
    cmd = [
        "docker", "compose",
        "--env-file", env_file,
        "-f", compose_file,
        "run", "--rm",
        "-e", f"DBT_SCHEMA={prefix}_std",
        "dbt", "build",
        "--select",
    ]
    cmd.extend(select)
    if exclude:
        cmd.append("--exclude")
        cmd.extend(exclude)
    cmd.extend([
        "--exclude-resource-type", "unit_test",
        "--no-partial-parse",
        "--vars", vars_json,
    ])
    return cmd


def build_stamp_command(
    prefix: str,
    applied_through: str | None = None,
    run_date: str | None = None,
) -> list[str]:
    cmd = [
        sys.executable, "-m", "pipelines.modeling.stamp_build_id",
        "--curated-namespace", f"{prefix}_cur",
    ]
    if applied_through:
        cmd.extend(["--applied-through", applied_through])
    if run_date:
        cmd.extend(["--run-date", run_date])
    return cmd


def default_command_runner(
    cmd: list[str],
    env: dict[str, str] | None = None,
    timeout: int | None = None,
) -> subprocess.CompletedProcess:
    if timeout is None:
        cmd_str = " ".join(cmd)
        if "dbt" in cmd or any("dbt" in arg for arg in cmd):
            timeout = 1800
        elif "spark-submit" in cmd or any("spark-submit" in arg for arg in cmd):
            timeout = 1800
        else:
            timeout = 600

    full_env = os.environ.copy()
    if env:
        full_env.update(env)

    try:
        return subprocess.run(
            cmd,
            env=full_env,
            check=True,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(
            f"Lệnh vượt quá thời gian chờ cho phép ({timeout}s): {' '.join(cmd)}"
        ) from exc


def read_fixture_watermark(catalog: Any, tables: list[str]) -> Any | None:
    try:
        from alpha_engine.iceberg_reader import _build_ids_in_history
        from pipelines.modeling.build_plan import Watermark
        from pipelines.modeling.stamp_build_id import (
            DATA_BUILD_ID_PROPERTY,
            RAW_APPLIED_THROUGH_PROPERTY,
            RAW_RUN_DATE_PROPERTY,
        )

        if not tables:
            return None

        per_table = [_build_ids_in_history(catalog.load_table(t)) for t in tables]
        common = set.intersection(*per_table)
        if not common:
            return None
        build_id = max(common)

        tbl = catalog.load_table(tables[0])
        if not hasattr(tbl, "metadata") or not tbl.metadata.snapshots:
            return None
        for snapshot in tbl.metadata.snapshots:
            props = snapshot.summary.additional_properties or {}
            if props.get(DATA_BUILD_ID_PROPERTY) == build_id:
                if RAW_APPLIED_THROUGH_PROPERTY not in props or RAW_RUN_DATE_PROPERTY not in props:
                    return None
                app_at = dt.datetime.fromisoformat(props[RAW_APPLIED_THROUGH_PROPERTY])
                if app_at.tzinfo is None:
                    app_at = app_at.replace(tzinfo=dt.timezone.utc)
                return Watermark(
                    applied_through=app_at,
                    run_date=dt.date.fromisoformat(props[RAW_RUN_DATE_PROPERTY]),
                )
    except Exception:
        return None
    return None


def plan_build_step(
    catalog: Any,
    prefix: str,
    run_date_str: str,
    allow_missing: set[tuple[str, str]] | None = None,
    incremental_config_path: Path | str = REPO_ROOT / "configs" / "curated" / "incremental.yaml",
    sources_config_path: Path | str = REPO_ROOT / "configs" / "sources" / "data_sources.yaml",
) -> dict[str, Any]:
    inc_cfg = yaml.safe_load(Path(incremental_config_path).read_text(encoding="utf-8"))
    src_cfg = yaml.safe_load(Path(sources_config_path).read_text(encoding="utf-8"))

    engine_tables = [f"{prefix}_cur.{t}" for t in inc_cfg["engine_tables"]]
    windows = build_window_vars(src_cfg)
    mart_endpoints = load_mart_endpoints(Path(incremental_config_path))
    watermark = read_fixture_watermark(catalog, engine_tables)

    try:
        raw_rows = read_load_log(catalog, table=f"{prefix}_raw.raw_load_log")
        raw_log_runs = to_runs(raw_rows)
    except Exception:
        raw_log_runs = []

    r_date = dt.date.fromisoformat(run_date_str)
    enabled = enabled_endpoints(src_cfg)
    missing_allowed = source_gate(
        runs=raw_log_runs,
        enabled=enabled,
        run_date=r_date,
        allow_missing=allow_missing or set(),
    )

    plan = plan_build(
        raw_log_runs,
        windows,
        mart_endpoints,
        watermark,
        r_date,
    )

    return {
        "run_date": run_date_str,
        "allow_missing": sorted(list(allow_missing or set())),
        "missing_allowed": missing_allowed,
        "recompute_from": plan.recompute_from.isoformat() if plan.recompute_from else None,
        "rewrite_floors": plan.rewrite_floors,
        "applied_through": plan.applied_through.isoformat() if plan.applied_through else None,
        "empty_warehouse": plan.empty_warehouse,
    }


def evaluate_build_plan(
    catalog: Any,
    prefix: str,
    run_date_str: str,
    allow_missing: set[tuple[str, str]] | None = None,
    incremental_config_path: Path | str = REPO_ROOT / "configs" / "curated" / "incremental.yaml",
    sources_config_path: Path | str = REPO_ROOT / "configs" / "sources" / "data_sources.yaml",
) -> dict[str, Any]:
    return plan_build_step(
        catalog=catalog,
        prefix=prefix,
        run_date_str=run_date_str,
        allow_missing=allow_missing,
        incremental_config_path=incremental_config_path,
        sources_config_path=sources_config_path,
    )


EXCLUDED_RAW_WRITE_TIME_COLUMNS = frozenset({
    "applied_at", "ingested_at", "loaded_at",
    "snap_before_target", "snap_before_unresolved", "snap_after_target", "snap_after_unresolved",
})


def to_polars_df(table_or_df: Any) -> pl.DataFrame:
    if isinstance(table_or_df, pl.DataFrame):
        return table_or_df
    if hasattr(table_or_df, "scan"):
        scan_res = table_or_df.scan()
        if hasattr(scan_res, "to_arrow"):
            return pl.from_arrow(scan_res.to_arrow())
        return pl.from_arrow(scan_res)
    if hasattr(table_or_df, "to_arrow"):
        return pl.from_arrow(table_or_df.to_arrow())
    if isinstance(table_or_df, pa.Table):
        return pl.from_arrow(table_or_df)
    return pl.DataFrame(table_or_df)


def assert_table_contents_equal(
    before: Any,
    after: Any,
    table_name: str = "",
    exclude_columns: frozenset[str] | set[str] | None = None,
) -> None:
    df_before = to_polars_df(before)
    df_after = to_polars_df(after)

    exclude = set(exclude_columns if exclude_columns is not None else EXCLUDED_RAW_WRITE_TIME_COLUMNS)

    cols_before = [c for c in df_before.columns if c not in exclude]
    cols_after = [c for c in df_after.columns if c not in exclude]

    if set(cols_before) != set(cols_after):
        only_before = sorted(set(cols_before) - set(cols_after))
        only_after = sorted(set(cols_after) - set(cols_before))
        raise RuntimeError(
            f"Bảng {table_name}: tập cột khác nhau sau khi chạy lại! "
            f"Chỉ có ở trước: {only_before}, chỉ có ở sau: {only_after}"
        )

    sorted_cols = sorted(cols_before)
    df_b = df_before.select(sorted_cols)
    df_a = df_after.select(sorted_cols)

    if sorted_cols:
        df_b = df_b.sort(sorted_cols)
        df_a = df_a.sort(sorted_cols)

    if df_b.equals(df_a):
        return

    len_b = len(df_b)
    len_a = len(df_a)
    diff_samples: list[str] = []
    min_len = min(len_b, len_a)
    for i in range(min_len):
        r_b = df_b.row(i)
        r_a = df_a.row(i)
        if r_b != r_a:
            diff_samples.append(
                f"  Dòng {i}: trước={dict(zip(sorted_cols, r_b))} != sau={dict(zip(sorted_cols, r_a))}"
            )
            if len(diff_samples) >= 5:
                break

    if len(diff_samples) < 5 and len_b != len_a:
        if len_b > len_a:
            for i in range(min_len, min(min_len + 5 - len(diff_samples), len_b)):
                diff_samples.append(f"  Dòng thừa ở 'trước' {i}: {dict(zip(sorted_cols, df_b.row(i)))}")
        else:
            for i in range(min_len, min(min_len + 5 - len(diff_samples), len_a)):
                diff_samples.append(f"  Dòng thừa ở 'sau' {i}: {dict(zip(sorted_cols, df_a.row(i)))}")

    diff_str = "\n".join(diff_samples) if diff_samples else "  (Lệch kiểu dữ liệu hoặc biểu diễn cột)"
    raise RuntimeError(
        f"Lệch nội dung bảng '{table_name}': số dòng trước={len_b}, sau={len_a}.\n"
        f"Mẫu khác biệt:\n{diff_str}"
    )


def execute_raw_crash_simulation(
    catalog: Any,
    prefix: str,
    landing_root: str,
    runner: Callable[[list[str], dict[str, str] | None], subprocess.CompletedProcess],
) -> dict[str, Any]:
    raw_ns = f"{prefix}_raw"
    tables_list = catalog.list_tables(raw_ns)
    raw_table_names: list[str] = []
    for item in tables_list:
        full_name = ".".join(item) if isinstance(item, tuple) else str(item)
        if not full_name.startswith(f"{raw_ns}."):
            full_name = f"{raw_ns}.{full_name}"
        raw_table_names.append(full_name)
    log_table_name = f"{raw_ns}.raw_load_log"
    if log_table_name not in raw_table_names:
        raw_table_names.append(log_table_name)
    raw_table_names = sorted(set(raw_table_names))

    contents_before: dict[str, pl.DataFrame] = {}
    for t_name in raw_table_names:
        tbl = catalog.load_table(t_name)
        contents_before[t_name] = to_polars_df(tbl)

    log_before = contents_before[log_table_name]
    r5_date_str = RUN_R5.run_date
    r5_log_before = None
    if "run_date" in log_before.columns:
        r5_log_before = log_before.filter(pl.col("run_date").cast(pl.String) == r5_date_str)
        if len(r5_log_before) == 0:
            raise RuntimeError(
                f"Ca RAW CRASH R5: raw_load_log trước khi xoá không có dòng nào của {r5_date_str}! "
                f"Ca kiểm thử chưa ở trạng thái đã chạy xong R5 lần 1."
            )

    stocks_table = f"{raw_ns}.raw_sharadar_stocks"
    stocks_rows = r5_log_before.filter(pl.col("target_table") == stocks_table).to_dicts() if r5_log_before is not None else []
    if len(stocks_rows) != 1:
        raise RuntimeError(f"Ca RAW CRASH R5: cần đúng một dòng sổ của {stocks_table}, thực tế {len(stocks_rows)}")

    log_tbl = catalog.load_table(log_table_name)
    log_tbl.delete(f"run_date = '{r5_date_str}' AND target_table = '{stocks_table}'")

    log_after_delete = to_polars_df(catalog.load_table(log_table_name))
    remaining_r5 = log_after_delete.filter(
        (pl.col("run_date").cast(pl.String) == r5_date_str) & (pl.col("target_table") == stocks_table)
    )
    if len(remaining_r5) > 0:
        raise RuntimeError(
            f"Ca RAW CRASH R5 thất bại: raw_load_log vẫn còn {len(remaining_r5)} dòng "
            f"với run_date = '{r5_date_str}' sau khi delete!"
        )

    intent_tbl = catalog.load_table(f"{raw_ns}.raw_apply_intent")
    intent_tbl.append(pa.Table.from_pylist(
        [{
            "target_table": stocks_table,
            "from_date": dt.date.fromisoformat(r5_date_str),
            "snap_target": stocks_rows[0].get("snap_before_target"),
            "snap_unresolved": stocks_rows[0].get("snap_before_unresolved"),
            "opened_at": dt.datetime.now(dt.timezone.utc),
            "reason": f"apply {stocks_table} from {r5_date_str}",
        }],
        schema=intent_tbl.schema().as_arrow(),
    ))

    cmd = build_raw_command(
        landing_root=landing_root,
        target_namespace=raw_ns,
        run_date=RUN_R5.run_date,
        contracts=get_run_contracts(RUN_R5),
    )
    runner(cmd, None)

    for t_name in raw_table_names:
        tbl = catalog.load_table(t_name)
        content_after = to_polars_df(tbl)
        assert_table_contents_equal(
            before=contents_before[t_name],
            after=content_after,
            table_name=t_name,
        )

    if r5_log_before is not None:
        log_after_rerun = to_polars_df(catalog.load_table(log_table_name))
        r5_log_after = log_after_rerun.filter(pl.col("run_date").cast(pl.String) == r5_date_str)
        if len(r5_log_after) != len(r5_log_before):
            raise RuntimeError(
                f"Ca RAW CRASH R5: raw_load_log sau khi chạy lại R5 có {len(r5_log_after)} dòng R5, "
                f"nhưng trước khi xoá có {len(r5_log_before)} dòng!"
            )
        assert_table_contents_equal(
            before=r5_log_before,
            after=r5_log_after,
            table_name=f"{log_table_name} (R5 entries)",
        )

    return {"status": "PASSED", "verified_tables": len(raw_table_names)}


def execute_rerun_decision_simulations(
    catalog: Any,
    prefix: str,
    landing_root: str,
    runner: Callable[[list[str], dict[str, str] | None], subprocess.CompletedProcess],
) -> dict[str, Any]:
    raw_ns = f"{prefix}_raw"
    tables_list = catalog.list_tables(raw_ns)
    raw_table_names: list[str] = []
    for item in tables_list:
        full_name = ".".join(item) if isinstance(item, tuple) else str(item)
        if not full_name.startswith(f"{raw_ns}."):
            full_name = f"{raw_ns}.{full_name}"
        raw_table_names.append(full_name)
    log_table_name = f"{raw_ns}.raw_load_log"
    if log_table_name not in raw_table_names:
        raw_table_names.append(log_table_name)
    raw_table_names = sorted(set(raw_table_names))

    contents_before: dict[str, pl.DataFrame] = {}
    for t_name in raw_table_names:
        tbl = catalog.load_table(t_name)
        contents_before[t_name] = to_polars_df(tbl)

    log_before = contents_before[log_table_name]
    r5_date_str = RUN_R5.run_date
    r5_log_before = None
    if "run_date" in log_before.columns:
        r5_log_before = log_before.filter(pl.col("run_date").cast(pl.String) == r5_date_str)
        if len(r5_log_before) == 0:
            raise RuntimeError(
                f"Ca RERUN R5: raw_load_log trước khi chạy lại không có dòng nào của {r5_date_str}! "
                f"Ca kiểm thử chưa ở trạng thái đã chạy xong R5 lần 1."
            )

    cmd_r5 = build_raw_command(
        landing_root=landing_root,
        target_namespace=raw_ns,
        run_date=RUN_R5.run_date,
        contracts=get_run_contracts(RUN_R5),
    )
    runner(cmd_r5, None)

    if r5_log_before is not None:
        log_after_r5 = to_polars_df(catalog.load_table(log_table_name))
        r5_log_after = log_after_r5.filter(pl.col("run_date").cast(pl.String) == r5_date_str)
        if len(r5_log_after) != len(r5_log_before):
            raise RuntimeError(
                f"Ca RERUN R5: raw_load_log sau khi chạy lại R5 có {len(r5_log_after)} dòng R5, "
                f"nhưng trước khi chạy lại có {len(r5_log_before)} dòng (không đúng một bộ dòng, bị nhân đôi hoặc thiếu)!"
            )
        assert_table_contents_equal(
            before=r5_log_before,
            after=r5_log_after,
            table_name=f"{log_table_name} (R5 entries)",
        )

    contents_after_r5: dict[str, pl.DataFrame] = {}
    for t_name in raw_table_names:
        tbl = catalog.load_table(t_name)
        content_after = to_polars_df(tbl)
        contents_after_r5[t_name] = content_after
        assert_table_contents_equal(
            before=contents_before[t_name],
            after=content_after,
            table_name=t_name,
        )

    cmd_r3 = build_raw_command(
        landing_root=landing_root,
        target_namespace=raw_ns,
        run_date=RUNS[3].run_date,
        contracts=get_run_contracts(RUNS[3]),
    )
    runner(cmd_r3, None)

    for t_name in raw_table_names:
        tbl = catalog.load_table(t_name)
        content_after_r3 = to_polars_df(tbl)
        assert_table_contents_equal(
            before=contents_after_r5[t_name],
            after=content_after_r3,
            table_name=t_name,
        )

    return {"rerun_r5": "PASSED", "rerun_r3": "PASSED", "verified_tables": len(raw_table_names)}


def execute_clashing_keys_simulation(
    catalog: Any,
    prefix: str,
    landing_dir: Path,
    runner: Callable[[list[str], dict[str, str] | None], subprocess.CompletedProcess],
    landing_root: str,
    bucket: str = DEFAULT_LANDING_BUCKET,
    s3_client: Any = None,
) -> dict[str, Any]:
    raw_ns = f"{prefix}_raw"
    stocks_table = f"{raw_ns}.raw_sharadar_stocks"
    intent_name = f"{raw_ns}.raw_apply_intent"

    def table_names() -> list[str]:
        names = [".".join(i) if isinstance(i, tuple) else str(i) for i in catalog.list_tables(raw_ns)]
        names = [n if n.startswith(f"{raw_ns}.") else f"{raw_ns}.{n}" for n in names]
        return sorted(n for n in set(names) if n != intent_name)

    def open_intents() -> pl.DataFrame:
        return to_polars_df(catalog.load_table(intent_name)).filter(pl.col("target_table") == stocks_table)

    contents_before = {n: to_polars_df(catalog.load_table(n)) for n in table_names()}

    clashing_dir = landing_dir.parent / "_landing_clashing"
    build_all_landing(clashing_dir, runs=[RUN_R5B])
    clashing_prefix = f"fixture-landing/{prefix}_clashing"
    upload_run_landing_to_minio(
        landing_dir=clashing_dir,
        run_spec=RUN_R5B,
        ns_prefix=f"{prefix}_clashing",
        bucket=bucket,
        s3_client=s3_client,
    )
    clashing_root = resolve_s3_landing_root(f"{prefix}_clashing", bucket=bucket)

    cmd_r5b = build_raw_command(
        landing_root=clashing_root,
        target_namespace=raw_ns,
        run_date=RUN_R5B.run_date,
        contracts=get_run_contracts(RUN_R5B),
    )

    failed = False
    clashing_output: list[str] = []
    try:
        proc = runner(cmd_r5b, None)
        if proc is not None and getattr(proc, "returncode", 0) != 0:
            failed = True
            for attr in ("stdout", "stderr"):
                val = getattr(proc, attr, None)
                if val:
                    clashing_output.append(val.decode("utf-8", errors="replace") if isinstance(val, bytes) else str(val))
    except Exception as exc:
        failed = True
        for err in (exc, getattr(exc, "__cause__", None), getattr(exc, "__context__", None)):
            if err is None:
                continue
            for attr in ("stdout", "stderr", "output"):
                val = getattr(err, attr, None)
                if val:
                    val_str = val.decode("utf-8", errors="replace") if isinstance(val, bytes) else str(val)
                    if val_str not in clashing_output:
                        clashing_output.append(val_str)
            if str(err) not in clashing_output:
                clashing_output.append(str(err))
    finally:
        try:
            delete_fixture_landing_prefix(clashing_prefix, bucket=bucket, s3_client=s3_client)
        except Exception:
            pass

    if not failed:
        raise RuntimeError("Ca CLASHING KEYS R5b thất bại: Lệnh không bị báo lỗi!")

    combined_err = "\n".join(clashing_output)
    if "same key, different content" not in combined_err:
        raise RuntimeError(
            f"Ca CLASHING KEYS R5b thất bại: Lệnh bị lỗi nhưng không chứa 'same key, different content'. Lỗi thực tế:\n{combined_err}"
        )

    if len(open_intents()) != 1:
        raise RuntimeError(f"Ca CLASHING KEYS R5b thất bại: sau lỗi phải còn đúng một ý định mở của {stocks_table}")

    runner(
        build_raw_command(
            landing_root=landing_root,
            target_namespace=raw_ns,
            run_date=RUN_R5.run_date,
            contracts=get_run_contracts(RUN_R5),
        ),
        None,
    )

    if len(open_intents()) != 0:
        raise RuntimeError(f"Ca CLASHING KEYS R5b thất bại: lượt phục hồi không đóng ý định của {stocks_table}")
    for name, before in contents_before.items():
        assert_table_contents_equal(
            before=before,
            after=to_polars_df(catalog.load_table(name)),
            table_name=name,
        )

    return {"clashing_keys_rejected": True, "recovered": True}


def execute_correction_landing_simulation(
    catalog: Any,
    prefix: str,
    landing_path: Path,
    runner: Callable[[list[str], dict[str, str] | None], subprocess.CompletedProcess],
    bucket: str = DEFAULT_LANDING_BUCKET,
    s3_client: Any = None,
) -> dict[str, Any]:
    snaps_before = collect_namespace_snapshots(catalog, prefix)

    corr_prefix = f"fixture-landing/{prefix}_correction"
    corr_ns = f"{prefix}_corr_raw"
    upload_run_landing_to_minio(
        landing_dir=landing_path,
        run_spec=RUN_R4_CORRECTION,
        ns_prefix=f"{prefix}_correction",
        bucket=bucket,
        s3_client=s3_client,
    )
    corr_root = resolve_s3_landing_root(f"{prefix}_correction", bucket=bucket)
    corr_cmd = build_raw_command(
        landing_root=corr_root,
        target_namespace=corr_ns,
        run_date=RUN_R4_CORRECTION.run_date,
        contracts=get_run_contracts(RUN_R4_CORRECTION),
    )

    try:
        runner(corr_cmd, None)

        log = to_polars_df(catalog.load_table(f"{corr_ns}.raw_load_log"))
        corr_rows = log.filter(
            (pl.col("run_date").cast(pl.String) == RUN_R4_CORRECTION.run_date)
            & (pl.col("mode") == "correction")
        )
        delivered = len(RUN_R4_CORRECTION.deliveries[("sharadar", "stocks")])
        stocks_rows = corr_rows.filter(pl.col("target_table").str.contains("raw_sharadar_stocks"))
        if len(stocks_rows) != 1 or stocks_rows["rows_delivered"].item() != delivered:
            raise RuntimeError(
                f"Ca CORRECTION R4 thất bại: raw_load_log phải có đúng một dòng stocks giao {delivered} dòng, "
                f"thực tế: {stocks_rows.to_dicts()}"
            )
    finally:
        delete_fixture_landing_prefix(corr_prefix, bucket=bucket, s3_client=s3_client)
        drop_fixture_namespace(catalog, corr_ns)

    snaps_after = collect_namespace_snapshots(catalog, prefix)
    for t in (t for t in snaps_before if t.startswith(f"{prefix}_raw.")):
        if snaps_before.get(t) != snaps_after.get(t):
            raise RuntimeError(
                f"Ca CORRECTION R4 thất bại: Bảng {t} của kho fixture bị đổi snapshot "
                f"({snaps_before.get(t)} != {snaps_after.get(t)})"
            )

    return {"correction_applied": True}


def run_stepwise(
    landing_dir: str | Path = DEFAULT_LANDING_DIR,
    ns_prefix: str = "fx",
    only_raw: bool = False,
    catalog: Any = None,
    runner: Callable[[list[str], dict[str, str] | None], subprocess.CompletedProcess] | None = None,
    runs: list[RunSpec] | None = None,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    bucket: str = DEFAULT_LANDING_BUCKET,
    s3_client: Any = None,
) -> dict[str, Any]:
    start_time = time.time()
    cmd_runner = runner or default_command_runner

    if catalog is None:
        from pyiceberg.catalog import load_catalog
        catalog = load_catalog("default")

    baseline_external = record_external_snapshots(catalog)

    rm_fn = (lambda c: cmd_runner(c, None)) if cmd_runner else None
    raw_ns, std_ns, cur_ns = setup_fixture_namespaces(catalog, ns_prefix, rm_runner=rm_fn)

    landing_path = Path(landing_dir).resolve()
    build_all_landing(landing_path)
    landing_root = resolve_s3_landing_root(ns_prefix, bucket=bucket)

    client = s3_client or get_s3_client()
    try:
        delete_fixture_landing_prefix(f"fixture-landing/{ns_prefix}", bucket=bucket, s3_client=client)
    except Exception:
        pass

    run_list = runs if runs is not None else RUNS
    runs_output: dict[str, Any] = {}

    for idx, run_spec in enumerate(run_list):
        if time.time() - start_time > timeout_seconds:
            raise TimeoutError(f"Quá thời gian thực thi cho phép ({timeout_seconds} giây)")

        run_name = f"R{idx}"
        r_date_str = run_spec.run_date
        timings: dict[str, float] = {}

        upload_run_landing_to_minio(
            landing_dir=landing_path,
            run_spec=run_spec,
            ns_prefix=ns_prefix,
            bucket=bucket,
            s3_client=client,
        )

        t0 = time.time()
        raw_cmd = build_raw_command(
            landing_root=landing_root,
            target_namespace=raw_ns,
            run_date=r_date_str,
        )
        cmd_runner(raw_cmd, None)

        special_results: dict[str, Any] = {}
        if run_name == "R4":
            corr_res = execute_correction_landing_simulation(
                catalog=catalog,
                prefix=ns_prefix,
                landing_path=landing_path,
                runner=cmd_runner,
                bucket=bucket,
                s3_client=client,
            )
            special_results["correction_applied"] = corr_res.get("correction_applied", False)

        timings["raw"] = round(time.time() - t0, 3)

        if run_name == "R5" and not only_raw:
            special_results["raw_crash"] = execute_raw_crash_simulation(catalog, ns_prefix, landing_root, cmd_runner)
            special_results["rerun_decisions"] = execute_rerun_decision_simulations(catalog, ns_prefix, landing_root, cmd_runner)
            special_results["clashing_keys"] = execute_clashing_keys_simulation(
                catalog, ns_prefix, landing_path, cmd_runner, landing_root, bucket=bucket, s3_client=client
            )

        if only_raw:
            runs_output[run_name] = {
                "run_date": r_date_str,
                "timings": timings,
                "snapshots": collect_namespace_snapshots(catalog, ns_prefix),
                "plan": None,
                "gate": None,
                "special_cases": special_results,
            }
            continue

        t0 = time.time()
        allow_missing = ALLOW_MISSING_BY_RUN.get(r_date_str, set())
        plan_dict = plan_build_step(
            catalog=catalog,
            prefix=ns_prefix,
            run_date_str=r_date_str,
            allow_missing=allow_missing,
        )
        timings["plan_build"] = round(time.time() - t0, 3)

        t0 = time.time()
        std_vars = (
            {}
            if plan_dict.get("empty_warehouse")
            else {"rewrite_floors": plan_dict["rewrite_floors"]}
        )
        dbt_std_vars = compute_dbt_vars(
            prefix=ns_prefix,
            extra_vars=std_vars,
        )
        vars_std_json = json.dumps(dbt_std_vars, ensure_ascii=False)
        std_select = ["standardize", "resource_type:seed", "source:raw", "path:tests"]
        std_exclude = [
            "path:seeds/curated_pit",
            "curated+",
            "assert_known_from_not_in_future",
            "assert_session_calendar_matches_price_days",
        ]
        cmd_std = build_dbt_command(
            prefix=ns_prefix,
            select=std_select,
            exclude=std_exclude,
            vars_json=vars_std_json,
        )
        cmd_runner(cmd_std, None)
        timings["standardize"] = round(time.time() - t0, 3)

        t0 = time.time()
        cur_vars = (
            {}
            if plan_dict.get("empty_warehouse")
            else {"recompute_from": plan_dict["recompute_from"]}
        )
        dbt_cur_vars = compute_dbt_vars(
            prefix=ns_prefix,
            extra_vars=cur_vars,
        )
        vars_cur_json = json.dumps(dbt_cur_vars, ensure_ascii=False)
        cur_select = list(CURATED_SELECT)
        cur_exclude = list(CURATED_EXCLUDE)
        cmd_cur = build_dbt_command(
            prefix=ns_prefix,
            select=cur_select,
            exclude=cur_exclude,
            vars_json=vars_cur_json,
        )
        cmd_runner(cmd_cur, None)
        timings["curated"] = round(time.time() - t0, 3)

        t0 = time.time()
        stamp_cmd = build_stamp_command(
            prefix=ns_prefix,
            applied_through=plan_dict.get("applied_through"),
            run_date=r_date_str,
        )
        cmd_runner(stamp_cmd, None)
        timings["stamp"] = round(time.time() - t0, 3)

        snapshots_after = collect_namespace_snapshots(catalog, ns_prefix)

        captures_dir = landing_path / "captures" / run_name
        captures_dir.mkdir(parents=True, exist_ok=True)
        captures: dict[str, str] = {}
        for tbl_name in snapshots_after:
            try:
                t_obj = catalog.load_table(tbl_name)
                df_tbl = to_polars_df(t_obj)
                p_file = captures_dir / f"{tbl_name}.parquet"
                df_tbl.write_parquet(p_file)
                captures[tbl_name] = str(p_file)
            except Exception:
                pass

        verify_external_snapshots(catalog, baseline_external)

        runs_output[run_name] = {
            "run_date": r_date_str,
            "timings": timings,
            "snapshots": snapshots_after,
            "captures": captures,
            "plan": plan_dict,
            "gate": {"reasons": [], "curated_vars": cur_vars},
            "special_cases": special_results,
        }

    runs_file = landing_path / "runs.json"
    result_data = {
        "mode": "stepwise",
        "ns_prefix": ns_prefix,
        "runs": runs_output,
        "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    runs_file.write_text(json.dumps(result_data, indent=2, ensure_ascii=False), encoding="utf-8")

    return result_data


def run_replay(
    landing_dir: str | Path = DEFAULT_LANDING_DIR,
    ns_prefix: str = "fx2",
    catalog: Any = None,
    runner: Callable[[list[str], dict[str, str] | None], subprocess.CompletedProcess] | None = None,
    runs: list[RunSpec] | None = None,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    bucket: str = DEFAULT_LANDING_BUCKET,
    s3_client: Any = None,
) -> dict[str, Any]:
    start_time = time.time()
    cmd_runner = runner or default_command_runner

    if catalog is None:
        from pyiceberg.catalog import load_catalog
        catalog = load_catalog("default")

    baseline_external = record_external_snapshots(catalog)

    rm_fn = (lambda c: cmd_runner(c, None)) if cmd_runner else None
    raw_ns, std_ns, cur_ns = setup_fixture_namespaces(catalog, ns_prefix, rm_runner=rm_fn)

    landing_path = Path(landing_dir).resolve()
    build_all_landing(landing_path)
    landing_root = resolve_s3_landing_root(ns_prefix, bucket=bucket)

    client = s3_client or get_s3_client()
    try:
        delete_fixture_landing_prefix(f"fixture-landing/{ns_prefix}", bucket=bucket, s3_client=client)
    except Exception:
        pass

    run_list = runs if runs is not None else RUNS
    raw_timings: dict[str, float] = {}

    for idx, run_spec in enumerate(run_list):
        if time.time() - start_time > timeout_seconds:
            raise TimeoutError(f"Quá thời gian cho phép ({timeout_seconds} giây)")

        run_name = f"R{idx}"
        upload_run_landing_to_minio(
            landing_dir=landing_path,
            run_spec=run_spec,
            ns_prefix=ns_prefix,
            bucket=bucket,
            s3_client=client,
        )
        t0 = time.time()
        raw_cmd = build_raw_command(
            landing_root=landing_root,
            target_namespace=raw_ns,
            run_date=run_spec.run_date,
        )
        cmd_runner(raw_cmd, None)

        raw_timings[run_name] = round(time.time() - t0, 3)

    t0_build = time.time()
    dbt_vars = compute_dbt_vars(prefix=ns_prefix)
    vars_json = json.dumps(dbt_vars, ensure_ascii=False)

    std_select = ["standardize", "resource_type:seed", "source:raw", "path:tests"]
    std_exclude = [
        "path:seeds/curated_pit",
        "curated+",
        "assert_known_from_not_in_future",
        "assert_session_calendar_matches_price_days",
    ]
    cmd_std = build_dbt_command(
        prefix=ns_prefix,
        select=std_select,
        exclude=std_exclude,
        vars_json=vars_json,
    )
    cmd_runner(cmd_std, None)

    cur_select = list(CURATED_SELECT)
    cur_exclude = list(CURATED_EXCLUDE)
    cmd_cur = build_dbt_command(
        prefix=ns_prefix,
        select=cur_select,
        exclude=cur_exclude,
        vars_json=vars_json,
    )
    cmd_runner(cmd_cur, None)

    stamp_cmd = build_stamp_command(prefix=ns_prefix, run_date=run_list[-1].run_date)
    cmd_runner(stamp_cmd, None)

    total_build_time = round(time.time() - t0_build, 3)

    snapshots = collect_namespace_snapshots(catalog, ns_prefix)

    verify_external_snapshots(catalog, baseline_external)

    result_data = {
        "mode": "replay",
        "ns_prefix": ns_prefix,
        "raw_timings": raw_timings,
        "full_build_time": total_build_time,
        "snapshots": snapshots,
        "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }

    runs_replay_file = landing_path / "runs_replay.json"
    runs_replay_file.write_text(json.dumps(result_data, indent=2, ensure_ascii=False), encoding="utf-8")

    return result_data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Runner phát lại fixture R0–R5 (Plan D5).")
    parser.add_argument(
        "--mode",
        choices=["stepwise", "replay"],
        required=True,
        help="Chế độ chạy: stepwise (nạp từng lượt R0..R5) hoặc replay (RAW R0..R5 rồi 1 full build ở cuối)",
    )
    parser.add_argument(
        "--landing",
        default=str(DEFAULT_LANDING_DIR),
        help=f"Thư mục chứa landing fixture (mặc định: {DEFAULT_LANDING_DIR})",
    )
    parser.add_argument(
        "--ns-prefix",
        default=None,
        help="Tiền tố namespace (mặc định: 'fx' cho stepwise, 'fx2' cho replay)",
    )
    parser.add_argument(
        "--only-raw",
        action="store_true",
        help="Chỉ chạy bước RAW, bỏ qua dbt và stamp (chỉ áp dụng cho stepwise)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"Thời gian tối đa (giây, mặc định: {DEFAULT_TIMEOUT_SECONDS})",
    )

    args = parser.parse_args(argv)

    ns_prefix = args.ns_prefix
    if ns_prefix is None:
        ns_prefix = "fx" if args.mode == "stepwise" else "fx2"

    if args.mode == "stepwise":
        res = run_stepwise(
            landing_dir=args.landing,
            ns_prefix=ns_prefix,
            only_raw=args.only_raw,
            timeout_seconds=args.timeout,
        )
        print(f"Stepwise hoàn tất: {len(res.get('runs', {}))} lượt chạy đã ghi vào {args.landing}/runs.json")
    else:
        res = run_replay(
            landing_dir=args.landing,
            ns_prefix=ns_prefix,
            timeout_seconds=args.timeout,
        )
        print(f"Replay hoàn tất: đã ghi vào {args.landing}/runs_replay.json")

    return 0


if __name__ == "__main__":
    sys.exit(main())
