from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from typing import Any, Callable, Protocol

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.window import Window
from pyspark.storagelevel import StorageLevel

from pipelines.raw.contract import contract_schema_ddl
from pipelines.raw.iceberg_writer import table_exists, write_iceberg_table
from pipelines.raw.scd2.frames import (
    STATUS,
    UnitCounts,
    apply_run,
    dedupe_within_run,
    effective_unit,
    run_counts,
    undo_run,
    with_attr_hash,
)
from pipelines.raw.scd2.intents import (
    INTENT_TABLE_NAME,
    PROPAGATED_REASON,
    Intent,
    close_intent,
    open_intent,
    pending_intent,
)
from pipelines.raw.scd2.load_log import (
    LOG_SCHEMA,
    LOG_TABLE_NAME,
    applied_runs,
    build_log_record,
    ensure_load_log_schema,
    extract_requested_at_max,
    logged_units,
    pinned_after_snapshot,
    replace_log_from,
)
from pipelines.raw.scd2.resolve import resolve_permaticker
from pipelines.raw.scd2.resolve_cutoff import resolve_cutoff
from pipelines.raw.scd2.rules import (
    AppliedRun,
    LandingModeError,
    _order_key,
    acceptance_floor,
    combine_modes,
    delivery_floor,
    previous_run,
    validate_landing_mode,
)
from pipelines.raw.scd2.spec import load_scd2_spec
from pipelines.raw.scd2.units import (
    Delivery,
    delivery_order_key,
    fingerprint,
    group_units,
    unit_scope_keys,
)


class SnapshotExpiredError(Exception):
    def __init__(self, table: str, snapshot_id: int | None, message: str | None = None):
        msg = message or f"Snapshot {snapshot_id} for table {table} has expired or does not exist"
        super().__init__(msg)
        self.table = table
        self.snapshot_id = snapshot_id


class TableIO(Protocol):
    spark: SparkSession

    def read(self, table: str) -> DataFrame | None: ...
    def overwrite_partitions(self, df: DataFrame, table: str, table_config: dict[str, Any] | None = None) -> None: ...
    def replace(self, df: DataFrame, table: str, table_config: dict[str, Any] | None = None) -> None: ...
    def append(self, df: DataFrame, table: str) -> None: ...
    def delete_run(self, table: str, run_date: date) -> None: ...
    def delete_where(self, table: str, condition_sql: str) -> None: ...
    def current_snapshot(self, table: str) -> int | None: ...
    def rollback(self, table: str, snapshot_id: int | None) -> None: ...
    def read_at(self, table: str, snapshot_id: int | None) -> DataFrame | None: ...


class IcebergIO:
    def __init__(self, spark: SparkSession):
        self.spark = spark

    def read(self, table: str) -> DataFrame | None:
        if table_exists(self.spark, table):
            return self.spark.table(table)
        return None

    def overwrite_partitions(self, df: DataFrame, table: str, table_config: dict[str, Any] | None = None) -> None:
        write_iceberg_table(df, table, write_mode="overwrite-partitions", table_config=table_config)

    def replace(self, df: DataFrame, table: str, table_config: dict[str, Any] | None = None) -> None:
        write_iceberg_table(df, table, write_mode="replace-table", table_config=table_config)

    def append(self, df: DataFrame, table: str) -> None:
        if table.endswith(LOG_TABLE_NAME):
            cfg = {"partition_strategy": {"spec": []}}
            ensure_load_log_schema(self.spark, table)
        else:
            cfg = None
        write_iceberg_table(df, table, write_mode="append", table_config=cfg)

    def delete_run(self, table: str, run_date: date) -> None:
        if table_exists(self.spark, table):
            self.spark.sql(f"DELETE FROM {table} WHERE run_date = DATE '{run_date}'")

    def delete_where(self, table: str, condition_sql: str) -> None:
        if table_exists(self.spark, table):
            self.spark.sql(f"DELETE FROM {table} WHERE {condition_sql}")

    def current_snapshot(self, table: str) -> int | None:
        if not table_exists(self.spark, table):
            return None
        try:
            history_df = self.spark.table(f"{table}.history")
            rows = (
                history_df.filter(F.col("is_current_ancestor") == True)  # noqa: E712
                .sort(F.col("made_current_at").desc())
                .limit(1)
                .collect()
            )
            if rows:
                return int(rows[0]["snapshot_id"])
            snaps_df = self.spark.table(f"{table}.snapshots")
            s_rows = snaps_df.sort(F.col("committed_at").desc()).limit(1).collect()
            if s_rows:
                return int(s_rows[0]["snapshot_id"])
        except Exception:
            return None
        return None

    def rollback(self, table: str, snapshot_id: int | None) -> None:
        if not table_exists(self.spark, table):
            return
        if snapshot_id is None:
            self.spark.sql(f"DELETE FROM {table} WHERE 1=1")
            return
        parts = table.split(".")
        if len(parts) >= 3:
            catalog = parts[0]
            call_sql = f"CALL {catalog}.system.rollback_to_snapshot(table => '{table}', snapshot_id => {snapshot_id})"
        else:
            call_sql = f"CALL system.rollback_to_snapshot(table => '{table}', snapshot_id => {snapshot_id})"
        try:
            self.spark.sql(call_sql)
        except Exception as exc:
            raise SnapshotExpiredError(table, snapshot_id) from exc

    def read_at(self, table: str, snapshot_id: int | None) -> DataFrame | None:
        if snapshot_id is None:
            return None
        if not table_exists(self.spark, table):
            return None
        try:
            return self.spark.read.option("snapshot-id", str(snapshot_id)).table(table)
        except Exception:
            return None


class MemoryIO:
    def __init__(self, spark: SparkSession):
        self.spark = spark
        self.tables: dict[str, DataFrame] = {}
        self.snapshots: dict[str, dict[int, DataFrame]] = {}
        self.current_snapshots: dict[str, int | None] = {}
        self._next_snapshot_id: int = 1
        self.fail_next_append: bool = False

    def _materialize(self, df: DataFrame) -> DataFrame:
        return self.spark.createDataFrame(df.collect(), df.schema)

    def _record_snapshot(self, table: str) -> int:
        snap_id = self._next_snapshot_id
        self._next_snapshot_id += 1
        if table not in self.snapshots:
            self.snapshots[table] = {}
        self.snapshots[table][snap_id] = self.tables[table]
        self.current_snapshots[table] = snap_id
        return snap_id

    def current_snapshot(self, table: str) -> int | None:
        if table not in self.tables:
            return None
        return self.current_snapshots.get(table)

    def rollback(self, table: str, snapshot_id: int | None) -> None:
        if table not in self.tables:
            return
        if snapshot_id is None:
            empty_df = self.spark.createDataFrame([], self.tables[table].schema)
            self.tables[table] = empty_df
            self.current_snapshots[table] = None
            return
        if table not in self.snapshots or snapshot_id not in self.snapshots[table]:
            raise SnapshotExpiredError(table, snapshot_id)
        self.tables[table] = self.snapshots[table][snapshot_id]
        self.current_snapshots[table] = snapshot_id

    def read_at(self, table: str, snapshot_id: int | None) -> DataFrame | None:
        if snapshot_id is None or table not in self.snapshots:
            return None
        return self.snapshots[table].get(snapshot_id)

    def delete_where(self, table: str, condition_sql: str) -> None:
        if table in self.tables:
            filtered = self.tables[table].filter(F.expr(f"not ({condition_sql})"))
            self.tables[table] = self._materialize(filtered)
            self._record_snapshot(table)

    def read(self, table: str) -> DataFrame | None:
        return self.tables.get(table)

    def overwrite_partitions(self, df: DataFrame, table: str, table_config: dict[str, Any] | None = None) -> None:
        if df.rdd.isEmpty() or "origin_date" not in df.columns:
            if table not in self.tables:
                self.tables[table] = self._materialize(df)
                self._record_snapshot(table)
            return
        months = [
            row[0]
            for row in df.select(F.trunc("origin_date", "month")).distinct().collect()
            if row[0] is not None
        ]
        if table in self.tables:
            existing = self.tables[table]
            if months and "origin_date" in existing.columns:
                filtered = existing.filter(~F.trunc("origin_date", "month").isin(months))
                combined = filtered.unionByName(df)
                self.tables[table] = self._materialize(combined)
            else:
                self.tables[table] = self._materialize(df)
        else:
            self.tables[table] = self._materialize(df)
        self._record_snapshot(table)

    def replace(self, df: DataFrame, table: str, table_config: dict[str, Any] | None = None) -> None:
        self.tables[table] = self._materialize(df)
        self._record_snapshot(table)

    def append(self, df: DataFrame, table: str) -> None:
        if self.fail_next_append:
            self.fail_next_append = False
            raise RuntimeError(f"Simulated failure appending to {table}")
        if table in self.tables:
            combined = self.tables[table].unionByName(df, allowMissingColumns=True)
            self.tables[table] = self._materialize(combined)
        else:
            self.tables[table] = self._materialize(df)
        self._record_snapshot(table)

    def delete_run(self, table: str, run_date: date) -> None:
        if table in self.tables:
            filtered = self.tables[table].filter(F.col("run_date") != F.lit(run_date))
            self.tables[table] = self._materialize(filtered)
            self._record_snapshot(table)


def empty_target_and_unresolved_dfs(
    spark: SparkSession,
    contract: dict[str, Any],
    run_date: date | str = "1970-01-01",
) -> tuple[DataFrame, DataFrame | None]:
    spec = load_scd2_spec(contract)
    if spec is None:
        raise ValueError(f"Contract {contract.get('dataset')} missing scd2 block")

    run_d = date.fromisoformat(str(run_date)) if not isinstance(run_date, date) else run_date

    empty_raw = spark.createDataFrame([], contract_schema_ddl(contract))
    cols_to_drop = [c for c in ("run_date", "mode", "partition_key", "ingested_at") if c in empty_raw.columns]
    clean_df = empty_raw.drop(*cols_to_drop).withColumn("_delivery_mode", F.lit("").cast("string"))

    if spec.reference:
        origin_df = clean_df.withColumn("origin_date", F.lit(run_d).cast("date"))
    else:
        if spec.origin_column and spec.origin_column in clean_df.columns:
            origin_df = clean_df.withColumn("origin_date", F.col(spec.origin_column).cast("date"))
        else:
            origin_df = clean_df.withColumn("origin_date", F.lit(run_d).cast("date"))

    if spec.resolve is not None:
        unresolved_df = (
            origin_df.drop("_delivery_mode")
            .withColumn("reason", F.lit(None).cast("string"))
            .withColumn("run_date", F.lit(run_d).cast("date"))
        )
        if "permaticker" not in origin_df.columns:
            working_df = origin_df.withColumn("permaticker", F.lit(None).cast("long"))
        else:
            working_df = origin_df
    else:
        unresolved_df = None
        working_df = origin_df

    working_df = with_attr_hash(working_df, spec.hash_columns)
    ready_df = working_df.drop("_delivery_mode").withColumn("load_mode", F.lit("").cast("string"))
    applied_df = apply_run(None, ready_df, spec.key, run_d, F.lit("").cast("string"))
    empty_target_df = applied_df.drop(STATUS)

    return empty_target_df, unresolved_df


def create_empty_scd2_tables(
    spark: SparkSession,
    contract: dict[str, Any],
    table_config: dict[str, Any] | None,
    io: TableIO,
    namespace: str | None = None,
    run_date: date | str = "1970-01-01",
) -> None:
    spec = load_scd2_spec(contract)
    if spec is None:
        raise ValueError(f"Contract {contract.get('dataset')} missing scd2 block")

    table_name = contract["target_table"].split(".")[-1]
    target_table = f"{namespace}.{table_name}" if namespace else contract["target_table"]
    unresolved_table = f"{target_table}__unresolved"

    target_df, unresolved_df = empty_target_and_unresolved_dfs(spark, contract, run_date)

    if io.read(target_table) is None:
        if spec.reference:
            io.replace(target_df, target_table, table_config)
        else:
            io.overwrite_partitions(target_df, target_table, table_config)

    if unresolved_df is not None and io.read(unresolved_table) is None:
        io.append(unresolved_df, unresolved_table)


def _delete_log_run(
    io: TableIO,
    log_table: str,
    target_table: str,
    run_d: date,
    run_date_str: str,
    spark: SparkSession,
    slot_id: str = "manual",
    scope_keys: list[str] | None = None,
) -> None:
    if isinstance(io, MemoryIO):
        if log_table in io.tables:
            slot_col = F.coalesce(F.col("slot_id"), F.lit("manual")) if "slot_id" in io.tables[log_table].columns else F.lit("manual")
            cond = (F.col("target_table") == target_table) & (F.col("run_date") == F.lit(run_d)) & (slot_col == F.lit(slot_id))
            if scope_keys and "scope_keys" in io.tables[log_table].columns:
                cond = cond | (
                    (F.col("target_table") == target_table)
                    & (F.col("run_date") == F.lit(run_d))
                    & F.arrays_overlap(F.col("scope_keys"), F.array(*[F.lit(k) for k in scope_keys]))
                )
            io.tables[log_table] = io.tables[log_table].filter(~cond)
    elif isinstance(io, IcebergIO):
        if scope_keys:
            arr_lit = ", ".join(f"'{k}'" for k in scope_keys)
            sql = (
                f"DELETE FROM {log_table} WHERE target_table = '{target_table}' AND run_date = DATE '{run_date_str}' "
                f"AND (coalesce(slot_id, 'manual') = '{slot_id}' OR (scope_keys IS NOT NULL AND arrays_overlap(scope_keys, array({arr_lit}))))"
            )
        else:
            sql = (
                f"DELETE FROM {log_table} WHERE target_table = '{target_table}' AND run_date = DATE '{run_date_str}' "
                f"AND coalesce(slot_id, 'manual') = '{slot_id}'"
            )
        spark.sql(sql)


def effective_from_date(first_changed: date | None, intent: Intent | None) -> date | None:
    candidates = []
    if first_changed is not None:
        candidates.append(first_changed)
    if intent is not None and intent.from_date is not None:
        candidates.append(intent.from_date)
    return min(candidates) if candidates else None


def load_contract_scd2(
    spark: SparkSession,
    contract: dict[str, Any],
    table_config: dict[str, Any] | None,
    io: TableIO,
    namespace: str | None = None,
    window_days: int | None = None,
    *,
    deliveries: dict[date, list[tuple[Delivery, DataFrame]]],
    from_date: date,
    resolve_as_of: Callable[[list[Delivery]], date] | None = None,
    dependents: list[str] | None = None,
) -> list[dict[str, Any]]:
    spec = load_scd2_spec(contract)
    if spec is None:
        raise ValueError(f"Contract {contract.get('dataset')} missing scd2 block")

    from_d = date.fromisoformat(str(from_date)) if not isinstance(from_date, date) else from_date

    table_name = contract["target_table"].split(".")[-1]
    target_table = f"{namespace}.{table_name}" if namespace else contract["target_table"]
    unresolved_table = f"{target_table}__unresolved"
    log_table = f"{namespace}.{LOG_TABLE_NAME}" if namespace else LOG_TABLE_NAME
    ns = namespace or (contract["target_table"].rsplit(".", 1)[0] if "." in contract["target_table"] else "raw")
    tickers_table = f"{ns}.raw_sharadar_tickers"
    if not namespace and io.read(tickers_table) is None and io.read("raw_sharadar_tickers") is not None:
        tickers_table = "raw_sharadar_tickers"

    intent = pending_intent(io, ns, target_table)
    is_propagated_intent = intent is not None and intent.reason == PROPAGATED_REASON

    if intent is not None and not is_propagated_intent and intent.from_date < from_d:
        from_d = intent.from_date

    log_df = io.read(log_table)
    units = logged_units(log_df, target_table)
    units_ge = [u for u in units if u.run_date >= from_d]
    if units_ge:
        earliest_unit = units_ge[0]
        log_snap_target = earliest_unit.snap_before_target
        log_snap_unresolved = earliest_unit.snap_before_unresolved
    else:
        log_snap_target = io.current_snapshot(target_table)
        log_snap_unresolved = io.current_snapshot(unresolved_table) if spec.resolve is not None else None

    if intent is not None and not is_propagated_intent and intent.from_date <= from_d:
        snap_target = intent.snap_target
    else:
        snap_target = log_snap_target

    if spec.resolve is None:
        snap_unresolved = None
    elif intent is not None and not is_propagated_intent and intent.from_date <= from_d:
        snap_unresolved = intent.snap_unresolved
    else:
        snap_unresolved = log_snap_unresolved

    open_intent(
        io=io,
        log_table_ns=ns,
        target_table=target_table,
        from_date=from_d,
        snap_target=snap_target,
        snap_unresolved=snap_unresolved,
        reason=f"apply {target_table} from {from_d}",
        replace=is_propagated_intent,
    )

    try:
        io.rollback(target_table, snap_target)
    except SnapshotExpiredError as exc:
        raise SnapshotExpiredError(
            table=target_table,
            snapshot_id=snap_target,
            message=(
                f"Bảng {target_table} không thể rollback về snapshot {snap_target} cho ngày {from_d}: "
                f"snapshot đã hết hạn hoặc không tồn tại. Hãy chạy lại với --rebuild-endpoint."
            ),
        ) from exc

    if spec.resolve is not None:
        try:
            io.rollback(unresolved_table, snap_unresolved)
        except SnapshotExpiredError as exc:
            raise SnapshotExpiredError(
                table=unresolved_table,
                snapshot_id=snap_unresolved,
                message=(
                    f"Bảng {unresolved_table} không thể rollback về snapshot {snap_unresolved} cho ngày {from_d}: "
                    f"snapshot đã hết hạn hoặc không tồn tại. Hãy chạy lại với --rebuild-endpoint."
                ),
            ) from exc

    unit_dates = sorted([d for d in deliveries.keys() if d >= from_d])
    if not unit_dates:
        close_intent(io, ns, target_table)
        return []

    is_tickers = (
        table_name == "raw_sharadar_tickers"
        or contract.get("dataset") == "raw_sharadar_tickers"
        or contract.get("source_endpoint") == "tickers"
    )
    ticker_reapply_dates: list[date] = []
    if is_tickers and dependents:
        ticker_units_before = logged_units(log_df, target_table)
        ticker_reapply_dates = [
            d for d in unit_dates
            if any(u.run_date >= d for u in ticker_units_before)
        ]

    scope_col = "series_id"
    log_records: list[tuple] = []
    logs_output: list[dict[str, Any]] = []

    cur_log_df = io.read(log_table)
    applied = [r for r in applied_runs(cur_log_df, target_table) if r.run_date < from_d]

    for run_d in unit_dates:
        raw_deliveries = deliveries[run_d]
        unit_deliveries = sorted(raw_deliveries, key=lambda item: delivery_order_key(item[0]))

        unit_snap_before_target = io.current_snapshot(target_table)
        unit_snap_before_unresolved = io.current_snapshot(unresolved_table) if spec.resolve is not None else None

        total_rows_delivered = 0
        unresolved_dfs_for_unit: list[DataFrame] = []
        parts_for_unit: list[tuple[Delivery, DataFrame, date | None]] = []
        to_unpersist: list[DataFrame] = []

        if spec.resolve is not None:
            if resolve_as_of is not None:
                as_of_date = resolve_as_of([d for d, _ in unit_deliveries])
                log_df_for_resolve = io.read(log_table)
                ticker_units = logged_units(log_df_for_resolve, tickers_table)
                if not any(u.run_date == as_of_date for u in ticker_units):
                    raise ValueError(f"tickers chưa áp ngày {as_of_date}")
                snap = pinned_after_snapshot(log_df_for_resolve, tickers_table, as_of_date)
                tickers_df = io.read_at(tickers_table, snap)
            else:
                as_of_date = run_d
                tickers_df = io.read(tickers_table)
            if tickers_df is None:
                raise ValueError(f"Tickers table {tickers_table} not found in io for resolve")
        else:
            as_of_date = run_d
            tickers_df = None

        for d, df in unit_deliveries:
            if spec.reference:
                origin_df = df.withColumn("origin_date", F.lit(d.run_date).cast("date"))
            else:
                if spec.origin_column and spec.origin_column in df.columns:
                    origin_df = df.withColumn("origin_date", F.col(spec.origin_column).cast("date"))
                else:
                    origin_df = df.withColumn("origin_date", F.lit(d.run_date).cast("date"))

            deliv_count = origin_df.count()
            total_rows_delivered += deliv_count

            if spec.resolve is not None:
                resolved_df, unresolved_df = resolve_permaticker(
                    origin_df, tickers_df, as_of=as_of_date, spec=spec.resolve
                )
                resolved_df = resolved_df.persist(StorageLevel.MEMORY_AND_DISK)
                unresolved_df = unresolved_df.persist(StorageLevel.MEMORY_AND_DISK)
                to_unpersist.extend([resolved_df, unresolved_df])
                unresolved_dfs_for_unit.append(unresolved_df)
                working_df = resolved_df
            else:
                working_df = origin_df

            working_df = with_attr_hash(working_df, spec.hash_columns)
            floor = delivery_floor(d, applied, window_days)
            parts_for_unit.append((d, working_df, floor))

        current_table_df = io.read(target_table)

        if total_rows_delivered == 0:
            rows_duplicate = 0
            rows_unresolved = 0
            rows_refused = 0
            refused_age_p50 = None
            refused_age_p90 = None
            refused_age_max = None
            rows_new = 0
            rows_changed = 0
            rows_unchanged = 0
            rows_removed = 0
            if current_table_df is None:
                create_empty_scd2_tables(
                    spark=spark,
                    contract=contract,
                    table_config=table_config,
                    io=io,
                    namespace=namespace,
                    run_date=run_d,
                )
        else:
            rows_unresolved = 0
            if spec.resolve is not None and unresolved_dfs_for_unit:
                combined_unresolved = unresolved_dfs_for_unit[0]
                for u_df in unresolved_dfs_for_unit[1:]:
                    combined_unresolved = combined_unresolved.unionByName(u_df, allowMissingColumns=True)
                rows_unresolved = combined_unresolved.count()
                if rows_unresolved > 0 or io.read(unresolved_table) is None:
                    unresolved_to_write = combined_unresolved
                    if "_delivery_mode" in unresolved_to_write.columns:
                        unresolved_to_write = unresolved_to_write.drop("_delivery_mode")
                    if "run_date" not in unresolved_to_write.columns:
                        unresolved_to_write = unresolved_to_write.withColumn("run_date", F.lit(run_d).cast("date"))
                    io.append(unresolved_to_write, unresolved_table)

            active_scope_col = scope_col if (parts_for_unit and scope_col in parts_for_unit[0][1].columns) else None
            content, covered, counts = effective_unit(
                parts_for_unit,
                key=spec.key,
                origin_col="origin_date",
                scope_col=active_scope_col,
            )

            rows_duplicate = counts.rows_duplicate
            rows_refused = counts.rows_refused
            refused_age_p50 = counts.refused_age_p50
            refused_age_p90 = counts.refused_age_p90
            refused_age_max = counts.refused_age_max

            if current_table_df is None and content.rdd.isEmpty():
                create_empty_scd2_tables(
                    spark=spark,
                    contract=contract,
                    table_config=table_config,
                    io=io,
                    namespace=namespace,
                    run_date=run_d,
                )
                rows_new = rows_changed = rows_unchanged = rows_removed = 0
            else:
                if spec.reference:
                    unit_deliv_list = [d for d, _ in unit_deliveries]
                    ref_scope = unit_scope_keys(unit_deliv_list)
                    applied_df = apply_run(
                        current=current_table_df,
                        content=content,
                        run_date=run_d,
                        key=spec.key,
                        covered=None,
                        full_snapshot=True,
                        scope=ref_scope,
                        scope_col=active_scope_col,
                    )
                else:
                    applied_df = apply_run(
                        current=current_table_df,
                        content=content,
                        run_date=run_d,
                        key=spec.key,
                        covered=covered,
                        origin_col="origin_date",
                        scope_col=active_scope_col,
                    )
                counts_dict = run_counts(applied_df)
                rows_new = counts_dict["new"]
                rows_changed = counts_dict["changed"]
                rows_unchanged = counts_dict["unchanged"]
                rows_removed = counts_dict["removed"]

                final_df = applied_df.drop(STATUS)
                if "_delivery_mode" in final_df.columns:
                    final_df = final_df.drop("_delivery_mode")
                if spec.reference:
                    io.replace(final_df, target_table, table_config)
                else:
                    io.overwrite_partitions(final_df, target_table, table_config)

        for df_c in to_unpersist:
            try:
                df_c.unpersist()
            except Exception:
                pass

        snap_after_target = io.current_snapshot(target_table)
        snap_after_unresolved = io.current_snapshot(unresolved_table) if spec.resolve is not None else None

        unit_deliveries_list = [d for d, _ in unit_deliveries]
        mode_combined = combine_modes(d.mode for d in unit_deliveries_list)
        slot_id_last = unit_deliveries_list[-1].slot_id
        scope_keys_unit = unit_scope_keys(unit_deliveries_list)
        deliv_fp = fingerprint(unit_deliveries_list)
        pulled_at_last = unit_deliveries_list[-1].pulled_at

        applied.append(
            AppliedRun(
                run_date=run_d,
                mode=mode_combined,
                slot_id=slot_id_last,
                scope_keys=tuple(scope_keys_unit),
            )
        )

        applied_at = datetime.now(timezone.utc)
        requested_at_max = None
        if total_rows_delivered > 0:
            req_candidates = [
                extract_requested_at_max(df)
                for _, df in unit_deliveries
                if hasattr(df, "columns") and "requested_at" in df.columns
            ]
            valid_reqs = [r for r in req_candidates if r is not None]
            if valid_reqs:
                requested_at_max = max(valid_reqs)

        rec = build_log_record(
            target_table=target_table,
            source=str(contract.get("source", "")),
            endpoint=str(contract.get("source_endpoint", "")),
            run_date=run_d,
            mode=str(mode_combined),
            rows_delivered=int(total_rows_delivered),
            rows_duplicate=int(rows_duplicate),
            rows_unresolved=int(rows_unresolved),
            rows_refused=int(rows_refused),
            refused_age_p50=refused_age_p50,
            refused_age_p90=refused_age_p90,
            refused_age_max=refused_age_max,
            rows_new=int(rows_new),
            rows_changed=int(rows_changed),
            rows_unchanged=int(rows_unchanged),
            rows_removed=int(rows_removed),
            applied_at=applied_at,
            requested_at_max=requested_at_max,
            slot_id=slot_id_last,
            scope_keys=scope_keys_unit,
            pulled_at=pulled_at_last,
            snap_before_target=unit_snap_before_target,
            snap_before_unresolved=unit_snap_before_unresolved,
            snap_after_target=snap_after_target,
            snap_after_unresolved=snap_after_unresolved,
            deliveries=deliv_fp,
        )
        log_records.append(rec)

        log_dict = {
            "target_table": target_table,
            "source": contract.get("source"),
            "endpoint": contract.get("source_endpoint"),
            "run_date": str(run_d),
            "mode": mode_combined,
            "rows_delivered": int(total_rows_delivered),
            "rows_duplicate": int(rows_duplicate),
            "rows_unresolved": int(rows_unresolved),
            "rows_refused": int(rows_refused),
            "refused_age_p50": refused_age_p50,
            "refused_age_p90": refused_age_p90,
            "refused_age_max": refused_age_max,
            "rows_new": int(rows_new),
            "rows_changed": int(rows_changed),
            "rows_unchanged": int(rows_unchanged),
            "rows_removed": int(rows_removed),
            "removed_count": int(rows_removed),
            "applied_at": applied_at.isoformat(),
            "requested_at_max": (
                requested_at_max.isoformat()
                if requested_at_max is not None and hasattr(requested_at_max, "isoformat")
                else (str(requested_at_max) if requested_at_max is not None else None)
            ),
            "slot_id": slot_id_last,
            "scope_keys": scope_keys_unit,
            "pulled_at": (
                pulled_at_last.isoformat()
                if pulled_at_last is not None and hasattr(pulled_at_last, "isoformat")
                else (str(pulled_at_last) if pulled_at_last is not None else None)
            ),
            "snap_before_target": unit_snap_before_target,
            "snap_before_unresolved": unit_snap_before_unresolved,
            "snap_after_target": snap_after_target,
            "snap_after_unresolved": snap_after_unresolved,
            "deliveries": deliv_fp,
        }
        logs_output.append(log_dict)

    replace_log_from(io, log_table, target_table, from_d, log_records)
    close_intent(io, ns, target_table)

    if is_tickers and dependents and ticker_reapply_dates:
        min_reapplied_d = min(ticker_reapply_dates)
        cur_log = io.read(log_table)
        if cur_log is not None:
            for dep_name in dependents:
                dep_short = dep_name.split(".")[-1]
                dep_target = dep_name if "." in dep_name else (f"{ns}.{dep_name}" if ns else dep_name)
                dep_rows = cur_log.filter(
                    (cur_log.target_table == dep_target)
                    | (cur_log.target_table == dep_short)
                    | (cur_log.target_table.endswith("." + dep_short))
                ).collect()
                matching_dates: list[date] = []
                for row in dep_rows:
                    r_date = row["run_date"] if isinstance(row["run_date"], date) else date.fromisoformat(str(row["run_date"]))
                    slot_ids: list[str] = []
                    if "deliveries" in row and row["deliveries"]:
                        try:
                            raw_deliv = json.loads(row["deliveries"]) if isinstance(row["deliveries"], str) else row["deliveries"]
                            if isinstance(raw_deliv, dict):
                                slot_ids = [k.split("|")[0] for k in raw_deliv.keys() if "|" in k]
                        except Exception:
                            pass
                    if not slot_ids and "slot_id" in row and row["slot_id"]:
                        slot_ids = [str(row["slot_id"])]
                    if not slot_ids:
                        slot_ids = ["manual"]
                    try:
                        u_cutoff = max(resolve_cutoff(r_date, s) for s in slot_ids)
                    except Exception:
                        u_cutoff = r_date
                    if u_cutoff >= min_reapplied_d:
                        matching_dates.append(r_date)
                if matching_dates:
                    earliest_dep_d = min(matching_dates)
                    open_intent(
                        io=io,
                        log_table_ns=ns,
                        target_table=dep_target,
                        from_date=earliest_dep_d,
                        snap_target=None,
                        snap_unresolved=None,
                        reason=PROPAGATED_REASON,
                    )

    return logs_output

