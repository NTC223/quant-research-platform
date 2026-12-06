import json
from pathlib import Path
import pytest

from pipelines.raw.load_to_raw import load_contract_to_raw, resolve_json_landing_mode


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession
    s = SparkSession.builder.master("local[1]").config("spark.sql.ansi.enabled", "false").getOrCreate()
    yield s
    s.stop()


def test_resolve_json_landing_mode_from_marker_meta():
    path = "s3a://lakehouse/landing/fred/series_observations/dt=2026-11-06/_SUCCESS.json"
    assert resolve_json_landing_mode(path, {"mode": "backfill"}) == "backfill"
    assert resolve_json_landing_mode(path, {"mode": "incremental"}) == "incremental"


def test_resolve_json_landing_mode_prefers_marker_over_path():
    path = "s3a://lakehouse/landing/fred/series_observations/dt=2026-11-06/incremental/_SUCCESS.json"
    assert resolve_json_landing_mode(path, {"mode": "backfill"}) == "backfill"


def test_resolve_json_landing_mode_fallback_to_path():
    path = "s3a://lakehouse/landing/fred/series_observations/dt=2026-11-06/backfill/_SUCCESS.json"
    assert resolve_json_landing_mode(path, {}) == "backfill"
    assert resolve_json_landing_mode(path, None) == "backfill"


def test_resolve_json_landing_mode_defaults_incremental():
    path = "s3a://lakehouse/landing/fred/series_observations/dt=2026-11-06/_SUCCESS.json"
    assert resolve_json_landing_mode(path, {}) == "incremental"
    assert resolve_json_landing_mode(path, None) == "incremental"
    assert resolve_json_landing_mode(path, {"series_count": 2}) == "incremental"


def test_resolve_json_landing_mode_with_slot_path():
    path = "s3a://lakehouse/landing/fred/series_observations/dt=2026-11-06/slot=fred_0815/_SUCCESS.json"
    assert resolve_json_landing_mode(path, {"mode": "backfill"}) == "backfill"
    assert resolve_json_landing_mode(path, {}) == "incremental"


def test_fred_marker_backfill_mode_without_path_mode(spark, tmp_path):
    from pipelines.raw.scd2.job import MemoryIO

    landing_dir = tmp_path / "fred" / "series_observations" / "dt=2026-11-06"
    landing_dir.mkdir(parents=True, exist_ok=True)

    marker = {
        "source": "fred",
        "endpoint": "series_observations",
        "run_date": "2026-11-06",
        "mode": "backfill",
        "series_count": 1,
        "pulled_at": "2026-11-06T23:30:00+00:00",
    }
    (landing_dir / "_SUCCESS.json").write_text(json.dumps(marker), encoding="utf-8")

    data = {
        "source": "fred",
        "endpoint": "series_observations",
        "run_date": "2026-11-06",
        "partition_key": "DFF",
        "requested_at": "2026-11-06T23:30:00Z",
        "request_url": "https://api.stlouisfed.org/fred/series/observations?series_id=DFF",
        "request_params": {"series_id": "DFF"},
        "response_status": 200,
        "payload": {
            "observations": [
                {
                    "date": "2026-11-06",
                    "realtime_start": "2026-11-06",
                    "realtime_end": "9999-12-31",
                    "value": "5.25",
                }
            ]
        },
    }
    (landing_dir / "DFF.json").write_text(json.dumps(data), encoding="utf-8")

    memory_io = MemoryIO(spark)
    total_rows, logs = load_contract_to_raw(
        spark=spark,
        contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
        table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
        run_date="2026-11-06",
        landing_root=str(tmp_path),
        slot_id=None,
        io=memory_io,
        target_namespace="raw",
        return_logs=True,
    )

    assert total_rows == 1
    assert len(logs) == 1
    assert logs[0]["mode"] == "backfill"
    assert logs[0]["slot_id"] == "manual"

    log_rows = memory_io.tables["raw.raw_load_log"].collect()
    assert len(log_rows) == 1
    assert log_rows[0]["mode"] == "backfill"
    assert log_rows[0]["slot_id"] == "manual"


def test_fred_marker_missing_mode_defaults_incremental(spark, tmp_path):
    from pipelines.raw.scd2.job import MemoryIO

    landing_dir = tmp_path / "fred" / "series_observations" / "dt=2026-11-06"
    landing_dir.mkdir(parents=True, exist_ok=True)

    marker = {
        "source": "fred",
        "endpoint": "series_observations",
        "run_date": "2026-11-06",
        "series_count": 0,
        "pulled_at": "2026-11-06T20:00:00+00:00",
    }
    (landing_dir / "_SUCCESS.json").write_text(json.dumps(marker), encoding="utf-8")

    memory_io = MemoryIO(spark)
    total_rows, logs = load_contract_to_raw(
        spark=spark,
        contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
        table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
        run_date="2026-11-06",
        landing_root=str(tmp_path),
        slot_id=None,
        io=memory_io,
        target_namespace="raw",
        return_logs=True,
    )

    assert len(logs) == 1
    assert logs[0]["mode"] == "incremental"

    log_rows = memory_io.tables["raw.raw_load_log"].collect()
    assert len(log_rows) == 1
    assert log_rows[0]["mode"] == "incremental"


def test_fred_applied_backfill_not_reloaded(spark, tmp_path):
    from pipelines.raw.scd2.job import MemoryIO

    landing_dir = tmp_path / "fred" / "series_observations" / "dt=2026-11-06"
    landing_dir.mkdir(parents=True, exist_ok=True)

    marker = {
        "source": "fred",
        "endpoint": "series_observations",
        "run_date": "2026-11-06",
        "mode": "backfill",
        "series_count": 1,
        "pulled_at": "2026-11-06T23:30:00+00:00",
    }
    (landing_dir / "_SUCCESS.json").write_text(json.dumps(marker), encoding="utf-8")

    data = {
        "source": "fred",
        "endpoint": "series_observations",
        "run_date": "2026-11-06",
        "partition_key": "DFF",
        "requested_at": "2026-11-06T23:30:00Z",
        "request_url": "https://api.stlouisfed.org/fred/series/observations?series_id=DFF",
        "request_params": {"series_id": "DFF"},
        "response_status": 200,
        "payload": {
            "observations": [
                {
                    "date": "2026-11-06",
                    "realtime_start": "2026-11-06",
                    "realtime_end": "9999-12-31",
                    "value": "5.25",
                }
            ]
        },
    }
    (landing_dir / "DFF.json").write_text(json.dumps(data), encoding="utf-8")

    memory_io = MemoryIO(spark)
    total_rows_1, logs_1 = load_contract_to_raw(
        spark=spark,
        contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
        table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
        run_date="2026-11-06",
        landing_root=str(tmp_path),
        slot_id=None,
        io=memory_io,
        target_namespace="raw",
        return_logs=True,
    )
    assert total_rows_1 == 1
    assert len(logs_1) == 1
    assert logs_1[0]["mode"] == "backfill"

    total_rows_2, logs_2 = load_contract_to_raw(
        spark=spark,
        contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
        table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
        run_date="2026-11-06",
        landing_root=str(tmp_path),
        slot_id=None,
        io=memory_io,
        target_namespace="raw",
        return_logs=True,
    )
    assert total_rows_2 is None
    assert logs_2 == []

    log_rows = memory_io.tables["raw.raw_load_log"].collect()
    assert len(log_rows) == 1
    assert log_rows[0]["mode"] == "backfill"
