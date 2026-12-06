#!/usr/bin/env python3
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
packages_path = REPO_ROOT / "packages"
if str(packages_path) not in sys.path:
    sys.path.insert(0, str(packages_path))

try:
    from pipelines.raw.run_batch import discover_contract_paths
except ImportError:
    def discover_contract_paths(root: str, explicit_contracts: list[str]) -> list[str]:
        if explicit_contracts:
            return explicit_contracts
        return [str(path) for path in sorted(Path(root).glob("*/*.schema.yaml"))]

from pipelines.raw.scd2.units import parse_legacy_log_key

EXCLUDED_COLUMNS = (
    "applied_at",
    "data_build_id",
    "snap_before_target",
    "snap_before_unresolved",
    "snap_after_target",
    "snap_after_unresolved",
    "deliveries",
    "loaded_at",
)

UNIT_ONLY_TABLES = (
    "curated_build_log",
    "raw_load_log",
    "raw_apply_intent",
)

SPARK_THRIFT_URL = "jdbc:hive2://localhost:10000"


def default_runner(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=True, **kwargs)


def clean_beeline_output(stdout: str) -> list[str]:
    cleaned: list[str] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        line = re.sub(r"^\d+:\s*jdbc:hive2:[^>]*>\s*", "", line).strip()
        if not line:
            continue
        if (
            line.startswith("WARN")
            or line.startswith("SLF4J:")
            or line.startswith("Connecting to")
            or line.startswith("Connected to:")
            or line.startswith("Beeline version")
            or line.startswith("Closing:")
            or line.startswith("Driver:")
            or line.startswith("Transaction isolation:")
            or "rows selected" in line
            or "row selected" in line
        ):
            continue
        cleaned.append(line)
    return cleaned


def execute_beeline_query(
    runner: Callable[[list[str]], subprocess.CompletedProcess],
    sql: str,
) -> str:
    cmd = [
        "docker", "exec", "spark-thriftserver",
        "beeline", "-u", SPARK_THRIFT_URL,
        "--silent=true", "--outputformat=tsv2", "--showHeader=false",
        "-e", sql,
    ]
    res = runner(cmd)
    return res.stdout.strip()


def get_table_columns(
    runner: Callable[[list[str]], subprocess.CompletedProcess],
    full_table: str,
) -> list[str]:
    raw_out = execute_beeline_query(runner, f"DESCRIBE {full_table}")
    lines = clean_beeline_output(raw_out)
    cols: list[str] = []
    for line in lines:
        if not line or line.startswith("#"):
            break
        parts = [p.strip() for p in line.split("\t") if p.strip()]
        if not parts:
            break
        col_name = parts[0]
        if col_name.lower() in ("col_name", "data_type", "comment"):
            continue
        cols.append(col_name)
    return cols


def get_double_columns(
    runner: Callable[[list[str]], subprocess.CompletedProcess],
    full_table: str,
) -> set[str]:
    out: set[str] = set()
    for line in clean_beeline_output(execute_beeline_query(runner, f"DESCRIBE {full_table}")):
        parts = [p.strip() for p in line.split("\t") if p.strip()]
        if not parts or parts[0].startswith("#"):
            break
        if len(parts) > 1 and parts[1].lower() in ("double", "float"):
            out.add(parts[0])
    return out


def select_deliveries(source_log_rows: list[dict[str, Any]]) -> dict[str, dict[str, list[str]]]:
    selected: dict[str, dict[str, list[str]]] = {}

    for row in source_log_rows:
        tbl = str(row.get("target_table") or "").strip()
        if not tbl:
            continue

        raw_date = row.get("run_date")
        if raw_date is None:
            continue
        run_date_str = str(raw_date).split("T")[0].split(" ")[0]

        keys: list[str] = []
        deliveries_val = row.get("deliveries")

        if deliveries_val:
            parsed_d: dict[str, Any] | None = None
            if isinstance(deliveries_val, dict):
                parsed_d = deliveries_val
            elif isinstance(deliveries_val, str):
                try:
                    loaded = json.loads(deliveries_val)
                    if isinstance(loaded, dict):
                        parsed_d = loaded
                except Exception:
                    parsed_d = None

            if parsed_d:
                keys = list(parsed_d.keys())

        if not keys and "mode" in row and row["mode"]:
            mode_str = str(row.get("mode") or "").strip()
            slot_id = row.get("slot_id")
            legacy_tuples = parse_legacy_log_key(mode_str, slot_id)
            keys = [f"{s}|{m}" for s, m in legacy_tuples]

        if not keys:
            continue

        short_tbl = tbl.split(".")[-1]
        target_keys = {tbl, short_tbl}
        for target_key in target_keys:
            date_map = selected.setdefault(target_key, {})
            existing_keys = date_map.setdefault(run_date_str, [])
            for k in keys:
                if k not in existing_keys:
                    existing_keys.append(k)

    return selected


def assert_safe_cleanup_location(location: str, prefix: str) -> None:
    loc_clean = location.strip()
    if not loc_clean:
        raise ValueError("Refusing empty location")

    pattern = rf"/{re.escape(prefix)}_[^/]+\.db/"
    if not re.search(pattern, loc_clean if loc_clean.endswith("/") else loc_clean + "/"):
        raise ValueError(
            f"Refusing foreign location: '{location}' is outside '/{prefix}_*.db/'"
        )

    parts = loc_clean.rstrip("/").split("/")
    if parts[-1].endswith(".db") or not any(p.startswith(f"{prefix}_") and p.endswith(".db") for p in parts[:-1]):
        raise ValueError(
            f"Refusing foreign location: '{location}' is outside '/{prefix}_*.db/'"
        )


def copy_worktree_code(runner: Callable[[list[str]], subprocess.CompletedProcess], repo_root: Path) -> None:
    runner(["docker", "exec", "spark-master", "mkdir", "-p", "/tmp/dag-gates"])
    for folder in ["pipelines", "contracts", "configs", "packages"]:
        runner(["docker", "cp", str(repo_root / folder), "spark-master:/tmp/dag-gates/"])

    runner([
        "docker", "exec", "spark-master", "bash", "-c",
        "if [ ! -d /tmp/dag-gates/pylib/psycopg2 ]; then pip install -q --target /tmp/dag-gates/pylib psycopg2-binary==2.9.12; fi",
    ])


def build_raw_spark_submit_command(
    contract_path: str,
    target_prefix: str,
    deliveries_file_name: str,
    run_date: str,
    repo_root: Path | None = None,
) -> list[str]:
    c_p = Path(contract_path)
    if repo_root and c_p.is_absolute():
        try:
            rel = c_p.relative_to(repo_root)
            container_contract = f"/tmp/dag-gates/{rel}"
        except ValueError:
            container_contract = f"/tmp/dag-gates/{contract_path}"
    else:
        container_contract = f"/tmp/dag-gates/{contract_path.lstrip('/')}"

    bash_cmd = (
        f"cd /tmp/dag-gates && PYTHONPATH=/tmp/dag-gates:/tmp/dag-gates/pylib spark-submit "
        f"--master spark://spark-master:7077 "
        f"--conf spark.executor.cores=2 "
        f"--conf spark.cores.max=2 "
        f"--conf spark.executor.memory=4g "
        f"--driver-memory 512m "
        f"/tmp/dag-gates/pipelines/raw/run_batch.py "
        f"--contracts-root /tmp/dag-gates/contracts/raw "
        f"--tables-root /tmp/dag-gates/configs/tables "
        f"--sources-config /tmp/dag-gates/configs/sources/data_sources.yaml "
        f"--contract {container_contract} "
        f"--target-namespace {target_prefix}_raw "
        f"--deliveries-file /tmp/dag-gates/{deliveries_file_name} "
        f"--run-date {run_date} "
        f"--manifest-root /tmp/dag-gates/manifests"
    )
    return ["docker", "exec", "spark-master", "bash", "-c", bash_cmd]


def run_raw_stage(
    target_prefix: str,
    contracts: list[str],
    deliveries_file_path: Path,
    runner: Callable[[list[str]], subprocess.CompletedProcess],
    run_date: str,
    parallel: int = 4,
    repo_root: Path | None = None,
) -> None:
    runner([
        "docker", "cp",
        str(deliveries_file_path),
        f"spark-master:/tmp/dag-gates/{deliveries_file_path.name}",
    ])

    tickers_contract: str | None = None
    other_contracts: list[str] = []
    for c in contracts:
        if "raw_sharadar_tickers" in c:
            tickers_contract = c
        else:
            other_contracts.append(c)

    if tickers_contract:
        print(f"[raw] Chạy contract ghim tickers trước: {tickers_contract}")
        cmd_tickers = build_raw_spark_submit_command(
            contract_path=tickers_contract,
            target_prefix=target_prefix,
            deliveries_file_name=deliveries_file_path.name,
            run_date=run_date,
            repo_root=repo_root,
        )
        runner(cmd_tickers)

    if other_contracts:
        print(f"[raw] Chạy {len(other_contracts)} contracts song song (tối đa {parallel} workers)...")
        with ThreadPoolExecutor(max_workers=parallel) as executor:
            future_to_c = {
                executor.submit(
                    runner,
                    build_raw_spark_submit_command(
                        contract_path=c,
                        target_prefix=target_prefix,
                        deliveries_file_name=deliveries_file_path.name,
                        run_date=run_date,
                        repo_root=repo_root,
                    ),
                ): c
                for c in other_contracts
            }
            for future in as_completed(future_to_c):
                c_name = future_to_c[future]
                try:
                    future.result()
                    print(f"  ✓ Đã xong contract: {Path(c_name).stem}")
                except Exception as exc:
                    print(f"  ✗ Lỗi contract {c_name}: {exc}")
                    raise


def load_universe_vars(repo_root: Path) -> dict[str, Any]:
    try:
        from pipelines.modeling.universe_vars import (
            DEFAULT_CONFIG,
            DEFAULT_SOURCES,
            build_publication_vars,
            build_vars,
            build_window_vars,
        )
        import yaml

        u_cfg = repo_root / "configs" / "universes" / "universe.yaml"
        s_cfg = repo_root / "configs" / "sources" / "data_sources.yaml"
        u_data = yaml.safe_load(u_cfg.read_text(encoding="utf-8")) if u_cfg.exists() else yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))
        s_data = yaml.safe_load(s_cfg.read_text(encoding="utf-8")) if s_cfg.exists() else yaml.safe_load(DEFAULT_SOURCES.read_text(encoding="utf-8"))

        res = build_vars(u_data)
        res["settle_window_days"] = build_window_vars(s_data)
        res["publication"] = build_publication_vars(s_data)
        return res
    except Exception as exc:
        print(f"Cảnh báo: Không thể nạp universe_vars trực tiếp ({exc}), dùng mặc định cơ bản")
        return {
            "universe_top_n": 3000,
            "universe_adv_window_days": 63,
            "universe_min_price": 1.0,
            "universe_min_market_cap": 50000000.0,
        }


def get_dbt_command(
    stage: str,
    target_prefix: str,
    universe_vars: dict[str, Any] | None = None,
    repo_root: Path | None = None,
) -> list[str]:
    root = (repo_root or REPO_ROOT).resolve()
    vars_dict: dict[str, Any] = {
        "env_raw": f"{target_prefix}_raw",
        "env_standardize": f"{target_prefix}_std",
        "env_curated": f"{target_prefix}_cur",
    }
    if universe_vars:
        vars_dict.update(universe_vars)

    vars_json = json.dumps(vars_dict)

    base_cmd = [
        "docker", "compose",
        "--env-file", str(root / ".env"),
        "-f", str(root / "infra" / "docker-compose.yml"),
        "run", "--rm", "--no-deps", "dbt", "build",
    ]

    if stage == "standardize":
        args = [
            "--select", "standardize", "resource_type:seed", "source:raw", "path:tests",
            "--exclude", "path:seeds/curated_pit", "curated+",
            "--exclude-resource-type", "unit_test",
            "--vars", vars_json,
            "--no-partial-parse",
        ]
    elif stage == "curated":
        args = [
            "--select", "curated",
            "--exclude", "curated_pit_test+",
            "--exclude-resource-type", "unit_test",
            "--vars", vars_json,
            "--no-partial-parse",
        ]
    else:
        raise ValueError(f"Unknown dbt stage: {stage}")

    return base_cmd + args


def run_compare_stage(
    target_prefix: str,
    source_namespace: str,
    runner: Callable[[list[str]], subprocess.CompletedProcess],
    repo_root: Path,
    layers: tuple[str, ...] = ("raw", "standardize", "curated"),
    compare_to_prefix: str | None = None,
    catalog: Any = None,
) -> list[dict[str, Any]]:
    if compare_to_prefix:
        namespaces_to_compare = [
            (f"{compare_to_prefix}_raw", f"{target_prefix}_raw"),
            (f"{compare_to_prefix}_std", f"{target_prefix}_std"),
            (f"{compare_to_prefix}_cur", f"{target_prefix}_cur"),
        ]
    else:
        namespaces_to_compare = [
            (source_namespace, f"{target_prefix}_raw"),
            ("standardize", f"{target_prefix}_std"),
            ("curated", f"{target_prefix}_cur"),
        ]
    names = ("raw", "standardize", "curated")
    namespaces_to_compare = [p for n, p in zip(names, namespaces_to_compare) if n in layers]

    results: list[dict[str, Any]] = []

    print("\n" + "=" * 70)
    print(f"{'BẢNG':<40} | {'CHỈ Ở THẬT':<12} | {'CHỈ Ở PHÁT LẠI':<14}")
    print("-" * 70)

    for src_ns, tgt_ns in namespaces_to_compare:
        src_tables: set[str] = set()
        tgt_tables: set[str] = set()
        try:
            tbl_out_src = execute_beeline_query(runner, f"SHOW TABLES IN lakehouse.{src_ns}")
            for line in clean_beeline_output(tbl_out_src):
                parts = [p.strip() for p in line.split("\t") if p.strip()]
                if len(parts) >= 2:
                    src_tables.add(parts[1])
                elif len(parts) == 1:
                    src_tables.add(parts[0])
        except Exception as exc:
            print(f"Cảnh báo: Không thể lấy bảng từ {src_ns}: {exc}")

        try:
            tbl_out_tgt = execute_beeline_query(runner, f"SHOW TABLES IN lakehouse.{tgt_ns}")
            for line in clean_beeline_output(tbl_out_tgt):
                parts = [p.strip() for p in line.split("\t") if p.strip()]
                if len(parts) >= 2:
                    tgt_tables.add(parts[1])
                elif len(parts) == 1:
                    tgt_tables.add(parts[0])
        except Exception as exc:
            print(f"Cảnh báo: Không thể lấy bảng từ {tgt_ns}: {exc}")

        all_tables = sorted(src_tables | tgt_tables)
        for tbl in all_tables:
            full_src = f"lakehouse.{src_ns}.{tbl}"
            full_tgt = f"lakehouse.{tgt_ns}.{tbl}"

            if tbl not in tgt_tables:
                results.append({"table": tbl, "only_source": -1, "only_target": 0, "error": f"missing in {tgt_ns}"})
                print(f"{tbl:<40} | MISSING      | 0              ({tgt_ns} thiếu)")
                continue
            if tbl not in src_tables:
                results.append({"table": tbl, "only_source": 0, "only_target": -1, "error": f"missing in {src_ns}"})
                print(f"{tbl:<40} | 0            | MISSING        ({src_ns} thiếu)")
                continue

            if tbl in UNIT_ONLY_TABLES:
                if tbl == "curated_build_log":
                    unit_cols = "data_build_id"
                elif tbl == "raw_apply_intent":
                    unit_cols = "target_table, from_date"
                else:
                    unit_cols = "target_table, run_date"

                try:
                    q1 = f"SELECT count(*) FROM (SELECT {unit_cols} FROM {full_src} EXCEPT ALL SELECT {unit_cols} FROM {full_tgt})"
                    q2 = f"SELECT count(*) FROM (SELECT {unit_cols} FROM {full_tgt} EXCEPT ALL SELECT {unit_cols} FROM {full_src})"
                    r1 = clean_beeline_output(execute_beeline_query(runner, q1))
                    r2 = clean_beeline_output(execute_beeline_query(runner, q2))
                    diff1 = int(r1[-1]) if r1 else 0
                    diff2 = int(r2[-1]) if r2 else 0
                except Exception as exc:
                    diff1, diff2 = -1, -1

                status = f"{tbl:<40} | {diff1:<12} | {diff2:<14} (unit set)"
                print(status)
                results.append({"table": tbl, "only_source": diff1, "only_target": diff2, "type": "unit_set"})
                continue

            is_curated = (src_ns == "curated" or src_ns.endswith("_cur") or tgt_ns.endswith("_cur"))
            if is_curated:
                try:
                    cols = get_table_columns(runner, full_src)
                    cols_to_compare = [c for c in cols if c.lower() not in EXCLUDED_COLUMNS]
                    candidate_keys = []
                    if "date" in cols_to_compare and "security_id" in cols_to_compare:
                        candidate_keys = ["date", "security_id"]
                    elif "date" in cols_to_compare and "series_id" in cols_to_compare:
                        candidate_keys = ["date", "series_id"]
                    elif "date" in cols_to_compare and "ticker" in cols_to_compare:
                        candidate_keys = ["date", "ticker"]
                    elif f"{tbl.replace('curated_', '').rstrip('s')}_id" in cols_to_compare:
                        candidate_keys = [f"{tbl.replace('curated_', '').rstrip('s')}_id"]
                    else:
                        id_cols = [c for c in cols_to_compare if c.endswith("_id") or c.endswith("_key") or c == "date"]
                        candidate_keys = [id_cols[0]] if id_cols else (cols_to_compare[:1] if cols_to_compare else ["date"])

                    from scripts.dev.compare_snapshots import compare_snapshot
                    comp_res = compare_snapshot(
                        table=f"{src_ns}.{tbl}",
                        table_b=f"{tgt_ns}.{tbl}",
                        cols="all-common",
                        keys=candidate_keys,
                        catalog=catalog,
                        rel_tol=1e-12,
                    )
                    mismatches = comp_res.get("mismatches", {})
                    missing_keys = comp_res.get("missing_keys", 0)
                    dup_keys = comp_res.get("dup_keys", 0)
                    total_diff = sum(mismatches.values()) + missing_keys + dup_keys
                    row_str = f"{tbl:<40} | {total_diff:<12} | {total_diff:<14} (compare_frames)"
                    print(row_str)
                    results.append({
                        "table": tbl,
                        "only_source": total_diff,
                        "only_target": total_diff,
                        "type": "compare_frames",
                        "mismatches": mismatches,
                        "missing_keys": missing_keys,
                        "dup_keys": dup_keys,
                    })
                except Exception as exc:
                    print(f"{tbl:<40} | ERROR        | ERROR          ({exc})")
                    results.append({"table": tbl, "only_source": -1, "only_target": -1, "error": str(exc), "type": "compare_frames"})
                continue

            try:
                cols = get_table_columns(runner, full_src)
                cols_to_compare = [c for c in cols if c.lower() not in EXCLUDED_COLUMNS]
                if not cols_to_compare:
                    continue
                doubles = get_double_columns(runner, full_src)
                cols_sql = ", ".join(f"cast({c} as float) as {c}" if c in doubles else c for c in cols_to_compare)

                date_col = None
                for candidate in ["date", "trade_date", "run_date", "period_end_date", "observation_date"]:
                    if candidate in cols_to_compare:
                        date_col = candidate
                        break

                total_diff1 = 0
                total_diff2 = 0

                if date_col:
                    years_out = execute_beeline_query(
                        runner,
                        f"SELECT DISTINCT year({date_col}) FROM {full_src} WHERE {date_col} IS NOT NULL ORDER BY 1",
                    )
                    years_lines = clean_beeline_output(years_out)
                    years = [y.strip() for y in years_lines if y.strip().isdigit()]
                    if not years:
                        years = [None]
                else:
                    years = [None]

                for y in years:
                    where_clause = f" WHERE year({date_col}) = {y}" if y is not None else ""
                    q1 = f"SELECT count(*) FROM (SELECT {cols_sql} FROM {full_src}{where_clause} EXCEPT ALL SELECT {cols_sql} FROM {full_tgt}{where_clause})"
                    q2 = f"SELECT count(*) FROM (SELECT {cols_sql} FROM {full_tgt}{where_clause} EXCEPT ALL SELECT {cols_sql} FROM {full_src}{where_clause})"
                    r1 = clean_beeline_output(execute_beeline_query(runner, q1))
                    r2 = clean_beeline_output(execute_beeline_query(runner, q2))
                    d1 = int(r1[-1]) if r1 else 0
                    d2 = int(r2[-1]) if r2 else 0
                    total_diff1 += d1
                    total_diff2 += d2

                row_str = f"{tbl:<40} | {total_diff1:<12} | {total_diff2:<14}"
                print(row_str)
                results.append({"table": tbl, "only_source": total_diff1, "only_target": total_diff2, "type": "full"})
            except Exception as exc:
                print(f"{tbl:<40} | ERROR        | ERROR          ({exc})")
                results.append({"table": tbl, "only_source": -1, "only_target": -1, "error": str(exc)})

    print("=" * 70 + "\n")
    return results


def parse_describe_location(lines: list[str]) -> str | None:
    in_detailed = False
    for line in lines:
        parts = [p.strip() for p in line.split("\t")]
        if not parts:
            continue
        first_col = parts[0]
        if not in_detailed:
            if first_col.startswith("# Detailed Table Information"):
                in_detailed = True
            continue
        if first_col.lower() == "location" and len(parts) >= 2:
            return parts[1] if parts[1] else None
    return None


def cleanup(
    target_prefix: str,
    runner: Callable[[list[str]], subprocess.CompletedProcess],
    table_locations: dict[str, str] | None = None,
    repo_root: Path | None = None,
) -> None:
    print(f"[cleanup] Bắt đầu dọn kho phát lại tiền tố '{target_prefix}'...")

    target_namespaces = [
        f"{target_prefix}_raw",
        f"{target_prefix}_std",
        f"{target_prefix}_cur",
    ]

    locations: dict[str, str] = {}
    if table_locations is not None:
        locations.update(table_locations)
    else:
        for ns in target_namespaces:
            try:
                tbl_out = execute_beeline_query(runner, f"SHOW TABLES IN lakehouse.{ns}")
                for line in clean_beeline_output(tbl_out):
                    parts = [p.strip() for p in line.split("\t") if p.strip()]
                    tbl_name = parts[1] if len(parts) >= 2 else (parts[0] if parts else "")
                    if tbl_name:
                        desc = execute_beeline_query(runner, f"DESCRIBE EXTENDED lakehouse.{ns}.{tbl_name}")
                        loc = parse_describe_location(clean_beeline_output(desc))
                        if loc is None:
                            raise ValueError(f"Không thể xác định Location cho bảng lakehouse.{ns}.{tbl_name} từ DESCRIBE EXTENDED")
                        locations[f"{ns}.{tbl_name}"] = loc
            except ValueError:
                raise
            except Exception as exc:
                print(f"Cảnh báo: Không thể liệt kê bảng trong {ns}: {exc}")

    for tbl_id, loc in locations.items():
        assert_safe_cleanup_location(loc, prefix=target_prefix)
        print(f"  ✓ Location an toàn: {tbl_id} -> {loc}")

    for tbl_id in locations:
        print(f"  Bỏ đăng ký bảng: lakehouse.{tbl_id}")
        execute_beeline_query(runner, f"DROP TABLE IF EXISTS lakehouse.{tbl_id}")

    for ns in target_namespaces:
        print(f"  Gỡ namespace: lakehouse.{ns}")
        try:
            execute_beeline_query(runner, f"DROP DATABASE IF EXISTS lakehouse.{ns} CASCADE")
        except Exception:
            pass

    for ns in target_namespaces:
        db_folder = f"{ns}.db"
        print(f"  mc rm tiền tố MinIO: local/lakehouse/warehouse/{db_folder}")
        runner([
            "docker", "exec", "minio",
            "mc", "rm", "--recursive", "--force",
            f"local/lakehouse/warehouse/{db_folder}",
        ])

    print("  Xoá /tmp/dag-gates trong spark-master")
    runner(["docker", "exec", "spark-master", "rm", "-rf", "/tmp/dag-gates"])
    print("[cleanup] Hoàn tất dọn dẹp an toàn.")


def read_source_log_rows(
    source_namespace: str,
    runner: Callable[[list[str]], subprocess.CompletedProcess],
) -> list[dict[str, Any]]:
    table_name = f"lakehouse.{source_namespace}.raw_load_log"
    cols = get_table_columns(runner, table_name)
    has_deliveries = "deliveries" in [c.lower() for c in cols]

    if has_deliveries:
        sql = f"SELECT target_table, run_date, mode, slot_id, deliveries FROM {table_name}"
    else:
        sql = f"SELECT target_table, run_date, mode, slot_id FROM {table_name}"

    raw_tsv = execute_beeline_query(runner, sql)
    lines = clean_beeline_output(raw_tsv)

    rows: list[dict[str, Any]] = []
    for line in lines:
        parts = line.split("\t")
        if len(parts) >= 2:
            target_table = parts[0].strip()
            if target_table.lower() == "target_table":
                continue
            run_date = parts[1].strip()
            mode = parts[2].strip() if len(parts) > 2 else ""
            slot_id = parts[3].strip() if len(parts) > 3 else ""
            deliveries = None
            if has_deliveries and len(parts) > 4:
                raw_deliv = parts[4].strip()
                deliveries = raw_deliv if raw_deliv != "NULL" and raw_deliv != "" else None

            rows.append({
                "target_table": target_table,
                "run_date": run_date,
                "mode": mode,
                "slot_id": slot_id if slot_id != "NULL" and slot_id != "" else None,
                "deliveries": deliveries,
            })
    return rows


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Công cụ phát lại landing và so khớp ba tầng (Task 12, spec §4.8)."
    )
    parser.add_argument(
        "--target-prefix",
        default="rp",
        help="Tiền tố namespace phát lại (mặc định: rp -> rp_raw, rp_std, rp_cur)",
    )
    parser.add_argument(
        "--source-namespace",
        default="raw",
        help="Namespace nguồn kho thật để lấy log (mặc định: raw)",
    )
    parser.add_argument(
        "--compare-to-prefix",
        default=None,
        help="Tiền tố namespace kho nguồn để so thay vì kho thật (vd: rpb -> rpb_raw, rpb_std, rpb_cur)",
    )
    parser.add_argument(
        "--stage",
        choices=["raw", "standardize", "curated", "compare", "all"],
        default="all",
        help="Giai đoạn cần chạy (mặc định: all)",
    )
    parser.add_argument(
        "--compare-layers",
        default="raw,standardize,curated",
        help="Tầng cần so ở stage compare, phân cách dấu phẩy (mặc định: cả ba)",
    )
    parser.add_argument(
        "--parallel",
        type=int,
        default=4,
        help="Số contract raw chạy song song tối đa (mặc định: 4)",
    )
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="Dọn kho phát lại (CHỈ KHI TRUYỀN TƯỜNG MINH, SAU KHI ĐÃ BÁO KẾT QUẢ)",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="Đường dẫn thư mục repo (mặc định: root của worktree/repo)",
    )
    parser.add_argument(
        "--run-date",
        default=dt.date.today().isoformat(),
        help="Ngày chạy raw (mặc định: hôm nay)",
    )
    parser.add_argument(
        "--deliveries-file",
        type=Path,
        default=None,
        help="Đường dẫn file JSON deliveries sẵn có (nếu không truyền sẽ tự sinh từ log kho thật)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, runner: Callable[[list[str]], subprocess.CompletedProcess] | None = None) -> int:
    args = parse_args(argv)
    r = runner or default_runner
    repo_root = Path(args.repo_root).resolve()

    if args.cleanup:
        cleanup(target_prefix=args.target_prefix, runner=r, repo_root=repo_root)
        return 0

    stage_timings: dict[str, float] = {}

    if args.stage in ("raw", "all"):
        t0 = time.time()
        print(f"\n[stage: raw] Khởi động phát lại raw vào '{args.target_prefix}_raw'...")
        copy_worktree_code(runner=r, repo_root=repo_root)

        if args.deliveries_file and args.deliveries_file.is_file():
            deliveries_path = args.deliveries_file
        else:
            print(f"[raw] Đọc log từ {args.source_namespace}.raw_load_log...")
            log_rows = read_source_log_rows(source_namespace=args.source_namespace, runner=r)
            selected = select_deliveries(log_rows)
            deliveries_path = repo_root / f".tmp_deliveries_{args.target_prefix}.json"
            deliveries_path.write_text(json.dumps(selected, indent=2), encoding="utf-8")
            print(f"[raw] Đã ghi file deliveries ({len(selected)} bảng) vào {deliveries_path}")

        contracts_root = str(repo_root / "contracts" / "raw")
        contracts = discover_contract_paths(contracts_root, [])

        run_raw_stage(
            target_prefix=args.target_prefix,
            contracts=contracts,
            deliveries_file_path=deliveries_path,
            runner=r,
            run_date=args.run_date,
            parallel=args.parallel,
            repo_root=repo_root,
        )
        stage_timings["raw"] = time.time() - t0
        print(f"[stage: raw] Hoàn thành sau {stage_timings['raw']:.1f}s")

    universe_vars = load_universe_vars(repo_root)

    if args.stage in ("standardize", "all"):
        t0 = time.time()
        print(f"\n[stage: standardize] Chạy dbt standardize vào '{args.target_prefix}_std'...")
        cmd_std = get_dbt_command(stage="standardize", target_prefix=args.target_prefix, universe_vars=universe_vars, repo_root=repo_root)
        r(cmd_std, cwd=str(repo_root))
        stage_timings["standardize"] = time.time() - t0
        print(f"[stage: standardize] Hoàn thành sau {stage_timings['standardize']:.1f}s")

    if args.stage in ("curated", "all"):
        t0 = time.time()
        print(f"\n[stage: curated] Chạy dbt curated vào '{args.target_prefix}_cur'...")
        cmd_cur = get_dbt_command(stage="curated", target_prefix=args.target_prefix, universe_vars=universe_vars, repo_root=repo_root)
        r(cmd_cur, cwd=str(repo_root))
        stage_timings["curated"] = time.time() - t0
        print(f"[stage: curated] Hoàn thành sau {stage_timings['curated']:.1f}s")

    if args.stage in ("compare", "all"):
        t0 = time.time()
        print(f"\n[stage: compare] So khớp các bảng giữa kho thật và kho phát lại...")
        run_compare_stage(
            target_prefix=args.target_prefix,
            source_namespace=args.source_namespace,
            runner=r,
            repo_root=repo_root,
            layers=tuple(args.compare_layers.split(",")),
            compare_to_prefix=args.compare_to_prefix,
        )
        stage_timings["compare"] = time.time() - t0
        print(f"[stage: compare] Hoàn thành sau {stage_timings['compare']:.1f}s")

    print("\n" + "=" * 50)
    print("TỔNG KẾT THỜI GIAN CÁC TẦNG:")
    for stage_name, elapsed in stage_timings.items():
        print(f"  - {stage_name:<15}: {elapsed:.1f}s ({elapsed / 60:.2f} phút)")
    print("=" * 50)

    return 0


if __name__ == "__main__":
    sys.exit(main())
