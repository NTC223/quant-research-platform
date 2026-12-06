from datetime import date
import pytest

pytest.importorskip("pyspark")
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from pipelines.raw.scd2.frames import UnitCounts, apply_run, effective_unit, with_attr_hash
from pipelines.raw.scd2.rules import AppliedRun, delivery_floor
from pipelines.raw.scd2.units import Delivery

D = date.fromisoformat


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[1]")
        .appName("scd2-regions")
        .config("spark.sql.ansi.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    yield session
    session.stop()


def test_backfill_then_incremental_same_day_keeps_history(spark):
    schema = "permaticker long, date date, close double, origin_date date"
    key = ["permaticker", "date"]
    hash_cols = ["close"]

    d1 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="manual",
        mode="backfill",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=None,
        path="landing/sharadar/sep/dt=2026-10-30/slot=manual/_SUCCESS.json",
    )
    floor1 = delivery_floor(d1, applied=[], settle_window_days=10)
    assert floor1 is None

    rows1 = [
        (1, D("2020-01-01"), 10.0, D("2020-01-01")),
        (1, D("2026-10-22"), 15.0, D("2026-10-22")),
        (1, D("2026-10-28"), 20.0, D("2026-10-28")),
        (1, D("2026-10-29"), 25.0, D("2026-10-29")),
    ]
    df1 = with_attr_hash(spark.createDataFrame(rows1, schema), hash_cols)

    d2 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="sharadar_1745",
        mode="incremental",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=D("2026-10-23"),
        path="landing/sharadar/sep/dt=2026-10-30/slot=sharadar_1745/_SUCCESS.json",
    )
    floor2 = delivery_floor(d2, applied=[], settle_window_days=10)
    assert floor2 == D("2026-10-23")

    rows2 = [
        (1, D("2026-10-29"), 26.0, D("2026-10-29")),
    ]
    df2 = with_attr_hash(spark.createDataFrame(rows2, schema), hash_cols)

    content, covered, counts = effective_unit(
        [(d1, df1, floor1), (d2, df2, floor2)],
        key=key,
        origin_col="origin_date",
        scope_col=None,
    )

    cov_rows = sorted(
        [(r.scope_value, r.origin_floor) for r in covered.collect()],
        key=lambda x: str(x),
    )
    assert cov_rows == [(None, None)]

    content_rows = {
        (r.permaticker, r.date, r.close)
        for r in content.collect()
    }
    assert (1, D("2020-01-01"), 10.0) in content_rows
    assert (1, D("2026-10-22"), 15.0) in content_rows
    assert (1, D("2026-10-28"), 20.0) in content_rows
    assert (1, D("2026-10-29"), 26.0) in content_rows

    current_rows = [
        (1, D("2020-01-01"), 10.0, D("2020-01-01")),
        (1, D("2026-10-22"), 15.0, D("2026-10-22")),
        (1, D("2026-10-28"), 20.0, D("2026-10-28")),
        (1, D("2026-10-29"), 25.0, D("2026-10-29")),
    ]
    current_df = (
        with_attr_hash(spark.createDataFrame(current_rows, schema), hash_cols)
        .withColumn("valid_from_run", F.lit(D("2026-10-29")).cast("date"))
        .withColumn("valid_to_run", F.lit(None).cast("date"))
        .withColumn("load_mode", F.lit("backfill"))
    )

    applied_df = apply_run(
        current=current_df,
        content=content,
        run_date=D("2026-10-30"),
        key=key,
        covered=covered,
        origin_col="origin_date",
        scope_col=None,
    )
    r28 = applied_df.filter(F.col("date") == D("2026-10-28")).collect()
    assert len(r28) == 1
    assert r28[0].valid_to_run is None
    assert r28[0]._scd2_status == "unchanged"

    r29 = applied_df.filter(F.col("date") == D("2026-10-29")).collect()
    assert len(r29) == 2


def test_fred_multi_scope_same_day(spark):
    schema = "series_id string, date date, value double, origin_date date"
    key = ["series_id", "date"]
    hash_cols = ["value"]
    S = D("2026-10-20")

    current_rows = [
        ("A", D("2026-10-10"), 1.0, D("2026-10-10")),
        ("A", D("2026-10-25"), 2.0, D("2026-10-25")),
        ("B", D("2026-10-10"), 10.0, D("2026-10-10")),
        ("B", D("2026-10-25"), 20.0, D("2026-10-25")),
        ("C", D("2026-10-10"), 100.0, D("2026-10-10")),
        ("C", D("2026-10-25"), 200.0, D("2026-10-25")),
    ]
    current_df = (
        with_attr_hash(spark.createDataFrame(current_rows, schema), hash_cols)
        .withColumn("valid_from_run", F.lit(D("2026-10-15")).cast("date"))
        .withColumn("valid_to_run", F.lit(None).cast("date"))
        .withColumn("load_mode", F.lit("backfill"))
    )

    d1 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="manual",
        mode="backfill",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=None,
        path="landing/fred/observations/dt=2026-10-30/slot=manual/_SUCCESS.json",
    )
    floor1 = delivery_floor(d1, applied=[], settle_window_days=10)
    rows1 = [
        ("A", D("2026-10-10"), 1.1, D("2026-10-10")),
        ("B", D("2026-10-10"), 10.1, D("2026-10-10")),
        ("C", D("2026-10-10"), 100.0, D("2026-10-10")),
        ("C", D("2026-10-25"), 201.0, D("2026-10-25")),
    ]
    df1 = with_attr_hash(spark.createDataFrame(rows1, schema), hash_cols)

    d2 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="fred_a",
        mode="incremental",
        scope_keys=("A",),
        finished_at=None,
        pulled_at=None,
        window_floor=S,
        path="landing/fred/observations/dt=2026-10-30/slot=fred_a/_SUCCESS.json",
    )
    floor2 = delivery_floor(d2, applied=[], settle_window_days=10)
    rows2 = [
        ("A", D("2026-10-25"), 2.5, D("2026-10-25")),
    ]
    df2 = with_attr_hash(spark.createDataFrame(rows2, schema), hash_cols)

    d3 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="fred_b",
        mode="incremental",
        scope_keys=("B",),
        finished_at=None,
        pulled_at=None,
        window_floor=S,
        path="landing/fred/observations/dt=2026-10-30/slot=fred_b/_SUCCESS.json",
    )
    floor3 = delivery_floor(d3, applied=[], settle_window_days=10)
    rows3 = [
        ("B", D("2026-10-25"), 20.5, D("2026-10-25")),
    ]
    df3 = with_attr_hash(spark.createDataFrame(rows3, schema), hash_cols)

    content, covered, counts = effective_unit(
        [(d1, df1, floor1), (d2, df2, floor2), (d3, df3, floor3)],
        key=key,
        origin_col="origin_date",
        scope_col="series_id",
    )

    c_map = {(r.series_id, r.date): r.value for r in content.collect()}
    assert c_map[("C", D("2026-10-10"))] == 100.0
    assert c_map[("C", D("2026-10-25"))] == 201.0
    assert c_map[("A", D("2026-10-10"))] == 1.1
    assert c_map[("B", D("2026-10-10"))] == 10.1
    assert c_map[("A", D("2026-10-25"))] == 2.5
    assert c_map[("B", D("2026-10-25"))] == 20.5


def test_backfill_scope_A_plus_incremental_scope_B(spark):
    schema = "series_id string, date date, value double, origin_date date"
    key = ["series_id", "date"]
    hash_cols = ["value"]
    S = D("2026-10-20")

    current_rows = [
        ("B", D("2026-10-10"), 10.0, D("2026-10-10")),
    ]
    current_df = (
        with_attr_hash(spark.createDataFrame(current_rows, schema), hash_cols)
        .withColumn("valid_from_run", F.lit(D("2026-10-15")).cast("date"))
        .withColumn("valid_to_run", F.lit(None).cast("date"))
        .withColumn("load_mode", F.lit("backfill"))
    )

    d1 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="fred_a",
        mode="backfill",
        scope_keys=("A",),
        finished_at=None,
        pulled_at=None,
        window_floor=None,
        path="landing/fred/observations/dt=2026-10-30/slot=fred_a/_SUCCESS.json",
    )
    floor1 = delivery_floor(d1, applied=[], settle_window_days=10)
    rows1 = [
        ("A", D("2026-10-10"), 1.0, D("2026-10-10")),
        ("A", D("2026-10-25"), 2.0, D("2026-10-25")),
    ]
    df1 = with_attr_hash(spark.createDataFrame(rows1, schema), hash_cols)

    d2 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="fred_b",
        mode="incremental",
        scope_keys=("B",),
        finished_at=None,
        pulled_at=None,
        window_floor=S,
        path="landing/fred/observations/dt=2026-10-30/slot=fred_b/_SUCCESS.json",
    )
    floor2 = delivery_floor(d2, applied=[], settle_window_days=10)
    rows2 = [
        ("B", D("2026-10-25"), 20.0, D("2026-10-25")),
    ]
    df2 = with_attr_hash(spark.createDataFrame(rows2, schema), hash_cols)

    content, covered, counts = effective_unit(
        [(d1, df1, floor1), (d2, df2, floor2)],
        key=key,
        origin_col="origin_date",
        scope_col="series_id",
    )

    applied_df = apply_run(
        current=current_df,
        content=content,
        run_date=D("2026-10-30"),
        key=key,
        covered=covered,
        origin_col="origin_date",
        scope_col="series_id",
    )

    b_hist = applied_df.filter((F.col("series_id") == "B") & (F.col("date") == D("2026-10-10"))).collect()
    assert len(b_hist) == 1
    assert b_hist[0].valid_to_run is None
    assert b_hist[0]._scd2_status == "carried"


def test_later_delivery_wins_in_overlap(spark):
    schema = "permaticker long, date date, close double, origin_date date"
    key = ["permaticker", "date"]
    hash_cols = ["close"]
    S = D("2026-10-20")

    current_rows = [
        (1, D("2026-10-25"), 100.0, D("2026-10-25")),
        (1, D("2026-10-26"), 200.0, D("2026-10-26")),
    ]
    current_df = (
        with_attr_hash(spark.createDataFrame(current_rows, schema), hash_cols)
        .withColumn("valid_from_run", F.lit(D("2026-10-25")).cast("date"))
        .withColumn("valid_to_run", F.lit(None).cast("date"))
        .withColumn("load_mode", F.lit("incremental"))
    )

    d1 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="slot_1",
        mode="incremental",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=S,
        path="landing/dt=2026-10-30/slot=slot_1/_SUCCESS.json",
    )
    floor1 = delivery_floor(d1, applied=[], settle_window_days=10)
    df1 = with_attr_hash(spark.createDataFrame(current_rows, schema), hash_cols)

    d2 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="slot_2",
        mode="incremental",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=S,
        path="landing/dt=2026-10-30/slot=slot_2/_SUCCESS.json",
    )
    floor2 = delivery_floor(d2, applied=[], settle_window_days=10)
    rows2 = [
        (1, D("2026-10-26"), 205.0, D("2026-10-26")),
    ]
    df2 = with_attr_hash(spark.createDataFrame(rows2, schema), hash_cols)

    content, covered, counts = effective_unit(
        [(d1, df1, floor1), (d2, df2, floor2)],
        key=key,
        origin_col="origin_date",
        scope_col=None,
    )

    assert covered.count() == 0

    c_map = {r.date: r.close for r in content.collect()}
    assert D("2026-10-25") in c_map
    assert c_map[D("2026-10-25")] == 100.0
    assert D("2026-10-26") in c_map
    assert c_map[D("2026-10-26")] == 205.0

    applied_df = apply_run(
        current=current_df,
        content=content,
        run_date=D("2026-10-30"),
        key=key,
        covered=covered,
        origin_col="origin_date",
        scope_col=None,
    )

    x_rows = applied_df.filter(F.col("date") == D("2026-10-25")).collect()
    assert len(x_rows) == 1
    assert x_rows[0].valid_to_run is None
    assert x_rows[0]._scd2_status == "unchanged"

    active_y = applied_df.filter((F.col("date") == D("2026-10-26")) & F.col("valid_to_run").isNull()).collect()
    assert len(active_y) == 1
    assert active_y[0].close == 205.0
    assert active_y[0]._scd2_status == "changed"


def test_backfill_scope_then_incremental_redelivers_absent_row_remains_active(spark):
    schema = "series_id string, date date, value double, origin_date date"
    key = ["series_id", "date"]
    hash_cols = ["value"]

    current_rows = [
        ("A", D("2026-10-10"), 1.0, D("2026-10-10")),
        ("A", D("2026-10-15"), 2.0, D("2026-10-15")),
    ]
    current_df = (
        with_attr_hash(spark.createDataFrame(current_rows, schema), hash_cols)
        .withColumn("valid_from_run", F.lit(D("2026-10-15")).cast("date"))
        .withColumn("valid_to_run", F.lit(None).cast("date"))
        .withColumn("load_mode", F.lit("backfill"))
    )

    d1 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="slot_bf",
        mode="backfill",
        scope_keys=("A",),
        finished_at=None,
        pulled_at=None,
        window_floor=None,
        path="landing/fred/observations/dt=2026-10-30/slot=slot_bf/_SUCCESS.json",
    )
    floor1 = delivery_floor(d1, applied=[], settle_window_days=10)
    rows1 = [
        ("A", D("2026-10-15"), 2.0, D("2026-10-15")),
    ]
    df1 = with_attr_hash(spark.createDataFrame(rows1, schema), hash_cols)

    d2 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="slot_inc",
        mode="incremental",
        scope_keys=("A",),
        finished_at=None,
        pulled_at=None,
        window_floor=D("2026-10-01"),
        path="landing/fred/observations/dt=2026-10-30/slot=slot_inc/_SUCCESS.json",
    )
    floor2 = delivery_floor(d2, applied=[], settle_window_days=10)
    rows2 = [
        ("A", D("2026-10-10"), 1.5, D("2026-10-10")),
    ]
    df2 = with_attr_hash(spark.createDataFrame(rows2, schema), hash_cols)

    content, covered, counts = effective_unit(
        [(d1, df1, floor1), (d2, df2, floor2)],
        key=key,
        origin_col="origin_date",
        scope_col="series_id",
    )

    cov_rows = [(r.scope_value, r.origin_floor) for r in covered.collect()]
    assert cov_rows == [("A", None)]

    c_map = {(r.series_id, r.date): r.value for r in content.collect()}
    assert ("A", D("2026-10-10")) in c_map
    assert c_map[("A", D("2026-10-10"))] == 1.5
    assert ("A", D("2026-10-15")) in c_map
    assert c_map[("A", D("2026-10-15"))] == 2.0

    applied_df = apply_run(
        current=current_df,
        content=content,
        run_date=D("2026-10-30"),
        key=key,
        covered=covered,
        origin_col="origin_date",
        scope_col="series_id",
    )

    active_x = applied_df.filter(
        (F.col("series_id") == "A") & (F.col("date") == D("2026-10-10")) & F.col("valid_to_run").isNull()
    ).collect()
    assert len(active_x) == 1
    assert active_x[0].value == 1.5
    assert active_x[0]._scd2_status == "changed"


def test_counts(spark):
    schema = "permaticker long, date date, close double, origin_date date"
    key = ["permaticker", "date"]
    hash_cols = ["close"]

    d1 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="slot_1",
        mode="incremental",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=D("2026-10-20"),
        path="landing/dt=2026-10-30/slot=slot_1/_SUCCESS.json",
    )
    floor1 = D("2026-10-20")
    rows1 = [
        (1, D("2026-10-15"), 10.0, D("2026-10-15")),
        (1, D("2026-10-25"), 20.0, D("2026-10-25")),
        (1, D("2026-10-25"), 20.0, D("2026-10-25")),
    ]
    df1 = with_attr_hash(spark.createDataFrame(rows1, schema), hash_cols)

    d2 = Delivery(
        run_date=D("2026-10-30"),
        slot_id="slot_2",
        mode="incremental",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=D("2026-10-22"),
        path="landing/dt=2026-10-30/slot=slot_2/_SUCCESS.json",
    )
    floor2 = D("2026-10-22")
    rows2 = [
        (2, D("2026-10-10"), 30.0, D("2026-10-10")),
        (2, D("2026-10-26"), 40.0, D("2026-10-26")),
        (2, D("2026-10-26"), 40.0, D("2026-10-26")),
    ]
    df2 = with_attr_hash(spark.createDataFrame(rows2, schema), hash_cols)

    content, covered, counts = effective_unit(
        [(d1, df1, floor1), (d2, df2, floor2)],
        key=key,
        origin_col="origin_date",
        scope_col=None,
    )

    assert counts.rows_delivered == 6
    assert counts.rows_duplicate == 2
    assert counts.rows_refused == 2
    assert counts.refused_age_max == 20
    assert counts.refused_age_p50 is not None
    assert 15 <= counts.refused_age_p50 <= 20
    assert 15 <= counts.refused_age_p90 <= 20
