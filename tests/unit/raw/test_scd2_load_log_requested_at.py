from datetime import date, datetime, timezone

import pytest

from pipelines.raw.scd2.load_log import (
    LOG_SCHEMA,
    build_log_record,
    ensure_load_log_schema,
    extract_requested_at_max,
)


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession
    s = SparkSession.builder.master("local[1]").config("spark.sql.ansi.enabled", "false").getOrCreate()
    yield s
    s.stop()


def test_log_schema_ends_with_requested_at_max():
    parts = [p.strip() for p in LOG_SCHEMA.strip().split(",")]
    i = parts.index("requested_at_max timestamp")
    assert parts[i - 1].startswith("applied_at")


def test_extract_requested_at_max_none_frame():
    assert extract_requested_at_max(None) is None


def test_extract_requested_at_max_when_column_absent_object():
    class DummyFrame:
        columns = ["ticker", "raw_close"]

    assert extract_requested_at_max(DummyFrame()) is None


def test_build_log_record_with_requested_at_max():
    d = date(2026, 10, 16)
    applied_ts = datetime(2026, 10, 16, 4, 0, 0, tzinfo=timezone.utc)
    req_max = datetime(2026, 10, 16, 3, 30, 0, tzinfo=timezone.utc)

    rec = build_log_record(
        target_table="raw.raw_sharadar_stocks",
        source="sharadar",
        endpoint="stocks",
        run_date=d,
        mode="incremental",
        rows_delivered=100,
        rows_duplicate=5,
        rows_unresolved=0,
        rows_refused=0,
        refused_age_p50=None,
        refused_age_p90=None,
        refused_age_max=None,
        rows_new=80,
        rows_changed=15,
        rows_unchanged=0,
        rows_removed=0,
        applied_at=applied_ts,
        requested_at_max=req_max,
    )
    schema_cols = [p.strip() for p in LOG_SCHEMA.split(",")]
    assert len(rec) == len(schema_cols)
    names = [c.split()[0] for c in schema_cols]
    assert rec[names.index("requested_at_max")] == req_max
    assert rec[names.index("applied_at")] == applied_ts
    assert rec[0] == "raw.raw_sharadar_stocks"
    assert rec[3] == d


def test_build_log_record_without_requested_at_max():
    d = date(2026, 10, 16)
    applied_ts = datetime(2026, 10, 16, 4, 0, 0, tzinfo=timezone.utc)

    rec = build_log_record(
        target_table="raw.raw_sharadar_stocks",
        source="sharadar",
        endpoint="stocks",
        run_date=d,
        mode="incremental",
        rows_delivered=0,
        rows_duplicate=0,
        rows_unresolved=0,
        rows_refused=0,
        refused_age_p50=None,
        refused_age_p90=None,
        refused_age_max=None,
        rows_new=0,
        rows_changed=0,
        rows_unchanged=0,
        rows_removed=0,
        applied_at=applied_ts,
    )
    assert rec[-1] is None


def test_extract_requested_at_max_from_frame_with_timestamps(spark):
    t1 = datetime(2026, 10, 16, 2, 0, 0)
    t2 = datetime(2026, 10, 16, 3, 30, 0)

    df = spark.createDataFrame(
        [("AAPL", t1), ("MSFT", t2)],
        "ticker string, requested_at timestamp",
    )
    val = extract_requested_at_max(df)
    assert val == t2


def test_extract_requested_at_max_when_column_absent(spark):
    df = spark.createDataFrame(
        [("AAPL", 10.0), ("MSFT", 20.0)],
        "ticker string, raw_close double",
    )
    val = extract_requested_at_max(df)
    assert val is None


def test_ensure_load_log_schema_adds_column_when_missing(spark):
    tbl_name = "test_raw_load_log_add_column"
    spark.sql(f"DROP TABLE IF EXISTS {tbl_name}")
    try:
        spark.sql(f"CREATE TABLE {tbl_name} (target_table STRING, applied_at TIMESTAMP)")
        assert "requested_at_max" not in spark.table(tbl_name).columns

        ensure_load_log_schema(spark, tbl_name)
        assert "requested_at_max" in spark.table(tbl_name).columns

        ensure_load_log_schema(spark, tbl_name)
        assert spark.table(tbl_name).columns == [
            "target_table",
            "applied_at",
            "requested_at_max",
            "slot_id",
            "scope_keys",
            "pulled_at",
            "snap_before_target",
            "snap_before_unresolved",
            "snap_after_target",
            "snap_after_unresolved",
            "deliveries",
        ]
    finally:
        spark.sql(f"DROP TABLE IF EXISTS {tbl_name}")


def test_ensure_load_log_schema_does_nothing_when_already_present(spark):
    tbl_name = "test_raw_load_log_already_present"
    spark.sql(f"DROP TABLE IF EXISTS {tbl_name}")
    try:
        spark.sql(f"CREATE TABLE {tbl_name} (target_table STRING, applied_at TIMESTAMP, requested_at_max TIMESTAMP, "
                  f"slot_id STRING, scope_keys ARRAY<STRING>, pulled_at TIMESTAMP, "
                  f"snap_before_target BIGINT, snap_before_unresolved BIGINT, snap_after_target BIGINT, snap_after_unresolved BIGINT, deliveries STRING)")
        cols_before = spark.table(tbl_name).columns
        ensure_load_log_schema(spark, tbl_name)
        assert spark.table(tbl_name).columns == cols_before
    finally:
        spark.sql(f"DROP TABLE IF EXISTS {tbl_name}")


def test_ensure_load_log_schema_creates_table_when_not_exists_and_idempotent(spark):
    tbl_name = "test_raw_load_log_when_not_exists"
    spark.sql(f"DROP TABLE IF EXISTS {tbl_name}")
    try:
        ensure_load_log_schema(spark, tbl_name)
        assert spark.catalog.tableExists(tbl_name)
        cols1 = spark.table(tbl_name).columns
        assert "target_table" in cols1
        assert "run_date" in cols1
        assert "requested_at_max" in cols1
        assert "snap_before_target" in cols1
        assert "deliveries" in cols1

        ensure_load_log_schema(spark, tbl_name)
        assert spark.table(tbl_name).columns == cols1
    finally:
        spark.sql(f"DROP TABLE IF EXISTS {tbl_name}")
