from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest

pytest.importorskip("pyspark")
from pyspark.sql import SparkSession  # noqa: E402

from pipelines.raw.scd2.intents import (  # noqa: E402
    INTENT_SCHEMA,
    Intent,
    close_intent,
    ensure_intent_table,
    open_intent,
    pending_intent,
)
from pipelines.raw.scd2.job import MemoryIO  # noqa: E402
from pipelines.raw.scd2.load_log import (  # noqa: E402
    LOG_SCHEMA,
    LoggedUnit,
    build_log_record,
    ensure_load_log_schema,
    logged_fingerprints,
    logged_units,
    pinned_after_snapshot,
    replace_log_from,
)


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[1]")
        .appName("scd2-intents")
        .config("spark.sql.ansi.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    yield session
    session.stop()


def test_intent_lifecycle(spark):
    io = MemoryIO(spark)
    ns = "raw"
    target = "raw_sharadar_stocks"

    assert pending_intent(io, ns, target) is None

    open_intent(
        io,
        ns,
        target,
        from_date=date(2026, 10, 20),
        snap_target=100,
        snap_unresolved=50,
        reason="replay from landing",
    )
    intent = pending_intent(io, ns, target)
    assert intent is not None
    assert intent.target_table == target
    assert intent.from_date == date(2026, 10, 20)
    assert intent.snap_target == 100
    assert intent.snap_unresolved == 50
    assert intent.reason == "replay from landing"

    open_intent(
        io,
        ns,
        target,
        from_date=date(2026, 10, 25),
        snap_target=120,
        snap_unresolved=60,
        reason="second run",
    )
    intent = pending_intent(io, ns, target)
    assert intent is not None
    assert intent.from_date == date(2026, 10, 20)
    assert intent.snap_target == 100

    open_intent(
        io,
        ns,
        target,
        from_date=date(2026, 10, 15),
        snap_target=80,
        snap_unresolved=40,
        reason="older replay",
    )
    intent = pending_intent(io, ns, target)
    assert intent is not None
    assert intent.from_date == date(2026, 10, 15)
    assert intent.snap_target == 80

    close_intent(io, ns, target)
    assert pending_intent(io, ns, target) is None


def test_logged_fingerprints(spark):
    fp1 = {"manual|backfill": "2026-10-20T10:00:00"}
    fp2 = {"sharadar_1745|incremental": "2026-10-21T18:00:00"}
    r1 = build_log_record(
        target_table="raw_sharadar_stocks",
        source="sharadar",
        endpoint="stocks",
        run_date=date(2026, 10, 20),
        mode="backfill",
        rows_delivered=100,
        rows_duplicate=0,
        rows_unresolved=0,
        rows_refused=0,
        refused_age_p50=None,
        refused_age_p90=None,
        refused_age_max=None,
        rows_new=100,
        rows_changed=0,
        rows_unchanged=0,
        rows_removed=0,
        applied_at=datetime(2026, 10, 20, 10, 0, tzinfo=timezone.utc),
        snap_before_target=None,
        snap_before_unresolved=None,
        snap_after_target=10,
        snap_after_unresolved=None,
        deliveries=fp1,
    )
    r2 = build_log_record(
        target_table="raw_sharadar_stocks",
        source="sharadar",
        endpoint="stocks",
        run_date=date(2026, 10, 21),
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
        rows_unchanged=100,
        rows_removed=0,
        applied_at=datetime(2026, 10, 21, 18, 0, tzinfo=timezone.utc),
        snap_before_target=10,
        snap_before_unresolved=None,
        snap_after_target=20,
        snap_after_unresolved=None,
        deliveries=fp2,
    )
    df = spark.createDataFrame([r1, r2], LOG_SCHEMA)
    fps = logged_fingerprints(df, "raw_sharadar_stocks")
    assert fps == {
        date(2026, 10, 20): fp1,
        date(2026, 10, 21): fp2,
    }

    units = logged_units(df, "raw_sharadar_stocks")
    assert len(units) == 2
    assert units[0].run_date == date(2026, 10, 20)
    assert units[0].snap_after_target == 10
    assert units[1].run_date == date(2026, 10, 21)
    assert units[1].snap_after_target == 20

    assert pinned_after_snapshot(df, "raw_sharadar_stocks", date(2026, 10, 20)) == 10
    assert pinned_after_snapshot(df, "raw_sharadar_stocks", date(2026, 10, 21)) == 20
    assert pinned_after_snapshot(df, "raw_sharadar_stocks", date(2026, 10, 22)) is None


def test_logged_fingerprints_legacy_schema_returns_empty_dict(spark):
    old_schema = (
        "target_table string, source string, endpoint string, run_date date, mode string, rows_delivered bigint, "
        "rows_duplicate bigint, rows_unresolved bigint, rows_refused bigint, refused_age_p50 int, refused_age_p90 int, "
        "refused_age_max int, rows_new bigint, rows_changed bigint, rows_unchanged bigint, rows_removed bigint, applied_at timestamp, "
        "requested_at_max timestamp, slot_id string, scope_keys array<string>, pulled_at timestamp"
    )
    row = (
        "raw_sharadar_stocks", "sharadar", "stocks", date(2026, 10, 19), "incremental",
        10, 0, 0, 0, None, None, None, 10, 0, 0, 0,
        datetime(2026, 10, 19, 10, 0, tzinfo=timezone.utc),
        None, "manual", [], None,
    )
    old_df = spark.createDataFrame([row], old_schema)
    fps = logged_fingerprints(old_df, "raw_sharadar_stocks")
    assert fps == {date(2026, 10, 19): {}}


def test_replace_log_from_replaces_only_target_and_date_ge_d(spark):
    io = MemoryIO(spark)
    log_table = "raw.raw_load_log"

    r_a1 = build_log_record(
        target_table="raw_sharadar_stocks", source="sharadar", endpoint="stocks",
        run_date=date(2026, 10, 10), mode="incremental",
        rows_delivered=10, rows_duplicate=0, rows_unresolved=0, rows_refused=0,
        refused_age_p50=None, refused_age_p90=None, refused_age_max=None,
        rows_new=10, rows_changed=0, rows_unchanged=0, rows_removed=0,
        applied_at=datetime(2026, 10, 10, 10, 0, tzinfo=timezone.utc),
    )
    r_a2_old = build_log_record(
        target_table="raw_sharadar_stocks", source="sharadar", endpoint="stocks",
        run_date=date(2026, 10, 15), mode="incremental",
        rows_delivered=10, rows_duplicate=0, rows_unresolved=0, rows_refused=0,
        refused_age_p50=None, refused_age_p90=None, refused_age_max=None,
        rows_new=10, rows_changed=0, rows_unchanged=0, rows_removed=0,
        applied_at=datetime(2026, 10, 15, 10, 0, tzinfo=timezone.utc),
    )
    r_b = build_log_record(
        target_table="raw_sharadar_daily", source="sharadar", endpoint="daily",
        run_date=date(2026, 10, 15), mode="incremental",
        rows_delivered=50, rows_duplicate=0, rows_unresolved=0, rows_refused=0,
        refused_age_p50=None, refused_age_p90=None, refused_age_max=None,
        rows_new=50, rows_changed=0, rows_unchanged=0, rows_removed=0,
        applied_at=datetime(2026, 10, 15, 10, 0, tzinfo=timezone.utc),
    )
    initial_df = spark.createDataFrame([r_a1, r_a2_old, r_b], LOG_SCHEMA)
    io.append(initial_df, log_table)

    r_a2_new = build_log_record(
        target_table="raw_sharadar_stocks", source="sharadar", endpoint="stocks",
        run_date=date(2026, 10, 15), mode="incremental",
        rows_delivered=12, rows_duplicate=0, rows_unresolved=0, rows_refused=0,
        refused_age_p50=None, refused_age_p90=None, refused_age_max=None,
        rows_new=12, rows_changed=0, rows_unchanged=0, rows_removed=0,
        applied_at=datetime(2026, 10, 15, 12, 0, tzinfo=timezone.utc),
    )
    r_a3 = build_log_record(
        target_table="raw_sharadar_stocks", source="sharadar", endpoint="stocks",
        run_date=date(2026, 10, 16), mode="incremental",
        rows_delivered=15, rows_duplicate=0, rows_unresolved=0, rows_refused=0,
        refused_age_p50=None, refused_age_p90=None, refused_age_max=None,
        rows_new=15, rows_changed=0, rows_unchanged=0, rows_removed=0,
        applied_at=datetime(2026, 10, 16, 10, 0, tzinfo=timezone.utc),
    )

    replace_log_from(io, log_table, "raw_sharadar_stocks", date(2026, 10, 15), [r_a2_new, r_a3])

    result_df = io.read(log_table)
    rows = result_df.collect()
    assert len(rows) == 4

    a1_rows = [r for r in rows if r.target_table == "raw_sharadar_stocks" and r.run_date == date(2026, 10, 10)]
    assert len(a1_rows) == 1
    assert a1_rows[0].rows_delivered == 10

    b_rows = [r for r in rows if r.target_table == "raw_sharadar_daily"]
    assert len(b_rows) == 1
    assert b_rows[0].rows_delivered == 50

    a2_rows = [r for r in rows if r.target_table == "raw_sharadar_stocks" and r.run_date == date(2026, 10, 15)]
    assert len(a2_rows) == 1
    assert a2_rows[0].rows_delivered == 12

    a3_rows = [r for r in rows if r.target_table == "raw_sharadar_stocks" and r.run_date == date(2026, 10, 16)]
    assert len(a3_rows) == 1
    assert a3_rows[0].rows_delivered == 15


def test_datetime_normalization_with_none_and_naive(spark):
    io = MemoryIO(spark)
    ns = "raw"
    intent_table = f"{ns}.raw_apply_intent"

    r_none = ("raw_sharadar_stocks", date(2026, 10, 20), None, None, None, "reason 1")
    r_naive = ("raw_sharadar_stocks", date(2026, 10, 20), 10, None, datetime(2026, 10, 20, 10, 0), "reason 2")
    r_aware = ("raw_sharadar_stocks", date(2026, 10, 20), 20, None, datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc), "reason 3")
    df_intent = spark.createDataFrame([r_none, r_naive, r_aware], INTENT_SCHEMA)
    io.append(df_intent, intent_table)

    intent = pending_intent(io, ns, "raw_sharadar_stocks")
    assert intent is not None
    assert intent.from_date == date(2026, 10, 20)
    assert intent.opened_at.tzinfo is not None

    r_log1 = build_log_record(
        target_table="raw_sharadar_stocks", source="sharadar", endpoint="stocks",
        run_date=date(2026, 10, 20), mode="incremental",
        rows_delivered=10, rows_duplicate=0, rows_unresolved=0, rows_refused=0,
        refused_age_p50=None, refused_age_p90=None, refused_age_max=None,
        rows_new=10, rows_changed=0, rows_unchanged=0, rows_removed=0,
        applied_at=None,
        deliveries={"manual|incremental": "2026-10-20T00:00:00"},
    )
    r_log2 = build_log_record(
        target_table="raw_sharadar_stocks", source="sharadar", endpoint="stocks",
        run_date=date(2026, 10, 20), mode="incremental",
        rows_delivered=20, rows_duplicate=0, rows_unresolved=0, rows_refused=0,
        refused_age_p50=None, refused_age_p90=None, refused_age_max=None,
        rows_new=20, rows_changed=0, rows_unchanged=0, rows_removed=0,
        applied_at=datetime(2026, 10, 20, 11, 0),
        snap_after_target=30,
        deliveries={"manual|incremental": "2026-10-20T11:00:00"},
    )
    r_log3 = build_log_record(
        target_table="raw_sharadar_stocks", source="sharadar", endpoint="stocks",
        run_date=date(2026, 10, 21), mode="incremental",
        rows_delivered=30, rows_duplicate=0, rows_unresolved=0, rows_refused=0,
        refused_age_p50=None, refused_age_p90=None, refused_age_max=None,
        rows_new=30, rows_changed=0, rows_unchanged=0, rows_removed=0,
        applied_at=datetime(2026, 10, 21, 10, 0, tzinfo=timezone.utc),
        snap_after_target=40,
        deliveries={"manual|incremental": "2026-10-21T10:00:00"},
    )
    df_log = spark.createDataFrame([r_log1, r_log2, r_log3], LOG_SCHEMA)

    fps = logged_fingerprints(df_log, "raw_sharadar_stocks")
    assert date(2026, 10, 20) in fps
    assert date(2026, 10, 21) in fps

    units = logged_units(df_log, "raw_sharadar_stocks")
    assert len(units) == 2
    assert units[0].run_date == date(2026, 10, 20)
    assert units[0].snap_after_target == 30
    assert units[1].run_date == date(2026, 10, 21)
    assert units[1].snap_after_target == 40


def test_ensure_intent_table_creates_table_and_idempotent(spark):
    tbl_name = "test_raw_apply_intent_missing"
    spark.sql(f"DROP TABLE IF EXISTS {tbl_name}")
    try:
        ensure_intent_table(spark, tbl_name)
        assert spark.catalog.tableExists(tbl_name)
        cols1 = spark.table(tbl_name).columns
        assert "target_table" in cols1
        assert "from_date" in cols1
        assert "snap_target" in cols1
        assert "reason" in cols1

        ensure_intent_table(spark, tbl_name)
        assert spark.table(tbl_name).columns == cols1
    finally:
        spark.sql(f"DROP TABLE IF EXISTS {tbl_name}")


def test_ensure_tables_set_snapshot_isolation_properties(spark):
    from pipelines.raw.scd2.intents import _is_iceberg_conflict

    exc = Exception(
        "py4j.protocol.Py4JJavaError: An error occurred while calling o39.sql.\n"
        ": org.apache.iceberg.exceptions.ValidationException: Found conflicting files that can contain records matching ref(name=run_date) >= 20728"
    )
    assert _is_iceberg_conflict(exc) is True

    intent_tbl = "test_ensure_intent_tbl_props"
    log_tbl = "test_ensure_log_tbl_props"
    spark.sql(f"DROP TABLE IF EXISTS {intent_tbl}")
    spark.sql(f"DROP TABLE IF EXISTS {log_tbl}")
    try:
        ensure_intent_table(spark, intent_tbl)
        ensure_load_log_schema(spark, log_tbl)

        for tbl in (intent_tbl, log_tbl):
            props = {r[0]: r[1] for r in spark.sql(f"SHOW TBLPROPERTIES {tbl}").collect()}
            assert props.get("write.delete.isolation-level") == "snapshot"
            assert props.get("write.update.isolation-level") == "snapshot"
            assert props.get("write.merge.isolation-level") == "snapshot"

        ensure_intent_table(spark, intent_tbl)
        ensure_load_log_schema(spark, log_tbl)

        for tbl in (intent_tbl, log_tbl):
            props = {r[0]: r[1] for r in spark.sql(f"SHOW TBLPROPERTIES {tbl}").collect()}
            assert props.get("write.delete.isolation-level") == "snapshot"
            assert props.get("write.update.isolation-level") == "snapshot"
            assert props.get("write.merge.isolation-level") == "snapshot"
    finally:
        spark.sql(f"DROP TABLE IF EXISTS {intent_tbl}")
        spark.sql(f"DROP TABLE IF EXISTS {log_tbl}")

