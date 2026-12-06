from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import date
from typing import Any, Iterable

BUCKET = "lakehouse"
ROOT = "warehouse"
OLD_PREFIX = f"{ROOT}/_old_"

_MARKER_RE = re.compile(r"^landing/(?P<source>[^/]+)/(?P<endpoint>[^/]+)/dt=(?P<date>\d{4}-\d{2}-\d{2})/.*_SUCCESS\.json$")


def landing_runs(keys: Iterable[str]) -> set[tuple[str, str, date]]:
    runs = set()
    for key in keys:
        m = _MARKER_RE.match(key)
        if m:
            runs.add((m["source"], m["endpoint"], date.fromisoformat(m["date"])))
    return runs


def _logged(log_rows: Iterable[dict[str, Any]]) -> set[tuple[str, str, date]]:
    def _as_date(v: Any) -> date:
        return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])

    return {(r["source"], r["endpoint"], _as_date(r["run_date"])) for r in log_rows}


def runs_missing_from_landing(
    log_rows: Iterable[dict[str, Any]], landing: set[tuple[str, str, date]]
) -> set[tuple[str, str, date]]:
    return _logged(log_rows) - landing


def runs_not_in_log(
    log_rows: Iterable[dict[str, Any]], landing: set[tuple[str, str, date]]
) -> set[tuple[str, str, date]]:
    return landing - _logged(log_rows)


def _strip_scheme(location: str) -> str:
    return re.sub(r"^[a-z0-9]+://", "", location)


def location_violations(tables: list[tuple[str, str]], bucket: str = BUCKET, root: str = ROOT) -> list[str]:
    bad = []
    for identifier, location in tables:
        ns = identifier.split(".")[0]
        if not _strip_scheme(location).startswith(f"{bucket}/{root}/{ns}.db/"):
            bad.append(f"{identifier} -> {location}")
    return bad


def _list_keys(s3, bucket: str, prefix: str) -> list[str]:
    keys: list[str] = []
    token = None
    while True:
        kwargs = {"Bucket": bucket, "Prefix": prefix}
        if token:
            kwargs["ContinuationToken"] = token
        page = s3.list_objects_v2(**kwargs)
        keys.extend(o["Key"] for o in page.get("Contents", []))
        if not page.get("IsTruncated"):
            return keys
        token = page["NextContinuationToken"]


def move_prefix(s3, bucket: str, src: str, dst: str) -> int:
    if _list_keys(s3, bucket, dst):
        raise RuntimeError(f"{bucket}/{dst} đã có object -- không ghi đè (lượt dời trước còn dở?)")
    keys = _list_keys(s3, bucket, src)
    for key in keys:
        s3.copy_object(Bucket=bucket, Key=dst + key[len(src):], CopySource={"Bucket": bucket, "Key": key})
        s3.delete_object(Bucket=bucket, Key=key)
    return len(keys)


def delete_prefix(s3, bucket: str, prefix: str) -> int:
    if not prefix.startswith(OLD_PREFIX):
        raise ValueError(f"chỉ xoá được dưới {OLD_PREFIX}*, nhận {prefix!r}")
    keys = _list_keys(s3, bucket, prefix)
    for key in keys:
        s3.delete_object(Bucket=bucket, Key=key)
    return len(keys)


def _default_catalog():
    from pyiceberg.catalog import load_catalog

    return load_catalog("default")


def _default_s3():
    import boto3

    return boto3.client("s3", endpoint_url=os.environ["AWS_ENDPOINT_URL"])


def _tables(catalog, namespaces: list[str]) -> list[tuple[str, str]]:
    out = []
    for ns in namespaces:
        for ident in catalog.list_tables(ns):
            name = ".".join(ident)
            out.append((name, catalog.load_table(name).location()))
    return out


def main(argv: list[str] | None = None, *, catalog=None, s3=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipelines.ops.warehouse_reset")
    parser.add_argument("cmd", choices=["audit", "drop", "move", "purge-old"])
    parser.add_argument("--namespaces", required=True, help="danh sách cách nhau bởi dấu phẩy")
    parser.add_argument("--execute", action="store_true", help="drop: thực sự bỏ đăng ký (mặc định chỉ liệt kê)")
    args = parser.parse_args(argv)
    namespaces = [n.strip() for n in args.namespaces.split(",") if n.strip()]

    if args.cmd in ("audit", "drop"):
        catalog = catalog if catalog is not None else _default_catalog()
    if args.cmd in ("audit", "move", "purge-old"):
        s3 = s3 if s3 is not None else _default_s3()

    if args.cmd == "audit":
        landing = landing_runs(_list_keys(s3, BUCKET, "landing/"))
        latest = max((d for _, _, d in landing), default=None)
        print(f"landing: {len(landing)} lượt giao, run_date lớn nhất {latest}")
        rows = catalog.load_table("raw.raw_load_log").scan().to_arrow().to_pylist()
        missing = sorted(runs_missing_from_landing(rows, landing))
        print(f"raw_load_log: {len(rows)} dòng; lượt không còn trên landing: {len(missing)}")
        for item in missing:
            print(f"  missing {item[0]}.{item[1]} {item[2]}")
        extra = sorted(runs_not_in_log(rows, landing))
        print(f"lượt trên landing mà kho cũ chưa áp (dựng lại sẽ áp thêm): {len(extra)}")
        for item in extra:
            print(f"  extra {item[0]}.{item[1]} {item[2]}")
        return 3 if missing else 0

    if args.cmd == "drop":
        tables = _tables(catalog, namespaces)
        for name, location in tables:
            print(f"{name}\t{location}")
        bad = location_violations(tables)
        if bad:
            for line in bad:
                print(f"VI PHẠM location: {line}", file=sys.stderr)
            return 2
        print(f"{len(tables)} bảng, 0 vi phạm location")
        if not args.execute:
            return 0
        for name, _ in tables:
            catalog.drop_table(name)
        for ns in namespaces:
            catalog.drop_namespace(ns)
        print(f"đã bỏ đăng ký {len(tables)} bảng, {len(namespaces)} namespace (không purge)")
        return 0

    for ns in namespaces:
        if args.cmd == "move":
            n = move_prefix(s3, BUCKET, f"{ROOT}/{ns}.db/", f"{OLD_PREFIX}{ns}.db/")
            print(f"move {ns}: {n} object -> {OLD_PREFIX}{ns}.db/")
        else:
            n = delete_prefix(s3, BUCKET, f"{OLD_PREFIX}{ns}.db/")
            print(f"purge-old {ns}: xoá {n} object")
    return 0


if __name__ == "__main__":
    sys.exit(main())
