from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Callable

from pyspark.sql import functions as F

if TYPE_CHECKING:
    from pipelines.raw.scd2.job import TableIO

INTENT_SCHEMA = (
    "target_table string, from_date date, snap_target bigint, snap_unresolved bigint, "
    "opened_at timestamp, reason string"
)
INTENT_TABLE_NAME = "raw_apply_intent"
PROPAGATED_REASON = "tickers_reapply"


@dataclass(frozen=True)
class Intent:
    target_table: str
    from_date: date
    snap_target: int | None
    snap_unresolved: int | None
    opened_at: datetime
    reason: str


def _is_already_exists(exc: BaseException) -> bool:
    exc_type = type(exc).__name__.lower()
    exc_msg = str(exc).lower()
    markers = [
        "alreadyexistsexception",
        "tablealreadyexists",
        "already exists",
        "alreadyexist",
    ]
    return any(m in exc_type for m in markers) or any(m in exc_msg for m in markers)


def _is_iceberg_conflict(exc: BaseException) -> bool:
    exc_type = type(exc).__name__.lower()
    exc_msg = str(exc).lower()
    if "validationexception" in exc_type or "validationexception" in exc_msg:
        if "conflicting files" in exc_msg or "conflict" in exc_msg:
            return True
    conflict_markers = [
        "commitfailedexception",
        "cleanedupfailedcommitexception",
        "conflict",
        "concurrent",
        "conflicting files",
    ]
    return any(m in exc_type for m in conflict_markers) or any(m in exc_msg for m in conflict_markers)


def commit_with_retry(fn: Callable[[], None], attempts: int = 5) -> None:
    for attempt in range(attempts):
        try:
            fn()
            return
        except Exception as exc:
            if _is_already_exists(exc):
                return
            if attempt == attempts - 1 or not _is_iceberg_conflict(exc):
                raise
            time.sleep(2 ** attempt)


def ensure_intent_table(spark: SparkSession | Any, intent_table: str) -> None:
    if not hasattr(spark, "sql"):
        return

    try:
        exists = spark.catalog.tableExists(intent_table)
    except Exception:
        exists = False

    if not exists:
        def do_create() -> None:
            if "." in intent_table:
                ns = intent_table.split(".")[0]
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
            create_sql = f"CREATE TABLE IF NOT EXISTS {intent_table} ({INTENT_SCHEMA}) USING iceberg {tbl_props}"
            try:
                spark.sql(create_sql)
            except Exception as e:
                err_msg = str(e).lower()
                if "data_source_not_found" in err_msg or ("iceberg" in err_msg and "not found" in err_msg):
                    spark.sql(f"CREATE TABLE IF NOT EXISTS {intent_table} ({INTENT_SCHEMA}) {tbl_props}")
                else:
                    raise

        commit_with_retry(do_create)

    def do_set_props() -> None:
        try:
            spark.sql(
                f"ALTER TABLE {intent_table} SET TBLPROPERTIES ("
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
        cols = [f.name.lower() if hasattr(f, "name") else str(f).lower() for f in spark.table(intent_table).schema.fields]
    except Exception:
        return

    intent_columns = [
        ("target_table", "target_table string"),
        ("from_date", "from_date date"),
        ("snap_target", "snap_target bigint"),
        ("snap_unresolved", "snap_unresolved bigint"),
        ("opened_at", "opened_at timestamp"),
        ("reason", "reason string"),
    ]
    for col_name, col_def in intent_columns:
        if col_name not in cols:
            def do_add(name: str = col_name, definition: str = col_def) -> None:
                try:
                    curr = [f.name.lower() if hasattr(f, "name") else str(f).lower() for f in spark.table(intent_table).schema.fields]
                except Exception:
                    return
                if name in curr:
                    return
                try:
                    spark.sql(f"ALTER TABLE {intent_table} ADD COLUMNS ({definition})")
                except Exception as e:
                    try:
                        curr_after = [f.name.lower() if hasattr(f, "name") else str(f).lower() for f in spark.table(intent_table).schema.fields]
                    except Exception:
                        curr_after = []
                    if name in curr_after:
                        return
                    err_str = str(e).lower()
                    if "already exists" in err_str or "alreadyexist" in err_str:
                        return
                    raise

            commit_with_retry(do_add)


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


def pending_intent(io: TableIO, ns: str, target_table: str) -> Intent | None:
    intent_table = f"{ns}.{INTENT_TABLE_NAME}"
    df = io.read(intent_table)
    if df is None:
        return None

    target_short = target_table.split(".")[-1]
    filtered = df.filter(
        (df.target_table == target_table)
        | (df.target_table == target_short)
        | (df.target_table.endswith("." + target_short))
    )
    rows = filtered.collect()
    if not rows:
        return None

    sorted_rows = sorted(
        rows,
        key=lambda r: (
            r["from_date"] if isinstance(r["from_date"], date) else date.fromisoformat(str(r["from_date"])),
            _to_utc(r["opened_at"]),
        ),
    )
    best = sorted_rows[0]
    f_date = best["from_date"] if isinstance(best["from_date"], date) else date.fromisoformat(str(best["from_date"]))
    o_at = _to_utc(best["opened_at"])

    return Intent(
        target_table=str(best["target_table"]),
        from_date=f_date,
        snap_target=int(best["snap_target"]) if best["snap_target"] is not None else None,
        snap_unresolved=int(best["snap_unresolved"]) if best["snap_unresolved"] is not None else None,
        opened_at=o_at,
        reason=str(best["reason"] or ""),
    )


def open_intent(
    io: TableIO,
    log_table_ns: str,
    target_table: str,
    from_date: date,
    snap_target: int | None,
    snap_unresolved: int | None,
    reason: str,
    *,
    replace: bool = False,
) -> None:
    intent_table = f"{log_table_ns}.{INTENT_TABLE_NAME}"
    existing = pending_intent(io, log_table_ns, target_table)
    if existing is not None:
        if not replace and existing.from_date <= from_date:
            return
        close_intent(io, log_table_ns, target_table)

    if hasattr(io, "spark"):
        ensure_intent_table(io.spark, intent_table)

    record = (
        target_table,
        from_date,
        snap_target,
        snap_unresolved,
        datetime.now(timezone.utc),
        str(reason),
    )
    df = io.spark.createDataFrame([record], INTENT_SCHEMA)
    commit_with_retry(lambda: io.append(df, intent_table))


def close_intent(io: TableIO, ns: str, target_table: str) -> None:
    intent_table = f"{ns}.{INTENT_TABLE_NAME}"
    target_short = target_table.split(".")[-1]
    cond = (
        f"target_table = '{target_table}' "
        f"OR target_table = '{target_short}' "
        f"OR target_table = '{ns}.{target_short}'"
    )
    commit_with_retry(lambda: io.delete_where(intent_table, cond))
