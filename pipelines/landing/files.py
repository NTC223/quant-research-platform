from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from pipelines.landing.object_store import make_s3_client, write_local_json, write_minio_json

SUCCESS_NAME = "_SUCCESS.json"
_TARGETS = {"local", "minio", "both"}


def _check_target(write_target: str) -> None:
    if write_target not in _TARGETS:
        raise ValueError(f"Unsupported write target: {write_target}")


def endpoint_prefix(prefix: str, source: str, endpoint: str) -> str:
    return f"{prefix}/{source}/{endpoint}/"


def mode_prefix(prefix: str, source: str, endpoint: str, run_date: str, mode: str, slot_id: str | None = None) -> str:
    if slot_id is not None:
        return f"{prefix}/{source}/{endpoint}/dt={run_date}/slot={slot_id}/{mode}/"
    return f"{prefix}/{source}/{endpoint}/dt={run_date}/{mode}/"


def build_file_key(prefix: str, source: str, endpoint: str, run_date: str, mode: str, name: str, slot_id: str | None = None) -> str:
    return mode_prefix(prefix, source, endpoint, run_date, mode, slot_id=slot_id) + name


def put_file(write_target: str, landing_root: str, bucket: str, key: str, local_path: str, content_type: str) -> str:
    _check_target(write_target)
    written = ""
    if write_target in {"local", "both"}:
        destination = Path(landing_root) / key
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(local_path, destination)
        written = str(destination)
    if write_target in {"minio", "both"}:
        make_s3_client().upload_file(str(local_path), bucket, key, ExtraArgs={"ContentType": content_type})
        written = f"s3://{bucket}/{key}"
    return written


def put_json(write_target: str, landing_root: str, bucket: str, key: str, data: dict[str, Any]) -> str:
    _check_target(write_target)
    written = ""
    if write_target in {"local", "both"}:
        written = write_local_json(root=landing_root, object_key=key, data=data)
    if write_target in {"minio", "both"}:
        written = write_minio_json(bucket=bucket, object_key=key, data=data)
    return written


def list_keys(write_target: str, landing_root: str, bucket: str, prefix: str) -> list[str]:
    _check_target(write_target)
    if write_target in {"local", "both"}:
        root = Path(landing_root)
        base = root / prefix
        if not base.is_dir():
            return []
        return sorted(path.relative_to(root).as_posix() for path in base.rglob("*") if path.is_file())
    keys: list[str] = []
    paginator = make_s3_client().get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        keys.extend(item["Key"] for item in page.get("Contents", []))
    return sorted(keys)


def read_json(write_target: str, landing_root: str, bucket: str, key: str) -> dict[str, Any]:
    _check_target(write_target)
    if write_target in {"local", "both"}:
        return json.loads((Path(landing_root) / key).read_text(encoding="utf-8"))
    body = make_s3_client().get_object(Bucket=bucket, Key=key)["Body"].read()
    return json.loads(body.decode("utf-8"))


def _success_first(keys: list[str]) -> list[str]:
    return sorted(keys, key=lambda key: (not key.endswith("/" + SUCCESS_NAME), key))


def delete_prefix(write_target: str, landing_root: str, bucket: str, prefix: str) -> int:
    _check_target(write_target)
    deleted = 0
    if write_target in {"local", "both"}:
        root = Path(landing_root)
        for key in _success_first(list_keys("local", landing_root, bucket, prefix)):
            (root / key).unlink()
            deleted += 1
    if write_target in {"minio", "both"}:
        client = make_s3_client()
        remote_keys = _success_first(list_keys("minio", landing_root, bucket, prefix))
        for key in remote_keys:
            client.delete_object(Bucket=bucket, Key=key)
        if write_target == "minio":
            deleted = len(remote_keys)
    return deleted
