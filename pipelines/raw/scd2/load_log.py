from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pyspark.sql import DataFrame, SparkSession

from pipelines.raw.scd2.rules import AppliedRun, combine_modes

LOG_TABLE_NAME = "raw_load_log"
LOG_SCHEMA = (
    "target_table string, source string, endpoint string, run_date date, mode string, rows_delivered bigint, "
    "rows_duplicate bigint, rows_unresolved bigint, rows_refused bigint, refused_age_p50 int, refused_age_p90 int, "
    "refused_age_max int, rows_new bigint, rows_changed bigint, rows_unchanged bigint, rows_removed bigint, applied_at timestamp, "
    "requested_at_max timestamp, slot_id string, scope_keys array<string>, pulled_at timestamp, "
    "snap_before_target bigint, snap_before_unresolved bigint, snap_after_target bigint, snap_after_unresolved bigint, deliveries string"
)


@dataclass(frozen=True)
class LoggedUnit:
    run_date: date
    snap_before_target: int | None
    snap_before_unresolved: int | None
    snap_after_target: int | None
    snap_after_unresolved: int | None = None


def applied_runs(log_df: DataFrame | None, target_table: str) -> list[AppliedRun]:
    if log_df is None:
        return []
    target_short = target_table.split(".")[-1]
    filtered_df = log_df.filter(
        (log_df.target_table == target_table)
        | (log_df.target_table == target_short)
        | (log_df.target_table.endswith("." + target_short))
    )
    cols = filtered_df.columns
    select_cols = ["run_date", "mode"]
    if "slot_id" in cols:
        select_cols.append("slot_id")
    if "scope_keys" in cols:
        select_cols.append("scope_keys")

    rows = filtered_df.select(*select_cols).collect()
    by_key: dict[tuple[date, str], dict[str, Any]] = {}
    for row in rows:
        r_date = row["run_date"] if isinstance(row["run_date"], date) else date.fromisoformat(str(row["run_date"]))
        m = str(row["mode"]) if row["mode"] is not None else ""
        s_id = str(row["slot_id"]) if ("slot_id" in row and row["slot_id"] is not None) else "manual"
        s_keys = list(row["scope_keys"]) if ("scope_keys" in row and row["scope_keys"] is not None) else []
        key = (r_date, s_id)
        if key not in by_key:
            by_key[key] = {"modes": [], "scope_keys": set()}
        by_key[key]["modes"].append(m)
        by_key[key]["scope_keys"].update(s_keys)

    return [
        AppliedRun(
            run_date=r_date,
            slot_id=s_id,
            mode=combine_modes(info["modes"]),
            scope_keys=tuple(sorted(info["scope_keys"])),
        )
        for (r_date, s_id), info in by_key.items()
    ]


def applied_times(log_df: DataFrame | None, target_table: str) -> dict[tuple[str, str], int]:
    if log_df is None or "applied_at" not in log_df.columns:
        return {}
    target_short = target_table.split(".")[-1]
    filtered_df = log_df.filter(
        (log_df.target_table == target_table)
        | (log_df.target_table == target_short)
        | (log_df.target_table.endswith("." + target_short))
    )
    select_cols = ["run_date", "applied_at"] + (["slot_id"] if "slot_id" in filtered_df.columns else [])
    out: dict[tuple[str, str], int] = {}
    for row in filtered_df.select(*select_cols).collect():
        slot_id = str(row["slot_id"]) if ("slot_id" in row and row["slot_id"] is not None) else "manual"
        key = (str(row["run_date"]), slot_id)
        out[key] = max(out.get(key, 0), int(row["applied_at"].timestamp() * 1000))
    return out


def ensure_load_log_schema(spark: SparkSession | Any, log_table: str) -> None:
    if not hasattr(spark, "sql"):
        return

    from pipelines.raw.scd2.intents import commit_with_retry

    try:
        exists = spark.catalog.tableExists(log_table)
    except Exception:
        exists = False

    if not exists:
        def do_create() -> None:
            if "." in log_table:
                ns = log_table.split(".")[0]
                try:
                    spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {ns}")
                except Exception:
                    try:
                        spark.sql(f"CREATE DATABASE IF NOT EXISTS {ns}")
                    except Exception:
                        pass
            tbl_props = (
                "TBLPROPERTIES ("
                "'write.delete.isolation-level'='snapshot', "
                "'write.update.isolation-level'='snapshot', "
                "'write.merge.isolation-level'='snapshot')"
            )
            create_sql = f"CREATE TABLE IF NOT EXISTS {log_table} ({LOG_SCHEMA}) USING iceberg {tbl_props}"
            try:
                spark.sql(create_sql)
            except Exception as e:
                err_msg = str(e).lower()
                if "data_source_not_found" in err_msg or ("iceberg" in err_msg and "not found" in err_msg):
                    spark.sql(f"CREATE TABLE IF NOT EXISTS {log_table} ({LOG_SCHEMA}) {tbl_props}")
                else:
                    raise

        commit_with_retry(do_create)

    def do_set_props() -> None:
        try:
            spark.sql(
                f"ALTER TABLE {log_table} SET TBLPROPERTIES ("
                "'write.delete.isolation-level'='snapshot', "
                "'write.update.isolation-level'='snapshot', "
                "'write.merge.isolation-level'='snapshot')"
            )
        except Exception as e:
            err_msg = str(e).lower()
            if "not supported" in err_msg or "unsupported" in err_msg:
                return
            raise

    commit_with_retry(do_set_props)

    try:
        cols = [f.name.lower() if hasattr(f, "name") else str(f).lower() for f in spark.table(log_table).schema.fields]
    except Exception:
        return

    columns_to_add = [
        ("requested_at_max", "requested_at_max timestamp"),
        ("slot_id", "slot_id string"),
        ("scope_keys", "scope_keys array<string>"),
        ("pulled_at", "pulled_at timestamp"),
        ("snap_before_target", "snap_before_target bigint"),
        ("snap_before_unresolved", "snap_before_unresolved bigint"),
        ("snap_after_target", "snap_after_target bigint"),
        ("snap_after_unresolved", "snap_after_unresolved bigint"),
        ("deliveries", "deliveries string"),
    ]

    for col_name, col_def in columns_to_add:
        if col_name not in cols:
            def do_add_col(name: str = col_name, definition: str = col_def) -> None:
                try:
                    curr = [f.name.lower() if hasattr(f, "name") else str(f).lower() for f in spark.table(log_table).schema.fields]
                except Exception:
                    return
                if name in curr:
                    return
                try:
                    spark.sql(f"ALTER TABLE {log_table} ADD COLUMNS ({definition})")
                except Exception as e:
                    try:
                        curr_after = [f.name.lower() if hasattr(f, "name") else str(f).lower() for f in spark.table(log_table).schema.fields]
                    except Exception:
                        curr_after = []
                    if name in curr_after:
                        return
                    err_str = str(e).lower()
                    if "already exists" in err_str or "alreadyexist" in err_str:
                        return
                    raise

            commit_with_retry(do_add_col)


def extract_requested_at_max(df: DataFrame | Any) -> datetime | None:
    if df is None or not hasattr(df, "columns") or "requested_at" not in df.columns:
        return None
    try:
        from pyspark.sql import functions as F
        col_expr = F.max("requested_at")
    except ImportError:
        col_expr = "max(requested_at)"

    res = df.agg(col_expr).collect()
    if res and len(res) > 0:
        return res[0][0]
    return None


def build_log_record(
    target_table: str,
    source: str,
    endpoint: str,
    run_date: date,
    mode: str,
    rows_delivered: int,
    rows_duplicate: int,
    rows_unresolved: int,
    rows_refused: int,
    refused_age_p50: int | None,
    refused_age_p90: int | None,
    refused_age_max: int | None,
    rows_new: int,
    rows_changed: int,
    rows_unchanged: int,
    rows_removed: int,
    applied_at: datetime,
    requested_at_max: datetime | None = None,
    slot_id: str = "manual",
    scope_keys: list[str] | tuple[str, ...] | None = None,
    pulled_at: datetime | None = None,
    snap_before_target: int | None = None,
    snap_before_unresolved: int | None = None,
    snap_after_target: int | None = None,
    snap_after_unresolved: int | None = None,
    deliveries: str | dict[str, str] | None = None,
) -> tuple:
    if isinstance(deliveries, dict):
        deliv_str: str | None = json.dumps(deliveries, sort_keys=True)
    else:
        deliv_str = deliveries

    return (
        target_table,
        str(source),
        str(endpoint),
        run_date,
        str(mode),
        int(rows_delivered),
        int(rows_duplicate),
        int(rows_unresolved),
        int(rows_refused),
        refused_age_p50,
        refused_age_p90,
        refused_age_max,
        int(rows_new),
        int(rows_changed),
        int(rows_unchanged),
        int(rows_removed),
        applied_at,
        requested_at_max,
        str(slot_id or "manual"),
        list(scope_keys or []),
        pulled_at,
        snap_before_target,
        snap_before_unresolved,
        snap_after_target,
        snap_after_unresolved,
        deliv_str,
    )


def _to_utc(dt: Any) -> datetime:
    if dt is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    if isinstance(dt, datetime):
        return dt.astimezone(timezone.utc) if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    if isinstance(dt, str):
        try:
            parsed = datetime.fromisoformat(dt)
            return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
        except Exception:
            return datetime.min.replace(tzinfo=timezone.utc)
    return datetime.min.replace(tzinfo=timezone.utc)


def logged_fingerprints(log_df: DataFrame | None, target_table: str) -> dict[date, dict[str, str]]:
    if log_df is None:
        return {}
    target_short = target_table.split(".")[-1]
    filtered_df = log_df.filter(
        (log_df.target_table == target_table)
        | (log_df.target_table == target_short)
        | (log_df.target_table.endswith("." + target_short))
    )
    cols = filtered_df.columns
    has_deliveries = "deliveries" in cols
    select_cols = ["run_date"]
    if has_deliveries:
        select_cols.append("deliveries")
    if "applied_at" in cols:
        select_cols.append("applied_at")

    rows = filtered_df.select(*select_cols).collect()
    if "applied_at" in cols:
        rows = sorted(
            rows,
            key=lambda r: _to_utc(r["applied_at"]),
        )

    out: dict[date, dict[str, str]] = {}
    for row in rows:
        r_date = row["run_date"] if isinstance(row["run_date"], date) else date.fromisoformat(str(row["run_date"]))
        if not has_deliveries or row["deliveries"] is None:
            out[r_date] = {}
        else:
            raw_str = row["deliveries"]
            try:
                out[r_date] = json.loads(raw_str) if isinstance(raw_str, str) else {}
            except Exception:
                out[r_date] = {}
    return out


def logged_units(log_df: DataFrame | None, target_table: str) -> list[LoggedUnit]:
    if log_df is None:
        return []
    target_short = target_table.split(".")[-1]
    filtered_df = log_df.filter(
        (log_df.target_table == target_table)
        | (log_df.target_table == target_short)
        | (log_df.target_table.endswith("." + target_short))
    )
    cols = filtered_df.columns
    select_cols = ["run_date"]
    for col_name in ("snap_before_target", "snap_before_unresolved", "snap_after_target", "snap_after_unresolved", "applied_at"):
        if col_name in cols:
            select_cols.append(col_name)

    rows = filtered_df.select(*select_cols).collect()
    by_date: dict[date, Any] = {}
    for row in rows:
        r_date = row["run_date"] if isinstance(row["run_date"], date) else date.fromisoformat(str(row["run_date"]))
        if r_date not in by_date:
            by_date[r_date] = row
        else:
            prev = by_date[r_date]
            p_app = _to_utc(prev["applied_at"]) if "applied_at" in cols else datetime.min.replace(tzinfo=timezone.utc)
            curr_app = _to_utc(row["applied_at"]) if "applied_at" in cols else datetime.min.replace(tzinfo=timezone.utc)
            if curr_app >= p_app:
                by_date[r_date] = row

    res: list[LoggedUnit] = []
    for r_date in sorted(by_date.keys()):
        row = by_date[r_date]
        res.append(
            LoggedUnit(
                run_date=r_date,
                snap_before_target=int(row["snap_before_target"]) if "snap_before_target" in cols and row["snap_before_target"] is not None else None,
                snap_before_unresolved=int(row["snap_before_unresolved"]) if "snap_before_unresolved" in cols and row["snap_before_unresolved"] is not None else None,
                snap_after_target=int(row["snap_after_target"]) if "snap_after_target" in cols and row["snap_after_target"] is not None else None,
                snap_after_unresolved=int(row["snap_after_unresolved"]) if "snap_after_unresolved" in cols and row["snap_after_unresolved"] is not None else None,
            )
        )
    return res


def pinned_after_snapshot(log_df: DataFrame | None, target_table: str, run_date: date) -> int | None:
    units = logged_units(log_df, target_table)
    for u in units:
        if u.run_date == run_date:
            return u.snap_after_target
    return None


def replace_log_from(
    io: Any,
    log_table: str,
    target_table: str,
    from_date: date,
    records: list[tuple] | DataFrame,
) -> None:
    from pipelines.raw.scd2.intents import commit_with_retry

    if hasattr(io, "spark") and not hasattr(io, "tables"):
        ensure_load_log_schema(io.spark, log_table)

    target_short = target_table.split(".")[-1]
    cond = (
        f"(target_table = '{target_table}' "
        f"OR target_table = '{target_short}' "
        f"OR target_table LIKE '%.{target_short}') "
        f"AND run_date >= DATE '{from_date}'"
    )

    def do_replace() -> None:
        io.delete_where(log_table, cond)
        if isinstance(records, list):
            if records:
                df = io.spark.createDataFrame(records, LOG_SCHEMA)
                io.append(df, log_table)
        else:
            if hasattr(records, "rdd") and not records.rdd.isEmpty():
                io.append(records, log_table)

    commit_with_retry(do_replace)
