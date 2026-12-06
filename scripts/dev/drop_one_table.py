#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys
from typing import Any, Callable
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_BUCKET = "lakehouse"
DEFAULT_CATALOG = "default"


def normalize_table_id(tbl: str | tuple[str, ...], default_ns: str = "") -> str:
    if isinstance(tbl, tuple):
        return ".".join(tbl)
    tbl_str = str(tbl)
    if "." not in tbl_str and default_ns:
        return f"{default_ns}.{tbl_str}"
    return tbl_str


def parse_location_prefix(location: str, bucket: str = DEFAULT_BUCKET) -> str:
    loc = location.strip()
    if loc.startswith("s3a://") or loc.startswith("s3://"):
        parsed = urlparse(loc)
        prefix = parsed.path.lstrip("/")
        return prefix
    elif loc.startswith("http://") or loc.startswith("https://"):
        parsed = urlparse(loc)
        path_parts = parsed.path.strip("/").split("/")
        if path_parts and path_parts[0] == bucket:
            return "/".join(path_parts[1:])
        return parsed.path.lstrip("/")
    else:
        loc_clean = loc.lstrip("/")
        if loc_clean.startswith(f"{bucket}/"):
            return loc_clean[len(bucket) + 1 :]
        return loc_clean


def check_location_safety(
    target_table_id: str | tuple[str, ...],
    catalog: Any,
) -> tuple[str, dict[str, str]]:
    target_id_str = normalize_table_id(target_table_id)
    target_table = catalog.load_table(target_table_id)
    target_loc = target_table.location().rstrip("/")
    if not target_loc:
        raise ValueError(f"Bảng '{target_id_str}' có location rỗng: {target_loc!r}")

    prefix = parse_location_prefix(target_loc).strip("/")
    if not prefix:
        raise ValueError(f"Tiền tố MinIO rỗng: bảng '{target_id_str}' có location '{target_loc}' không có đường dẫn bảng.")
    if prefix in ("warehouse", "landing", "default"):
        raise ValueError(
            f"Tiền tố MinIO '{prefix}' là thư mục kho chung ('{target_loc}'), từ chối vì quá rộng."
        )

    target_prefix_dir = target_loc + "/"

    other_locations: dict[str, str] = {}
    try:
        namespaces = catalog.list_namespaces()
    except Exception as exc:
        raise RuntimeError(f"Không thể liệt kê namespaces trong catalog: {exc}") from exc

    if hasattr(catalog, "_client"):
        for ns in namespaces:
            ns_str = ns[0] if isinstance(ns, tuple) else str(ns)
            table_objs: dict[str, Any] = {}
            try:
                with catalog._client as cl:
                    all_names = cl.get_all_tables(db_name=ns_str)
                    for name in all_names:
                        tbl_id_str = f"{ns_str}.{name}"
                        if tbl_id_str == target_id_str:
                            continue
                        try:
                            hms_tbl = cl.get_table(dbname=ns_str, tbl_name=name)
                        except Exception as exc:
                            raise RuntimeError(
                                f"Không thể lấy thông tin bảng/view '{tbl_id_str}' từ HMS: {exc}"
                            ) from exc
                        table_objs[name] = hms_tbl
            except Exception as exc:
                if isinstance(exc, RuntimeError):
                    raise
                raise RuntimeError(
                    f"Không thể liệt kê bảng/view trong namespace '{ns_str}' qua HMS client: {exc}"
                ) from exc

            for name, hms_tbl in table_objs.items():
                tbl_id_str = f"{ns_str}.{name}"
                loc = None
                try:
                    other_tbl = catalog.load_table((ns_str, name))
                    loc = other_tbl.location()
                except Exception:
                    pass
                if not loc:
                    if getattr(hms_tbl, "sd", None) and getattr(hms_tbl.sd, "location", None):
                        loc = hms_tbl.sd.location
                    elif getattr(hms_tbl, "parameters", None) and "metadata_location" in hms_tbl.parameters:
                        m_loc = hms_tbl.parameters["metadata_location"]
                        loc = m_loc.rsplit("/metadata", 1)[0] if "/metadata" in m_loc else m_loc.rsplit("/", 1)[0]
                if loc:
                    other_locations[tbl_id_str] = loc.rstrip("/")
    else:
        for ns in namespaces:
            ns_str = ns[0] if isinstance(ns, tuple) else str(ns)
            try:
                tables = catalog.list_tables(ns)
            except Exception as exc:
                raise RuntimeError(f"Không thể liệt kê bảng trong namespace '{ns_str}': {exc}") from exc

            views = []
            if hasattr(catalog, "list_views"):
                try:
                    views = catalog.list_views(ns)
                except NotImplementedError:
                    pass
                except Exception as exc:
                    raise RuntimeError(f"Không thể liệt kê view trong namespace '{ns_str}': {exc}") from exc

            for tbl in list(tables) + list(views):
                tbl_id_str = normalize_table_id(tbl)
                if tbl_id_str == target_id_str:
                    continue
                try:
                    if hasattr(catalog, "load_view") and tbl in views:
                        other_tbl = catalog.load_view(tbl)
                    else:
                        other_tbl = catalog.load_table(tbl)
                    other_loc = other_tbl.location().rstrip("/")
                except Exception as exc:
                    raise RuntimeError(f"Không thể tải bảng/view '{tbl_id_str}': {exc}") from exc
                other_locations[tbl_id_str] = other_loc

    for tbl_id_str, other_loc in other_locations.items():
        other_prefix_dir = other_loc + "/"
        if other_loc == target_loc:
            raise ValueError(
                f"Location trùng: bảng '{target_id_str}' có location '{target_loc}' "
                f"trùng với bảng '{tbl_id_str}'."
            )
        if other_loc.startswith(target_prefix_dir):
            raise ValueError(
                f"Location là cha: bảng '{target_id_str}' có location '{target_loc}' "
                f"là thư mục cha của bảng '{tbl_id_str}' ('{other_loc}')."
            )
        if target_loc.startswith(other_prefix_dir):
            raise ValueError(
                f"Location là con: bảng '{target_id_str}' có location '{target_loc}' "
                f"là thư mục con của bảng '{tbl_id_str}' ('{other_loc}')."
            )

    return target_loc, other_locations


def check_prefix_for_deletion(
    prefix: str,
    other_locations: dict[str, str],
    bucket: str = DEFAULT_BUCKET,
    target_table_id: str | tuple[str, ...] | None = None,
    target_location: str | None = None,
) -> str:
    clean_prefix = prefix.strip("/")
    if not clean_prefix:
        raise ValueError("Tiền tố MinIO rỗng, từ chối xoá để bảo vệ bucket.")

    if clean_prefix in ("warehouse", "landing", "default"):
        raise ValueError(
            f"Tiền tố MinIO '{clean_prefix}' là thư mục kho chung, từ chối xoá."
        )

    parts = clean_prefix.split("/")
    if parts[-1].endswith(".db"):
        raise ValueError(
            f"Tiền tố MinIO '{clean_prefix}' là cấp namespace ('{parts[-1]}'), từ chối xoá."
        )
    if (parts[0] in ("warehouse", "landing") and len(parts) < 3) or len(parts) < 2:
        raise ValueError(
            f"Tiền tố MinIO '{clean_prefix}' quá nông (cấp namespace hoặc gốc kho), từ chối xoá."
        )

    if target_location is not None:
        expected_p = parse_location_prefix(target_location, bucket=bucket).strip("/")
        if clean_prefix != expected_p:
            raise ValueError(
                f"Tiền tố xoá '{clean_prefix}' không đúng bằng location của bảng cần gỡ ('{expected_p}')."
            )

    clean_prefix_dir = clean_prefix + "/"
    for tbl_id, other_loc in other_locations.items():
        other_p = parse_location_prefix(other_loc, bucket=bucket).strip("/")
        if other_p == clean_prefix or other_p.startswith(clean_prefix_dir):
            raise ValueError(
                f"Tiền tố MinIO '{clean_prefix}' là cha hoặc trùng với tiền tố của bảng "
                f"'{tbl_id}' ('{other_p}'). Từ chối xoá."
            )
        other_p_dir = other_p + "/"
        if clean_prefix.startswith(other_p_dir):
            raise ValueError(
                f"Tiền tố MinIO '{clean_prefix}' là con của tiền tố bảng "
                f"'{tbl_id}' ('{other_p}'). Từ chối xoá."
            )

    return clean_prefix


def drop_one_table(
    table_id: str | tuple[str, ...],
    catalog: Any,
    execute: bool = False,
    delete_files: bool = False,
    bucket: str = DEFAULT_BUCKET,
    rm_runner: Callable[[list[str]], None] | None = None,
) -> dict[str, Any]:
    tbl_id_str = normalize_table_id(table_id)
    target_loc, other_locations = check_location_safety(table_id, catalog)
    prefix = parse_location_prefix(target_loc, bucket=bucket)

    if delete_files:
        clean_prefix = check_prefix_for_deletion(
            prefix,
            other_locations,
            bucket=bucket,
            target_table_id=table_id,
            target_location=target_loc,
        )
    else:
        clean_prefix = prefix.strip("/")

    minio_cmd = [
        "docker",
        "exec",
        "minio",
        "mc",
        "rm",
        "--recursive",
        "--force",
        f"local/{bucket}/{clean_prefix}/",
    ]

    plan = {
        "table": tbl_id_str,
        "location": target_loc,
        "prefix": clean_prefix,
        "bucket": bucket,
        "other_tables_checked": len(other_locations),
        "execute": execute,
        "delete_files": delete_files,
        "minio_cmd": minio_cmd,
    }

    if not execute:
        print(f"[DRY-RUN] Kế hoạch gỡ bảng '{tbl_id_str}':")
        print(f"  Location: {target_loc}")
        print(f"  Đã kiểm tra an toàn so với {len(other_locations)} bảng khác trong catalog.")
        print(f"  Thao tác: catalog.drop_table('{tbl_id_str}') (purge=False)")
        if delete_files:
            print(f"  [DRY-RUN] Thao tác MinIO (chỉ khi có --execute): {' '.join(minio_cmd)}")
        return plan

    print(f"[EXECUTE] Đang bỏ đăng ký bảng '{tbl_id_str}' khỏi catalog...")
    catalog.drop_table(table_id)
    print(f"[EXECUTE] Đã bỏ đăng ký bảng '{tbl_id_str}'.")

    if delete_files:
        print(f"[EXECUTE] Xoá tiền tố trên MinIO: {' '.join(minio_cmd)}")
        if rm_runner is not None:
            rm_runner(minio_cmd)
        else:
            subprocess.run(minio_cmd, check=True)
        print(f"[EXECUTE] Đã xoá tiền tố 'local/{bucket}/{clean_prefix}'.")

    return plan


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Gỡ một bảng khỏi catalog Iceberg một cách an toàn (dry-run mặc định)."
    )
    parser.add_argument(
        "--table",
        required=True,
        help="Identifier của bảng cần gỡ, ví dụ: 'curated.curated_alpha_fields_daily'.",
    )
    parser.add_argument(
        "--catalog",
        default=DEFAULT_CATALOG,
        help=f"Tên catalog PyIceberg (mặc định: '{DEFAULT_CATALOG}').",
    )
    parser.add_argument(
        "--bucket",
        default=DEFAULT_BUCKET,
        help=f"Tên bucket MinIO (mặc định: '{DEFAULT_BUCKET}').",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Thực thi gỡ bảng (mặc định chỉ dry-run in kế hoạch và kiểm tra).",
    )
    parser.add_argument(
        "--delete-files",
        action="store_true",
        help="Xoá tiền tố dữ liệu trên MinIO (chỉ hoạt động khi có kèm --execute và location đạt kiểm tra).",
    )

    args = parser.parse_args(argv)

    if args.delete_files and not args.execute:
        print("LƯU Ý: --delete-files được chỉ định nhưng không có --execute; script sẽ chỉ kiểm tra tiền tố ở chế độ dry-run.")

    from pyiceberg.catalog import load_catalog

    catalog = load_catalog(args.catalog)
    drop_one_table(
        table_id=args.table,
        catalog=catalog,
        execute=args.execute,
        delete_files=args.delete_files,
        bucket=args.bucket,
    )


if __name__ == "__main__":
    main()
