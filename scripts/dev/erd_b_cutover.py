#!/usr/bin/env python3
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
import threading
from typing import Any, Callable

from pyiceberg.catalog import load_catalog

from pipelines.modeling.column_op import run_column_op
from pipelines.modeling.universe_vars import (
    DEFAULT_CONFIG,
    DEFAULT_SOURCES,
    build_publication_vars,
    build_vars,
    build_window_vars,
)
from scripts.dev.replay_lakehouse import copy_worktree_code

REPO_ROOT = Path(__file__).resolve().parents[2]

FULL_REWRITE_FLOOR = "1900-01-01"
DEFAULT_OPS_CONFIG = REPO_ROOT / "scripts" / "dev" / "erd_b_cutover_ops.json"
DEFAULT_MANIFEST = REPO_ROOT / "analytics" / "dbt" / "target" / "manifest.json"


class RunnerError(subprocess.CalledProcessError, RuntimeError):
    def __init__(
        self,
        returncode: int,
        cmd: list[str] | str,
        output: str | None = None,
        stderr: str | None = None,
        message: str = "",
    ) -> None:
        super().__init__(returncode, cmd, output=output, stderr=stderr)
        self.message = message

    def __str__(self) -> str:
        return self.message


def _default_runner(cmd: list[str] | str, shell: bool = False, input: str | None = None) -> str:
    res = subprocess.run(cmd, shell=shell, check=False, capture_output=True, text=True, input=input)
    if res.returncode != 0:
        stdout_tail = "\n".join((res.stdout or "").splitlines()[-40:])
        stderr_tail = "\n".join((res.stderr or "").splitlines()[-40:])
        err_msg = (
            f"Command failed with exit code {res.returncode}: {cmd}\n"
            f"--- Last 40 lines of stdout ---\n{stdout_tail}\n"
            f"--- Last 40 lines of stderr ---\n{stderr_tail}"
        )
        raise RunnerError(
            returncode=res.returncode,
            cmd=cmd,
            output=res.stdout,
            stderr=res.stderr,
            message=err_msg,
        )
    return res.stdout


def get_incremental_standardize_models(
    manifest_path: Path | str | None = None,
    repo_root: Path | None = None,
) -> list[str]:
    root = repo_root or REPO_ROOT
    m_path = Path(manifest_path) if manifest_path else root / "analytics" / "dbt" / "target" / "manifest.json"
    if m_path.exists():
        try:
            data = json.loads(m_path.read_text(encoding="utf-8"))
            models = []
            for node_id, node in data.get("nodes", {}).items():
                if node.get("resource_type") == "model" and node.get("config", {}).get("materialized") == "incremental":
                    fqn = node.get("fqn", [])
                    orig_path = node.get("original_file_path", "")
                    if "standardize" in fqn or "standardize" in orig_path:
                        alias = node.get("alias") or node.get("name")
                        if alias:
                            models.append(alias)
            if models:
                return sorted(set(models))
        except Exception:
            pass
    return [
        "std_ac_valuation_metric",
        "std_tx_daily_price_bar",
        "std_tx_alpaca_daily_bar",
    ]


def build_raw_rebuild_command(
    endpoint: str,
    raw_ns: str,
    run_date: str,
    deliveries_file_name: str | None = None,
) -> list[str]:
    container_contract = f"/tmp/dag-gates/contracts/raw/sharadar/raw_sharadar_{endpoint}.schema.yaml"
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
        f"--target-namespace {raw_ns} "
    )
    if deliveries_file_name:
        fname = Path(deliveries_file_name).name
        bash_cmd += f"--deliveries-file /tmp/dag-gates/{fname} "
    bash_cmd += (
        f"--run-date {run_date} "
        f"--rebuild-endpoint "
        f"--manifest-root /tmp/dag-gates/manifests"
    )
    return ["docker", "exec", "spark-master", "bash", "-c", bash_cmd]


def get_latest_run_date(
    catalog: Any,
    raw_ns: str,
) -> str:
    try:
        raw_tbl = catalog.load_table(f"{raw_ns}.raw_load_log")
        rows = raw_tbl.scan().to_arrow().to_pylist()
        dates = [r["run_date"] for r in rows if r.get("run_date")]
        if dates:
            max_d = max(dates)
            if isinstance(max_d, str):
                return max_d
            return max_d.isoformat()
    except Exception:
        pass
    return dt.date.today().isoformat()


def run_cutover(
    prefix: str,
    mode: str,
    runner: Callable[..., Any] | None = None,
    catalog: Any | None = None,
    repo_root: Path | None = None,
    manifest_path: Path | None = None,
    ops_config_path: Path | None = None,
    snapshots_dir: Path | None = None,
    operator: str = "cutover",
    reason: str = "erd_b_cutover",
    run_date: str | None = None,
    deliveries_file: Path | str | None = None,
    parallel: int = 3,
) -> dict[str, Any]:
    if prefix not in ("rpa", "real"):
        raise ValueError(f"Prefix must be 'rpa' or 'real', got '{prefix}'")
    if mode not in ("plan", "execute"):
        raise ValueError(f"Mode must be 'plan' or 'execute', got '{mode}'")
    if parallel < 1:
        raise ValueError(f"--parallel must be >= 1, got {parallel}")

    root = (repo_root or REPO_ROOT).resolve()
    r = runner or _default_runner

    if prefix == "rpa":
        raw_ns = "rpa_raw"
        std_ns = "rpa_std"
        cur_ns = "rpa_cur"
        col_op_prefix = "rpa"
    else:
        raw_ns = "raw"
        std_ns = "standardize"
        cur_ns = "curated"
        col_op_prefix = ""

    ops_file = Path(ops_config_path or DEFAULT_OPS_CONFIG)
    if not ops_file.exists():
        raise FileNotFoundError(f"Ops config file not found: {ops_file}")
    ops_config = json.loads(ops_file.read_text(encoding="utf-8"))

    s_dir = (snapshots_dir or root).resolve()
    snapshots_path = s_dir / f"snapshots-before-{prefix}.json"

    if mode == "plan":
        if run_date:
            effective_run_date = run_date
        elif catalog is not None:
            effective_run_date = get_latest_run_date(catalog, raw_ns)
        else:
            effective_run_date = f"latest run_date của {raw_ns}"

        std_actions: list[str] = []
        for op in ops_config.get("standardize", {}).get("drop_columns", []):
            t_name = f"{std_ns}.{op['table'].split('.')[-1]}"
            cols = ", ".join(op.get("columns", []))
            std_actions.append(f"column_op drop_columns trên {t_name} ({cols})")
        for op in ops_config.get("standardize", {}).get("rename_columns", []):
            t_name = f"{std_ns}.{op['table'].split('.')[-1]}"
            renames = ", ".join(f"{k}:{v}" for k, v in op.get("renames", {}).items())
            std_actions.append(f"column_op rename_columns trên {t_name} ({renames})")
        std_actions.append("dbt build standardize (như replay/DAG, không unit test) với rewrite_floors")

        cur_actions: list[str] = []
        for op in ops_config.get("curated", {}).get("add_columns", []):
            t_name = f"{cur_ns}.{op['table'].split('.')[-1]}"
            cols = ", ".join(op.get("columns", []))
            cur_actions.append(f"column_op add_columns trên {t_name} ({cols})")
        for op in ops_config.get("curated", {}).get("drop_columns", []):
            t_name = f"{cur_ns}.{op['table'].split('.')[-1]}"
            cols = ", ".join(op.get("columns", []))
            cur_actions.append(f"column_op drop_columns trên {t_name} ({cols})")
        cur_actions.append("dbt build curated, recompute_from 1990-01-01")

        plan_report = {
            "prefix": prefix,
            "namespaces": {"raw": raw_ns, "standardize": std_ns, "curated": cur_ns},
            "parallel": parallel,
            "run_date": effective_run_date,
            "deliveries_file": str(deliveries_file) if deliveries_file else None,
            "steps": [
                {
                    "step": 1,
                    "layer": "raw",
                    "actions": [
                        f"ALTER TABLE volume -> split_adj_volume trên {raw_ns}.raw_sharadar_stocks, {raw_ns}.raw_sharadar_stocks__unresolved, {raw_ns}.raw_sharadar_funds, {raw_ns}.raw_sharadar_funds__unresolved",
                        f"run_batch --rebuild-endpoint cho stocks, funds, events, holdings_ticker, insiders, sp500, actions vào {raw_ns} (parallel {parallel})",
                    ],
                },
                {
                    "step": 2,
                    "layer": "standardize",
                    "actions": std_actions,
                },
                {
                    "step": 3,
                    "layer": "curated",
                    "actions": cur_actions,
                },
            ],
        }
        print(json.dumps(plan_report, indent=2))
        return plan_report

    cat = catalog or load_catalog("default")
    effective_run_date = run_date or get_latest_run_date(cat, raw_ns)

    existing_snapshot_data: dict[str, Any] = {}
    completed_steps: dict[str, bool] = {}
    if snapshots_path.exists():
        try:
            existing_snapshot_data = json.loads(snapshots_path.read_text(encoding="utf-8"))
            completed_steps = existing_snapshot_data.get("completed_steps", {})
        except Exception:
            pass

    if not existing_snapshot_data:
        captured_snapshots: dict[str, int | None] = {}
        target_namespaces = [raw_ns, std_ns, cur_ns]
        for ns in target_namespaces:
            try:
                tables = cat.list_tables(ns)
                for tbl_ident in tables:
                    full_tbl_name = f"{tbl_ident[0]}.{tbl_ident[1]}" if isinstance(tbl_ident, tuple) else str(tbl_ident)
                    try:
                        t = cat.load_table(full_tbl_name)
                        snap = t.current_snapshot()
                        captured_snapshots[full_tbl_name] = snap.snapshot_id if snap else None
                    except Exception:
                        pass
            except Exception:
                pass

        snapshot_record = {
            "prefix": prefix,
            "captured_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "snapshots": captured_snapshots,
            "completed_steps": completed_steps,
        }
        snapshots_path.write_text(json.dumps(snapshot_record, indent=2), encoding="utf-8")

    def _save_state():
        state = {
            "prefix": prefix,
            "captured_at": existing_snapshot_data.get("captured_at", dt.datetime.now(dt.timezone.utc).isoformat()),
            "snapshots": existing_snapshot_data.get("snapshots", {}),
            "completed_steps": completed_steps,
        }
        snapshots_path.write_text(json.dumps(state, indent=2), encoding="utf-8")

    raw_rename_tables = [
        "raw_sharadar_stocks",
        "raw_sharadar_stocks__unresolved",
        "raw_sharadar_funds",
        "raw_sharadar_funds__unresolved",
    ]
    for tbl_name in raw_rename_tables:
        full_table = f"{raw_ns}.{tbl_name}"
        try:
            tbl = cat.load_table(full_table)
            fields = {f.name.lower() for f in tbl.schema().fields}
            if "split_adj_volume" in fields and "volume" not in fields:
                continue
            if "volume" in fields:
                alter_cmd = [
                    "docker", "exec", "spark-thriftserver",
                    "beeline", "-u", "jdbc:hive2://localhost:10000",
                    "-e", f"ALTER TABLE {full_table} RENAME COLUMN volume TO split_adj_volume",
                ]
                r(alter_cmd)
        except Exception as exc:
            print(f"Cảnh báo khi kiểm tra bảng raw {full_table}: {exc}")

    rebuild_endpoints = ["stocks", "funds", "events", "holdings_ticker", "insiders", "sp500", "actions"]
    needed_raw_rebuild = any(not completed_steps.get(f"raw_rebuild_{ep}") for ep in rebuild_endpoints)
    if needed_raw_rebuild:
        copy_worktree_code(runner=r, repo_root=root)
        if deliveries_file:
            d_path = Path(deliveries_file)
            r([
                "docker", "cp",
                str(d_path),
                f"spark-master:/tmp/dag-gates/{d_path.name}",
            ])

        pending_endpoints = [ep for ep in rebuild_endpoints if not completed_steps.get(f"raw_rebuild_{ep}")]
        if pending_endpoints:
            state_lock = threading.Lock()

            def _rebuild_single_endpoint(ep: str) -> None:
                step_key = f"raw_rebuild_{ep}"
                rebuild_cmd = build_raw_rebuild_command(
                    endpoint=ep,
                    raw_ns=raw_ns,
                    run_date=effective_run_date,
                    deliveries_file_name=Path(deliveries_file).name if deliveries_file else None,
                )
                r(rebuild_cmd)
                with state_lock:
                    completed_steps[step_key] = True
                    _save_state()

            first_exc: Exception | None = None
            with ThreadPoolExecutor(max_workers=parallel) as executor:
                future_to_ep = {
                    executor.submit(_rebuild_single_endpoint, ep): ep
                    for ep in pending_endpoints
                }
                for future in as_completed(future_to_ep):
                    if future.cancelled():
                        continue
                    try:
                        future.result()
                    except Exception as exc:
                        if first_exc is None:
                            first_exc = exc
                            for f in future_to_ep:
                                f.cancel()

            if first_exc is not None:
                with state_lock:
                    _save_state()
                raise first_exc

    inc_models = get_incremental_standardize_models(manifest_path, repo_root=root)
    drop_ops = ops_config.get("standardize", {}).get("drop_columns", [])
    configured_drop_tables = {op["table"].split(".")[-1] for op in drop_ops}

    for model_name in inc_models:
        tbl_id = f"{std_ns}.{model_name}"
        try:
            t = cat.load_table(tbl_id)
            f_names = {f.name.lower() for f in t.schema().fields}
            if "pit_basis" in f_names and model_name not in configured_drop_tables:
                raise RuntimeError(
                    f"Thiếu thao tác column_op cho bảng incremental '{tbl_id}': "
                    f"cột 'pit_basis' vẫn còn trong bảng nhưng không có trong {ops_file.name}"
                )
        except Exception as exc:
            if "Thiếu thao tác" in str(exc):
                raise

    rename_ops = ops_config.get("standardize", {}).get("rename_columns", [])
    for op in drop_ops:
        t_name = op["table"]
        target_name = f"{std_ns}.{t_name.split('.')[-1]}"
        cols = op["columns"]
        already_dropped = False
        tbl_fields: set[str] = set()
        try:
            t = cat.load_table(target_name)
            tbl_fields = {f.name.lower() for f in t.schema().fields}
            if not any(c.lower() in tbl_fields for c in cols):
                already_dropped = True
        except Exception:
            pass

        if not already_dropped:
            pending_renames: dict[str, str] = {}
            for r_op in rename_ops:
                if r_op.get("table", "").split(".")[-1] == t_name.split(".")[-1]:
                    for old_c, new_c in r_op.get("renames", {}).items():
                        if old_c.lower() in tbl_fields:
                            pending_renames[old_c.lower()] = new_c.lower()

            run_column_op(
                op="drop_columns",
                model=t_name.split(".")[-1],
                table=target_name,
                key_cols=[],
                columns=cols,
                types=None,
                reason=op.get("reason", reason),
                operator=operator,
                catalog=cat,
                cmd_runner=r,
                namespace_prefix=col_op_prefix,
                pending_renames=pending_renames if pending_renames else None,
            )

    for op in rename_ops:
        t_name = op["table"]
        target_name = f"{std_ns}.{t_name.split('.')[-1]}"
        renames = op["renames"]
        already_renamed = False
        try:
            t = cat.load_table(target_name)
            f_names = {f.name.lower() for f in t.schema().fields}
            if all(new_c.lower() in f_names and old_c.lower() not in f_names for old_c, new_c in renames.items()):
                already_renamed = True
        except Exception:
            pass

        if not already_renamed:
            run_column_op(
                op="rename_columns",
                model=t_name.split(".")[-1],
                table=target_name,
                key_cols=[],
                columns=[],
                types=None,
                reason=op.get("reason", reason),
                operator=operator,
                catalog=cat,
                cmd_runner=r,
                renames=renames,
                namespace_prefix=col_op_prefix,
            )

    universe_vars: dict[str, Any] = {}
    if DEFAULT_CONFIG.exists():
        u_data = json.loads(DEFAULT_CONFIG.read_text(encoding="utf-8")) if DEFAULT_CONFIG.suffix == ".json" else None
        if u_data is None:
            import yaml
            u_data = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))
        universe_vars.update(build_vars(u_data))
    if DEFAULT_SOURCES.exists():
        import yaml
        s_data = yaml.safe_load(DEFAULT_SOURCES.read_text(encoding="utf-8"))
        universe_vars["settle_window_days"] = build_window_vars(s_data)
        universe_vars["publication"] = build_publication_vars(s_data)

    if not completed_steps.get("standardize_dbt_build"):
        windows = universe_vars.get("settle_window_days", {})
        rewrite_floors: dict[str, dict[str, str]] = {}

        sharadar_eps = sorted(windows.get("sharadar", {}).keys())
        if sharadar_eps:
            rewrite_floors["sharadar"] = {}
            for ep in sharadar_eps:
                rewrite_floors["sharadar"][ep] = FULL_REWRITE_FLOOR

        alpaca_eps = list(windows.get("alpaca", {}).keys())
        if alpaca_eps:
            rewrite_floors["alpaca"] = {}
            for ep in alpaca_eps:
                rewrite_floors["alpaca"][ep] = FULL_REWRITE_FLOOR

        dbt_std_vars = {
            "env_raw": raw_ns,
            "env_standardize": std_ns,
            "env_curated": cur_ns,
            "rewrite_floors": rewrite_floors,
        }
        dbt_std_vars.update(universe_vars)

        dbt_std_cmd = [
            "docker", "compose",
            "--env-file", str(root / ".env"),
            "-f", str(root / "infra" / "docker-compose.yml"),
            "run", "--rm", "--no-deps", "dbt", "build",
            "--select", "standardize", "resource_type:seed", "source:raw", "path:tests",
            "--exclude", "path:seeds/curated_pit", "curated+",
            "--exclude-resource-type", "unit_test",
            "--vars", json.dumps(dbt_std_vars),
            "--no-partial-parse",
        ]
        r(dbt_std_cmd)
        completed_steps["standardize_dbt_build"] = True
        _save_state()

    cur_add_ops = ops_config.get("curated", {}).get("add_columns", [])
    for op in cur_add_ops:
        t_name = op["table"]
        target_name = f"{cur_ns}.{t_name.split('.')[-1]}"
        cols = op["columns"]
        types = op.get("types", {})
        key = op.get("key", ["date", "security_id"])

        already_added = False
        try:
            t = cat.load_table(target_name)
            f_names = {f.name.lower() for f in t.schema().fields}
            if all(c.lower() in f_names for c in cols):
                already_added = True
        except Exception:
            pass

        if not already_added:
            run_column_op(
                op="add_columns",
                model=t_name.split(".")[-1],
                table=target_name,
                key_cols=key,
                columns=cols,
                types=types,
                reason=op.get("reason", reason),
                operator=operator,
                catalog=cat,
                cmd_runner=r,
                namespace_prefix=col_op_prefix,
            )

    cur_drop_ops = ops_config.get("curated", {}).get("drop_columns", [])
    for op in cur_drop_ops:
        t_name = op["table"]
        target_name = f"{cur_ns}.{t_name.split('.')[-1]}"
        cols = op["columns"]
        already_dropped = False
        try:
            t = cat.load_table(target_name)
            f_names = {f.name.lower() for f in t.schema().fields}
            if not any(c.lower() in f_names for c in cols):
                already_dropped = True
        except Exception:
            pass

        if not already_dropped:
            run_column_op(
                op="drop_columns",
                model=t_name.split(".")[-1],
                table=target_name,
                key_cols=[],
                columns=cols,
                types=None,
                reason=op.get("reason", reason),
                operator=operator,
                catalog=cat,
                cmd_runner=r,
                namespace_prefix=col_op_prefix,
            )

    if not completed_steps.get("curated_dbt_build"):
        latest_rd = effective_run_date or get_latest_run_date(cat, raw_ns)
        dbt_cur_vars = {
            "env_raw": raw_ns,
            "env_standardize": std_ns,
            "env_curated": cur_ns,
            "run_date": latest_rd,
            "recompute_from": "1990-01-01",
        }
        dbt_cur_vars.update(universe_vars)

        dbt_cur_cmd = [
            "docker", "compose",
            "--env-file", str(root / ".env"),
            "-f", str(root / "infra" / "docker-compose.yml"),
            "run", "--rm", "--no-deps", "dbt", "build",
            "--select", "curated",
            "--exclude", "curated_pit_test+",
            "--exclude-resource-type", "unit_test",
            "--vars", json.dumps(dbt_cur_vars),
            "--no-partial-parse",
        ]
        r(dbt_cur_cmd)
        completed_steps["curated_dbt_build"] = True
        _save_state()

    return {
        "prefix": prefix,
        "mode": mode,
        "parallel": parallel,
        "completed_steps": completed_steps,
        "status": "success",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Script cutover chuyển đổi hồ dữ liệu theo thiết kế ERD plan B.")
    parser.add_argument("--prefix", required=True, choices=["rpa", "real"], help="Tiền tố chạy: rpa hoặc real")
    mode_group = parser.add_mutually_exclusive_group(required=True)
    mode_group.add_argument("--plan", action="store_true", help="Chỉ in kế hoạch thực hiện, không thay đổi dữ liệu")
    mode_group.add_argument("--execute", action="store_true", help="Thực thi quy trình cutover")

    parser.add_argument("--manifest-path", default="", help="Đường dẫn file manifest.json của dbt")
    parser.add_argument("--ops-config", default="", help="Đường dẫn file erd_b_cutover_ops.json")
    parser.add_argument("--operator", default="cutover", help="Tên người thực hiện")
    parser.add_argument("--catalog", default="default", help="Tên Iceberg catalog (mặc định: default)")
    parser.add_argument("--run-date", default="", help="Ngày chạy (YYYY-MM-DD)")
    parser.add_argument("--deliveries-file", default="", help="Đường dẫn file deliveries JSON")
    parser.add_argument(
        "--parallel",
        type=int,
        default=3,
        help="Số endpoint raw chạy song song tối đa (mặc định: 3, tối thiểu: 1)",
    )

    args = parser.parse_args(argv)
    if args.parallel < 1:
        parser.error(f"--parallel must be >= 1, got {args.parallel}")
    mode = "plan" if args.plan else "execute"

    res = run_cutover(
        prefix=args.prefix,
        mode=mode,
        manifest_path=Path(args.manifest_path) if args.manifest_path else None,
        ops_config_path=Path(args.ops_config) if args.ops_config else None,
        operator=args.operator,
        catalog=load_catalog(args.catalog) if mode == "execute" else None,
        run_date=args.run_date or None,
        deliveries_file=Path(args.deliveries_file) if args.deliveries_file else None,
        parallel=args.parallel,
    )
    print(f"Cutover finished with status: {res.get('status', 'plan')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
