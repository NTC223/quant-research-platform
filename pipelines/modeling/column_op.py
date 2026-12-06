from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Callable

from pyiceberg.catalog import load_catalog

from alpha_engine.iceberg_reader import ENGINE_TABLES
import yaml
from pipelines.modeling.build_log import (
    BUILD_LOG_TABLE,
    BuildRow,
    ColumnOpRow,
    ensure_column_op_log_table,
    latest_build,
    record_build,
    record_column_op,
)
from pipelines.modeling.stamp_build_id import new_build_id

UTC = dt.timezone.utc
REPO_ROOT = Path(__file__).resolve().parents[2]
DBT_MODELS_DIR = REPO_ROOT / "analytics" / "dbt" / "models"


class ConcurrentWriteError(RuntimeError):
    pass


class ColumnOrderMismatchError(ValueError):
    pass


def resolve_data_build_id(catalog: Any, finished_at: dt.datetime, table_name: str = BUILD_LOG_TABLE) -> str:
    cand_id = new_build_id(finished_at)
    latest = latest_build(catalog, table_name=table_name)
    if latest is None or not latest.data_build_id:
        return cand_id

    latest_id = latest.data_build_id
    if cand_id <= latest_id:
        try:
            latest_dt = dt.datetime.strptime(latest_id, "%Y-%m-%dT%H-%M-%SZ").replace(tzinfo=dt.timezone.utc)
            return new_build_id(latest_dt + dt.timedelta(seconds=1))
        except ValueError:
            return cand_id

    return cand_id


def merge_sql(target: str, key_cols: list[str], columns: list[str], select_sql: str) -> str:
    clean_select = select_sql.strip()
    while clean_select.endswith(";"):
        clean_select = clean_select[:-1].strip()

    join_on = " AND ".join(f"t.{k} = s.{k}" for k in key_cols)
    set_clause = ",\n  ".join(f"t.{c} = s.{c}" for c in columns)

    stmt1 = f"CREATE OR REPLACE TEMPORARY VIEW _column_op_source AS\n{clean_select};"
    stmt2 = (
        f"MERGE INTO {target} t\n"
        f"USING _column_op_source s\n"
        f"ON {join_on}\n"
        f"WHEN MATCHED THEN UPDATE SET\n"
        f"  {set_clause};"
    )
    stmt3 = "DROP VIEW IF EXISTS _column_op_source;"

    return f"{stmt1}\n\n{stmt2}\n\n{stmt3}\n"


def add_columns_sql(target: str, columns: dict[str, str]) -> str:
    col_defs = ", ".join(f"{col} {data_type}" for col, data_type in columns.items())
    return f"ALTER TABLE {target} ADD COLUMNS ({col_defs});"


def drop_columns_sql(target: str, columns: list[str]) -> str:
    col_list = ", ".join(columns)
    return f"ALTER TABLE {target} DROP COLUMNS ({col_list})"


def rename_columns_sql(
    target: str,
    renames_or_old: dict[str, str] | list[tuple[str, str]] | str,
    new: str | None = None,
) -> list[str] | str:
    if isinstance(renames_or_old, str) and new is not None:
        return f"ALTER TABLE {target} RENAME COLUMN {renames_or_old} TO {new}"
    if isinstance(renames_or_old, dict):
        pairs = list(renames_or_old.items())
    elif isinstance(renames_or_old, list):
        pairs = renames_or_old
    else:
        raise ValueError(f"Invalid renames argument: {renames_or_old}")
    return [f"ALTER TABLE {target} RENAME COLUMN {old} TO {new}" for old, new in pairs]


def resolve_model_path(
    table: str,
    model: str | None = None,
    repo_root: Path | None = None,
    namespace_prefix: str = "",
) -> Path:
    P = (namespace_prefix or "").strip()
    cur_ns = f"{P}_cur" if P else "curated"
    std_ns = f"{P}_std" if P else "standardize"
    raw_ns = f"{P}_raw" if P else "raw"

    if table.startswith("raw.") or (P and table.startswith(f"{raw_ns}.")):
        ns_raw = "raw" if table.startswith("raw.") else raw_ns
        raise ValueError(f"Namespace '{ns_raw}' is not supported (table '{table}' has no dbt model)")

    if "." in table:
        ns, tbl_name = table.split(".", 1)
        if ns in ("raw", raw_ns):
            raise ValueError(f"Namespace '{ns}' is not supported (table '{table}' has no dbt model)")
        if ns in ("curated", cur_ns):
            layer_dir = "curated"
        elif ns in ("standardize", std_ns):
            layer_dir = "standardize"
        else:
            raise ValueError(f"Unsupported namespace '{ns}' in table '{table}': only 'curated' and 'standardize' are supported")
    else:
        layer_dir = "curated"
        tbl_name = table

    model_name = model or tbl_name
    if model_name.endswith(".sql"):
        model_name = model_name[:-4]

    root = repo_root or DBT_MODELS_DIR
    search_dir = root / layer_dir
    if not search_dir.exists():
        cand = root / "analytics" / "dbt" / "models" / layer_dir
        if cand.exists():
            search_dir = cand

    matches = list(search_dir.glob(f"**/{model_name}.sql"))
    if not matches:
        raise FileNotFoundError(f"Could not find model file for '{model_name}' under {search_dir}")
    return matches[0]


def assert_snapshot_unchanged(expected: int | None, actual: int | None) -> None:
    if expected != actual:
        raise ConcurrentWriteError(
            f"Snapshot changed concurrently: expected {expected}, actual {actual}"
        )


def assert_column_order(table_cols: list[str], select_cols: list[str]) -> None:
    t_lower = [c.lower() for c in table_cols]
    s_lower = [c.lower() for c in select_cols]
    if t_lower != s_lower:
        raise ColumnOrderMismatchError(
            f"Column order mismatch:\n"
            f"  Table columns ({len(table_cols)}): {table_cols}\n"
            f"  Select columns ({len(select_cols)}): {select_cols}"
        )


def _k8s_runtime() -> bool:
    return os.environ.get("COLUMN_OP_RUNTIME", "compose") == "k8s"


def spark_exec_command(*args: str, stdin: bool = False) -> list[str]:
    if _k8s_runtime():
        return ["kubectl", "exec", *(["-i"] if stdin else []), "-n", "data", "spark-master-0",
                "-c", "spark-master", "--", *args]
    return ["docker", "exec", *(["-i"] if stdin else []), "spark-thriftserver", *args]


def beeline_command(*args: str) -> list[str]:
    jdbc = "jdbc:hive2://spark-thriftserver:10000" if _k8s_runtime() else "jdbc:hive2://localhost:10000"
    return spark_exec_command("beeline", "-u", jdbc, *args)


def dbt_compile_command(model: str, vars_dict: dict[str, Any]) -> list[str]:
    vars_json = json.dumps(vars_dict).replace('"', '\\"')
    compile_sh = (
        f"dbt compile --select {model} --vars \"{vars_json}\" > /tmp/c.log 2>&1 || "
        f"(cat /tmp/c.log >&2; exit 1) && "
        f"find /tmp/dbt-target/compiled -name \"{model}.sql\" -exec cat {{}} +"
    )
    if _k8s_runtime():
        return ["sh", "-c", f"cd {REPO_ROOT / 'analytics' / 'dbt'} && {compile_sh}"]
    return [
        "docker",
        "compose",
        "--env-file",
        ".env",
        "-f",
        "infra/docker-compose.yml",
        "run",
        "--rm",
        "--no-deps",
        "--entrypoint",
        "sh",
        "dbt",
        "-c",
        compile_sh,
    ]


def _split_sql_expressions(raw: str) -> list[str]:
    parts = []
    current: list[str] = []
    depth = 0
    in_single_quote = False
    in_double_quote = False

    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "'" and not in_double_quote:
            in_single_quote = not in_single_quote
            current.append(ch)
        elif ch == '"' and not in_single_quote:
            in_double_quote = not in_double_quote
            current.append(ch)
        elif not in_single_quote and not in_double_quote:
            if ch == "(":
                depth += 1
                current.append(ch)
            elif ch == ")":
                depth = max(0, depth - 1)
                current.append(ch)
            elif ch == "," and depth == 0:
                parts.append("".join(current).strip())
                current = []
            else:
                current.append(ch)
        else:
            current.append(ch)
        i += 1

    if current:
        tail = "".join(current).strip()
        if tail:
            parts.append(tail)
    return parts


def _normalize_type(t: str) -> str:
    s = t.strip().lower()
    s = re.sub(r"\(.*?\)", "", s).strip()
    mapping = {
        "integer": "int",
        "bigint": "long",
        "varchar": "string",
        "char": "string",
        "text": "string",
        "bool": "boolean",
    }
    return mapping.get(s, s)


def _type_matches(existing: str, requested: str) -> bool:
    return _normalize_type(existing) == _normalize_type(requested)


def _strip_comments_and_normalize(sql: str) -> str:
    clean = re.sub(r"\{#.*?#\}", "", sql, flags=re.DOTALL)
    out: list[str] = []
    i = 0
    n = len(clean)
    in_single = False
    in_double = False

    while i < n:
        ch = clean[i]
        if in_single:
            out.append(ch)
            if ch == "'":
                if i + 1 < n and clean[i + 1] == "'":
                    out.append(clean[i + 1])
                    i += 1
                else:
                    in_single = False
        elif in_double:
            out.append(ch)
            if ch == '"':
                if i + 1 < n and clean[i + 1] == '"':
                    out.append(clean[i + 1])
                    i += 1
                else:
                    in_double = False
        else:
            if ch == "'" and not in_double:
                in_single = True
                out.append(ch)
            elif ch == '"' and not in_single:
                in_double = True
                out.append(ch)
            elif ch == "-" and i + 1 < n and clean[i + 1] == "-":
                j = i + 2
                while j < n and clean[j] != "\n":
                    j += 1
                out.append(" ")
                i = j - 1
            elif ch == "/" and i + 1 < n and clean[i + 1] == "*":
                j = i + 2
                while j + 1 < n and not (clean[j] == "*" and clean[j + 1] == "/"):
                    j += 1
                out.append(" ")
                i = j + 1
            else:
                out.append(ch)
        i += 1
    return "".join(out)


def _find_select_from_clause(sql: str) -> str | None:
    clean_sql = _strip_comments_and_normalize(sql)

    m_final = re.search(r"\bfinal\s+as\s*\(", clean_sql, re.IGNORECASE)
    search_text = clean_sql
    if m_final:
        start_idx = m_final.end()
        depth = 1
        end_idx = start_idx
        in_s = False
        in_d = False
        i = start_idx
        n = len(clean_sql)
        while i < n:
            ch = clean_sql[i]
            if ch == "'" and not in_d:
                if in_s and i + 1 < n and clean_sql[i + 1] == "'":
                    i += 1
                else:
                    in_s = not in_s
            elif ch == '"' and not in_s:
                if in_d and i + 1 < n and clean_sql[i + 1] == '"':
                    i += 1
                else:
                    in_d = not in_d
            elif not in_s and not in_d:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        end_idx = i
                        break
            i += 1
        search_text = clean_sql[start_idx:end_idx]

    cols_start = None
    cols_end = None
    depth = 0
    in_s = False
    in_d = False
    i = 0
    n = len(search_text)
    while i < n:
        ch = search_text[i]
        if ch == "'" and not in_d:
            if in_s and i + 1 < n and search_text[i + 1] == "'":
                i += 1
            else:
                in_s = not in_s
        elif ch == '"' and not in_s:
            if in_d and i + 1 < n and search_text[i + 1] == '"':
                i += 1
            else:
                in_d = not in_d
        elif not in_s and not in_d:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            elif depth == 0:
                if cols_start is None:
                    if (i == 0 or not re.match(r"\w", search_text[i - 1])):
                        m = re.match(r"^select\b", search_text[i:], re.IGNORECASE)
                        if m:
                            cols_start = i + m.end()
                            i += m.end() - 1
                else:
                    if (i == 0 or not re.match(r"\w", search_text[i - 1])):
                        m = re.match(r"^from\b", search_text[i:], re.IGNORECASE)
                        if m:
                            cols_end = i
                            break
        i += 1

    if cols_start is not None and cols_end is not None:
        return search_text[cols_start:cols_end].strip()
    return None


def extract_select_columns(sql: str) -> list[str]:
    cols_raw = _find_select_from_clause(sql)
    if not cols_raw:
        raise ValueError(f"Could not extract select columns from SQL query:\n{sql[:300]}")

    parts = _split_sql_expressions(cols_raw)
    cols: list[str] = []
    for part in parts:
        part = re.sub(r"--.*", "", part).strip()
        if not part:
            continue
        m_as = re.search(r"\bas\s+([a-zA-Z0-9_]+)$", part, re.IGNORECASE)
        if m_as:
            cols.append(m_as.group(1))
        else:
            ident = part.split()[-1]
            ident = ident.split(".")[-1]
            ident = re.sub(r"[^a-zA-Z0-9_]", "", ident)
            if ident:
                cols.append(ident)

    if not cols:
        raise ValueError(f"No columns could be parsed from select clause:\n{cols_raw}")
    return cols


def _run_cmd_default(cmd: list[str] | str, shell: bool = False, input: str | None = None) -> str:
    res = subprocess.run(cmd, shell=shell, check=True, capture_output=True, text=True, input=input)
    return res.stdout


def _exec(runner: Callable[..., str], cmd: list[str] | str, input: str | None = None) -> str:
    if input is not None:
        try:
            return runner(cmd, input=input)
        except TypeError:
            return runner(cmd)
    return runner(cmd)


def get_universe_vars(extra_vars: dict[str, Any] | None = None) -> dict[str, Any]:
    from pipelines.modeling.universe_vars import (
        DEFAULT_CONFIG,
        DEFAULT_SOURCES,
        build_publication_vars,
        build_vars,
        build_window_vars,
    )
    vars_out: dict[str, Any] = {}
    if DEFAULT_CONFIG.exists():
        universe = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))
        vars_out.update(build_vars(universe))
    if DEFAULT_SOURCES.exists():
        sources = yaml.safe_load(DEFAULT_SOURCES.read_text(encoding="utf-8"))
        vars_out["settle_window_days"] = build_window_vars(sources)
        vars_out["publication"] = build_publication_vars(sources)
    if extra_vars:
        vars_out.update(extra_vars)
    return vars_out


def run_column_op(
    op: str,
    model: str | None,
    table: str,
    key_cols: list[str],
    columns: list[str],
    types: dict[str, str] | None,
    reason: str,
    operator: str,
    catalog: Any | None = None,
    cmd_runner: Callable[..., str] | None = None,
    renames: dict[str, str] | None = None,
    rename: dict[str, str] | None = None,
    namespace_prefix: str = "",
    pending_renames: dict[str, str] | None = None,
) -> dict[str, Any]:
    P = (namespace_prefix or "").strip()
    cur_ns = f"{P}_cur" if P else "curated"
    std_ns = f"{P}_std" if P else "standardize"
    raw_ns = f"{P}_raw" if P else "raw"
    col_op_log_table = f"{cur_ns}.curated_column_op_log"
    build_log_table = f"{cur_ns}.curated_build_log"
    raw_log_table = f"{raw_ns}.raw_load_log"

    if table.startswith("raw.") or (P and table.startswith(f"{raw_ns}.")):
        ns_raw = "raw" if table.startswith("raw.") else raw_ns
        raise ValueError(f"Namespace '{ns_raw}' is not supported (table '{table}' has no dbt model)")
    if "." in table:
        ns_check, tbl_name = table.split(".", 1)
        if ns_check in ("raw", raw_ns):
            raise ValueError(f"Namespace '{ns_check}' is not supported (table '{table}' has no dbt model)")
        if ns_check in ("curated", cur_ns):
            table = f"{cur_ns}.{tbl_name}"
            layer = "curated"
        elif ns_check in ("standardize", std_ns):
            table = f"{std_ns}.{tbl_name}"
            layer = "standardize"
        else:
            raise ValueError(f"Unsupported namespace '{ns_check}' in table '{table}': only 'curated' and 'standardize' are supported")
    else:
        tbl_name = table
        table = f"{cur_ns}.{tbl_name}"
        layer = "curated"

    actual_renames = renames or rename or {}
    if op == "rename_columns" and not actual_renames:
        raise ValueError("--rename is required for op rename_columns")

    if not model:
        model = table.split(".")[-1]

    runner = cmd_runner or _run_cmd_default
    cat = catalog or load_catalog("default")
    started_at = dt.datetime.now(UTC)
    op_id = f"col_op_{started_at.strftime('%Y%m%dT%H%M%SZ')}"
    snapshot_before = None
    op_recorded = False

    if op == "add_columns" and not types:
        raise ValueError("--types is required for op add_columns")

    tbl = None
    try:
        tbl = cat.load_table(table)
        curr_snap = tbl.current_snapshot()
        if curr_snap is not None:
            snapshot_before = curr_snap.snapshot_id
    except Exception:
        if op != "new_table":
            raise

    try:
        if op == "new_table":
            if _k8s_runtime():
                build_cmd = ["dbt", "build", "--project-dir", str(REPO_ROOT / "analytics" / "dbt"), "--select", model]
            else:
                build_cmd = [
                    "docker", "compose", "--env-file", ".env", "-f", "infra/docker-compose.yml",
                    "run", "--rm", "--no-deps", "dbt", "build", "--select", model,
                ]
            if P:
                build_vars = {
                    "env_raw": raw_ns,
                    "env_standardize": std_ns,
                    "env_curated": cur_ns,
                }
                build_cmd.extend(["--vars", json.dumps(build_vars)])
            _exec(runner, build_cmd)

            tbl = cat.load_table(table)
            curr_snap = tbl.current_snapshot()
            if curr_snap is None:
                raise RuntimeError(f"Table {table} has no snapshot after dbt build")
            snapshot_after = curr_snap.snapshot_id
            finished_at = dt.datetime.now(UTC)
            invariant_ok = True

            row_log = ColumnOpRow(
                op_id=op_id,
                op=op,
                table_name=table,
                columns=columns,
                reason=reason,
                operator=operator,
                started_at=started_at,
                finished_at=finished_at,
                snapshot_before=None,
                snapshot_after=snapshot_after,
                invariant_ok=invariant_ok,
            )
            record_column_op(cat, row_log, table_name=col_op_log_table)
            op_recorded = True

            endpoint_wm: dict[str, tuple[dt.datetime, dt.date]] = {}
            try:
                raw_tbl = cat.load_table(raw_log_table)
                raw_rows = raw_tbl.scan().to_arrow().to_pylist()
                for r in raw_rows:
                    src, ep = r.get("source"), r.get("endpoint")
                    if src and ep and r.get("run_date") and r.get("finished_at"):
                        cand_fin = _to_utc_datetime(r["finished_at"])
                        cand_rd = _to_date(r["run_date"])
                        ep_key = f"{src}.{ep}"
                        if ep_key not in endpoint_wm:
                            endpoint_wm[ep_key] = (cand_fin, cand_rd)
                        else:
                            prev_fin, prev_rd = endpoint_wm[ep_key]
                            if (cand_rd, cand_fin) > (prev_rd, prev_fin):
                                endpoint_wm[ep_key] = (cand_fin, cand_rd)
            except Exception:
                pass

            ready_through: dict[str, dt.date] = {}
            try:
                arrow_dates = tbl.scan(selected_fields=("date",)).to_arrow()["date"]
                if len(arrow_dates) > 0:
                    import pyarrow.compute as pc
                    max_d = pc.max(arrow_dates).as_py()
                    if max_d:
                        ready_through[table] = _to_date(max_d)
            except Exception:
                pass

            if layer == "standardize":
                norm_table = table
                is_engine_table = False
            else:
                norm_table = table
                is_engine_table = (f"curated.{tbl_name}" in ENGINE_TABLES) or (norm_table in ENGINE_TABLES)

            if is_engine_table or endpoint_wm:
                prev_build = latest_build(cat, table_name=build_log_table)
                if prev_build is None:
                    raise RuntimeError(
                        f"No existing build found in {build_log_table}; cannot update build log"
                    )
                new_snapshot_ids = dict(prev_build.snapshot_ids)
                if is_engine_table:
                    new_snapshot_ids[norm_table] = snapshot_after
                    if table != norm_table and table in new_snapshot_ids:
                        del new_snapshot_ids[table]

                new_ready_through = dict(prev_build.ready_through)
                if is_engine_table and ready_through:
                    new_date = ready_through.get(table) or ready_through.get(norm_table)
                    if new_date:
                        new_ready_through[norm_table] = new_date
                        if table != norm_table and table in new_ready_through:
                            del new_ready_through[table]

                new_endpoint_wm = dict(prev_build.endpoint_watermark)
                if endpoint_wm:
                    new_endpoint_wm.update(endpoint_wm)

                build_row = BuildRow(
                    data_build_id=resolve_data_build_id(cat, finished_at, table_name=build_log_table),
                    finished_at=finished_at,
                    snapshot_ids=new_snapshot_ids,
                    ready_through=new_ready_through,
                    endpoint_watermark=new_endpoint_wm,
                )
                record_build(cat, build_row, previous=prev_build, table_name=build_log_table)

            return {
                "op_id": op_id,
                "snapshot_before": None,
                "snapshot_after": snapshot_after,
                "invariant_ok": invariant_ok,
            }

        compile_vars = {"recompute_from": "1900-01-01"}
        if P:
            compile_vars["env_raw"] = raw_ns
            compile_vars["env_standardize"] = std_ns
            compile_vars["env_curated"] = cur_ns
        uv = get_universe_vars(compile_vars)

        compile_cmd = dbt_compile_command(model, uv)
        compiled_sql = _exec(runner, compile_cmd)

        if op == "drop_columns":
            select_cols = extract_select_columns(compiled_sql)
            select_cols_lower = [c.lower() for c in select_cols]
            still_selected = [c for c in columns if c.lower() in select_cols_lower]
            if still_selected:
                raise ValueError(f"model vẫn chọn cột bị bỏ: {', '.join(still_selected)}")

            tbl = cat.load_table(table)
            table_cols = [f.name for f in tbl.schema().fields]
            drop_set = {c.lower() for c in columns}
            table_cols_minus_dropped = [c for c in table_cols if c.lower() not in drop_set]
            if pending_renames:
                p_map = {old.lower(): new for old, new in pending_renames.items()}
                check_cols = [p_map.get(c.lower(), c) for c in table_cols_minus_dropped]
            else:
                check_cols = table_cols_minus_dropped
            assert_column_order(check_cols, select_cols)

            tbl = cat.load_table(table)
            curr_snap = tbl.current_snapshot()
            actual_before = curr_snap.snapshot_id if curr_snap else None
            assert_snapshot_unchanged(snapshot_before, actual_before)

            existing_col_names = {f.name.lower() for f in tbl.schema().fields}
            cols_to_drop = [c for c in columns if c.lower() in existing_col_names]
            if cols_to_drop:
                alter_sql = drop_columns_sql(table, cols_to_drop)
                beeline_drop_cmd = beeline_command("-e", alter_sql)
                _exec(runner, beeline_drop_cmd)

            tbl = cat.load_table(table)
            after_fields = {f.name.lower() for f in tbl.schema().fields}
            remaining_dropped = [c for c in columns if c.lower() in after_fields]
            if remaining_dropped:
                raise RuntimeError(f"Cột bị bỏ vẫn còn trong schema sau DROP COLUMNS: {remaining_dropped}")

            curr_snap = tbl.current_snapshot()
            snapshot_after = curr_snap.snapshot_id if curr_snap else None
            invariant_ok = (snapshot_after == snapshot_before)

            finished_at = dt.datetime.now(UTC)
            row_log = ColumnOpRow(
                op_id=op_id,
                op=op,
                table_name=table,
                columns=columns,
                reason=reason,
                operator=operator,
                started_at=started_at,
                finished_at=finished_at,
                snapshot_before=snapshot_before,
                snapshot_after=snapshot_after,
                invariant_ok=invariant_ok,
            )
            record_column_op(cat, row_log, table_name=col_op_log_table)
            op_recorded = True

            if not invariant_ok:
                raise RuntimeError(
                    f"Invariant check failed for table {table}: snapshot changed during drop_columns "
                    f"(before={snapshot_before}, after={snapshot_after})"
                )

            return {
                "op_id": op_id,
                "snapshot_before": snapshot_before,
                "snapshot_after": snapshot_after,
                "invariant_ok": invariant_ok,
            }

        if op == "rename_columns":
            select_cols = extract_select_columns(compiled_sql)
            select_cols_lower = [c.lower() for c in select_cols]

            old_still_selected = [old for old in actual_renames if old.lower() in select_cols_lower]
            if old_still_selected:
                raise ValueError(f"model vẫn chọn cột cũ: {', '.join(old_still_selected)}")

            tbl = cat.load_table(table)
            existing_fields = {f.name.lower(): f.name for f in tbl.schema().fields}
            for old_col, new_col in actual_renames.items():
                if new_col.lower() in existing_fields:
                    raise ValueError(f"Cột mới '{new_col}' đã tồn tại trong bảng '{table}'")
                if old_col.lower() not in existing_fields:
                    raise ValueError(f"Cột cũ '{old_col}' không tồn tại trong bảng '{table}'")

            table_cols = [f.name for f in tbl.schema().fields]
            rename_map = {old.lower(): new for old, new in actual_renames.items()}
            table_cols_renamed = [rename_map.get(c.lower(), c) for c in table_cols]
            assert_column_order(table_cols_renamed, select_cols)

            curr_snap = tbl.current_snapshot()
            actual_before = curr_snap.snapshot_id if curr_snap else None
            assert_snapshot_unchanged(snapshot_before, actual_before)

            alter_sqls = rename_columns_sql(table, actual_renames)
            for alter_sql in alter_sqls:
                beeline_rename_cmd = beeline_command("-e", alter_sql)
                _exec(runner, beeline_rename_cmd)

            tbl = cat.load_table(table)
            after_fields = {f.name.lower(): f.name for f in tbl.schema().fields}
            for old_col, new_col in actual_renames.items():
                if old_col.lower() in after_fields:
                    raise RuntimeError(f"Cột cũ '{old_col}' vẫn còn trong schema sau RENAME COLUMN")
                if new_col.lower() not in after_fields:
                    raise RuntimeError(f"Cột mới '{new_col}' không có trong schema sau RENAME COLUMN")

            curr_snap = tbl.current_snapshot()
            snapshot_after = curr_snap.snapshot_id if curr_snap else None
            invariant_ok = (snapshot_after == snapshot_before)

            finished_at = dt.datetime.now(UTC)
            logged_cols = columns if columns else [f"{k}:{v}" for k, v in actual_renames.items()]
            row_log = ColumnOpRow(
                op_id=op_id,
                op=op,
                table_name=table,
                columns=logged_cols,
                reason=reason,
                operator=operator,
                started_at=started_at,
                finished_at=finished_at,
                snapshot_before=snapshot_before,
                snapshot_after=snapshot_after,
                invariant_ok=invariant_ok,
            )
            record_column_op(cat, row_log, table_name=col_op_log_table)
            op_recorded = True

            if not invariant_ok:
                raise RuntimeError(
                    f"Invariant check failed for table {table}: snapshot changed during rename_columns "
                    f"(before={snapshot_before}, after={snapshot_after})"
                )

            return {
                "op_id": op_id,
                "snapshot_before": snapshot_before,
                "snapshot_after": snapshot_after,
                "invariant_ok": invariant_ok,
            }

        if op == "add_columns":
            if not types:
                raise ValueError("--types is required for op add_columns")

            tbl = cat.load_table(table)
            existing_fields = {f.name.lower(): f for f in tbl.schema().fields}
            cols_to_add: dict[str, str] = {}
            for col_name, req_type in types.items():
                col_lower = col_name.lower()
                if col_lower in existing_fields:
                    existing_type_str = str(existing_fields[col_lower].field_type)
                    if not _type_matches(existing_type_str, req_type):
                        raise ValueError(
                            f"Column '{col_name}' already exists in table '{table}' with type "
                            f"'{existing_type_str}', which differs from requested type '{req_type}'"
                        )
                else:
                    cols_to_add[col_name] = req_type

            if cols_to_add:
                alter_sql = add_columns_sql(table, cols_to_add)
                beeline_alter_cmd = beeline_command("-e", alter_sql)
                _exec(runner, beeline_alter_cmd)

        tbl = cat.load_table(table)
        table_cols = [f.name for f in tbl.schema().fields]
        select_cols = extract_select_columns(compiled_sql)
        assert_column_order(table_cols, select_cols)

        tbl = cat.load_table(table)
        curr_snap = tbl.current_snapshot()
        actual_before = curr_snap.snapshot_id if curr_snap else None
        assert_snapshot_unchanged(snapshot_before, actual_before)

        full_merge_script = merge_sql(table, key_cols, columns, compiled_sql)
        write_file_cmd = spark_exec_command("sh", "-c", "cat > /tmp/column_op.sql", stdin=True)
        _exec(runner, write_file_cmd, input=full_merge_script)

        beeline_merge_cmd = beeline_command("--silent=true", "-f", "/tmp/column_op.sql")
        _exec(runner, beeline_merge_cmd)

        tbl = cat.load_table(table)
        curr_snap = tbl.current_snapshot()
        if curr_snap is None:
            raise RuntimeError(f"Table {table} has no snapshot after merge")
        snapshot_after = curr_snap.snapshot_id

        from scripts.dev.check_column_invariant import check_column_invariant
        inv_res = check_column_invariant(
            table=tbl,
            table_name=table,
            before_snapshot_id=snapshot_before,
            after_snapshot_id=snapshot_after,
            changed_columns=columns,
            key_cols=key_cols,
        )
        invariant_ok = inv_res["invariant_ok"]

        finished_at = dt.datetime.now(UTC)
        row_log = ColumnOpRow(
            op_id=op_id,
            op=op,
            table_name=table,
            columns=columns,
            reason=reason,
            operator=operator,
            started_at=started_at,
            finished_at=finished_at,
            snapshot_before=snapshot_before,
            snapshot_after=snapshot_after,
            invariant_ok=invariant_ok,
        )
        record_column_op(cat, row_log, table_name=col_op_log_table)
        op_recorded = True

        if layer == "standardize":
            norm_table = table
            is_engine_table = False
        else:
            norm_table = table
            is_engine_table = (f"curated.{tbl_name}" in ENGINE_TABLES) or (norm_table in ENGINE_TABLES)

        if is_engine_table and invariant_ok:
            prev_build = latest_build(cat, table_name=build_log_table)
            if prev_build is None:
                raise RuntimeError(
                    f"No existing build found in {build_log_table}; cannot update build log for table {table}"
                )
            new_snapshot_ids = dict(prev_build.snapshot_ids)
            new_snapshot_ids[norm_table] = snapshot_after
            if table != norm_table and table in new_snapshot_ids:
                del new_snapshot_ids[table]

            build_row = BuildRow(
                data_build_id=resolve_data_build_id(cat, finished_at, table_name=build_log_table),
                finished_at=finished_at,
                snapshot_ids=new_snapshot_ids,
                ready_through=dict(prev_build.ready_through),
                endpoint_watermark=dict(prev_build.endpoint_watermark),
            )
            record_build(cat, build_row, previous=prev_build, table_name=build_log_table)

        if not invariant_ok:
            raise RuntimeError(f"Invariant check failed for table {table}: {inv_res}")

        return {
            "op_id": op_id,
            "snapshot_before": snapshot_before,
            "snapshot_after": snapshot_after,
            "invariant_ok": invariant_ok,
        }

    except Exception:
        if not op_recorded:
            finished_at = dt.datetime.now(UTC)
            try:
                fail_row = ColumnOpRow(
                    op_id=op_id,
                    op=op,
                    table_name=table,
                    columns=columns,
                    reason=reason,
                    operator=operator,
                    started_at=started_at,
                    finished_at=finished_at,
                    snapshot_before=snapshot_before,
                    snapshot_after=None,
                    invariant_ok=False,
                )
                record_column_op(cat, fail_row, table_name=col_op_log_table)
            except Exception:
                pass
        raise


def _to_utc_datetime(val: Any) -> dt.datetime:
    if isinstance(val, str):
        val = dt.datetime.fromisoformat(val)
    if isinstance(val, dt.datetime):
        return val if val.tzinfo else val.replace(tzinfo=UTC)
    return dt.datetime.now(UTC)


def _to_date(val: Any) -> dt.date:
    if isinstance(val, dt.date) and not isinstance(val, dt.datetime):
        return val
    if isinstance(val, dt.datetime):
        return val.date()
    if isinstance(val, str):
        return dt.date.fromisoformat(val)
    raise ValueError(f"Cannot convert {val!r} to date")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="CLI thực hiện thao tác cột (add_columns, fix_columns, new_table, drop_columns, rename_columns) có ghi sổ và kiểm I3-cột."
    )
    parser.add_argument(
        "--op",
        required=True,
        choices=["add_columns", "fix_columns", "new_table", "drop_columns", "rename_columns"],
        help="Thao tác cột: add_columns, fix_columns, new_table, drop_columns, hoặc rename_columns",
    )
    parser.add_argument("--model", default="", help="Tên dbt model (vd: curated_fields_price_daily)")
    parser.add_argument("--table", required=True, help="Tên bảng kèm namespace (vd: curated.curated_fields_price_daily)")
    parser.add_argument("--key", default="date,security_id", help="Các cột khoá phân cách bằng dấu phẩy (mặc định: date,security_id)")
    parser.add_argument("--columns", default="", help="Các cột thay đổi / thêm mới phân cách bằng dấu phẩy (vd: c1,c2)")
    parser.add_argument("--types", default="", help="Kiểu dữ liệu cho add_columns dạng c1=double,c2=string")
    parser.add_argument("--rename", default="", help="Các cặp cột đổi tên dạng cũ:mới phân cách bằng dấu phẩy (vd: vendor_market_cap:market_cap)")
    parser.add_argument("--reason", required=True, help="Lý do thực hiện thao tác cột")
    parser.add_argument("--operator", required=True, help="Tên người thực hiện")
    parser.add_argument("--catalog", default="default", help="Tên Iceberg catalog (mặc định: default)")
    parser.add_argument(
        "--namespace-prefix",
        default="",
        help="Tiền tố namespace (vd: rpa -> rpa_std, rpa_cur). Mặc định rỗng.",
    )

    args = parser.parse_args(argv)

    key_cols = [k.strip() for k in args.key.split(",") if k.strip()]
    columns = [c.strip() for c in args.columns.split(",") if c.strip()]

    types_dict: dict[str, str] = {}
    if args.types:
        for item in args.types.split(","):
            if "=" in item:
                col_name, col_type = item.split("=", 1)
                types_dict[col_name.strip()] = col_type.strip()

    if args.op == "add_columns" and not types_dict:
        parser.error("--types is required for op add_columns (vd: --types col1=double,col2=string)")

    renames_dict: dict[str, str] = {}
    if args.rename:
        for item in args.rename.split(","):
            item = item.strip()
            if ":" in item:
                old_c, new_c = item.split(":", 1)
                renames_dict[old_c.strip()] = new_c.strip()

    if args.op == "rename_columns" and not renames_dict:
        parser.error("--rename is required for op rename_columns (vd: --rename vendor_market_cap:market_cap)")

    cat = load_catalog(args.catalog)
    res = run_column_op(
        op=args.op,
        model=args.model or args.table.split(".")[-1],
        table=args.table,
        key_cols=key_cols,
        columns=columns,
        types=types_dict if types_dict else None,
        reason=args.reason,
        operator=args.operator,
        catalog=cat,
        renames=renames_dict if renames_dict else None,
        namespace_prefix=args.namespace_prefix,
    )

    print(json.dumps(res, indent=2))
    return 0 if res["invariant_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
