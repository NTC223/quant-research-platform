#!/usr/bin/env python
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_BASELINE = "/data/sc/baseline-2026-10-15"
DEFAULT_LANDING_BACKUP = "/data/sc/landing-backup-2026-10-15"
DEFAULT_BUCKET = "lakehouse"
DEFAULT_CATALOG = "default"

WIPE_PREFIXES = ("landing/", "warehouse/")
BASELINE_REQUIRED_TABLES = (
    "curated_fields_price_daily",
    "curated_fields_vwap_daily",
    "curated_fields_fundamental_daily",
    "curated_fields_group_daily",
    "curated_fields_ratios_daily",
)


def _normalize_ns(ns: str | tuple[str, ...]) -> str:
    if isinstance(ns, tuple):
        return ".".join(ns) if len(ns) > 1 else ns[0]
    return str(ns)


def _normalize_table_id(tbl: str | tuple[str, ...], default_ns: str = "") -> str:
    if isinstance(tbl, tuple):
        return ".".join(tbl)
    tbl_str = str(tbl)
    if "." not in tbl_str and default_ns:
        return f"{default_ns}.{tbl_str}"
    return tbl_str


def get_landing_stats_minio(bucket: str, prefix: str = "landing/", s3_client=None) -> tuple[int, int]:
    if s3_client is None:
        from pipelines.landing.object_store import make_s3_client
        s3_client = make_s3_client()

    count = 0
    total_bytes = 0
    paginator = s3_client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            count += 1
            total_bytes += int(item.get("Size", 0))
    return count, total_bytes


def get_landing_stats_local(backup_dir: Path | str) -> tuple[int, int]:
    path = Path(backup_dir)
    if not path.exists() or not path.is_dir():
        return 0, 0
    count = 0
    total_bytes = 0
    for p in path.rglob("*"):
        if p.is_file():
            count += 1
            total_bytes += p.stat().st_size
    return count, total_bytes


def count_parquet_rows(directory: Path) -> int:
    import pyarrow.parquet as pq

    total = 0
    parquet_files = list(directory.rglob("*.parquet"))
    for pf in parquet_files:
        meta = pq.read_metadata(pf)
        total += meta.num_rows
    return total


def _extract_expected_records_from_inventory(inventory: dict[str, Any], table_name: str) -> int | None:
    tables_data = inventory.get("tables", {})

    candidates: list[dict[str, Any]] = []
    if isinstance(tables_data, dict):
        for k, v in tables_data.items():
            k_str = ".".join(k) if isinstance(k, (tuple, list)) else str(k)
            if k_str == table_name:
                if isinstance(v, dict):
                    candidates.append(v)
    elif isinstance(tables_data, list):
        for item in tables_data:
            if isinstance(item, dict):
                ident = item.get("identifier") or item.get("table") or item.get("name", "")
                ident_str = ".".join(ident) if isinstance(ident, (tuple, list)) else str(ident)
                if ident_str == table_name:
                    candidates.append(item)

    for cand in candidates:
        for key in ("total-records", "total_records", "rows", "num_rows"):
            if key in cand and cand[key] is not None:
                return int(cand[key])
        summary = cand.get("summary")
        if isinstance(summary, dict) and "total-records" in summary:
            return int(summary["total-records"])

    return None


def check_prerequisites(
    catalog,
    s3_client,
    baseline_dir: Path | str,
    landing_backup_dir: Path | str,
    bucket: str = DEFAULT_BUCKET,
) -> None:
    baseline_path = Path(baseline_dir)
    backup_path = Path(landing_backup_dir)

    inventory_file = baseline_path / "inventory.json"
    if not inventory_file.is_file():
        raise ValueError(f"Thiếu inventory: file {inventory_file} không tồn tại.")

    try:
        with inventory_file.open("r", encoding="utf-8") as f:
            inventory = json.load(f)
    except Exception as exc:
        raise ValueError(f"Không thể đọc inventory {inventory_file}: {exc}") from exc

    for req_tbl in BASELINE_REQUIRED_TABLES:
        candidate_dirs = [
            baseline_path / req_tbl,
            baseline_path / f"curated.{req_tbl}",
            baseline_path / "curated" / req_tbl,
        ]
        target_dir = next((d for d in candidate_dirs if d.is_dir()), None)
        if target_dir is None:
            raise ValueError(f"Parquet mốc so thiếu dữ liệu: không tìm thấy thư mục cho bảng {req_tbl}.")

        parquet_files = list(target_dir.rglob("*.parquet"))
        if not parquet_files:
            raise ValueError(f"Parquet mốc so thiếu file .parquet cho bảng {req_tbl}.")

        actual_rows = count_parquet_rows(target_dir)

        full_tbl_name = f"curated.{req_tbl}"
        expected_rows = _extract_expected_records_from_inventory(inventory, full_tbl_name)

        if expected_rows is None:
            raise ValueError(
                f"inventory.json thiếu thông tin bảng hoặc total-records cho bảng {req_tbl}."
            )

        if actual_rows != expected_rows:
            raise ValueError(
                f"Parquet mốc so không đủ số dòng (lệch dòng) cho bảng {req_tbl}: "
                f"parquet có {actual_rows} dòng, mốc so inventory có {expected_rows} dòng."
            )

    if not backup_path.exists() or not backup_path.is_dir():
        raise ValueError(f"Thiếu bản sao landing: thư mục {backup_path} không tồn tại.")

    local_count, local_bytes = get_landing_stats_local(backup_path)
    minio_count, minio_bytes = get_landing_stats_minio(bucket, prefix="landing/", s3_client=s3_client)

    if minio_count > 0 and local_count == 0:
        raise ValueError(f"Thiếu bản sao landing: thư mục {backup_path} không có file nào.")

    if local_count != minio_count:
        raise ValueError(
            f"Lệch số object bản sao landing: local={local_count}, minio={minio_count}."
        )

    if local_bytes != minio_bytes:
        raise ValueError(
            f"Lệch tổng byte bản sao landing: local={local_bytes}, minio={minio_bytes}."
        )

    all_ns = [_normalize_ns(ns) for ns in catalog.list_namespaces()]

    if "default" in all_ns:
        default_tables = catalog.list_tables("default")

        for tbl in default_tables:
            tbl_id = _normalize_table_id(tbl, default_ns="default")
            table_obj = catalog.load_table(tbl)
            location = table_obj.location() if callable(getattr(table_obj, "location", None)) else getattr(table_obj, "location", "")
            if not location and hasattr(table_obj, "metadata"):
                location = getattr(table_obj.metadata, "location", "")
            if not location:
                raise ValueError(
                    f"Không thể xác định location của bảng {tbl_id} trong namespace default."
                )

            norm_location = location.rstrip("/") + "/" if location else ""
            for prefix in WIPE_PREFIXES:
                if f"/{prefix}" in norm_location or norm_location.startswith(prefix):
                    raise ValueError(
                        f"Bảng ở default có location nằm dưới tiền tố sẽ xoá: {tbl_id} trỏ tới {location}."
                    )


def build_plan(catalog, bucket: str = DEFAULT_BUCKET) -> dict[str, Any]:
    raw_namespaces = catalog.list_namespaces()
    namespaces_to_drop = []
    for ns in raw_namespaces:
        ns_str = _normalize_ns(ns)
        if ns_str != "default":
            namespaces_to_drop.append(ns_str)
    namespaces_to_drop.sort()

    tables_to_drop = []
    for ns_str in namespaces_to_drop:
        tbls = catalog.list_tables(ns_str)
        for tbl in tbls:
            tbl_id = _normalize_table_id(tbl, default_ns=ns_str)
            tables_to_drop.append(tbl_id)
    tables_to_drop.sort()

    minio_prefixes_to_delete = sorted(list(WIPE_PREFIXES))

    return {
        "tables_to_drop": tables_to_drop,
        "namespaces_to_drop": namespaces_to_drop,
        "minio_prefixes_to_delete": minio_prefixes_to_delete,
        "bucket": bucket,
    }


def compute_token(plan: dict[str, Any]) -> str:
    canonical = {
        "bucket": plan.get("bucket", DEFAULT_BUCKET),
        "minio_prefixes_to_delete": sorted(plan["minio_prefixes_to_delete"]),
        "namespaces_to_drop": sorted(plan["namespaces_to_drop"]),
        "tables_to_drop": sorted(plan["tables_to_drop"]),
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def generate_plan_and_token(
    catalog,
    s3_client,
    baseline_dir: Path | str,
    landing_backup_dir: Path | str,
    bucket: str = DEFAULT_BUCKET,
) -> tuple[dict[str, Any], str]:
    check_prerequisites(
        catalog=catalog,
        s3_client=s3_client,
        baseline_dir=baseline_dir,
        landing_backup_dir=landing_backup_dir,
        bucket=bucket,
    )
    plan = build_plan(catalog=catalog, bucket=bucket)
    token = compute_token(plan)
    return plan, token


def execute_wipe(
    plan: dict[str, Any],
    token: str,
    confirm_token: str,
    catalog,
    rm_runner: Callable[[list[str]], None] | None = None,
) -> None:
    if not confirm_token:
        raise ValueError("Chế độ --execute yêu cầu --confirm-token <token>.")

    if confirm_token != token:
        raise ValueError(
            f"Token xác nhận không khớp kế hoạch hiện tại. Mong đợi: {token}, nhận: {confirm_token}"
        )

    for tbl_id in plan["tables_to_drop"]:
        catalog.drop_table(tbl_id)

    for ns in plan["namespaces_to_drop"]:
        if hasattr(catalog, "_client"):
            try:
                with catalog._client as cl:
                    for tbl_name in cl.get_all_tables(db_name=ns):
                        try:
                            cl.drop_table(dbname=ns, name=tbl_name, deleteData=False)
                        except Exception as exc:
                            print(f"Cảnh báo: không thể drop table/view '{tbl_name}' trong HMS namespace '{ns}': {exc}")
            except Exception as exc:
                print(f"Cảnh báo: không thể kết nối hoặc dọn HMS client cho namespace '{ns}': {exc}")

        catalog.drop_namespace(ns)

    bucket = plan.get("bucket", "")
    if not bucket or not str(bucket).strip():
        raise ValueError(f"Bucket MinIO không được để rỗng: {bucket!r}")
    for prefix in plan.get("minio_prefixes_to_delete", []):
        if not bucket or not str(bucket).strip():
            raise ValueError(f"Bucket MinIO không được để rỗng: {bucket!r}")
        if prefix not in ("landing/", "warehouse/"):
            raise ValueError(
                f"Tiền tố MinIO không nằm trong whitelist ('landing/', 'warehouse/'): {prefix!r}"
            )
        cmd = [
            "docker",
            "exec",
            "minio",
            "mc",
            "rm",
            "--recursive",
            "--force",
            f"local/{bucket}/{prefix}",
        ]
        if rm_runner is not None:
            rm_runner(cmd)
        else:
            subprocess.run(cmd, check=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Lập kế hoạch (dry-run) và thực thi xoá kho lakehouse (Plan D2)."
    )
    parser.add_argument(
        "--plan",
        action="store_true",
        default=True,
        help="Lập kế hoạch và in token xác nhận (mặc định, dry-run).",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        default=False,
        help="Thực thi xoá kho thật (yêu cầu --confirm-token).",
    )
    parser.add_argument(
        "--confirm-token",
        type=str,
        default="",
        help="Token sha256 xác nhận kế hoạch (bắt buộc khi dùng --execute).",
    )
    parser.add_argument(
        "--baseline",
        type=str,
        default=DEFAULT_BASELINE,
        help=f"Đường dẫn thư mục mốc so Parquet và inventory.json (mặc định: {DEFAULT_BASELINE}).",
    )
    parser.add_argument(
        "--landing-backup",
        type=str,
        default=DEFAULT_LANDING_BACKUP,
        help=f"Đường dẫn thư mục bản sao landing cục bộ (mặc định: {DEFAULT_LANDING_BACKUP}).",
    )
    parser.add_argument(
        "--bucket",
        type=str,
        default=DEFAULT_BUCKET,
        help=f"Tên bucket MinIO (mặc định: {DEFAULT_BUCKET}).",
    )
    parser.add_argument(
        "--catalog",
        type=str,
        default=DEFAULT_CATALOG,
        help=f"Tên catalog PyIceberg (mặc định: {DEFAULT_CATALOG}).",
    )

    args = parser.parse_args(argv)

    is_execute = args.execute

    from pyiceberg.catalog import load_catalog
    from pipelines.landing.object_store import make_s3_client

    catalog = load_catalog(args.catalog)
    s3_client = make_s3_client()

    plan, token = generate_plan_and_token(
        catalog=catalog,
        s3_client=s3_client,
        baseline_dir=args.baseline,
        landing_backup_dir=args.landing_backup,
        bucket=args.bucket,
    )

    print("=== Kế hoạch xoá Lakehouse ===")
    print(f"Bucket: {plan['bucket']}")
    print(f"Namespaces sẽ xoá ({len(plan['namespaces_to_drop'])}):")
    for ns in plan["namespaces_to_drop"]:
        print(f"  - {ns}")
    print(f"Bảng sẽ bỏ đăng ký khỏi catalog ({len(plan['tables_to_drop'])}):")
    for tbl in plan["tables_to_drop"]:
        print(f"  - {tbl}")
    print(f"Tiền tố MinIO sẽ xoá ({len(plan['minio_prefixes_to_delete'])}):")
    for prefix in plan["minio_prefixes_to_delete"]:
        print(f"  - local/{plan['bucket']}/{prefix}")
    print(f"Token kế hoạch: {token}")

    if is_execute:
        print("\nĐang thực thi xoá kho theo kế hoạch...")
        execute_wipe(
            plan=plan,
            token=token,
            confirm_token=args.confirm_token,
            catalog=catalog,
        )
        print("Xoá kho hoàn tất thành công.")
    else:
        print("\nChế độ dry-run (--plan). Không có thay đổi nào được thực hiện.")
        print(
            f"Để thực thi, chạy lại lệnh với:\n"
            f"  --execute --confirm-token {token} --baseline {args.baseline} --landing-backup {args.landing_backup}"
        )


if __name__ == "__main__":
    main()
