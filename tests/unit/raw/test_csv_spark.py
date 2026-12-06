import csv
import datetime as dt
import os
from pathlib import Path
import sys

_CONDA_PREFIX = "/home/sc/miniconda3/envs/alpha-dsl"
os.environ["JAVA_HOME"] = _CONDA_PREFIX
os.environ["PATH"] = f"{_CONDA_PREFIX}/bin:{os.environ.get('PATH', '')}"
os.environ["PYSPARK_PYTHON"] = sys.executable
os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable

import pytest

pytest.importorskip("pyspark", reason="nhánh CSV của raw chạy trên Spark")

from pyspark.sql import SparkSession  # noqa: E402

from pipelines.raw.landing_reader import read_landing_csv  # noqa: E402
from pipelines.raw.mapper import build_raw_dataframe_from_csv, cast_loss_counts  # noqa: E402

CONTRACT = {
    "source": "sharadar",
    "source_endpoint": "sep",
    "columns": [
        {"name": "ticker", "type": "string", "source": "ticker"},
        {"name": "date", "type": "date", "source": "date"},
        {"name": "volume", "type": "bigint", "source": "volume"},
        {"name": "split_adj_close", "type": "double", "source": "close"},
        {"name": "name", "type": "string", "source": "name"},
        {"name": "raw_close", "type": "double", "source": "closeunadj"},
        {"name": "source_table", "type": "string", "value": "SEP"},
    ],
    "metadata_columns": [
        {"name": "source", "type": "string"},
        {"name": "source_endpoint", "type": "string"},
        {"name": "run_date", "type": "date"},
        {"name": "mode", "type": "string"},
        {"name": "partition_key", "type": "string"},
        {"name": "requested_at", "type": "timestamp"},
        {"name": "landing_key", "type": "string"},
        {"name": "ingested_at", "type": "timestamp"},
    ],
}

HEADER = ["ticker", "date", "volume", "close", "name"]


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[1]")
        .appName("test_csv_spark")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "1")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "false")
        .getOrCreate()
    )
    yield session
    session.stop()


def write_csv(tmp_path: Path, name: str, rows: list[list[str]], run_date: str = "2026-10-05",
              mode: str = "backfill") -> Path:
    path = tmp_path / "landing" / "sharadar" / "sep" / f"dt={run_date}" / mode / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(rows)
    return path


def uri(path: Path) -> str:
    return f"file://{path}"


def landing_count(path: Path) -> int:
    with path.open(newline="", encoding="utf-8") as handle:
        return sum(1 for _ in csv.reader(handle)) - 1


def test_quoted_comma_newline_and_quote_count_like_landing(spark, tmp_path):
    path = write_csv(tmp_path, "part-0001.csv", [
        ["AAA", "2026-01-02", "100", "1.5", "Acme, Inc."],
        ["BBB", "2026-01-02", "200", "2.5", "Two\nLines Corp"],
        ["CCC", "2026-01-02", "300", "3.5", 'The "Quoted" Co'],
    ])

    df = read_landing_csv(spark, [uri(path)])

    assert df.count() == landing_count(path) == 3
    assert {row["ticker"]: row["name"] for row in df.collect()} == {
        "AAA": "Acme, Inc.", "BBB": "Two\nLines Corp", "CCC": 'The "Quoted" Co',
    }


def test_every_column_is_read_as_string(spark, tmp_path):
    path = write_csv(tmp_path, "part-0001.csv", [["AAA", "2026-01-02", "100", "1.5", "Acme"]])

    df = read_landing_csv(spark, [uri(path)])

    assert df.columns == HEADER
    assert {kind for _, kind in df.dtypes} == {"string"}


def test_only_the_listed_files_are_read(spark, tmp_path):
    wanted = write_csv(tmp_path, "part-0001.csv", [["AAA", "2026-01-02", "100", "1.5", "Acme"]])
    write_csv(tmp_path, "part-0002.csv", [["ZZZ", "2026-01-02", "900", "9.5", "Other"]])

    df = read_landing_csv(spark, [uri(wanted)])

    assert [row["ticker"] for row in df.collect()] == ["AAA"]


def test_row_with_too_many_fields_fails_the_read(spark, tmp_path):
    path = write_csv(tmp_path, "part-0001.csv", [
        ["AAA", "2026-01-02", "100", "1.5", "Acme"],
        ["BBB", "2026-01-02", "200", "2.5", "Beta", "extra"],
    ])

    with pytest.raises(Exception, match="(?i)malformed"):
        read_landing_csv(spark, [uri(path)]).collect()


def test_values_are_cast_to_contract_types(spark, tmp_path):
    path = write_csv(tmp_path, "part-0001.csv", [["AAA", "2026-01-02", "12345678901", "1.5", "Acme"]])
    df = read_landing_csv(spark, [uri(path)])

    raw = build_raw_dataframe_from_csv(df, CONTRACT, {uri(path): "2026-10-05T01:02:03+00:00"})

    assert dict(raw.dtypes)["date"] == "date"
    assert dict(raw.dtypes)["volume"] == "bigint"
    assert dict(raw.dtypes)["split_adj_close"] == "double"
    row = raw.collect()[0]
    assert (row["ticker"], row["date"], row["volume"], row["split_adj_close"], row["name"]) == (
        "AAA", dt.date(2026, 1, 2), 12345678901, 1.5, "Acme",
    )
    assert row["source_table"] == "SEP"


def test_contract_column_absent_from_csv_becomes_null(spark, tmp_path):
    path = write_csv(tmp_path, "part-0001.csv", [["AAA", "2026-01-02", "100", "1.5", "Acme"]])
    df = read_landing_csv(spark, [uri(path)])

    raw = build_raw_dataframe_from_csv(df, CONTRACT, {uri(path): "2026-10-05T01:02:03+00:00"})

    assert dict(raw.dtypes)["raw_close"] == "double"
    assert raw.collect()[0]["raw_close"] is None


def test_metadata_comes_from_the_file_path(spark, tmp_path):
    first = write_csv(tmp_path, "part-0001.csv", [["AAA", "2026-01-02", "100", "1.5", "Acme"]])
    second = write_csv(tmp_path, "part-0002.csv", [["BBB", "2026-01-03", "200", "2.5", "Beta"]],
                       run_date="2026-10-06", mode="incremental")
    df = read_landing_csv(spark, [uri(first), uri(second)])

    raw = build_raw_dataframe_from_csv(df, CONTRACT, {
        uri(first): "2026-10-05T01:02:03+00:00",
        uri(second): "2026-10-06T04:05:06+00:00",
    })

    rows = {row["ticker"]: row for row in raw.collect()}
    assert len(rows) == 2
    a, b = rows["AAA"], rows["BBB"]
    assert (a["source"], a["source_endpoint"]) == ("sharadar", "sep")
    assert (a["run_date"], a["mode"], a["partition_key"]) == (dt.date(2026, 10, 5), "backfill", "backfill/part-0001")
    assert (b["run_date"], b["mode"], b["partition_key"]) == (dt.date(2026, 10, 6), "incremental", "incremental/part-0002")
    assert a["landing_key"] == uri(first)
    assert a["requested_at"] == dt.datetime(2026, 10, 5, 1, 2, 3)
    assert b["requested_at"] == dt.datetime(2026, 10, 6, 4, 5, 6)
    assert a["ingested_at"] is not None


def test_cast_loss_is_empty_for_clean_data_and_blank_cells(spark, tmp_path):
    path = write_csv(tmp_path, "part-0001.csv", [
        ["AAA", "2026-01-02", "100", "1.5", "Acme"],
        ["BBB", "2026-01-02", "", "", "Beta"],
        ["CCC", "2026-01-02", "   ", "2.5", "Gamma"],
    ])
    df = read_landing_csv(spark, [uri(path)])

    assert cast_loss_counts(df, CONTRACT) == {}


def test_cast_loss_counts_cells_that_would_silently_become_null(spark, tmp_path):
    path = write_csv(tmp_path, "part-0001.csv", [
        ["AAA", "2026-01-02", "100", "1.5", "Acme"],
        ["BBB", "not-a-date", "1e3x", "2.5", "Beta"],
        ["CCC", "2026-13-45", "99999999999999999999", "abc", "Gamma"],
    ])
    df = read_landing_csv(spark, [uri(path)])

    assert cast_loss_counts(df, CONTRACT) == {"date": 2, "volume": 2, "split_adj_close": 1}


def test_slot_run_reads_other_slot_same_day(spark, tmp_path):
    import json
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.scd2.job import MemoryIO

    header = ["date", "action", "ticker", "name", "value", "contraticker", "contraname"]
    row_manual = ["2026-10-05", "acquisition", "AAA", "Acme", "10.5", "BBB", "Beta"]
    row_slot = ["2026-10-05", "spinoff", "CCC", "Corp", "20.0", "DDD", "Delta"]

    manual_dir = tmp_path / "sharadar" / "actions" / "dt=2026-10-05" / "slot=manual" / "incremental"
    manual_dir.mkdir(parents=True, exist_ok=True)
    with (manual_dir / "page-0000.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerow(row_manual)
    (manual_dir / "page-0000.meta.json").write_text(json.dumps({
        "requested_at": "2026-10-05T00:00:00+00:00",
        "row_count": 1,
        "header": header,
    }), encoding="utf-8")
    (manual_dir / "_SUCCESS.json").write_text(json.dumps({
        "source": "sharadar", "endpoint": "actions", "run_date": "2026-10-05",
        "slot_id": "manual", "mode": "incremental", "finished_at": "2026-10-05T08:00:00+00:00",
    }), encoding="utf-8")

    slot_dir = tmp_path / "sharadar" / "actions" / "dt=2026-10-05" / "slot=sharadar_1745" / "incremental"
    slot_dir.mkdir(parents=True, exist_ok=True)
    with (slot_dir / "page-0000.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerow(row_slot)
    (slot_dir / "page-0000.meta.json").write_text(json.dumps({
        "requested_at": "2026-10-05T17:45:00+00:00",
        "row_count": 1,
        "header": header,
    }), encoding="utf-8")
    (slot_dir / "_SUCCESS.json").write_text(json.dumps({
        "source": "sharadar", "endpoint": "actions", "run_date": "2026-10-05",
        "slot_id": "sharadar_1745", "mode": "incremental", "finished_at": "2026-10-05T17:45:00+00:00",
    }), encoding="utf-8")

    memory_io = MemoryIO(spark)
    tickers_df = spark.createDataFrame(
        [("SEP", 1001, "AAA", dt.date(2016, 1, 4), None, None, dt.date(2026, 10, 5), None, "incremental"),
         ("SEP", 1002, "CCC", dt.date(2016, 1, 4), None, None, dt.date(2026, 10, 5), None, "incremental")],
        "source_table string, permaticker long, ticker string, firstpricedate date, lastpricedate date, firstquarter date, "
        "valid_from_run date, valid_to_run date, load_mode string",
    )
    memory_io.replace(tickers_df, "raw.raw_sharadar_tickers")
    snap_id = memory_io.current_snapshot("raw.raw_sharadar_tickers")

    from pipelines.raw.scd2.load_log import LOG_SCHEMA
    memory_io.tables["raw.raw_load_log"] = spark.createDataFrame(
        [("raw.raw_sharadar_tickers", "sharadar", "tickers", dt.date(2026, 10, 5), "incremental", 2, 0, 0, 0,
          None, None, None, 2, 0, 0, 0, dt.datetime(2026, 10, 5, 8, 0), None,
          "sharadar_1745", [], None, None, None, snap_id, None, '{"sharadar_1745|incremental": "2026-10-05T08:00:00"}')],
        LOG_SCHEMA,
    )
    _, logs = load_contract_to_raw(
        spark=spark,
        contract_path="contracts/raw/sharadar/raw_sharadar_actions.schema.yaml",
        table_config_path="configs/tables/raw/raw_sharadar_actions.yaml",
        run_date="2026-10-05",
        landing_root=str(tmp_path),
        slot_id="sharadar_1745",
        io=memory_io,
        target_namespace="raw",
        return_logs=True,
    )
    assert len(logs) == 1
    log_rows = memory_io.tables["raw.raw_load_log"].collect()
    actions_logs = [r for r in log_rows if r["target_table"] == "raw.raw_sharadar_actions"]
    assert len(actions_logs) == 1
    deliveries_fp = json.loads(actions_logs[0]["deliveries"])
    assert "manual|incremental" in deliveries_fp
    assert "sharadar_1745|incremental" in deliveries_fp


def test_csv_without_multiline_splits_large_file(spark, tmp_path):
    old_max = spark.conf.get("spark.sql.files.maxPartitionBytes")
    max_bytes = 65536
    try:
        spark.conf.set("spark.sql.files.maxPartitionBytes", str(max_bytes))
        num_rows = 6000
        rows = [
            [f"T{i % 100:03d}", "2026-01-02", str(i * 10), "12.34", f"Long Company Name For Splitting Test {i:05d}"]
            for i in range(num_rows)
        ]
        path = write_csv(tmp_path, "large.csv", rows)
        file_size = path.stat().st_size
        assert file_size >= 3 * max_bytes, f"file size {file_size} must be >= {3 * max_bytes}"

        df = read_landing_csv(spark, [uri(path)], multiline=False)
        assert df.rdd.getNumPartitions() > 1
        assert df.count() == num_rows
    finally:
        spark.conf.set("spark.sql.files.maxPartitionBytes", old_max)


def test_csv_multiline_default_kept(spark, tmp_path):
    path = write_csv(tmp_path, "multiline.csv", [
        ["AAA", "2026-01-02", "100", "1.5", "First Line\nSecond Line Corp"],
        ["BBB", "2026-01-02", "200", "2.5", "Single Line Inc"],
    ])

    df = read_landing_csv(spark, [uri(path)])

    assert df.count() == 2
    rows = {row["ticker"]: row["name"] for row in df.collect()}
    assert rows["AAA"] == "First Line\nSecond Line Corp"
    assert rows["BBB"] == "Single Line Inc"

