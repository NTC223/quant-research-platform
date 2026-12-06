from __future__ import annotations

import pytest

pytest.importorskip("pyspark")
from pyspark.sql import SparkSession  # noqa: E402

from pipelines.raw.scd2.job import MemoryIO, SnapshotExpiredError  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[1]")
        .appName("scd2-io-snapshots")
        .config("spark.sql.ansi.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    yield session
    session.stop()


def test_current_snapshot_increments_on_writes(spark):
    io = MemoryIO(spark)
    assert io.current_snapshot("test_tbl") is None

    df1 = spark.createDataFrame([(1, "A"), (2, "B")], "id int, val string")
    io.append(df1, "test_tbl")
    s1 = io.current_snapshot("test_tbl")
    assert s1 is not None

    df2 = spark.createDataFrame([(3, "C")], "id int, val string")
    io.append(df2, "test_tbl")
    s2 = io.current_snapshot("test_tbl")
    assert s2 is not None
    assert s2 > s1


def test_rollback_to_snapshot_restores_data_and_current_snapshot(spark):
    io = MemoryIO(spark)
    df1 = spark.createDataFrame([(1, "A"), (2, "B")], "id int, val string")
    io.append(df1, "test_tbl")
    s1 = io.current_snapshot("test_tbl")

    df2 = spark.createDataFrame([(3, "C")], "id int, val string")
    io.append(df2, "test_tbl")
    s2 = io.current_snapshot("test_tbl")

    io.rollback("test_tbl", s1)
    assert io.current_snapshot("test_tbl") == s1
    rows = sorted(io.read("test_tbl").collect())
    assert rows == [spark.createDataFrame([(1, "A"), (2, "B")], "id int, val string").collect()[0],
                    spark.createDataFrame([(1, "A"), (2, "B")], "id int, val string").collect()[1]]


def test_rollback_to_none_clears_rows_and_preserves_schema(spark):
    io = MemoryIO(spark)
    df = spark.createDataFrame([(1, "A"), (2, "B")], "id int, val string")
    io.append(df, "test_tbl")
    original_schema = df.schema

    io.rollback("test_tbl", None)
    read_df = io.read("test_tbl")
    assert read_df is not None
    assert read_df.count() == 0
    assert read_df.schema == original_schema

    io.rollback("non_existent_tbl", None)
    assert io.read("non_existent_tbl") is None


def test_read_at_does_not_change_current_state(spark):
    io = MemoryIO(spark)
    df1 = spark.createDataFrame([(1, "A")], "id int, val string")
    io.append(df1, "test_tbl")
    s1 = io.current_snapshot("test_tbl")

    df2 = spark.createDataFrame([(2, "B")], "id int, val string")
    io.append(df2, "test_tbl")
    s2 = io.current_snapshot("test_tbl")

    assert io.read_at("test_tbl", None) is None

    at_s1 = io.read_at("test_tbl", s1)
    assert at_s1 is not None
    assert [r.id for r in at_s1.collect()] == [1]

    assert io.current_snapshot("test_tbl") == s2
    assert sorted([r.id for r in io.read("test_tbl").collect()]) == [1, 2]


def test_delete_where(spark):
    io = MemoryIO(spark)
    df = spark.createDataFrame([(1, "A"), (2, "B"), (3, "A")], "id int, val string")
    io.append(df, "test_tbl")
    assert io.read("test_tbl").count() == 3

    io.delete_where("test_tbl", "val = 'A'")
    remaining = io.read("test_tbl").collect()
    assert len(remaining) == 1
    assert remaining[0].id == 2


def test_rollback_expired_or_invalid_snapshot_raises(spark):
    io = MemoryIO(spark)
    df = spark.createDataFrame([(1, "A")], "id int, val string")
    io.append(df, "test_tbl")

    with pytest.raises(SnapshotExpiredError):
        io.rollback("test_tbl", 999999)
