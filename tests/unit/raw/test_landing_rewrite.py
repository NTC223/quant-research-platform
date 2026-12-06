import json
import os
import time
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession

    s = SparkSession.builder.master("local[1]").config("spark.sql.ansi.enabled", "false").getOrCreate()
    yield s
    s.stop()


def test_applied_times_keeps_latest_applied_at_per_run(spark) -> None:
    from pipelines.raw.scd2.load_log import applied_times

    first = datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc)
    second = datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc)
    log_df = spark.createDataFrame(
        [("raw.t", date(2026, 10, 29), "s", first), ("raw.t", date(2026, 10, 29), "s", second),
         ("raw.other", date(2026, 10, 29), "s", second)],
        "target_table string, run_date date, slot_id string, applied_at timestamp",
    )
    assert applied_times(log_df, "raw.t") == {("2026-10-29", "s"): int(second.timestamp() * 1000)}
    assert applied_times(None, "raw.t") == {}


def test_restored_landing_new_mtime_no_reapply(spark, tmp_path: Path) -> None:
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.scd2.job import MemoryIO

    landing_dir = tmp_path / "fred" / "series_observations" / "dt=2026-10-17" / "slot=fred_0815"
    landing_dir.mkdir(parents=True)
    success = landing_dir / "_SUCCESS.json"
    success.write_text(
        json.dumps({
            "source": "fred", "endpoint": "series_observations", "run_date": "2026-10-17",
            "slot_id": "fred_0815", "mode": "incremental", "scope_keys": ["SOFR"],
            "finished_at": "2026-10-17T08:15:00+00:00",
            "pulled_at": "2026-10-17T08:15:00+00:00",
        }),
        encoding="utf-8",
    )
    past = time.time() - 3600
    os.utime(success, (past, past))

    memory_io = MemoryIO(spark)

    def load():
        return load_contract_to_raw(
            spark=spark,
            contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
            table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
            run_date="2026-10-17",
            landing_root=str(tmp_path),
            slot_id="fred_0815",
            io=memory_io,
            target_namespace="raw",
            return_logs=True,
        )

    total_rows, logs = load()
    assert len(logs) == 1

    now = time.time() + 1000
    os.utime(success, (now, now))

    total_rows_2, logs_2 = load()
    assert total_rows_2 is None
    assert logs_2 == []


def test_rewritten_marker_reapplies(spark, tmp_path: Path) -> None:
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.scd2.job import MemoryIO

    landing_dir = tmp_path / "fred" / "series_observations" / "dt=2026-10-17" / "slot=fred_0815"
    landing_dir.mkdir(parents=True)
    success = landing_dir / "_SUCCESS.json"
    marker_content = {
        "source": "fred", "endpoint": "series_observations", "run_date": "2026-10-17",
        "slot_id": "fred_0815", "mode": "incremental", "scope_keys": ["SOFR"],
        "finished_at": "2026-10-17T08:15:00+00:00",
        "pulled_at": "2026-10-17T08:15:00+00:00",
    }
    success.write_text(json.dumps(marker_content), encoding="utf-8")

    memory_io = MemoryIO(spark)

    def load():
        return load_contract_to_raw(
            spark=spark,
            contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
            table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
            run_date="2026-10-17",
            landing_root=str(tmp_path),
            slot_id="fred_0815",
            io=memory_io,
            target_namespace="raw",
            return_logs=True,
        )

    _, logs1 = load()
    assert len(logs1) == 1

    marker_content["finished_at"] = "2026-10-17T09:30:00+00:00"
    success.write_text(json.dumps(marker_content), encoding="utf-8")

    _, logs2 = load()
    assert len(logs2) == 1
    log_rows = memory_io.tables["raw.raw_load_log"].collect()
    assert len(log_rows) == 1
    deliveries_fp = json.loads(log_rows[0]["deliveries"])
    assert deliveries_fp["fred_0815|incremental"] == "2026-10-17T09:30:00+00:00"


def test_pending_intent_without_new_landing_reapplies(spark, tmp_path: Path) -> None:
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.scd2.intents import open_intent, pending_intent
    from pipelines.raw.scd2.job import MemoryIO

    landing_dir = tmp_path / "fred" / "series_observations" / "dt=2026-10-17" / "slot=fred_0815"
    landing_dir.mkdir(parents=True)
    success = landing_dir / "_SUCCESS.json"
    marker_content = {
        "source": "fred", "endpoint": "series_observations", "run_date": "2026-10-17",
        "slot_id": "fred_0815", "mode": "incremental", "scope_keys": ["SOFR"],
        "finished_at": "2026-10-17T08:15:00+00:00",
        "pulled_at": "2026-10-17T08:15:00+00:00",
    }
    success.write_text(json.dumps(marker_content), encoding="utf-8")

    memory_io = MemoryIO(spark)

    def load():
        return load_contract_to_raw(
            spark=spark,
            contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
            table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
            run_date="2026-10-17",
            landing_root=str(tmp_path),
            slot_id="fred_0815",
            io=memory_io,
            target_namespace="raw",
            return_logs=True,
        )

    _, logs1 = load()
    assert len(logs1) == 1

    target_table = "raw.raw_fred_series_observations"
    open_intent(
        io=memory_io,
        log_table_ns="raw",
        target_table=target_table,
        from_date=date(2026, 10, 17),
        snap_target=memory_io.current_snapshot(target_table),
        snap_unresolved=None,
        reason="manual_repair",
    )
    assert pending_intent(memory_io, "raw", target_table) is not None

    _, logs2 = load()
    assert len(logs2) == 1
    assert pending_intent(memory_io, "raw", target_table) is None


def test_intent_older_than_new_landing_reads_all_days(spark, tmp_path: Path) -> None:
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.scd2.intents import open_intent, pending_intent
    from pipelines.raw.scd2.job import MemoryIO

    dir_d = tmp_path / "fred" / "series_observations" / "dt=2026-10-16" / "slot=fred_0815"
    dir_d.mkdir(parents=True)
    (dir_d / "_SUCCESS.json").write_text(
        json.dumps({
            "source": "fred", "endpoint": "series_observations", "run_date": "2026-10-16",
            "slot_id": "fred_0815", "mode": "incremental", "scope_keys": ["SOFR"],
            "finished_at": "2026-10-16T08:15:00+00:00",
            "pulled_at": "2026-10-16T08:15:00+00:00",
        }),
        encoding="utf-8",
    )

    memory_io = MemoryIO(spark)

    def load():
        return load_contract_to_raw(
            spark=spark,
            contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
            table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
            run_date="2026-10-17",
            landing_root=str(tmp_path),
            slot_id="fred_0815",
            io=memory_io,
            target_namespace="raw",
            return_logs=True,
        )

    _, logs1 = load()
    assert len(logs1) == 1

    dir_r = tmp_path / "fred" / "series_observations" / "dt=2026-10-17" / "slot=fred_0815"
    dir_r.mkdir(parents=True)
    (dir_r / "_SUCCESS.json").write_text(
        json.dumps({
            "source": "fred", "endpoint": "series_observations", "run_date": "2026-10-17",
            "slot_id": "fred_0815", "mode": "incremental", "scope_keys": ["SOFR"],
            "finished_at": "2026-10-17T08:15:00+00:00",
            "pulled_at": "2026-10-17T08:15:00+00:00",
        }),
        encoding="utf-8",
    )

    target_table = "raw.raw_fred_series_observations"
    open_intent(
        io=memory_io,
        log_table_ns="raw",
        target_table=target_table,
        from_date=date(2026, 10, 16),
        snap_target=memory_io.current_snapshot(target_table),
        snap_unresolved=None,
        reason="tickers_reapply",
    )

    _, logs2 = load()
    assert len(logs2) == 2
    assert [l["run_date"] for l in logs2] == ["2026-10-16", "2026-10-17"]
    assert pending_intent(memory_io, "raw", target_table) is None
