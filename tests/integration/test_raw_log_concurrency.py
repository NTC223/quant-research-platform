from __future__ import annotations

import multiprocessing
import os
from datetime import date, datetime, timezone

import pytest

pytestmark = pytest.mark.integration

pytest.importorskip("pyspark")
from pyspark.sql import SparkSession

from pipelines.raw.iceberg_writer import table_exists
from pipelines.raw.scd2.job import IcebergIO
from pipelines.raw.scd2.load_log import (
    LOG_SCHEMA,
    LOG_TABLE_NAME,
    build_log_record,
    ensure_load_log_schema,
    replace_log_from,
)

NAMESPACE = "rp_io_test"
LOG_TABLE = f"{NAMESPACE}.{LOG_TABLE_NAME}"


NAMES_TABLE_LOCATION_SUBSTRING = "/rp_io_test.db/"


def _safe_drop_table(session: SparkSession, table_name: str) -> None:
    if not table_exists(session, table_name):
        return
    rows = session.sql(f"DESCRIBE TABLE EXTENDED {table_name}").collect()
    loc_rows = [r for r in rows if r[0] == "Location"]
    if not loc_rows:
        raise RuntimeError(f"Cannot determine location for table {table_name}")
    location = str(loc_rows[0][1])
    if NAMES_TABLE_LOCATION_SUBSTRING not in location:
        raise ValueError(
            f"Refusing to drop table {table_name}: location '{location}' does not contain '{NAMES_TABLE_LOCATION_SUBSTRING}'"
        )
    session.sql(f"DROP TABLE IF EXISTS {table_name}")


@pytest.fixture(scope="module")
def spark():
    session = SparkSession.builder.appName("test_raw_log_concurrency").getOrCreate()
    session.sql(f"CREATE NAMESPACE IF NOT EXISTS {NAMESPACE}")
    ensure_load_log_schema(session, LOG_TABLE)
    yield session
    try:
        tables = session.sql(f"SHOW TABLES IN {NAMESPACE}").collect()
        for t in tables:
            tbl_name = f"{NAMESPACE}.{t['tableName']}"
            _safe_drop_table(session, tbl_name)
        session.sql(f"DROP NAMESPACE IF EXISTS {NAMESPACE}")
    except Exception:
        pass


def test_iceberg_io_rollback_and_read_at(spark):
    io = IcebergIO(spark)
    table = f"{NAMESPACE}.small_test_tbl"
    _safe_drop_table(spark, table)

    d1 = date(2026, 10, 1)
    d2 = date(2026, 10, 2)
    df1 = spark.createDataFrame([(1, "A", d1), (2, "B", d1)], "id int, val string, run_date date")
    io.append(df1, table)
    s1 = io.current_snapshot(table)
    assert s1 is not None

    df2 = spark.createDataFrame([(3, "C", d2)], "id int, val string, run_date date")
    io.append(df2, table)
    s2 = io.current_snapshot(table)
    assert s2 is not None and s2 != s1
    snaps = spark.table(f"{table}.snapshots").orderBy("committed_at").collect()
    assert len(snaps) >= 2
    assert snaps[-2]["snapshot_id"] == s1
    assert snaps[-1]["snapshot_id"] == s2

    df_at_1 = io.read_at(table, s1)
    assert df_at_1 is not None
    assert df_at_1.count() == 2
    assert sorted([r.id for r in df_at_1.collect()]) == [1, 2]
    assert io.current_snapshot(table) == s2

    io.rollback(table, s1)
    assert io.current_snapshot(table) == s1
    assert io.read(table).count() == 2

    io.rollback(table, None)
    read_empty = io.read(table)
    assert read_empty is not None
    assert read_empty.count() == 0
    assert "id" in read_empty.columns and "val" in read_empty.columns and "run_date" in read_empty.columns


def _worker_log_replace(process_idx: int, iterations: int):
    spark = SparkSession.builder.appName(f"worker_log_proc_{process_idx}").getOrCreate()
    try:
        io = IcebergIO(spark)
        target = f"{NAMESPACE}.raw_target_{process_idx}"
        for i in range(iterations):
            run_d = date(2026, 10, 1 + i)
            record = build_log_record(
                target_table=target,
                source="sharadar",
                endpoint="test",
                run_date=run_d,
                mode="incremental",
                rows_delivered=10,
                rows_duplicate=0,
                rows_unresolved=0,
                rows_refused=0,
                refused_age_p50=None,
                refused_age_p90=None,
                refused_age_max=None,
                rows_new=10,
                rows_changed=0,
                rows_unchanged=0,
                rows_removed=0,
                applied_at=datetime.now(timezone.utc),
                snap_before_target=None,
                snap_before_unresolved=None,
                snap_after_target=None,
                snap_after_unresolved=None,
                deliveries={"manual|incremental": "2026-10-01T00:00:00"},
            )
            replace_log_from(io, LOG_TABLE, target, run_d, [record])
    finally:
        spark.stop()


def test_concurrent_replace_log_from(spark):
    num_processes = 4
    iterations = 20

    ctx = multiprocessing.get_context("spawn")
    processes = []
    for p_idx in range(num_processes):
        p = ctx.Process(target=_worker_log_replace, args=(p_idx, iterations))
        processes.append(p)
        p.start()

    for p in processes:
        p.join()
        assert p.exitcode == 0

    io = IcebergIO(spark)
    log_df = io.read(LOG_TABLE)
    assert log_df is not None

    total_rows = log_df.count()
    assert total_rows == num_processes * iterations
