#!/usr/bin/env python
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

LANDING_PREFIX = "landing/sharadar/"
TABLE_PREFIXES = ("raw_sharadar_",)


def classify(landing_keys: list[str], table_names: list[str]) -> dict[str, list[str]]:
    return {
        "landing_objects": sorted(key for key in landing_keys if key.startswith(LANDING_PREFIX)),
        "tables": sorted(name for name in table_names if name.startswith(TABLE_PREFIXES)),
    }


def _list_landing_keys(bucket: str) -> list[str]:
    from pipelines.landing.object_store import make_s3_client

    keys: list[str] = []
    paginator = make_s3_client().get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=LANDING_PREFIX):
        keys.extend(item["Key"] for item in page.get("Contents", []))
    return keys


def _list_raw_tables() -> list[str]:
    from pyiceberg.catalog import load_catalog

    catalog = load_catalog("default")
    return [identifier[-1] for identifier in catalog.list_tables("raw")]


def main() -> None:
    parser = argparse.ArgumentParser(description="Liệt kê dữ liệu Sharadar trong lakehouse (không xoá).")
    parser.add_argument("--bucket", default="lakehouse")
    parser.add_argument("--skip-tables", action="store_true", help="Bỏ qua catalog Iceberg (khi Hive Metastore không chạy).")
    args = parser.parse_args()

    if not os.getenv("AWS_ENDPOINT_URL"):
        raise SystemExit("AWS_ENDPOINT_URL chưa được đặt -- chạy `set -a && . ./.env && set +a` trước.")
    result = classify(_list_landing_keys(args.bucket), [] if args.skip_tables else _list_raw_tables())

    print(f"Object landing: {len(result['landing_objects'])} dưới s3://{args.bucket}/{LANDING_PREFIX}")
    for key in result["landing_objects"]:
        print(f"  {key}")
    print(f"Bảng Iceberg: {len(result['tables'])}")
    for name in result["tables"]:
        print(f"  lakehouse.raw.{name}")


if __name__ == "__main__":
    main()
