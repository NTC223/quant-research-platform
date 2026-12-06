from datetime import date, datetime, timezone

import pytest

pytest.importorskip("pyspark")
from pyspark.sql import DataFrame, SparkSession  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402

from pipelines.raw.scd2.frames import with_attr_hash  # noqa: E402
from pipelines.raw.scd2.job import MemoryIO, load_contract_scd2  # noqa: E402
from pipelines.raw.scd2.units import Delivery  # noqa: E402

CONTRACT = {
    "dataset": "raw_sharadar_stocks", "target_table": "lakehouse.raw.raw_sharadar_stocks",
    "source": "sharadar", "source_endpoint": "stocks",
    "columns": [{"name": "ticker", "type": "string"}, {"name": "date", "type": "date"},
                {"name": "raw_close", "type": "double"}, {"name": "volume", "type": "double"},
                {"name": "lastupdated", "type": "date"}],
    "scd2": {"key": ["permaticker", "date"], "origin_column": "date", "volatile_columns": ["ticker", "lastupdated"],
             "resolve": {"source_table": "SEP", "date_column": "date", "window": "price"}},
}
SCHEMA = "ticker string, date date, raw_close double, volume double, lastupdated date"
D = date.fromisoformat


@pytest.fixture(scope="module")
def spark():
    s = SparkSession.builder.master("local[1]").config("spark.sql.ansi.enabled", "false").getOrCreate()
    yield s
    s.stop()


@pytest.fixture()
def io(spark):
    memory = MemoryIO(spark)
    raw_tickers = spark.createDataFrame(
        [("SEP", 1, "AAA", D("2016-01-04"), None, None, D("2026-10-20"), None, "backfill")],
        "source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, firstquarter date, "
        "valid_from_run date, valid_to_run date, load_mode string")
    tickers_hash_cols = ("ticker", "firstpricedate", "lastpricedate", "firstquarter")
    memory.tables["lab.raw_sharadar_tickers"] = with_attr_hash(raw_tickers, tickers_hash_cols)
    return memory


def make_delivery(
    run_date: str | date,
    mode: str,
    slot_id: str = "manual",
    scope_keys: tuple[str, ...] = (),
    window_floor: date | None = None,
    finished_at: datetime | None = None,
    pulled_at: datetime | None = None,
    path: str = "",
) -> Delivery:
    r_date = date.fromisoformat(str(run_date)) if not isinstance(run_date, date) else run_date
    return Delivery(
        run_date=r_date,
        slot_id=slot_id,
        mode=mode,
        scope_keys=scope_keys,
        finished_at=finished_at,
        pulled_at=pulled_at,
        window_floor=window_floor,
        path=path or f"landing/dt={r_date}/slot={slot_id}/_SUCCESS.json",
    )


def run(spark, io, runs, from_date: date | str | None = None, contract: dict | None = None, window_days: int | None = 10):
    cntr = contract or CONTRACT
    deliveries: dict[date, list[tuple[Delivery, DataFrame]]] = {}
    for item in runs:
        if len(item) == 3:
            r, m, rows_or_df = item
            slot_id = "manual"
            scope_keys = ()
            window_floor = None
        elif len(item) == 4:
            r, m, rows_or_df, slot_id = item
            scope_keys = ()
            window_floor = None
        elif len(item) == 5:
            r, m, rows_or_df, slot_id, scope_keys = item
            window_floor = None
        else:
            r, m, rows_or_df, slot_id, scope_keys, window_floor = item[:6]

        r_date = date.fromisoformat(str(r)) if not isinstance(r, date) else r
        df = rows_or_df if isinstance(rows_or_df, DataFrame) else spark.createDataFrame(rows_or_df, SCHEMA)
        d = make_delivery(
            run_date=r_date,
            mode=str(m),
            slot_id=str(slot_id or "manual"),
            scope_keys=tuple(scope_keys or ()),
            window_floor=window_floor,
        )
        deliveries.setdefault(r_date, []).append((d, df))

    f_date = (date.fromisoformat(str(from_date)) if not isinstance(from_date, date) else from_date) if from_date is not None else (min(deliveries.keys()) if deliveries else D("1970-01-01"))
    return load_contract_scd2(
        spark,
        cntr,
        None,
        io,
        namespace="lab",
        window_days=window_days,
        deliveries=deliveries,
        from_date=f_date,
    )


def test_backfill_then_incremental_with_refused_old_row(spark, io):
    logs = run(spark, io, [
        ("2026-10-21", "incremental", [("AAA", D("2026-10-19"), 10.0, 120.0, None), ("AAA", D("2019-03-01"), 1.0, 1.0, None)]),
        ("2026-10-20", "backfill", [("AAA", D("2026-10-19"), 10.0, 100.0, None), ("AAA", D("2026-10-16"), 9.0, 80.0, None)]),
    ])
    assert [(l["run_date"], l["rows_new"], l["rows_changed"], l["rows_refused"]) for l in logs] == [
        ("2026-10-20", 2, 0, 0), ("2026-10-21", 0, 1, 1)]
    table = io.tables["lab.raw_sharadar_stocks"]
    assert table.filter("valid_to_run is null").count() == 2


def test_empty_delivery_is_logged_and_changes_nothing(spark, io):
    run(spark, io, [("2026-10-20", "backfill", [("AAA", D("2026-10-19"), 10.0, 100.0, None)])])
    before = sorted(io.tables["lab.raw_sharadar_stocks"].collect())
    logs = run(spark, io, [("2026-10-21", "incremental", [])])
    assert logs[0]["rows_delivered"] == 0
    assert sorted(io.tables["lab.raw_sharadar_stocks"].collect()) == before


def test_crash_between_data_and_log_is_undone_then_reapplied(spark, io):
    run(spark, io, [("2026-10-20", "backfill", [("AAA", D("2026-10-19"), 10.0, 100.0, None)])])
    io.fail_next_append = True
    with pytest.raises(RuntimeError):
        run(spark, io, [("2026-10-21", "incremental", [("AAA", D("2026-10-19"), 10.0, 120.0, None)])])
    run(spark, io, [("2026-10-21", "incremental", [("AAA", D("2026-10-19"), 10.0, 120.0, None)])])
    versions = io.tables["lab.raw_sharadar_stocks"].filter("date = '2026-10-19'").count()
    assert versions == 2


def test_unresolved_rows_go_to_their_own_table(spark, io):
    run(spark, io, [("2026-10-20", "backfill", [("ZZZ", D("2026-10-19"), 1.0, 1.0, None)])])
    assert io.tables["lab.raw_sharadar_stocks__unresolved"].collect()[0].reason == "no_ticker"


def test_retry_after_crash_does_not_duplicate_unresolved_rows(spark, io):
    rows = [("AAA", D("2026-10-19"), 1.0, 1.0, D("2026-10-19")), ("ZZZ", D("2026-10-19"), 1.0, 1.0, D("2026-10-19"))]
    original = io.overwrite_partitions

    def crash_once(df, table, table_config=None):
        io.overwrite_partitions = original
        raise RuntimeError("Simulated OOM")

    io.overwrite_partitions = crash_once
    with pytest.raises(RuntimeError, match="Simulated OOM"):
        run(spark, io, [("2026-10-20", "backfill", rows)])

    run(spark, io, [("2026-10-20", "backfill", rows)])

    assert io.tables["lab.raw_sharadar_stocks__unresolved"].count() == 1


def test_100_percent_unresolved_on_empty_warehouse_creates_empty_target_table(spark, io):
    target_table = "lab.raw_sharadar_stocks"
    unresolved_table = "lab.raw_sharadar_stocks__unresolved"
    assert target_table not in io.tables
    assert unresolved_table not in io.tables

    run(spark, io, [("2026-10-20", "backfill", [("ZZZ", D("2026-10-19"), 1.0, 1.0, None)])])

    assert target_table in io.tables
    assert io.tables[target_table].count() == 0
    assert unresolved_table in io.tables
    assert io.tables[unresolved_table].count() == 1
    assert io.tables[unresolved_table].collect()[0].reason == "no_ticker"


def test_unresolved_table_created_empty_when_all_rows_resolved(spark, io):
    run(spark, io, [("2026-10-20", "backfill", [("AAA", D("2026-10-19"), 10.0, 100.0, None)])])
    unresolved = io.tables.get("lab.raw_sharadar_stocks__unresolved")
    assert unresolved is not None
    assert unresolved.count() == 0
    expected_cols = ["ticker", "date", "raw_close", "volume", "lastupdated", "origin_date", "reason", "run_date"]
    assert unresolved.columns == expected_cols

    run(spark, io, [("2026-10-21", "incremental", [("ZZZ", D("2026-10-20"), 2.0, 2.0, None)])])
    rows = io.tables["lab.raw_sharadar_stocks__unresolved"].collect()
    assert len(rows) == 1
    assert rows[0].reason == "no_ticker"
    assert rows[0].run_date == D("2026-10-21")

    run(spark, io, [("2026-10-22", "incremental", [("AAA", D("2026-10-21"), 10.5, 105.0, None)])])
    assert io.tables["lab.raw_sharadar_stocks__unresolved"].count() == 1


def test_snapshot_as_of_a_past_run_is_stable(spark, io):
    run(spark, io, [("2026-10-20", "backfill", [("AAA", D("2026-10-19"), 10.0, 100.0, None)])])
    as_of = "valid_from_run <= '2026-10-20' and (valid_to_run is null or valid_to_run > '2026-10-20')"
    before = sorted(io.tables["lab.raw_sharadar_stocks"].filter(as_of).select("date", "volume").collect())
    run(spark, io, [("2026-10-21", "incremental", [("AAA", D("2026-10-19"), 10.0, 120.0, None)])])
    after = sorted(io.tables["lab.raw_sharadar_stocks"].filter(as_of).select("date", "volume").collect())
    assert before == after


def test_reference_table_uses_replace_and_run_date_as_origin(spark, io):
    ref_contract = {
        "dataset": "raw_sharadar_tickers",
        "target_table": "lakehouse.raw.raw_sharadar_tickers_ref_test",
        "source": "sharadar",
        "source_endpoint": "tickers",
        "columns": [
            {"name": "table", "type": "string"},
            {"name": "permaticker", "type": "long"},
            {"name": "ticker", "type": "string"},
        ],
        "scd2": {
            "key": ["table", "permaticker"],
            "reference": True,
            "volatile_columns": [],
        },
    }
    schema = "table string, permaticker long, ticker string"
    d_ref = make_delivery("2026-10-20", "backfill")
    df_ref = spark.createDataFrame([("SEP", 1, "AAA")], schema)
    logs = load_contract_scd2(
        spark,
        ref_contract,
        None,
        io,
        namespace="lab",
        deliveries={D("2026-10-20"): [(d_ref, df_ref)]},
        from_date=D("2026-10-20"),
    )
    assert len(logs) == 1
    assert logs[0]["rows_new"] == 1
    tbl = io.tables["lab.raw_sharadar_tickers_ref_test"]
    assert tbl.count() == 1
    assert tbl.collect()[0].origin_date == D("2026-10-20")


def test_reference_table_absent_key_closed_and_rerun_idempotent(spark, io):
    ref_contract = {
        "dataset": "raw_sharadar_tickers",
        "target_table": "lakehouse.raw.raw_sharadar_tickers_ref_test2",
        "source": "sharadar",
        "source_endpoint": "tickers",
        "columns": [
            {"name": "table", "type": "string"},
            {"name": "permaticker", "type": "long"},
            {"name": "ticker", "type": "string"},
        ],
        "scd2": {
            "key": ["table", "permaticker"],
            "reference": True,
            "volatile_columns": [],
        },
    }
    schema = "table string, permaticker long, ticker string"

    d1 = make_delivery("2026-10-20", "backfill")
    df1 = spark.createDataFrame([("SEP", 1, "AAA"), ("SEP", 2, "BBB")], schema)
    logs1 = load_contract_scd2(
        spark,
        ref_contract,
        None,
        io,
        namespace="lab",
        deliveries={D("2026-10-20"): [(d1, df1)]},
        from_date=D("2026-10-20"),
    )
    assert logs1[0]["rows_new"] == 2
    tbl1 = io.tables["lab.raw_sharadar_tickers_ref_test2"]
    assert tbl1.filter("valid_to_run is null").count() == 2

    d2 = make_delivery("2026-10-21", "incremental")
    df2 = spark.createDataFrame([("SEP", 1, "AAA")], schema)
    logs2 = load_contract_scd2(
        spark,
        ref_contract,
        None,
        io,
        namespace="lab",
        deliveries={D("2026-10-21"): [(d2, df2)]},
        from_date=D("2026-10-21"),
    )
    assert logs2[0]["rows_removed"] == 1
    assert logs2[0]["rows_unchanged"] == 1

    tbl2 = io.tables["lab.raw_sharadar_tickers_ref_test2"]
    closed_row = tbl2.filter("permaticker = 2").collect()[0]
    assert closed_row.valid_from_run == D("2026-10-20")
    assert closed_row.valid_to_run == D("2026-10-21")

    active_row = tbl2.filter("permaticker = 1").collect()[0]
    assert active_row.valid_from_run == D("2026-10-20")
    assert active_row.valid_to_run is None

    as_of_r2 = "valid_from_run <= '2026-10-21' and (valid_to_run is null or valid_to_run > '2026-10-21')"
    assert [r.permaticker for r in tbl2.filter(as_of_r2).collect()] == [1]

    snapshot_after_run2 = sorted((r.permaticker, str(r.valid_from_run), str(r.valid_to_run)) for r in tbl2.collect())

    logs2_rerun = load_contract_scd2(
        spark,
        ref_contract,
        None,
        io,
        namespace="lab",
        deliveries={D("2026-10-21"): [(d2, df2)]},
        from_date=D("2026-10-21"),
    )
    tbl2_rerun = io.tables["lab.raw_sharadar_tickers_ref_test2"]
    snapshot_after_rerun = sorted((r.permaticker, str(r.valid_from_run), str(r.valid_to_run)) for r in tbl2_rerun.collect())
    assert snapshot_after_rerun == snapshot_after_run2


def test_same_day_backfill_and_incremental_merged_run(spark, io):
    R0 = "2026-10-20"
    backfill_rows = [
        ("AAA", D("2026-10-17"), 10.0, 100.0, None),
        ("AAA", D("2026-10-18"), 11.0, 110.0, None),
        ("AAA", D("2026-09-15"), 9.0, 90.0, None),
    ]
    incremental_rows = [
        ("AAA", D("2026-10-18"), 11.5, 115.0, None),
        ("AAA", D("2026-10-20"), 12.0, 120.0, None),
    ]

    logs = run(spark, io, [
        (R0, "backfill", backfill_rows),
        (R0, "incremental", incremental_rows),
    ])

    assert len(logs) == 1
    assert logs[0]["run_date"] == R0
    assert logs[0]["mode"] == "backfill+incremental"

    tbl = io.tables["lab.raw_sharadar_stocks"]
    active = tbl.filter("valid_to_run is null")
    assert active.count() == 4

    rows_dict = {r["date"]: r for r in active.collect()}
    assert D("2026-10-17") in rows_dict
    assert rows_dict[D("2026-10-17")]["raw_close"] == 10.0
    assert rows_dict[D("2026-10-17")]["load_mode"] == "backfill"

    assert rows_dict[D("2026-10-18")]["raw_close"] == 11.5
    assert rows_dict[D("2026-10-18")]["volume"] == 115.0
    assert rows_dict[D("2026-10-18")]["load_mode"] == "incremental"

    assert rows_dict[D("2026-09-15")]["raw_close"] == 9.0
    assert rows_dict[D("2026-09-15")]["load_mode"] == "backfill"

    assert rows_dict[D("2026-10-20")]["raw_close"] == 12.0
    assert rows_dict[D("2026-10-20")]["load_mode"] == "incremental"


def test_same_key_same_mode_different_content_raises_contract_violation(spark, io):
    from pipelines.raw.scd2.frames import ContractViolation
    with pytest.raises(ContractViolation):
        run(spark, io, [
            ("2026-10-20", "incremental", [
                ("AAA", D("2026-10-19"), 10.0, 100.0, None),
                ("AAA", D("2026-10-19"), 12.0, 120.0, None),
            ]),
        ])


def test_rerun_with_clashing_keys_preserves_log_and_target_table(spark, io):
    from pipelines.raw.scd2.frames import ContractViolation
    from pipelines.raw.scd2.intents import pending_intent
    from pyspark.sql import functions as F

    R = "2026-10-20"
    target_table = "lab.raw_sharadar_stocks"
    log_table = "lab.raw_load_log"

    run(spark, io, [(R, "backfill", [("AAA", D("2026-10-19"), 10.0, 100.0, None)])])

    with pytest.raises(ContractViolation):
        run(spark, io, [
            (R, "incremental", [
                ("AAA", D("2026-10-19"), 10.0, 100.0, None),
                ("AAA", D("2026-10-19"), 12.0, 120.0, None),
            ])
        ])

    intent = pending_intent(io, "lab", target_table)
    assert intent is not None
    assert intent.from_date == D(R)

    run(spark, io, [
        (R, "incremental", [
            ("AAA", D("2026-10-19"), 15.0, 150.0, None),
        ])
    ])

    intent_after = pending_intent(io, "lab", target_table)
    assert intent_after is None

    rows = io.tables[target_table].collect()
    assert len(rows) == 1
    assert rows[0].raw_close == 15.0
    assert rows[0].volume == 150.0
    assert io.tables[log_table].filter(F.col("run_date") == D(R)).count() == 1


def test_rerun_valid_latest_run_undo_then_reapplies_cleanly(spark, io):
    from pyspark.sql import functions as F

    R = "2026-10-20"
    target_table = "lab.raw_sharadar_stocks"
    log_table = "lab.raw_load_log"

    run(spark, io, [(R, "backfill", [("AAA", D("2026-10-19"), 10.0, 100.0, None)])])
    assert io.tables[target_table].count() == 1
    assert io.tables[target_table].collect()[0].raw_close == 10.0
    assert io.tables[log_table].filter(F.col("run_date") == D(R)).count() == 1

    run(spark, io, [(R, "incremental", [("AAA", D("2026-10-19"), 15.0, 150.0, None)])])

    rows = io.tables[target_table].collect()
    assert len(rows) == 1
    assert rows[0].raw_close == 15.0
    assert rows[0].volume == 150.0

    r_logs = io.tables[log_table].filter(F.col("run_date") == D(R)).collect()
    assert len(r_logs) == 1
    assert r_logs[0].rows_delivered == 1


def test_two_slots_same_day_no_refuse(spark, io):
    import json
    R0 = D("2026-10-30")
    d_manual = Delivery(
        run_date=R0,
        slot_id="manual",
        mode="backfill",
        scope_keys=(),
        finished_at=datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc),
        pulled_at=datetime(2026, 10, 30, 9, 0, tzinfo=timezone.utc),
        window_floor=None,
        path="landing/sharadar/stocks/dt=2026-10-30/slot=manual/_SUCCESS.json",
    )
    rows_manual = [
        ("AAA", D("2020-01-01"), 10.0, 100.0, None),
        ("AAA", D("2026-10-28"), 20.0, 200.0, None),
        ("AAA", D("2026-10-29"), 25.0, 250.0, None),
    ]
    df_manual = spark.createDataFrame(rows_manual, SCHEMA)

    load_contract_scd2(
        spark, CONTRACT, None, io, namespace="lab", window_days=10,
        deliveries={R0: [(d_manual, df_manual)]},
        from_date=R0,
    )

    d_incr = Delivery(
        run_date=R0,
        slot_id="sharadar_1745",
        mode="incremental",
        scope_keys=(),
        finished_at=datetime(2026, 10, 30, 18, 0, tzinfo=timezone.utc),
        pulled_at=datetime(2026, 10, 30, 17, 45, tzinfo=timezone.utc),
        window_floor=D("2026-10-23"),
        path="landing/sharadar/stocks/dt=2026-10-30/slot=sharadar_1745/_SUCCESS.json",
    )
    rows_incr = [
        ("AAA", D("2026-10-29"), 26.0, 260.0, None),
    ]
    df_incr = spark.createDataFrame(rows_incr, SCHEMA)

    load_contract_scd2(
        spark, CONTRACT, None, io, namespace="lab", window_days=10,
        deliveries={R0: [(d_manual, df_manual), (d_incr, df_incr)]},
        from_date=R0,
    )

    log_rows = io.tables["lab.raw_load_log"].filter(F.col("run_date") == R0).collect()
    assert len(log_rows) == 1
    deliv_fp = json.loads(log_rows[0].deliveries)
    assert "manual|backfill" in deliv_fp
    assert "sharadar_1745|incremental" in deliv_fp

    tbl = io.tables["lab.raw_sharadar_stocks"]
    active = tbl.filter("valid_to_run is null")
    active_rows = {r.date: r for r in active.collect()}
    assert D("2020-01-01") in active_rows
    assert active_rows[D("2020-01-01")].raw_close == 10.0
    assert D("2026-10-28") in active_rows
    assert active_rows[D("2026-10-28")].raw_close == 20.0
    assert active_rows[D("2026-10-29")].raw_close == 26.0


def test_fred_unit_log_scope_empty(spark, io):
    fred_contract = {
        "dataset": "raw_fred_series_observations",
        "target_table": "lakehouse.raw.raw_fred_series_observations_test",
        "source": "fred",
        "source_endpoint": "observations",
        "columns": [
            {"name": "series_id", "type": "string"},
            {"name": "date", "type": "date"},
            {"name": "value", "type": "double"},
        ],
        "scd2": {
            "key": ["series_id", "date"],
            "origin_column": "date",
            "volatile_columns": ["value"],
        },
    }
    fred_schema = "series_id string, date date, value double"
    R0 = D("2026-10-30")
    d_bf = Delivery(
        run_date=R0,
        slot_id="manual",
        mode="backfill",
        scope_keys=(),
        finished_at=datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc),
        pulled_at=None,
        window_floor=None,
        path="landing/fred/obs/dt=2026-10-30/slot=manual/_SUCCESS.json",
    )
    df_bf = spark.createDataFrame([("CPI", D("2026-10-01"), 100.0)], fred_schema)

    d_a = Delivery(
        run_date=R0,
        slot_id="fred_a",
        mode="incremental",
        scope_keys=("A",),
        finished_at=datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc),
        pulled_at=None,
        window_floor=D("2026-10-20"),
        path="landing/fred/obs/dt=2026-10-30/slot=fred_a/_SUCCESS.json",
    )
    df_a = spark.createDataFrame([("A", D("2026-10-25"), 2.0)], fred_schema)

    load_contract_scd2(
        spark, fred_contract, None, io, namespace="lab", window_days=10,
        deliveries={R0: [(d_bf, df_bf), (d_a, df_a)]},
        from_date=R0,
    )

    log_rows = io.tables["lab.raw_load_log"].filter(F.col("target_table") == "lab.raw_fred_series_observations_test").collect()
    assert len(log_rows) == 1
    assert log_rows[0].scope_keys == []


def test_redeliver_old_day_reapplies_forward(spark, io):
    d29 = Delivery(run_date=D("2026-10-29"), slot_id="manual", mode="backfill", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p29")
    df29_orig = spark.createDataFrame([("AAA", D("2026-10-28"), 10.0, 100.0, None)], SCHEMA)

    d30 = Delivery(run_date=D("2026-10-30"), slot_id="manual", mode="incremental", scope_keys=(), finished_at=None, pulled_at=None, window_floor=D("2026-10-20"), path="p30")
    df30 = spark.createDataFrame([("AAA", D("2026-10-29"), 11.0, 110.0, None)], SCHEMA)

    d31 = Delivery(run_date=D("2026-10-31"), slot_id="manual", mode="incremental", scope_keys=(), finished_at=None, pulled_at=None, window_floor=D("2026-10-20"), path="p31")
    df31 = spark.createDataFrame([("AAA", D("2026-10-30"), 12.0, 120.0, None)], SCHEMA)

    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={D("2026-10-29"): [(d29, df29_orig)]}, from_date=D("2026-10-29"))
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={D("2026-10-30"): [(d30, df30)]}, from_date=D("2026-10-30"))
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={D("2026-10-31"): [(d31, df31)]}, from_date=D("2026-10-31"))

    df29_new = spark.createDataFrame([("AAA", D("2026-10-28"), 99.0, 999.0, None)], SCHEMA)
    deliveries_all = {
        D("2026-10-29"): [(d29, df29_new)],
        D("2026-10-30"): [(d30, df30)],
        D("2026-10-31"): [(d31, df31)],
    }
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries=deliveries_all, from_date=D("2026-10-29"))

    io_clean = MemoryIO(spark)
    io_clean.tables["lab.raw_sharadar_tickers"] = io.tables["lab.raw_sharadar_tickers"]
    load_contract_scd2(spark, CONTRACT, None, io_clean, namespace="lab", window_days=10, deliveries={D("2026-10-29"): [(d29, df29_new)]}, from_date=D("2026-10-29"))
    load_contract_scd2(spark, CONTRACT, None, io_clean, namespace="lab", window_days=10, deliveries={D("2026-10-30"): [(d30, df30)]}, from_date=D("2026-10-30"))
    load_contract_scd2(spark, CONTRACT, None, io_clean, namespace="lab", window_days=10, deliveries={D("2026-10-31"): [(d31, df31)]}, from_date=D("2026-10-31"))

    t1 = io.tables["lab.raw_sharadar_stocks"]
    t2 = io_clean.tables["lab.raw_sharadar_stocks"]
    assert t1.exceptAll(t2).count() == 0
    assert t2.exceptAll(t1).count() == 0


def test_backfill_after_history_allowed(spark, io):
    d1 = Delivery(run_date=D("2026-10-20"), slot_id="manual", mode="incremental", scope_keys=(), finished_at=None, pulled_at=None, window_floor=D("2026-10-10"), path="p1")
    df1 = spark.createDataFrame([("AAA", D("2026-10-19"), 10.0, 100.0, None)], SCHEMA)
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={D("2026-10-20"): [(d1, df1)]}, from_date=D("2026-10-20"))

    d2 = Delivery(run_date=D("2026-10-21"), slot_id="manual", mode="backfill", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p2")
    df2 = spark.createDataFrame([("AAA", D("2026-10-20"), 11.0, 110.0, None)], SCHEMA)
    logs = load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={D("2026-10-21"): [(d2, df2)]}, from_date=D("2026-10-21"))
    assert len(logs) == 1
    assert logs[0]["mode"] == "backfill"


def test_crash_after_write_before_log(spark, io):
    import pipelines.raw.scd2.job as job_mod
    R20 = D("2026-10-20")
    d20 = Delivery(run_date=R20, slot_id="manual", mode="backfill", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p20")
    rows20 = [
        ("AAA", D("2026-10-19"), 10.0, 100.0, None),
        ("ZZZ", D("2026-10-19"), 1.0, 1.0, None),
    ]
    df20 = spark.createDataFrame(rows20, SCHEMA)

    orig_replace = job_mod.replace_log_from
    failed = False

    def crashing_replace(*args, **kwargs):
        nonlocal failed
        if not failed:
            failed = True
            raise RuntimeError("Crash before log commit")
        return orig_replace(*args, **kwargs)

    job_mod.replace_log_from = crashing_replace
    try:
        with pytest.raises(RuntimeError, match="Crash before log commit"):
            load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={R20: [(d20, df20)]}, from_date=R20)
    finally:
        job_mod.replace_log_from = orig_replace

    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={R20: [(d20, df20)]}, from_date=R20)

    io_clean = MemoryIO(spark)
    io_clean.tables["lab.raw_sharadar_tickers"] = io.tables["lab.raw_sharadar_tickers"]
    load_contract_scd2(spark, CONTRACT, None, io_clean, namespace="lab", window_days=10, deliveries={R20: [(d20, df20)]}, from_date=R20)

    t1 = io.tables["lab.raw_sharadar_stocks"]
    t2 = io_clean.tables["lab.raw_sharadar_stocks"]
    assert t1.exceptAll(t2).count() == 0
    assert t2.exceptAll(t1).count() == 0

    u1 = io.tables["lab.raw_sharadar_stocks__unresolved"]
    u2 = io_clean.tables["lab.raw_sharadar_stocks__unresolved"]
    assert u1.count() == 1
    assert u1.exceptAll(u2).count() == 0


def test_first_unit_rollback_to_empty(spark, io):
    R30 = D("2026-10-30")
    d1 = Delivery(run_date=R30, slot_id="manual", mode="backfill", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p1")
    df1 = spark.createDataFrame([("AAA", D("2026-10-20"), 10.0, 100.0, None)], SCHEMA)

    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={R30: [(d1, df1)]}, from_date=R30)
    assert io.tables["lab.raw_sharadar_stocks"].count() == 1

    d2 = Delivery(run_date=R30, slot_id="sharadar_1745", mode="incremental", scope_keys=(), finished_at=None, pulled_at=None, window_floor=D("2026-10-25"), path="p2")
    df2 = spark.createDataFrame([("AAA", D("2026-10-29"), 15.0, 150.0, None)], SCHEMA)

    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={R30: [(d1, df1), (d2, df2)]}, from_date=R30)

    active = io.tables["lab.raw_sharadar_stocks"].filter("valid_to_run is null")
    assert active.count() == 2


def test_unresolved_snapshot_independent(spark, io):
    R20 = D("2026-10-20")
    d20 = Delivery(run_date=R20, slot_id="manual", mode="backfill", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p20")
    df20 = spark.createDataFrame([("AAA", D("2026-10-19"), 10.0, 100.0, None)], SCHEMA)
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={R20: [(d20, df20)]}, from_date=R20)

    R21 = D("2026-10-21")
    d21 = Delivery(run_date=R21, slot_id="manual", mode="incremental", scope_keys=(), finished_at=None, pulled_at=None, window_floor=D("2026-10-15"), path="p21")
    df21 = spark.createDataFrame([("ZZZ", D("2026-10-20"), 1.0, 1.0, None)], SCHEMA)
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={R21: [(d21, df21)]}, from_date=R21)
    assert io.tables["lab.raw_sharadar_stocks__unresolved"].count() == 1

    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={R20: [(d20, df20)]}, from_date=R20)
    assert io.tables["lab.raw_sharadar_stocks__unresolved"].count() == 0


def test_intent_from_date_earlier_than_existing(spark, io):
    from pipelines.raw.scd2.intents import open_intent, pending_intent
    target_table = "lab.raw_sharadar_stocks"
    D1 = D("2026-10-20")
    D2 = D("2026-10-25")

    d1 = Delivery(run_date=D1, slot_id="manual", mode="backfill", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p1")
    df1 = spark.createDataFrame([("AAA", D("2026-10-19"), 10.0, 100.0, None)], SCHEMA)
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={D1: [(d1, df1)]}, from_date=D1)

    d2 = Delivery(run_date=D2, slot_id="manual", mode="incremental", scope_keys=(), finished_at=None, pulled_at=None, window_floor=D("2026-10-15"), path="p2")
    df2 = spark.createDataFrame([("AAA", D("2026-10-24"), 11.0, 110.0, None)], SCHEMA)
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={D2: [(d2, df2)]}, from_date=D2)

    units = io.tables["lab.raw_load_log"].filter(F.col("run_date") == D1).collect()
    snap_before_d1 = units[0].snap_before_target

    open_intent(io, "lab", target_table, from_date=D2, snap_target=999, snap_unresolved=None, reason="test")

    df1_new = spark.createDataFrame([("AAA", D("2026-10-19"), 15.0, 150.0, None)], SCHEMA)
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={D1: [(d1, df1_new)], D2: [(d2, df2)]}, from_date=D1)

    assert pending_intent(io, "lab", target_table) is None
    rows = io.tables[target_table].filter("date = '2026-10-19'").collect()
    assert len(rows) == 1
    assert rows[0].raw_close == 15.0


def test_snapshot_expired_message(spark, io):
    from pipelines.raw.scd2.job import SnapshotExpiredError
    R20 = D("2026-10-20")
    d20 = Delivery(run_date=R20, slot_id="manual", mode="backfill", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p20")
    df20 = spark.createDataFrame([("AAA", D("2026-10-19"), 10.0, 100.0, None)], SCHEMA)

    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={R20: [(d20, df20)]}, from_date=R20)

    orig_rollback = io.rollback
    def expired_rollback(table, snap):
        raise SnapshotExpiredError(table, snap)
    io.rollback = expired_rollback
    try:
        with pytest.raises(SnapshotExpiredError) as exc_info:
            load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={R20: [(d20, df20)]}, from_date=R20)
        err_msg = str(exc_info.value)
        assert "lab.raw_sharadar_stocks" in err_msg
        assert "2026-10-20" in err_msg
        assert "--rebuild-endpoint" in err_msg
    finally:
        io.rollback = orig_rollback


def test_effective_from_date():
    from pipelines.raw.scd2.job import effective_from_date
    from pipelines.raw.scd2.intents import Intent

    assert effective_from_date(None, None) is None
    assert effective_from_date(D("2026-10-20"), None) == D("2026-10-20")

    intent = Intent("tbl", D("2026-10-22"), None, None, datetime.now(timezone.utc), "test")
    assert effective_from_date(None, intent) == D("2026-10-22")
    assert effective_from_date(D("2026-10-20"), intent) == D("2026-10-20")
    assert effective_from_date(D("2026-10-25"), intent) == D("2026-10-22")


def test_tickers_intent_not_treated_as_propagated(spark, io):
    from pipelines.raw.scd2.intents import open_intent
    ref_contract = {
        "dataset": "raw_sharadar_tickers",
        "target_table": "lakehouse.raw.raw_sharadar_tickers_ref_test_prop",
        "source": "sharadar",
        "source_endpoint": "tickers",
        "columns": [
            {"name": "table", "type": "string"},
            {"name": "permaticker", "type": "long"},
            {"name": "ticker", "type": "string"},
        ],
        "scd2": {
            "key": ["table", "permaticker"],
            "hash_columns": ["ticker"],
            "reference": True,
        },
    }
    target_tbl = "lab.raw_sharadar_tickers_ref_test_prop"
    schema = "table string, permaticker long, ticker string"
    R20 = D("2026-10-20")
    d1 = Delivery(run_date=R20, slot_id="manual", mode="backfill", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p1")
    df1 = spark.createDataFrame([("SEP", 1, "AAA")], schema)

    load_contract_scd2(spark, ref_contract, None, io, namespace="lab", deliveries={R20: [(d1, df1)]}, from_date=R20)
    snap_initial = io.current_snapshot(target_tbl)

    open_intent(
        io,
        "lab",
        target_tbl,
        from_date=R20,
        snap_target=snap_initial,
        snap_unresolved=None,
        reason=f"apply {target_tbl} from {R20}",
        replace=True,
    )

    io.append(df1, target_tbl)
    assert io.current_snapshot(target_tbl) != snap_initial

    rollbacked_snaps = []
    orig_rollback = io.rollback
    def tracking_rollback(tbl, snap):
        if tbl == target_tbl:
            rollbacked_snaps.append(snap)
        return orig_rollback(tbl, snap)
    io.rollback = tracking_rollback

    try:
        load_contract_scd2(spark, ref_contract, None, io, namespace="lab", deliveries={R20: [(d1, df1)]}, from_date=R20)
        assert rollbacked_snaps == [snap_initial]
    finally:
        io.rollback = orig_rollback


def test_intent_from_date_earlier_than_from_date_resets_and_reapplies(spark, io):
    from pipelines.raw.scd2.intents import open_intent, pending_intent
    target_table = "lab.raw_sharadar_stocks"
    D1 = D("2026-10-20")
    D2 = D("2026-10-25")

    d1 = Delivery(run_date=D1, slot_id="manual", mode="backfill", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p1")
    df1 = spark.createDataFrame([("AAA", D("2026-10-19"), 10.0, 100.0, None)], SCHEMA)
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={D1: [(d1, df1)]}, from_date=D1)

    d2 = Delivery(run_date=D2, slot_id="manual", mode="incremental", scope_keys=(), finished_at=None, pulled_at=None, window_floor=D("2026-10-15"), path="p2")
    df2 = spark.createDataFrame([("AAA", D("2026-10-24"), 20.0, 200.0, None)], SCHEMA)
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=10, deliveries={D2: [(d2, df2)]}, from_date=D2)

    units = io.tables["lab.raw_load_log"].filter(F.col("run_date") == D1).collect()
    snap_before_d1 = units[0].snap_before_target

    open_intent(
        io,
        "lab",
        target_table,
        from_date=D1,
        snap_target=snap_before_d1,
        snap_unresolved=None,
        reason=f"apply {target_table} from {D1}",
        replace=True,
    )

    df1_new = spark.createDataFrame([("AAA", D("2026-10-19"), 15.0, 150.0, None)], SCHEMA)
    df2_new = spark.createDataFrame([("AAA", D("2026-10-24"), 25.0, 250.0, None)], SCHEMA)

    load_contract_scd2(
        spark,
        CONTRACT,
        None,
        io,
        namespace="lab",
        window_days=10,
        deliveries={D1: [(d1, df1_new)], D2: [(d2, df2_new)]},
        from_date=D2,
    )

    assert pending_intent(io, "lab", target_table) is None

    row_d1 = io.tables[target_table].filter("date = '2026-10-19'").collect()[0]
    assert row_d1.raw_close == 15.0
    row_d2 = io.tables[target_table].filter("date = '2026-10-24'").collect()[0]
    assert row_d2.raw_close == 25.0


def test_reapply_marker_missing_window_floor_computes_floor_from_run_before_d(spark, io):
    target_table = "lab.raw_sharadar_stocks"
    R20 = D("2026-10-20")
    d20 = Delivery(run_date=R20, slot_id="manual", mode="backfill", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p20")
    df20 = spark.createDataFrame([("AAA", D("2026-10-19"), 10.0, 100.0, None)], SCHEMA)
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=5, deliveries={R20: [(d20, df20)]}, from_date=R20)

    R25 = D("2026-10-25")
    d25 = Delivery(run_date=R25, slot_id="manual", mode="incremental", scope_keys=(), finished_at=None, pulled_at=None, window_floor=D("2026-10-20"), path="p25")
    df25 = spark.createDataFrame([("AAA", D("2026-10-24"), 11.0, 110.0, None)], SCHEMA)
    load_contract_scd2(spark, CONTRACT, None, io, namespace="lab", window_days=5, deliveries={R25: [(d25, df25)]}, from_date=R25)

    d25_reapply = Delivery(run_date=R25, slot_id="manual", mode="incremental", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p25_reapply")
    df25_reapply = spark.createDataFrame([
        ("AAA", D("2026-10-18"), 20.0, 200.0, None),
        ("AAA", D("2026-10-10"), 30.0, 300.0, None),
    ], SCHEMA)

    logs = load_contract_scd2(
        spark,
        CONTRACT,
        None,
        io,
        namespace="lab",
        window_days=5,
        deliveries={R25: [(d25_reapply, df25_reapply)]},
        from_date=R25,
    )

    assert len(logs) == 1
    assert logs[0]["rows_delivered"] == 2
    assert logs[0]["rows_refused"] == 1
    active_dates = [r.date for r in io.tables[target_table].filter("valid_to_run is null").collect()]
    assert D("2026-10-18") in active_dates
    assert D("2026-10-10") not in active_dates


TICKERS_CONTRACT = {
    "dataset": "raw_sharadar_tickers",
    "target_table": "lakehouse.raw.raw_sharadar_tickers",
    "source": "sharadar",
    "source_endpoint": "tickers",
    "columns": [
        {"name": "source_table", "type": "string"},
        {"name": "permaticker", "type": "long"},
        {"name": "ticker", "type": "string"},
        {"name": "firstpricedate", "type": "date"},
        {"name": "lastpricedate", "type": "date"},
        {"name": "firstquarter", "type": "date"},
    ],
    "scd2": {
        "key": ["source_table", "permaticker"],
        "hash_columns": ["ticker"],
        "reference": True,
    },
}

INSIDERS_CONTRACT = {
    "dataset": "raw_sharadar_insiders",
    "target_table": "lakehouse.raw.raw_sharadar_insiders",
    "source": "sharadar",
    "source_endpoint": "insiders",
    "columns": [
        {"name": "ticker", "type": "string"},
        {"name": "filingdate", "type": "date"},
        {"name": "transactiondate", "type": "date"},
        {"name": "shares", "type": "double"},
    ],
    "scd2": {
        "key": ["permaticker", "filingdate", "transactiondate"],
        "origin_column": "filingdate",
        "volatile_columns": ["shares"],
        "resolve": {"source_table": "SF1", "date_column": "filingdate", "window": "filing"},
    },
}


def test_dependent_reads_pinned_tickers_during_rollback(spark, io):
    from pipelines.raw.scd2.intents import open_intent
    from pipelines.raw.scd2.resolve_cutoff import unit_cutoff

    R_prev = D("2026-10-19")
    R = D("2026-10-20")

    d_t = make_delivery(R_prev, "backfill", slot_id="sharadar_1745")
    df_t = spark.createDataFrame(
        [("SF1", 100, "AAA", D("2016-01-04"), None, None)],
        "source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, firstquarter date",
    )
    load_contract_scd2(
        spark,
        TICKERS_CONTRACT,
        None,
        io,
        namespace="lab",
        deliveries={R_prev: [(d_t, df_t)]},
        from_date=R_prev,
    )

    snap1 = io.current_snapshot("lab.raw_sharadar_tickers")
    open_intent(
        io,
        "lab",
        "lab.raw_sharadar_tickers",
        from_date=R_prev,
        snap_target=snap1,
        snap_unresolved=None,
        reason="apply lab.raw_sharadar_tickers",
    )
    io.rollback("lab.raw_sharadar_tickers", None)
    assert io.read("lab.raw_sharadar_tickers").count() == 0

    d_ins = make_delivery(R, "incremental", slot_id="sharadar_0215")
    df_ins = spark.createDataFrame(
        [("AAA", D("2026-10-18"), D("2026-10-18"), 50.0)],
        "ticker string, filingdate date, transactiondate date, shares double",
    )
    logs = load_contract_scd2(
        spark,
        INSIDERS_CONTRACT,
        None,
        io,
        namespace="lab",
        deliveries={R: [(d_ins, df_ins)]},
        from_date=R,
        resolve_as_of=unit_cutoff,
    )
    assert logs[0]["rows_delivered"] == 1
    assert logs[0]["rows_unresolved"] == 0
    ins_target = io.tables["lab.raw_sharadar_insiders"]
    assert ins_target.filter("valid_to_run is null").collect()[0].permaticker == 100

    unapplied_M = D("2026-10-25")
    with pytest.raises(ValueError, match=f"tickers chưa áp ngày {unapplied_M}"):
        load_contract_scd2(
            spark,
            INSIDERS_CONTRACT,
            None,
            io,
            namespace="lab",
            deliveries={R: [(d_ins, df_ins)]},
            from_date=R,
            resolve_as_of=lambda unit: unapplied_M,
        )


def test_tickers_reapply_same_latest_day_opens_intents(spark, io):
    from pipelines.raw.scd2.intents import PROPAGATED_REASON, pending_intent
    from pipelines.raw.scd2.resolve_cutoff import unit_cutoff

    D_run = D("2026-10-20")

    d_t1 = make_delivery(D_run, "backfill", slot_id="sharadar_1745")
    df_t1 = spark.createDataFrame(
        [("SEP", 1, "AAA", D("2016-01-04"), None, None)],
        "source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, firstquarter date",
    )
    load_contract_scd2(
        spark,
        TICKERS_CONTRACT,
        None,
        io,
        namespace="lab",
        deliveries={D_run: [(d_t1, df_t1)]},
        from_date=D_run,
    )

    d_s1 = make_delivery(D_run, "backfill", slot_id="sharadar_1745")
    df_s1 = spark.createDataFrame([("AAA", D("2026-10-19"), 10.0, 100.0, None)], SCHEMA)
    load_contract_scd2(
        spark,
        CONTRACT,
        None,
        io,
        namespace="lab",
        deliveries={D_run: [(d_s1, df_s1)]},
        from_date=D_run,
        resolve_as_of=unit_cutoff,
    )
    assert pending_intent(io, "lab", "lab.raw_sharadar_stocks") is None

    d_t2 = make_delivery(D_run, "incremental", slot_id="sharadar_1745")
    df_t2 = spark.createDataFrame(
        [("SEP", 1, "AAA", D("2016-01-04"), None, None)],
        "source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, firstquarter date",
    )
    load_contract_scd2(
        spark,
        TICKERS_CONTRACT,
        None,
        io,
        namespace="lab",
        deliveries={D_run: [(d_t2, df_t2)]},
        from_date=D_run,
        dependents=["raw_sharadar_stocks"],
    )

    intent = pending_intent(io, "lab", "lab.raw_sharadar_stocks")
    assert intent is not None
    assert intent.from_date == D_run
    assert intent.reason == PROPAGATED_REASON
    assert intent.snap_target is None
    assert intent.snap_unresolved is None


def test_tickers_new_day_no_intents(spark, io):
    from pipelines.raw.scd2.intents import pending_intent
    from pipelines.raw.scd2.resolve_cutoff import unit_cutoff

    D_run = D("2026-10-20")
    D_next = D("2026-10-21")

    d_t1 = make_delivery(D_run, "backfill", slot_id="sharadar_1745")
    df_t1 = spark.createDataFrame(
        [("SEP", 1, "AAA", D("2016-01-04"), None, None)],
        "source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, firstquarter date",
    )
    load_contract_scd2(
        spark,
        TICKERS_CONTRACT,
        None,
        io,
        namespace="lab",
        deliveries={D_run: [(d_t1, df_t1)]},
        from_date=D_run,
    )

    d_s1 = make_delivery(D_run, "backfill", slot_id="sharadar_1745")
    df_s1 = spark.createDataFrame([("AAA", D("2026-10-19"), 10.0, 100.0, None)], SCHEMA)
    load_contract_scd2(
        spark,
        CONTRACT,
        None,
        io,
        namespace="lab",
        deliveries={D_run: [(d_s1, df_s1)]},
        from_date=D_run,
        resolve_as_of=unit_cutoff,
    )
    assert pending_intent(io, "lab", "lab.raw_sharadar_stocks") is None

    d_t_next = make_delivery(D_next, "incremental", slot_id="sharadar_1745")
    df_t_next = spark.createDataFrame(
        [("SEP", 1, "AAA", D("2016-01-04"), None, None)],
        "source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, firstquarter date",
    )
    load_contract_scd2(
        spark,
        TICKERS_CONTRACT,
        None,
        io,
        namespace="lab",
        deliveries={D_next: [(d_t_next, df_t_next)]},
        from_date=D_next,
        dependents=["raw_sharadar_stocks"],
    )

    assert pending_intent(io, "lab", "lab.raw_sharadar_stocks") is None


def test_namespace_prefix(spark, io):
    target_ns = "rp_raw"
    schema_tickers = (
        "source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, firstquarter date, "
        "valid_from_run date, valid_to_run date, load_mode string"
    )
    raw_tickers = spark.createDataFrame(
        [("SEP", 999, "AAA", D("2016-01-04"), None, None, D("2026-10-20"), None, "backfill")],
        schema_tickers,
    )
    tickers_hash_cols = ("ticker", "firstpricedate", "lastpricedate", "firstquarter")
    io.tables[f"{target_ns}.raw_sharadar_tickers"] = with_attr_hash(raw_tickers, tickers_hash_cols)

    D_run = D("2026-10-20")
    d = make_delivery(D_run, "backfill")
    df = spark.createDataFrame([("AAA", D("2026-10-19"), 10.0, 100.0, None)], SCHEMA)

    load_contract_scd2(
        spark,
        CONTRACT,
        None,
        io,
        namespace=target_ns,
        deliveries={D_run: [(d, df)]},
        from_date=D_run,
    )

    stocks_df = io.tables[f"{target_ns}.raw_sharadar_stocks"]
    assert stocks_df.filter("valid_to_run is null").collect()[0].permaticker == 999
    assert f"{target_ns}.raw_load_log" in io.tables


def test_redelivery_same_content_metadata_differs_no_change(spark, io):
    d1_date = D("2026-10-20")
    d2_date = D("2026-10-21")

    schema_with_meta = (
        "ticker string, date date, raw_close double, volume double, lastupdated date, "
        "requested_at timestamp, landing_key string, _delivery_mode string"
    )

    rows_d1 = [
        ("AAA", D("2026-10-19"), 10.0, 100.0, None, datetime(2026, 10, 20, 1, 0, 0, tzinfo=timezone.utc), "key_d1", "backfill"),
    ]
    df1 = spark.createDataFrame(rows_d1, schema_with_meta)
    d1 = make_delivery(d1_date, "backfill")

    logs1 = load_contract_scd2(
        spark,
        CONTRACT,
        None,
        io,
        namespace="lab",
        window_days=10,
        deliveries={d1_date: [(d1, df1)]},
        from_date=d1_date,
    )
    assert logs1[0]["rows_new"] == 1
    assert logs1[0]["rows_changed"] == 0

    rows_d2 = [
        ("AAA", D("2026-10-19"), 10.0, 100.0, None, datetime(2026, 10, 21, 2, 0, 0, tzinfo=timezone.utc), "key_d2_different", "incremental"),
    ]
    df2 = spark.createDataFrame(rows_d2, schema_with_meta)
    d2 = make_delivery(d2_date, "incremental")

    logs2 = load_contract_scd2(
        spark,
        CONTRACT,
        None,
        io,
        namespace="lab",
        window_days=10,
        deliveries={d2_date: [(d2, df2)]},
        from_date=d2_date,
    )
    assert logs2[0]["rows_changed"] == 0
    assert logs2[0]["rows_unchanged"] == 1

    table = io.tables["lab.raw_sharadar_stocks"]
    all_rows = table.collect()
    assert len(all_rows) == 1
    assert all_rows[0].valid_from_run == d1_date
    assert all_rows[0].valid_to_run is None


def test_target_schema_has_no_internal_columns(spark, io):
    d_date = D("2026-10-20")
    schema_with_meta = (
        "ticker string, date date, raw_close double, volume double, lastupdated date, "
        "requested_at timestamp, landing_key string, _delivery_mode string"
    )

    rows = [
        ("AAA", D("2026-10-19"), 10.0, 100.0, None, datetime(2026, 10, 20, 1, 0, 0, tzinfo=timezone.utc), "key_1", "backfill"),
        ("ZZZ", D("2026-10-19"), 1.0, 1.0, None, datetime(2026, 10, 20, 1, 0, 0, tzinfo=timezone.utc), "key_2", "backfill"),
    ]
    df = spark.createDataFrame(rows, schema_with_meta)
    d = make_delivery(d_date, "backfill")

    load_contract_scd2(
        spark,
        CONTRACT,
        None,
        io,
        namespace="lab",
        window_days=10,
        deliveries={d_date: [(d, df)]},
        from_date=d_date,
    )

    target_table = io.tables["lab.raw_sharadar_stocks"]
    assert "_delivery_mode" not in target_table.columns
    internal_cols = [c for c in target_table.columns if c.startswith("_")]
    assert internal_cols == []

    unresolved_table = io.tables.get("lab.raw_sharadar_stocks__unresolved")
    assert unresolved_table is not None
    assert "_delivery_mode" not in unresolved_table.columns
    unresolved_internal_cols = [c for c in unresolved_table.columns if c.startswith("_")]
    assert unresolved_internal_cols == []


