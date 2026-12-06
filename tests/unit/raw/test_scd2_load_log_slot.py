from datetime import date, datetime, timezone
import pytest

from pipelines.raw.scd2.load_log import (
    LOG_SCHEMA,
    applied_runs,
    build_log_record,
    ensure_load_log_schema,
)
from pipelines.raw.scd2.rules import AppliedRun


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession
    s = SparkSession.builder.master("local[1]").config("spark.sql.ansi.enabled", "false").getOrCreate()
    yield s
    s.stop()


def test_log_schema_contains_slot_columns():
    cleaned = LOG_SCHEMA.strip()
    assert cleaned.endswith("deliveries string")
    parts = [p.strip() for p in cleaned.split(",")]
    assert parts[-8] == "slot_id string"
    assert parts[-7] == "scope_keys array<string>"
    assert parts[-6] == "pulled_at timestamp"
    assert parts[-5] == "snap_before_target bigint"
    assert parts[-4] == "snap_before_unresolved bigint"
    assert parts[-3] == "snap_after_target bigint"
    assert parts[-2] == "snap_after_unresolved bigint"
    assert parts[-1] == "deliveries string"
    assert "requested_at_max timestamp" in parts


def test_build_log_record_with_slot_fields():
    d = date(2026, 10, 17)
    applied_ts = datetime(2026, 10, 17, 8, 30, 0, tzinfo=timezone.utc)
    pulled_ts = datetime(2026, 10, 17, 8, 15, 0, tzinfo=timezone.utc)

    rec = build_log_record(
        target_table="raw.raw_fred_series_observations",
        source="fred",
        endpoint="series_observations",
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
        requested_at_max=None,
        slot_id="fred_0815",
        scope_keys=["SOFR"],
        pulled_at=pulled_ts,
    )
    schema_cols = [p.strip() for p in LOG_SCHEMA.split(",")]
    assert len(rec) == len(schema_cols)
    assert rec[-8] == "fred_0815"
    assert rec[-7] == ["SOFR"]
    assert rec[-6] == pulled_ts


def test_applied_run_dataclass_fields():
    run = AppliedRun(run_date=date(2026, 10, 17), mode="incremental")
    assert run.slot_id == "manual"
    assert run.scope_keys == ()

    run_scoped = AppliedRun(
        run_date=date(2026, 10, 17),
        mode="incremental",
        slot_id="fred_0815",
        scope_keys=("SOFR",),
    )
    assert run_scoped.slot_id == "fred_0815"
    assert run_scoped.scope_keys == ("SOFR",)


def test_ensure_load_log_schema_adds_three_columns(spark):
    tbl_name = "test_raw_load_log_add_slot_columns"
    spark.sql(f"DROP TABLE IF EXISTS {tbl_name}")
    try:
        spark.sql(f"CREATE TABLE {tbl_name} (target_table STRING, applied_at TIMESTAMP, requested_at_max TIMESTAMP)")
        cols_initial = spark.table(tbl_name).columns
        assert "slot_id" not in cols_initial
        assert "scope_keys" not in cols_initial
        assert "pulled_at" not in cols_initial

        ensure_load_log_schema(spark, tbl_name)
        cols_after = spark.table(tbl_name).columns
        assert "slot_id" in cols_after
        assert "scope_keys" in cols_after
        assert "pulled_at" in cols_after

        ensure_load_log_schema(spark, tbl_name)
        assert spark.table(tbl_name).columns == cols_after
    finally:
        spark.sql(f"DROP TABLE IF EXISTS {tbl_name}")


def test_applied_runs_groups_by_run_date_and_slot_id(spark):
    df = spark.createDataFrame(
        [
            ("raw.raw_fred_series_observations", date(2026, 10, 17), "incremental", "fred_0815", ["SOFR"]),
            ("raw.raw_fred_series_observations", date(2026, 10, 17), "incremental", "fred_2018", ["SP500"]),
        ],
        "target_table string, run_date date, mode string, slot_id string, scope_keys array<string>",
    )
    runs = applied_runs(df, "raw.raw_fred_series_observations")
    assert len(runs) == 2
    by_slot = {r.slot_id: r for r in runs}
    assert "fred_0815" in by_slot
    assert "fred_2018" in by_slot
    assert by_slot["fred_0815"].scope_keys == ("SOFR",)
    assert by_slot["fred_2018"].scope_keys == ("SP500",)


def test_applied_runs_backward_compatibility_null_slot(spark):
    df = spark.createDataFrame(
        [
            ("raw.raw_sharadar_stocks", date(2026, 10, 17), "incremental", None, None),
        ],
        "target_table string, run_date date, mode string, slot_id string, scope_keys array<string>",
    )
    runs = applied_runs(df, "raw.raw_sharadar_stocks")
    assert len(runs) == 1
    assert runs[0].slot_id == "manual"
    assert runs[0].scope_keys == ()


def test_delete_log_run_by_run_date_and_slot_id(spark):
    from pipelines.raw.scd2.job import MemoryIO, _delete_log_run

    memory_io = MemoryIO(spark)
    log_df = spark.createDataFrame(
        [
            ("raw.test", date(2026, 10, 17), "fred_0815"),
            ("raw.test", date(2026, 10, 17), "fred_2018"),
        ],
        "target_table string, run_date date, slot_id string",
    )
    memory_io.tables["raw_load_log"] = log_df

    _delete_log_run(
        io=memory_io,
        log_table="raw_load_log",
        target_table="raw.test",
        run_d=date(2026, 10, 17),
        run_date_str="2026-10-17",
        spark=spark,
        slot_id="fred_0815",
    )

    remaining = memory_io.tables["raw_load_log"].collect()
    assert len(remaining) == 1
    assert remaining[0]["slot_id"] == "fred_2018"


def test_load_contract_to_raw_zero_rows_retains_pulled_at(spark, tmp_path):
    import json
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.scd2.job import MemoryIO

    landing_dir = tmp_path / "fred" / "series_observations" / "dt=2026-10-17" / "slot=fred_0815"
    landing_dir.mkdir(parents=True, exist_ok=True)
    success_file = landing_dir / "_SUCCESS.json"
    marker = {
        "source": "fred",
        "endpoint": "series_observations",
        "run_date": "2026-10-17",
        "slot_id": "fred_0815",
        "mode": "incremental",
        "scope_keys": ["SOFR"],
        "pulled_at": "2026-10-17T08:15:00+00:00",
        "row_count": 0,
    }
    success_file.write_text(json.dumps(marker), encoding="utf-8")

    memory_io = MemoryIO(spark)
    total_rows, logs = load_contract_to_raw(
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

    assert total_rows == 0
    assert len(logs) == 1
    assert logs[0]["rows_delivered"] == 0
    assert logs[0]["slot_id"] == "fred_0815"
    assert logs[0]["scope_keys"] == ["SOFR"]
    assert logs[0]["pulled_at"] is not None

    log_rows = memory_io.tables["raw.raw_load_log"].collect()
    assert len(log_rows) == 1
    rec = log_rows[0]
    assert rec["slot_id"] == "fred_0815"
    assert rec["scope_keys"] == ["SOFR"]
    assert rec["pulled_at"].isoformat().startswith("2026-10-17T08:15:00")


def test_csv_landing_slots_isolation():
    from pipelines.raw.csv_landing import meta_paths_for, select_csv_files, success_times

    base = "s3a://lakehouse/landing/sharadar/stocks"
    paths = [
        f"{base}/dt=2026-10-17/incremental/page-00000.csv",
        f"{base}/dt=2026-10-17/incremental/page-00000.meta.json",
        f"{base}/dt=2026-10-17/incremental/_SUCCESS.json",
        f"{base}/dt=2026-10-17/slot=sharadar_1745/incremental/page-00000.csv",
        f"{base}/dt=2026-10-17/slot=sharadar_1745/incremental/page-00000.meta.json",
        f"{base}/dt=2026-10-17/slot=sharadar_1745/incremental/_SUCCESS.json",
    ]
    mtimes = {p: 100 for p in paths}
    st = success_times(mtimes)
    assert ("2026-10-17", "manual", "incremental") in st
    assert ("2026-10-17", "sharadar_1745", "incremental") in st
    assert len(st) == 2

    metas = {
        f"{base}/dt=2026-10-17/incremental/page-00000.meta.json": {
            "requested_at": "2026-10-17T00:00:00+00:00",
            "row_count": 10,
            "header": ["ticker"],
        },
        f"{base}/dt=2026-10-17/slot=sharadar_1745/incremental/page-00000.meta.json": {
            "requested_at": "2026-10-17T17:45:00+00:00",
            "row_count": 20,
            "header": ["ticker"],
        },
    }

    pair_manual = ("2026-10-17", "manual", "incremental")
    pair_slot = ("2026-10-17", "sharadar_1745", "incremental")

    assert meta_paths_for(paths, pair_manual) == [f"{base}/dt=2026-10-17/incremental/page-00000.meta.json"]
    assert meta_paths_for(paths, pair_slot) == [f"{base}/dt=2026-10-17/slot=sharadar_1745/incremental/page-00000.meta.json"]

    files_manual, _ = select_csv_files(paths, metas, pair_manual)
    files_slot, _ = select_csv_files(paths, metas, pair_slot)

    assert len(files_manual) == 1
    assert files_manual[0].row_count == 10
    assert "slot=sharadar_1745" not in files_manual[0].path

    assert len(files_slot) == 1
    assert files_slot[0].row_count == 20
    assert "slot=sharadar_1745" in files_slot[0].path


def test_landing_path_exists_marker_and_fallback_isolation(spark, tmp_path):
    from pipelines.raw.landing_reader import landing_path_exists

    root = str(tmp_path)
    base = tmp_path / "fred" / "series_observations" / "dt=2026-10-17"
    slot_dir = base / "slot=fred_0815"
    slot_dir.mkdir(parents=True, exist_ok=True)

    (slot_dir / "_SUCCESS.json").write_text('{"marker": true}', encoding="utf-8")
    assert not landing_path_exists(spark, "fred", "series_observations", "2026-10-17", landing_root=root, slot_id="fred_0815")

    (slot_dir / "SOFR.json").write_text('{"val": 1}', encoding="utf-8")
    assert landing_path_exists(spark, "fred", "series_observations", "2026-10-17", landing_root=root, slot_id="fred_0815")

    assert not landing_path_exists(spark, "fred", "series_observations", "2026-10-17", landing_root=root, slot_id="manual")

    (base / "old_layout.json").write_text('{"val": 2}', encoding="utf-8")
    assert landing_path_exists(spark, "fred", "series_observations", "2026-10-17", landing_root=root, slot_id="manual")


def test_two_slots_same_run_date_same_mode_both_loaded(spark, tmp_path):
    import json
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.scd2.job import MemoryIO

    slot1_dir = tmp_path / "fred" / "series_observations" / "dt=2026-10-17" / "slot=fred_0815"
    slot1_dir.mkdir(parents=True, exist_ok=True)
    (slot1_dir / "_SUCCESS.json").write_text(json.dumps({
        "source": "fred", "endpoint": "series_observations", "run_date": "2026-10-17",
        "slot_id": "fred_0815", "mode": "incremental", "scope_keys": ["SOFR"],
        "pulled_at": "2026-10-17T08:15:00+00:00", "row_count": 0,
    }), encoding="utf-8")

    slot2_dir = tmp_path / "fred" / "series_observations" / "dt=2026-10-17" / "slot=fred_2018"
    slot2_dir.mkdir(parents=True, exist_ok=True)
    (slot2_dir / "_SUCCESS.json").write_text(json.dumps({
        "source": "fred", "endpoint": "series_observations", "run_date": "2026-10-17",
        "slot_id": "fred_2018", "mode": "incremental", "scope_keys": ["SP500"],
        "pulled_at": "2026-10-17T20:18:00+00:00", "row_count": 0,
    }), encoding="utf-8")

    memory_io = MemoryIO(spark)
    total_rows, logs = load_contract_to_raw(
        spark=spark,
        contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
        table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
        run_date="2026-10-17",
        landing_root=str(tmp_path),
        slot_id=None,
        io=memory_io,
        target_namespace="raw",
        return_logs=True,
    )

    assert len(logs) == 1
    log_rows = memory_io.tables["raw.raw_load_log"].collect()
    assert len(log_rows) == 1
    deliveries_fp = json.loads(log_rows[0]["deliveries"])
    assert set(deliveries_fp.keys()) == {"fred_0815|incremental", "fred_2018|incremental"}


def test_manual_run_marker_read_error_raises_exception(spark, tmp_path):
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.landing_reader import read_json_objects
    from pipelines.raw.scd2.job import MemoryIO

    manual_dir = tmp_path / "fred" / "series_observations" / "dt=2026-10-17" / "slot=manual"
    manual_dir.mkdir(parents=True, exist_ok=True)
    bad_marker = manual_dir / "_SUCCESS.json"
    bad_marker.write_text("CORRUPTED_NOT_JSON", encoding="utf-8")

    with pytest.raises(Exception):
        read_json_objects(spark, [str(bad_marker)])

    memory_io = MemoryIO(spark)
    with pytest.raises(Exception):
        load_contract_to_raw(
            spark=spark,
            contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
            table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
            run_date="2026-10-17",
            landing_root=str(tmp_path),
            slot_id="manual",
            io=memory_io,
            target_namespace="raw",
            skip_missing_landing=True,
        )


def test_unslotted_manual_marker_corrupted_raises_exception(spark, tmp_path):
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.scd2.job import MemoryIO

    dt_dir = tmp_path / "fred" / "series_observations" / "dt=2026-10-17"
    dt_dir.mkdir(parents=True, exist_ok=True)
    bad_marker = dt_dir / "_SUCCESS.json"
    bad_marker.write_text("CORRUPTED_NOT_JSON", encoding="utf-8")

    memory_io = MemoryIO(spark)
    with pytest.raises(Exception):
        load_contract_to_raw(
            spark=spark,
            contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
            table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
            run_date="2026-10-17",
            landing_root=str(tmp_path),
            slot_id="manual",
            io=memory_io,
            target_namespace="raw",
            skip_missing_landing=True,
        )


def test_valid_old_marker_missing_slot_keys_assigns_defaults(spark, tmp_path):
    import json
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.scd2.job import MemoryIO

    landing_dir = tmp_path / "fred" / "series_observations" / "dt=2026-10-17"
    landing_dir.mkdir(parents=True, exist_ok=True)
    old_marker = {
        "source": "fred",
        "endpoint": "series_observations",
        "run_date": "2026-10-17",
        "mode": "incremental",
        "series_count": 0,
    }
    (landing_dir / "_SUCCESS.json").write_text(json.dumps(old_marker), encoding="utf-8")

    memory_io = MemoryIO(spark)
    total_rows, logs = load_contract_to_raw(
        spark=spark,
        contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
        table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
        run_date="2026-10-17",
        landing_root=str(tmp_path),
        slot_id="manual",
        io=memory_io,
        target_namespace="raw",
        return_logs=True,
    )
    assert len(logs) == 1
    assert logs[0]["slot_id"] == "manual"
    assert logs[0]["scope_keys"] == []
    assert logs[0]["pulled_at"] is None


def test_already_logged_json_run_with_corrupted_marker_raises(spark, tmp_path):
    import json
    from datetime import date as D
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.scd2.job import MemoryIO

    manual_dir = tmp_path / "fred" / "series_observations" / "dt=2026-10-17" / "slot=manual"
    manual_dir.mkdir(parents=True, exist_ok=True)
    bad_marker = manual_dir / "_SUCCESS.json"
    bad_marker.write_text("CORRUPTED_NOT_JSON", encoding="utf-8")

    memory_io = MemoryIO(spark)
    memory_io.tables["raw.raw_load_log"] = spark.createDataFrame(
        [("raw.raw_fred_series_observations", D(2026, 10, 17), "incremental", "manual")],
        "target_table string, run_date date, mode string, slot_id string",
    )

    with pytest.raises(json.JSONDecodeError):
        load_contract_to_raw(
            spark=spark,
            contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
            table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
            run_date="2026-10-17",
            landing_root=str(tmp_path),
            slot_id="manual",
            io=memory_io,
            target_namespace="raw",
            return_logs=True,
        )
