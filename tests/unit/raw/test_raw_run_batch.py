from pathlib import Path

import pytest

from pipelines.raw.contract import select_contract_paths


def write_contract(path: Path, source: str, endpoint: str) -> str:
    path.write_text(
        f"source: {source}\nsource_endpoint: {endpoint}\ntarget_table: lakehouse.raw.test\n",
        encoding="utf-8",
    )
    return str(path)


def test_select_contract_paths_filters_contracts(tmp_path: Path) -> None:
    sharadar = write_contract(tmp_path / "sharadar.yaml", "sharadar", "tickers")
    fred = write_contract(tmp_path / "fred.yaml", "fred", "series_observations")

    assert select_contract_paths([sharadar, fred], ["sharadar"], ["tickers"]) == [sharadar]


def test_select_contract_paths_rejects_unmatched_filters(tmp_path: Path) -> None:
    contract = write_contract(tmp_path / "sharadar.yaml", "sharadar", "tickers")

    with pytest.raises(ValueError, match="no raw contracts match"):
        select_contract_paths([contract], ["missing"], [])


def test_build_spark_limits_iceberg_advisory_partition_size(monkeypatch: pytest.MonkeyPatch) -> None:
    from pipelines.raw import run_batch

    session_conf: dict[str, str] = {}

    class FakeSession:
        builder = None
        conf = type("Conf", (), {"set": staticmethod(session_conf.__setitem__)})()

    class FakeBuilder:
        def appName(self, _name: str) -> "FakeBuilder":
            return self

        def config(self, _key: str, _value: str) -> "FakeBuilder":
            return self

        def getOrCreate(self) -> FakeSession:
            return FakeSession()

    FakeSession.builder = FakeBuilder()
    monkeypatch.setattr(run_batch, "SparkSession", FakeSession)

    run_batch.build_spark()

    assert session_conf["spark.sql.iceberg.advisory-partition-size"] == str(32 * 1024 * 1024)


def test_no_force_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    from pipelines.raw import run_batch

    monkeypatch.setattr("sys.argv", ["run_batch.py", "--run-date", "2026-10-30", "--force"])
    with pytest.raises(SystemExit):
        run_batch.parse_args()


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession

    s = SparkSession.builder.master("local[1]").config("spark.sql.ansi.enabled", "false").getOrCreate()
    yield s
    s.stop()


def test_rebuild_endpoint_from_first_day(spark, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import json
    from pipelines.raw import run_batch
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.scd2.job import MemoryIO

    monkeypatch.setattr("sys.argv", ["run_batch.py", "--run-date", "2026-10-30", "--rebuild-endpoint"])
    args = run_batch.parse_args()
    assert args.rebuild_endpoint is True

    for d in ("2026-10-16", "2026-10-17"):
        s_dir = tmp_path / "fred" / "series_observations" / f"dt={d}" / "slot=fred_0815"
        s_dir.mkdir(parents=True, exist_ok=True)
        (s_dir / "_SUCCESS.json").write_text(json.dumps({
            "source": "fred", "endpoint": "series_observations", "run_date": d,
            "slot_id": "fred_0815", "mode": "incremental", "scope_keys": ["SOFR"],
            "finished_at": f"{d}T08:15:00+00:00", "pulled_at": f"{d}T08:15:00+00:00",
        }), encoding="utf-8")

    memory_io = MemoryIO(spark)
    _, logs1 = load_contract_to_raw(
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
    assert len(logs1) == 2

    row_count, logs2 = load_contract_to_raw(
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
    assert row_count is None
    assert logs2 == []

    _, logs3 = load_contract_to_raw(
        spark=spark,
        contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
        table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
        run_date="2026-10-17",
        landing_root=str(tmp_path),
        slot_id="fred_0815",
        io=memory_io,
        target_namespace="raw",
        return_logs=True,
        rebuild_endpoint=True,
    )
    assert len(logs3) == 2
    assert [l["run_date"] for l in logs3] == ["2026-10-16", "2026-10-17"]


def test_deliveries_file_limits_set(spark, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import json
    from pipelines.raw import run_batch
    from pipelines.raw.load_to_raw import load_contract_to_raw
    from pipelines.raw.scd2.job import MemoryIO

    d_file = tmp_path / "deliveries.json"
    d_file.write_text('{"raw.raw_fred_series_observations": {"2026-10-16": ["fred_0815|incremental"]}}', encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["run_batch.py", "--run-date", "2026-10-30", "--deliveries-file", str(d_file)])
    args = run_batch.parse_args()
    assert args.deliveries_file == str(d_file)

    for d in ("2026-10-16", "2026-10-17"):
        s_dir = tmp_path / "fred" / "series_observations" / f"dt={d}" / "slot=fred_0815"
        s_dir.mkdir(parents=True, exist_ok=True)
        (s_dir / "_SUCCESS.json").write_text(json.dumps({
            "source": "fred", "endpoint": "series_observations", "run_date": d,
            "slot_id": "fred_0815", "mode": "incremental", "scope_keys": ["SOFR"],
            "finished_at": f"{d}T08:15:00+00:00", "pulled_at": f"{d}T08:15:00+00:00",
        }), encoding="utf-8")

    memory_io = MemoryIO(spark)
    _, logs = load_contract_to_raw(
        spark=spark,
        contract_path="contracts/raw/fred/raw_fred_series_observations.schema.yaml",
        table_config_path="configs/tables/raw/raw_fred_series_observations.yaml",
        run_date="2026-10-17",
        landing_root=str(tmp_path),
        slot_id="fred_0815",
        io=memory_io,
        target_namespace="raw",
        return_logs=True,
        deliveries_file=str(d_file),
    )
    assert len(logs) == 1
    assert logs[0]["run_date"] == "2026-10-16"
