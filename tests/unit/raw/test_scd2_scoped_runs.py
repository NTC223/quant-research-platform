from datetime import date, datetime, timezone
import pytest

pytest.importorskip("pyspark")
from pyspark.sql import SparkSession

from pipelines.landing.fetchers.cursor import previous_run_date
from pipelines.raw.scd2.frames import apply_run, undo_run
from pipelines.raw.scd2.job import MemoryIO, load_contract_scd2
from pipelines.raw.scd2.rules import AppliedRun, previous_run
from pipelines.raw.scd2.units import Delivery

D = date.fromisoformat

FRED_CONTRACT = {
    "dataset": "raw_fred_series_observations",
    "target_table": "lakehouse.raw.raw_fred_series_observations",
    "source": "fred",
    "source_endpoint": "series_observations",
    "columns": [
        {"name": "series_id", "type": "string"},
        {"name": "date", "type": "date"},
        {"name": "realtime_start", "type": "date"},
        {"name": "value", "type": "string"},
    ],
    "scd2": {
        "key": ["series_id", "date", "realtime_start"],
        "origin_column": "realtime_start",
        "volatile_columns": [],
    },
}
FRED_SCHEMA = "series_id string, date date, realtime_start date, value string"

REF_CONTRACT = {
    "dataset": "raw_fred_series_catalog",
    "target_table": "lakehouse.raw.raw_fred_series_catalog",
    "source": "fred",
    "source_endpoint": "series",
    "columns": [
        {"name": "series_id", "type": "string"},
        {"name": "title", "type": "string"},
    ],
    "scd2": {
        "key": ["series_id"],
        "reference": True,
        "volatile_columns": [],
    },
}
REF_SCHEMA = "series_id string, title string"


@pytest.fixture(scope="module")
def spark():
    s = SparkSession.builder.master("local[1]").config("spark.sql.ansi.enabled", "false").getOrCreate()
    yield s
    s.stop()


@pytest.fixture()
def io(spark):
    return MemoryIO(spark)


def test_two_slots_same_run_date_both_applied(spark, io):
    run_date = "2026-10-21"
    df_a = spark.createDataFrame([("SOFR", D("2026-10-19"), D("2026-10-19"), "5.0")], FRED_SCHEMA)
    df_b = spark.createDataFrame([("SP500", D("2026-10-19"), D("2026-10-19"), "5800.0")], FRED_SCHEMA)

    d_a = Delivery(
        run_date=D(run_date),
        slot_id="fred_0815",
        mode="incremental",
        scope_keys=("SOFR",),
        finished_at=datetime(2026, 10, 21, 8, 15, tzinfo=timezone.utc),
        pulled_at=datetime(2026, 10, 21, 8, 15, tzinfo=timezone.utc),
        window_floor=None,
        path="landing/fred_0815/_SUCCESS.json",
    )
    logs_a = load_contract_scd2(
        spark=spark,
        contract=FRED_CONTRACT,
        table_config=None,
        io=io,
        namespace="lab",
        deliveries={D(run_date): [(d_a, df_a)]},
        from_date=D(run_date),
    )
    assert len(logs_a) == 1
    assert logs_a[0]["rows_new"] == 1

    d_b = Delivery(
        run_date=D(run_date),
        slot_id="fred_2018",
        mode="incremental",
        scope_keys=("SP500",),
        finished_at=datetime(2026, 10, 21, 20, 18, tzinfo=timezone.utc),
        pulled_at=datetime(2026, 10, 21, 20, 18, tzinfo=timezone.utc),
        window_floor=None,
        path="landing/fred_2018/_SUCCESS.json",
    )
    logs_b = load_contract_scd2(
        spark=spark,
        contract=FRED_CONTRACT,
        table_config=None,
        io=io,
        namespace="lab",
        deliveries={D(run_date): [(d_a, df_a), (d_b, df_b)]},
        from_date=D(run_date),
    )
    assert len(logs_b) == 1
    assert logs_b[0]["rows_new"] == 2

    table = io.tables["lab.raw_fred_series_observations"]
    current_rows = table.filter("valid_to_run is null").collect()
    assert len(current_rows) == 2
    series_present = {r["series_id"] for r in current_rows}
    assert series_present == {"SOFR", "SP500"}


def test_force_one_slot_keeps_other(spark, io):
    run_date = "2026-10-21"
    df_a = spark.createDataFrame([("SOFR", D("2026-10-19"), D("2026-10-19"), "5.0")], FRED_SCHEMA)
    df_b = spark.createDataFrame([("SP500", D("2026-10-19"), D("2026-10-19"), "5800.0")], FRED_SCHEMA)

    d_a = Delivery(
        run_date=D(run_date),
        slot_id="fred_0815",
        mode="incremental",
        scope_keys=("SOFR",),
        finished_at=datetime(2026, 10, 21, 8, 15, tzinfo=timezone.utc),
        pulled_at=datetime(2026, 10, 21, 8, 15, tzinfo=timezone.utc),
        window_floor=None,
        path="landing/fred_0815/_SUCCESS.json",
    )
    d_b = Delivery(
        run_date=D(run_date),
        slot_id="fred_2018",
        mode="incremental",
        scope_keys=("SP500",),
        finished_at=datetime(2026, 10, 21, 20, 18, tzinfo=timezone.utc),
        pulled_at=datetime(2026, 10, 21, 20, 18, tzinfo=timezone.utc),
        window_floor=None,
        path="landing/fred_2018/_SUCCESS.json",
    )

    load_contract_scd2(
        spark=spark,
        contract=FRED_CONTRACT,
        table_config=None,
        io=io,
        namespace="lab",
        deliveries={D(run_date): [(d_a, df_a), (d_b, df_b)]},
        from_date=D(run_date),
    )

    df_a_v2 = spark.createDataFrame([("SOFR", D("2026-10-19"), D("2026-10-19"), "5.1")], FRED_SCHEMA)
    d_a_v2 = Delivery(
        run_date=D(run_date),
        slot_id="fred_0815",
        mode="incremental",
        scope_keys=("SOFR",),
        finished_at=datetime(2026, 10, 21, 21, 0, tzinfo=timezone.utc),
        pulled_at=datetime(2026, 10, 21, 21, 0, tzinfo=timezone.utc),
        window_floor=None,
        path="landing/fred_0815_v2/_SUCCESS.json",
    )
    load_contract_scd2(
        spark=spark,
        contract=FRED_CONTRACT,
        table_config=None,
        io=io,
        namespace="lab",
        deliveries={D(run_date): [(d_a_v2, df_a_v2), (d_b, df_b)]},
        from_date=D(run_date),
    )

    table = io.tables["lab.raw_fred_series_observations"]
    current_rows = table.filter("valid_to_run is null").collect()
    assert len(current_rows) == 2
    row_map = {r["series_id"]: r["value"] for r in current_rows}
    assert row_map["SOFR"] == "5.1"
    assert row_map["SP500"] == "5800.0"


def test_absent_key_closing_scoped(spark, io):
    run_date = "2026-10-21"
    df_x = spark.createDataFrame([("SOFR", "Secured Overnight Financing Rate")], REF_SCHEMA)
    d_x = Delivery(
        run_date=D(run_date),
        slot_id="fred_0815",
        mode="incremental",
        scope_keys=("SOFR",),
        finished_at=datetime(2026, 10, 21, 8, 15, tzinfo=timezone.utc),
        pulled_at=datetime(2026, 10, 21, 8, 15, tzinfo=timezone.utc),
        window_floor=None,
        path="landing/fred_0815/_SUCCESS.json",
    )
    df_y = spark.createDataFrame([("SP500", "S&P 500 Index")], REF_SCHEMA)
    d_y = Delivery(
        run_date=D(run_date),
        slot_id="fred_2018",
        mode="incremental",
        scope_keys=("SP500",),
        finished_at=datetime(2026, 10, 21, 20, 18, tzinfo=timezone.utc),
        pulled_at=datetime(2026, 10, 21, 20, 18, tzinfo=timezone.utc),
        window_floor=None,
        path="landing/fred_2018/_SUCCESS.json",
    )
    load_contract_scd2(
        spark=spark,
        contract=REF_CONTRACT,
        table_config=None,
        io=io,
        namespace="lab",
        deliveries={D(run_date): [(d_x, df_x), (d_y, df_y)]},
        from_date=D(run_date),
    )

    table = io.tables["lab.raw_fred_series_catalog"]
    active = table.filter("valid_to_run is null").collect()
    active_keys = {r["series_id"] for r in active}
    assert active_keys == {"SOFR", "SP500"}


def test_force_undoes_only_overlap(spark, io):
    run_date = "2026-10-21"
    df_a = spark.createDataFrame([("SOFR", D("2026-10-19"), D("2026-10-19"), "5.0")], FRED_SCHEMA)
    df_b = spark.createDataFrame([("SP500", D("2026-10-19"), D("2026-10-19"), "5800.0")], FRED_SCHEMA)
    d_a = Delivery(
        run_date=D(run_date),
        slot_id="fred_0815",
        mode="incremental",
        scope_keys=("SOFR",),
        finished_at=datetime(2026, 10, 21, 8, 15, tzinfo=timezone.utc),
        pulled_at=datetime(2026, 10, 21, 8, 15, tzinfo=timezone.utc),
        window_floor=None,
        path="landing/fred_0815/_SUCCESS.json",
    )
    d_b = Delivery(
        run_date=D(run_date),
        slot_id="fred_2018",
        mode="incremental",
        scope_keys=("SP500",),
        finished_at=datetime(2026, 10, 21, 20, 18, tzinfo=timezone.utc),
        pulled_at=datetime(2026, 10, 21, 20, 18, tzinfo=timezone.utc),
        window_floor=None,
        path="landing/fred_2018/_SUCCESS.json",
    )
    load_contract_scd2(
        spark=spark,
        contract=FRED_CONTRACT,
        table_config=None,
        io=io,
        namespace="lab",
        deliveries={D(run_date): [(d_a, df_a), (d_b, df_b)]},
        from_date=D(run_date),
    )

    df_manual = spark.createDataFrame([
        ("SOFR", D("2026-10-19"), D("2026-10-19"), "5.2"),
        ("DTWEXBGS", D("2026-10-19"), D("2026-10-19"), "100.0"),
    ], FRED_SCHEMA)
    d_manual = Delivery(
        run_date=D(run_date),
        slot_id="manual",
        mode="incremental",
        scope_keys=("SOFR", "DTWEXBGS"),
        finished_at=datetime(2026, 10, 21, 21, 0, tzinfo=timezone.utc),
        pulled_at=datetime(2026, 10, 21, 21, 0, tzinfo=timezone.utc),
        window_floor=None,
        path="landing/manual/_SUCCESS.json",
    )
    load_contract_scd2(
        spark=spark,
        contract=FRED_CONTRACT,
        table_config=None,
        io=io,
        namespace="lab",
        deliveries={D(run_date): [(d_a, df_a), (d_b, df_b), (d_manual, df_manual)]},
        from_date=D(run_date),
    )

    table = io.tables["lab.raw_fred_series_observations"]
    current_rows = table.filter("valid_to_run is null").collect()
    row_map = {r["series_id"]: r["value"] for r in current_rows}
    assert "SOFR" in row_map and row_map["SOFR"] == "5.2"
    assert "DTWEXBGS" in row_map and row_map["DTWEXBGS"] == "100.0"
    assert "SP500" in row_map and row_map["SP500"] == "5800.0"


def test_empty_scope_keeps_old_behavior(spark, io):
    contract = {
        "dataset": "raw_sharadar_stocks",
        "target_table": "lakehouse.raw.raw_sharadar_stocks_empty_scope",
        "source": "sharadar",
        "source_endpoint": "stocks",
        "columns": [
            {"name": "ticker", "type": "string"},
            {"name": "date", "type": "date"},
            {"name": "raw_close", "type": "double"},
            {"name": "volume", "type": "double"},
            {"name": "lastupdated", "type": "date"},
        ],
        "scd2": {
            "key": ["permaticker", "date"],
            "origin_column": "date",
            "volatile_columns": ["ticker", "lastupdated"],
            "resolve": {"source_table": "SEP", "date_column": "date", "window": "price"},
        },
    }
    schema = "ticker string, date date, raw_close double, volume double, lastupdated date"
    io.tables["lab.raw_sharadar_tickers"] = spark.createDataFrame(
        [("SEP", 1, "AAA", D("2016-01-04"), None, None, D("2026-10-20"), None, "backfill")],
        "source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, firstquarter date, "
        "valid_from_run date, valid_to_run date, load_mode string",
    )

    runs = [
        ("2026-10-21", "incremental", [("AAA", D("2026-10-19"), 10.0, 120.0, None), ("AAA", D("2019-03-01"), 1.0, 1.0, None)]),
        ("2026-10-20", "backfill", [("AAA", D("2026-10-19"), 10.0, 100.0, None), ("AAA", D("2026-10-16"), 9.0, 80.0, None)]),
    ]
    df_21 = spark.createDataFrame(runs[0][2], schema)
    df_20 = spark.createDataFrame(runs[1][2], schema)
    d_21 = Delivery(run_date=D("2026-10-21"), slot_id="manual", mode="incremental", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="")
    d_20 = Delivery(run_date=D("2026-10-20"), slot_id="manual", mode="backfill", scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="")
    logs = load_contract_scd2(
        spark=spark,
        contract=contract,
        table_config=None,
        io=io,
        namespace="lab",
        window_days=10,
        deliveries={
            D("2026-10-20"): [(d_20, df_20)],
            D("2026-10-21"): [(d_21, df_21)],
        },
        from_date=D("2026-10-20"),
    )
    assert [(l["run_date"], l["rows_new"], l["rows_changed"], l["rows_refused"]) for l in logs] == [
        ("2026-10-20", 2, 0, 0),
        ("2026-10-21", 0, 1, 1),
    ]
    table = io.tables["lab.raw_sharadar_stocks_empty_scope"]
    assert table.filter("valid_to_run is null").count() == 2


def test_previous_run_date_with_scope():
    markers = {
        "2026-10-18": [{"mode": "incremental", "slot_id": "fred_0815", "scope_keys": ["SOFR"]}],
        "2026-10-19": [{"mode": "incremental", "slot_id": "fred_2018", "scope_keys": ["SP500"]}],
    }
    assert previous_run_date(markers, "2026-10-21", scope_keys=["SOFR"]) == "2026-10-18"
    assert previous_run_date(markers, "2026-10-21", scope_keys=["SP500"]) == "2026-10-19"
    assert previous_run_date(markers, "2026-10-21") == "2026-10-19"


def test_previous_run_rule_with_scope():
    applied = [
        AppliedRun(D("2026-10-18"), "incremental", "fred_0815", ("SOFR",)),
        AppliedRun(D("2026-10-19"), "incremental", "fred_2018", ("SP500",)),
    ]
    assert previous_run(applied, D("2026-10-21"), scope_keys=["SOFR"]) == D("2026-10-18")
    assert previous_run(applied, D("2026-10-21"), scope_keys=["SP500"]) == D("2026-10-19")
    assert previous_run(applied, D("2026-10-21")) == D("2026-10-19")


def test_undo_run_scoped(spark):
    schema = "series_id string, valid_from_run date, valid_to_run date"
    df = spark.createDataFrame([
        ("SOFR", D("2026-10-21"), None),
        ("SP500", D("2026-10-21"), None),
        ("SOFR", D("2026-10-20"), D("2026-10-21")),
        ("SP500", D("2026-10-20"), D("2026-10-21")),
    ], schema)

    undone = undo_run(df, D("2026-10-21"), scope=frozenset(["SOFR"]))
    rows = undone.collect()
    sofr_rows = [r for r in rows if r["series_id"] == "SOFR"]
    sp500_rows = [r for r in rows if r["series_id"] == "SP500"]

    assert len(sofr_rows) == 1
    assert sofr_rows[0]["valid_from_run"] == D("2026-10-20")
    assert sofr_rows[0]["valid_to_run"] is None

    assert len(sp500_rows) == 2
    sp_current = [r for r in sp500_rows if r["valid_from_run"] == D("2026-10-21")][0]
    assert sp_current["valid_to_run"] is None
    sp_hist = [r for r in sp500_rows if r["valid_from_run"] == D("2026-10-20")][0]
    assert sp_hist["valid_to_run"] == D("2026-10-21")
