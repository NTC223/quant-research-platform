from datetime import date

import pytest

pytest.importorskip("pyspark")
from pyspark.sql import SparkSession  # noqa: E402

from pipelines.raw.scd2.frames import (  # noqa: E402
    ContractViolation, apply_run, dedupe_within_run, run_counts, undo_run, with_attr_hash,
)

KEY = ("permaticker", "date")
HASH = ("raw_close", "volume")
R0, R1 = date(2026, 10, 20), date(2026, 10, 21)


@pytest.fixture(scope="module")
def spark():
    session = (SparkSession.builder.master("local[1]").appName("scd2-frames")
               .config("spark.sql.ansi.enabled", "false").config("spark.sql.session.timeZone", "UTC").getOrCreate())
    yield session
    session.stop()


def delivered(spark, rows):
    df = spark.createDataFrame(rows, "permaticker long, date date, raw_close double, volume double, origin_date date")
    return with_attr_hash(df, HASH)


def snapshot(df):
    return sorted((r.permaticker, str(r.date), r.volume, str(r.valid_from_run), str(r.valid_to_run)) for r in df.collect())


def test_first_run_inserts_every_row(spark):
    d = delivered(spark, [(1, date(2026, 10, 19), 10.0, 100.0, date(2026, 10, 19))])
    out = apply_run(existing=None, delivered=d, key=KEY, run_date=R0, load_mode="backfill")
    assert snapshot(out) == [(1, "2026-10-19", 100.0, "2026-10-20", "None")]
    assert run_counts(out)["new"] == 1


def test_changed_value_closes_old_and_opens_new(spark):
    base = apply_run(None, delivered(spark, [(1, date(2026, 10, 19), 10.0, 100.0, date(2026, 10, 19))]), KEY, R0, "backfill")
    out = apply_run(base.drop("_scd2_status"),
                    delivered(spark, [(1, date(2026, 10, 19), 10.0, 120.0, date(2026, 10, 19)),
                                      (1, date(2026, 10, 20), 11.0, 90.0, date(2026, 10, 20))]), KEY, R1, "incremental")
    assert snapshot(out) == [
        (1, "2026-10-19", 100.0, "2026-10-20", "2026-10-21"),
        (1, "2026-10-19", 120.0, "2026-10-21", "None"),
        (1, "2026-10-20", 90.0, "2026-10-21", "None"),
    ]
    counts = run_counts(out)
    assert (counts["changed"], counts["new"], counts["closed"]) == (1, 1, 1)


def test_unchanged_redelivery_writes_nothing_new(spark):
    base = apply_run(None, delivered(spark, [(1, date(2026, 10, 19), 10.0, 100.0, date(2026, 10, 19))]), KEY, R0, "backfill")
    out = apply_run(base.drop("_scd2_status"), delivered(spark, [(1, date(2026, 10, 19), 10.0, 100.0, date(2026, 10, 19))]), KEY, R1, "incremental")
    assert snapshot(out) == [(1, "2026-10-19", 100.0, "2026-10-20", "None")]
    assert run_counts(out)["unchanged"] == 1


def test_null_fields_are_part_of_the_hash(spark):
    a = delivered(spark, [(1, date(2026, 10, 19), None, 5.0, date(2026, 10, 19))]).collect()[0].attr_hash
    b = delivered(spark, [(1, date(2026, 10, 19), 5.0, None, date(2026, 10, 19))]).collect()[0].attr_hash
    assert a != b


def test_identical_duplicates_collapse_conflicting_ones_fail(spark):
    same = delivered(spark, [(1, date(2026, 10, 19), 10.0, 100.0, date(2026, 10, 19))] * 2)
    assert dedupe_within_run(same, KEY).count() == 1
    clash = delivered(spark, [(1, date(2026, 10, 19), 10.0, 100.0, date(2026, 10, 19)),
                              (1, date(2026, 10, 19), 10.0, 101.0, date(2026, 10, 19))])
    with pytest.raises(ContractViolation, match="permaticker"):
        dedupe_within_run(clash, KEY)


def test_dedupe_within_run_deterministic_order(spark):
    schema = "permaticker long, date date, raw_close double, volume double, requested_at string, landing_key string"

    r1 = (1, date(2026, 10, 19), 10.0, 100.0, "2026-10-13T01:00:00", "page-00006.csv")
    r2 = (1, date(2026, 10, 19), 10.0, 100.0, "2026-10-13T02:00:00", "page-00005.csv")

    df_fwd = with_attr_hash(spark.createDataFrame([r1, r2], schema), HASH).repartition(2)
    df_rev = with_attr_hash(spark.createDataFrame([r2, r1], schema), HASH).repartition(3)

    out_fwd = dedupe_within_run(df_fwd, KEY).collect()
    out_rev = dedupe_within_run(df_rev, KEY).collect()

    assert len(out_fwd) == 1
    assert len(out_rev) == 1
    assert (out_fwd[0].requested_at, out_fwd[0].landing_key) == ("2026-10-13T01:00:00", "page-00006.csv")
    assert (out_rev[0].requested_at, out_rev[0].landing_key) == ("2026-10-13T01:00:00", "page-00006.csv")

    r3 = (1, date(2026, 10, 19), 10.0, 100.0, "2026-10-13T01:00:00", "page-00005.csv")
    r4 = (1, date(2026, 10, 19), 10.0, 100.0, "2026-10-13T01:00:00", "page-00006.csv")

    df_tie_fwd = with_attr_hash(spark.createDataFrame([r3, r4], schema), HASH).repartition(2)
    df_tie_rev = with_attr_hash(spark.createDataFrame([r4, r3], schema), HASH).repartition(3)

    out_tie_fwd = dedupe_within_run(df_tie_fwd, KEY).collect()
    out_tie_rev = dedupe_within_run(df_tie_rev, KEY).collect()

    assert len(out_tie_fwd) == 1
    assert len(out_tie_rev) == 1
    assert out_tie_fwd[0].landing_key == "page-00005.csv"
    assert out_tie_rev[0].landing_key == "page-00005.csv"

    schema_no_meta = "permaticker long, date date, raw_close double, volume double, extra string"
    r5 = (1, date(2026, 10, 19), 10.0, 100.0, "alpha")
    r6 = (1, date(2026, 10, 19), 10.0, 100.0, "beta")

    df_fallback_fwd = with_attr_hash(spark.createDataFrame([r5, r6], schema_no_meta), HASH).repartition(2)
    df_fallback_rev = with_attr_hash(spark.createDataFrame([r6, r5], schema_no_meta), HASH).repartition(3)

    out_fb_fwd = dedupe_within_run(df_fallback_fwd, KEY).collect()
    out_fb_rev = dedupe_within_run(df_fallback_rev, KEY).collect()

    assert len(out_fb_fwd) == 1
    assert len(out_fb_rev) == 1
    assert out_fb_fwd[0].extra == "alpha"
    assert out_fb_rev[0].extra == "alpha"


def test_undo_restores_the_previous_snapshot(spark):
    base = apply_run(None, delivered(spark, [(1, date(2026, 10, 19), 10.0, 100.0, date(2026, 10, 19))]), KEY, R0, "backfill").drop("_scd2_status")
    after = apply_run(base, delivered(spark, [(1, date(2026, 10, 19), 10.0, 120.0, date(2026, 10, 19))]), KEY, R1, "incremental").drop("_scd2_status")
    assert snapshot(undo_run(after, R1)) == snapshot(base)


def test_full_snapshot_closes_absent_keys_as_removed(spark):
    base = apply_run(
        None,
        delivered(spark, [
            (1, date(2026, 10, 19), 10.0, 100.0, date(2026, 10, 19)),
            (2, date(2026, 10, 19), 20.0, 200.0, date(2026, 10, 19)),
        ]),
        KEY,
        R0,
        "backfill",
        full_snapshot=True,
    ).drop("_scd2_status")

    out = apply_run(
        base,
        delivered(spark, [
            (1, date(2026, 10, 19), 10.0, 100.0, date(2026, 10, 19)),
        ]),
        KEY,
        R1,
        "incremental",
        full_snapshot=True,
    )
    counts = run_counts(out)
    assert counts["removed"] == 1
    assert counts["unchanged"] == 1
    assert snapshot(out) == [
        (1, "2026-10-19", 100.0, "2026-10-20", "None"),
        (2, "2026-10-19", 200.0, "2026-10-20", "2026-10-21"),
    ]

    assert snapshot(undo_run(out.drop("_scd2_status"), R1)) == snapshot(base)


def test_delta_table_keeps_absent_keys_carried(spark):
    base = apply_run(
        None,
        delivered(spark, [
            (1, date(2026, 10, 19), 10.0, 100.0, date(2026, 10, 19)),
            (2, date(2026, 10, 19), 20.0, 200.0, date(2026, 10, 19)),
        ]),
        KEY,
        R0,
        "backfill",
        full_snapshot=False,
    ).drop("_scd2_status")

    out = apply_run(
        base,
        delivered(spark, [
            (1, date(2026, 10, 19), 10.0, 100.0, date(2026, 10, 19)),
        ]),
        KEY,
        R1,
        "incremental",
        full_snapshot=False,
    )
    counts = run_counts(out)
    assert counts["carried"] == 1
    assert counts["removed"] == 0
    assert counts["unchanged"] == 1
    assert snapshot(out) == [
        (1, "2026-10-19", 100.0, "2026-10-20", "None"),
        (2, "2026-10-19", 200.0, "2026-10-20", "None"),
    ]
