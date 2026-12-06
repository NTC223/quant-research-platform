from datetime import date, datetime
from pathlib import Path
import pytest

pytest.importorskip("pyspark")
from pyspark.sql import SparkSession
from pyspark.sql.types import StructType

from pipelines.raw.contract import load_contract
from pipelines.raw.load_to_raw import load_csv_contract_scd2
from pipelines.raw.scd2.job import MemoryIO, create_empty_scd2_tables, load_contract_scd2
from pipelines.raw.scd2.units import Delivery

CONTRACT_STOCKS = {
    "dataset": "raw_sharadar_stocks",
    "target_table": "lakehouse.raw.raw_sharadar_stocks",
    "source": "sharadar",
    "source_endpoint": "stocks",
    "payload": {"format": "csv"},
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
SCHEMA_STOCKS = "ticker string, date date, raw_close double, volume double, lastupdated date"

CONTRACT_TICKERS = {
    "dataset": "raw_sharadar_tickers",
    "target_table": "lakehouse.raw.raw_sharadar_tickers",
    "source": "sharadar",
    "source_endpoint": "tickers",
    "payload": {"format": "csv"},
    "columns": [
        {"name": "source_table", "type": "string"},
        {"name": "permaticker", "type": "long"},
        {"name": "ticker", "type": "string"},
        {"name": "firstpricedate", "type": "date"},
        {"name": "lastpricedate", "type": "date"},
        {"name": "firstquarter", "type": "date"},
        {"name": "lastupdated", "type": "date"},
    ],
    "scd2": {
        "key": ["source_table", "permaticker"],
        "reference": True,
        "hash_columns": ["ticker", "firstpricedate", "lastpricedate", "firstquarter", "lastupdated"],
    },
}
SCHEMA_TICKERS = "source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, firstquarter date, lastupdated date"

D = date.fromisoformat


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


@pytest.fixture(scope="module")
def spark():
    s = SparkSession.builder.master("local[1]").config("spark.sql.ansi.enabled", "false").getOrCreate()
    yield s
    s.stop()


@pytest.fixture()
def tickers_io(spark):
    memory = MemoryIO(spark)
    memory.tables["lab.raw_sharadar_tickers"] = spark.createDataFrame(
        [("SEP", 1, "AAA", D("2016-01-04"), None, None, D("2026-10-20"), None, "backfill")],
        "source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, firstquarter date, "
        "valid_from_run date, valid_to_run date, load_mode string",
    )
    return memory


def test_scd2_create_missing_as_empty_creates_empty_table_with_exact_schema(spark, tickers_io, tmp_path):
    io_real = MemoryIO(spark)
    io_real.tables["lab.raw_sharadar_tickers"] = tickers_io.tables["lab.raw_sharadar_tickers"]
    d = make_delivery("2026-10-20", "backfill")
    df_data = spark.createDataFrame([("AAA", D("2026-10-19"), 10.0, 100.0, None)], SCHEMA_STOCKS)
    load_contract_scd2(
        spark,
        CONTRACT_STOCKS,
        None,
        io_real,
        namespace="lab",
        window_days=10,
        deliveries={D("2026-10-20"): [(d, df_data)]},
        from_date=D("2026-10-20"),
    )
    real_target_schema = io_real.tables["lab.raw_sharadar_stocks"].schema
    real_unresolved_schema = io_real.tables["lab.raw_sharadar_stocks__unresolved"].schema

    io_empty = MemoryIO(spark)
    empty_landing = tmp_path / "empty_landing"
    empty_landing.mkdir(parents=True, exist_ok=True)

    total_rows, logs = load_csv_contract_scd2(
        spark=spark,
        contract=CONTRACT_STOCKS,
        table_config=None,
        run_date="2026-10-20",
        target_namespace="lab",
        io=io_empty,
        create_missing_as_empty=True,
        skip_missing_landing=True,
        landing_root=str(empty_landing),
    )

    assert total_rows == 0
    assert logs == []

    assert "lab.raw_sharadar_stocks" in io_empty.tables
    assert io_empty.tables["lab.raw_sharadar_stocks"].count() == 0
    assert io_empty.tables["lab.raw_sharadar_stocks"].schema == real_target_schema

    assert "lab.raw_sharadar_stocks__unresolved" in io_empty.tables
    assert io_empty.tables["lab.raw_sharadar_stocks__unresolved"].count() == 0
    assert io_empty.tables["lab.raw_sharadar_stocks__unresolved"].schema == real_unresolved_schema


def test_scd2_create_missing_as_empty_reference_table_without_resolve(spark, tmp_path):
    io_real = MemoryIO(spark)
    d = make_delivery("2026-10-20", "backfill")
    df_data = spark.createDataFrame([("SEP", 1, "AAA", D("2016-01-04"), None, None, None)], SCHEMA_TICKERS)
    load_contract_scd2(
        spark,
        CONTRACT_TICKERS,
        None,
        io_real,
        namespace="lab",
        deliveries={D("2026-10-20"): [(d, df_data)]},
        from_date=D("2026-10-20"),
    )
    real_target_schema = io_real.tables["lab.raw_sharadar_tickers"].schema

    io_empty = MemoryIO(spark)
    empty_landing = tmp_path / "empty_landing_ref"
    empty_landing.mkdir(parents=True, exist_ok=True)

    total_rows, logs = load_csv_contract_scd2(
        spark=spark,
        contract=CONTRACT_TICKERS,
        table_config=None,
        run_date="2026-10-20",
        target_namespace="lab",
        io=io_empty,
        create_missing_as_empty=True,
        skip_missing_landing=True,
        landing_root=str(empty_landing),
    )

    assert total_rows == 0
    assert logs == []
    assert "lab.raw_sharadar_tickers" in io_empty.tables
    assert io_empty.tables["lab.raw_sharadar_tickers"].count() == 0
    assert io_empty.tables["lab.raw_sharadar_tickers"].schema == real_target_schema
    assert "lab.raw_sharadar_tickers__unresolved" not in io_empty.tables


def test_scd2_create_missing_as_empty_does_not_modify_existing_table(spark, tickers_io, tmp_path):
    io_existing = MemoryIO(spark)
    io_existing.tables["lab.raw_sharadar_tickers"] = tickers_io.tables["lab.raw_sharadar_tickers"]
    d = make_delivery("2026-10-20", "backfill")
    df_data = spark.createDataFrame([("AAA", D("2026-10-19"), 10.0, 100.0, None)], SCHEMA_STOCKS)
    load_contract_scd2(
        spark,
        CONTRACT_STOCKS,
        None,
        io_existing,
        namespace="lab",
        window_days=10,
        deliveries={D("2026-10-20"): [(d, df_data)]},
        from_date=D("2026-10-20"),
    )
    before_rows = sorted(io_existing.tables["lab.raw_sharadar_stocks"].collect())
    assert len(before_rows) == 1

    empty_landing = tmp_path / "empty_landing"
    empty_landing.mkdir(parents=True, exist_ok=True)

    total_rows, logs = load_csv_contract_scd2(
        spark=spark,
        contract=CONTRACT_STOCKS,
        table_config=None,
        run_date="2026-10-21",
        target_namespace="lab",
        io=io_existing,
        create_missing_as_empty=True,
        skip_missing_landing=True,
        landing_root=str(empty_landing),
    )

    assert total_rows is None
    assert logs == []
    assert sorted(io_existing.tables["lab.raw_sharadar_stocks"].collect()) == before_rows


def test_scd2_create_missing_as_empty_false_with_skip_does_not_create(spark, tmp_path):
    io_empty = MemoryIO(spark)
    empty_landing = tmp_path / "empty_landing"
    empty_landing.mkdir(parents=True, exist_ok=True)

    total_rows, logs = load_csv_contract_scd2(
        spark=spark,
        contract=CONTRACT_STOCKS,
        table_config=None,
        run_date="2026-10-20",
        target_namespace="lab",
        io=io_empty,
        create_missing_as_empty=False,
        skip_missing_landing=True,
        landing_root=str(empty_landing),
    )

    assert total_rows is None
    assert logs == []
    assert "lab.raw_sharadar_stocks" not in io_empty.tables
    assert "lab.raw_sharadar_stocks__unresolved" not in io_empty.tables


def test_scd2_empty_table_then_real_load_succeeds_and_preserves_schema(spark, tickers_io, tmp_path):
    io = MemoryIO(spark)
    io.tables["lab.raw_sharadar_tickers"] = tickers_io.tables["lab.raw_sharadar_tickers"]

    empty_landing = tmp_path / "empty_landing_4a"
    empty_landing.mkdir(parents=True, exist_ok=True)

    total_rows, logs = load_csv_contract_scd2(
        spark=spark,
        contract=CONTRACT_STOCKS,
        table_config=None,
        run_date="2026-10-20",
        target_namespace="lab",
        io=io,
        create_missing_as_empty=True,
        skip_missing_landing=True,
        landing_root=str(empty_landing),
    )
    assert total_rows == 0
    assert logs == []
    assert "lab.raw_sharadar_stocks" in io.tables
    assert io.tables["lab.raw_sharadar_stocks"].count() == 0
    initial_target_schema = io.tables["lab.raw_sharadar_stocks"].schema
    initial_unresolved_schema = io.tables["lab.raw_sharadar_stocks__unresolved"].schema

    real_df = spark.createDataFrame(
        [("AAA", D("2026-10-19"), 10.0, 100.0, None)],
        SCHEMA_STOCKS,
    )
    d = make_delivery("2026-10-20", "backfill")
    real_logs = load_contract_scd2(
        spark=spark,
        contract=CONTRACT_STOCKS,
        table_config=None,
        io=io,
        namespace="lab",
        window_days=10,
        deliveries={D("2026-10-20"): [(d, real_df)]},
        from_date=D("2026-10-20"),
    )

    assert len(real_logs) == 1
    assert io.tables["lab.raw_sharadar_stocks"].count() > 0
    assert io.tables["lab.raw_sharadar_stocks"].schema == initial_target_schema
    assert io.tables["lab.raw_sharadar_stocks__unresolved"].schema == initial_unresolved_schema


def test_scd2_create_missing_as_empty_non_reference_non_resolve(spark):
    contract = load_contract("contracts/raw/alpaca/raw_alpaca_daily_bars.schema.yaml")

    io_empty = MemoryIO(spark)
    create_empty_scd2_tables(
        spark=spark,
        contract=contract,
        table_config=None,
        io=io_empty,
        namespace="lab",
        run_date="2026-10-20",
    )
    assert "lab.raw_alpaca_daily_bars" in io_empty.tables
    assert io_empty.tables["lab.raw_alpaca_daily_bars"].count() == 0
    assert "lab.raw_alpaca_daily_bars__unresolved" not in io_empty.tables
    empty_target_schema = io_empty.tables["lab.raw_alpaca_daily_bars"].schema

    io_real = MemoryIO(spark)
    ts = datetime(2026, 10, 20, 12, 0, 0)
    technical = {"origin_date", "attr_hash", "load_mode", "valid_from_run", "valid_to_run"}
    input_schema = StructType([f for f in empty_target_schema if f.name not in technical])
    clean_df = spark.createDataFrame(
        [("AAPL", D("2026-10-19"), 150.0, 155.0, 149.0, 154.0, 1000.0, 152.0, 500, "alpaca", "daily_bars", ts, "k1")],
        input_schema,
    )

    d = make_delivery("2026-10-20", "incremental")
    load_contract_scd2(
        spark=spark,
        contract=contract,
        table_config=None,
        io=io_real,
        namespace="lab",
        deliveries={D("2026-10-20"): [(d, clean_df)]},
        from_date=D("2026-10-20"),
    )
    real_target_schema = io_real.tables["lab.raw_alpaca_daily_bars"].schema

    assert empty_target_schema == real_target_schema


def test_scd2_create_missing_as_empty_skipped_when_already_logged(spark, monkeypatch):
    io = MemoryIO(spark)
    io.tables["lab.raw_load_log"] = spark.createDataFrame(
        [("lab.raw_sharadar_stocks", D("2026-10-20"), "backfill", '{"manual|backfill": "2026-10-20T00:00:00+00:00"}')],
        "target_table string, run_date date, mode string, deliveries string",
    )
    assert io.read("lab.raw_sharadar_stocks") is None

    monkeypatch.setattr(
        "pipelines.raw.load_to_raw.list_landing_objects",
        lambda *args, **kwargs: {
            "s3a://lakehouse/landing/sharadar/stocks/dt=2026-10-20/backfill/_SUCCESS.json": 100,
        },
    )
    monkeypatch.setattr(
        "pipelines.raw.load_to_raw.read_json_objects",
        lambda _spark, paths: {
            p: {
                "run_date": "2026-10-20",
                "mode": "backfill",
                "slot_id": "manual",
                "finished_at": "2026-10-20T00:00:00+00:00",
            }
            for p in paths
        },
    )

    total_rows, logs = load_csv_contract_scd2(
        spark=spark,
        contract=CONTRACT_STOCKS,
        table_config=None,
        run_date="2026-10-20",
        target_namespace="lab",
        io=io,
        create_missing_as_empty=True,
    )

    assert total_rows is None
    assert logs == []
    assert io.read("lab.raw_sharadar_stocks") is None


def test_resolve_window_days_endpoint_without_window_returns_none():
    from pipelines.raw.load_to_raw import resolve_window_days

    cfg = {
        "sources": {
            "sharadar": {
                "endpoints": {
                    "tickers": {
                        "modes": {
                            "incremental": {
                                "scope": "bulk_file",
                                "params": {"years": 10},
                            }
                        }
                    }
                }
            }
        }
    }
    window = resolve_window_days(cfg, "sharadar", "tickers")
    assert window is None


def test_resolve_window_days_endpoint_with_window_returns_days():
    from pipelines.raw.load_to_raw import resolve_window_days

    cfg = {
        "sources": {
            "sharadar": {
                "endpoints": {
                    "stocks": {
                        "modes": {
                            "incremental": {
                                "scope": "filtered_pages",
                                "window": {"param": "date.gte", "origin_column": "date", "settle_window_days": 10},
                            }
                        }
                    }
                }
            }
        }
    }
    window = resolve_window_days(cfg, "sharadar", "stocks")
    assert window == 10


def test_resolve_window_days_broken_config_raises_error():
    from pipelines.raw.load_to_raw import resolve_window_days

    cfg_missing_ep = {"sources": {"sharadar": {"endpoints": {}}}}
    with pytest.raises(KeyError):
        resolve_window_days(cfg_missing_ep, "sharadar", "stocks")

    cfg_bad_modes = {"sources": {"sharadar": {"endpoints": {"stocks": {"modes": "invalid"}}}}}
    with pytest.raises((TypeError, KeyError, ValueError)):
        resolve_window_days(cfg_bad_modes, "sharadar", "stocks")

    cfg_bad_window = {
        "sources": {
            "sharadar": {
                "endpoints": {
                    "stocks": {
                        "modes": {
                            "incremental": {
                                "window": {"param": "date.gte", "origin_column": "date", "settle_window_days": "not_an_int"},
                            }
                        }
                    }
                }
            }
        }
    }
    with pytest.raises(ValueError):
        resolve_window_days(cfg_bad_window, "sharadar", "stocks")


