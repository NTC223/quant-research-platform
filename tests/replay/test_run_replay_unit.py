from __future__ import annotations

import json
from pathlib import Path
import subprocess
from typing import Any
from unittest import mock

import pytest

from tests.replay.run_replay import (
    CURATED_EXCLUDE,
    CURATED_SELECT,
    DEFAULT_LANDING_BUCKET,
    DEFAULT_RAW_SOURCES,
    EXCLUDED_RAW_WRITE_TIME_COLUMNS,
    assert_table_contents_equal,
    build_dbt_command,
    build_raw_command,
    build_stamp_command,
    compute_dbt_vars,
    delete_fixture_landing_prefix,
    drop_fixture_namespace,
    evaluate_build_plan,
    execute_clashing_keys_simulation,
    execute_raw_crash_simulation,
    execute_rerun_decision_simulations,
    get_run_landing_files,
    record_external_snapshots,
    resolve_s3_landing_root,
    run_replay,
    run_stepwise,
    setup_fixture_namespaces,
    to_polars_df,
    upload_files_to_minio,
    upload_run_landing_to_minio,
    verify_external_snapshots,
)
from tests.replay.scenario import RUN_R0, RUN_R1, RUN_R4_CORRECTION, RUN_R5, RUN_R5B, RUNS


class FakeSnapshot:
    def __init__(self, snapshot_id: int):
        self.snapshot_id = snapshot_id
        self.timestamp_ms = 1700000000000
        self.summary = type("Summary", (), {"additional_properties": {"data_build_id": "2026-11-06T00-00-00Z"}})()


class FakeTable:
    def __init__(self, identifier: str, snapshot_id: int = 100, data: Any = None):
        self.identifier = identifier
        self._snapshot_id = snapshot_id
        self.metadata = type("Metadata", (), {"snapshots": [FakeSnapshot(snapshot_id)]})()
        self.deleted_filters: list[str] = []
        self.appended: list[Any] = []
        self._data = data

    def current_snapshot(self) -> FakeSnapshot | None:
        if self._snapshot_id is None:
            return None
        return FakeSnapshot(self._snapshot_id)

    def delete(self, delete_filter: Any = None) -> None:
        self.deleted_filters.append(str(delete_filter))
        if self._data is not None and delete_filter:
            import polars as pl
            df = to_polars_df(self._data)
            match = pl.lit(True)
            for clause in str(delete_filter).strip().split(" AND "):
                col_name, val = [p.strip() for p in clause.split("=", 1)]
                val = val.strip("'\"")
                if col_name in df.columns:
                    match = match & (pl.col(col_name).cast(pl.String) == val)
            self._data = df.filter(~match).to_arrow()

    def schema(self) -> Any:
        return type("Schema", (), {"as_arrow": staticmethod(lambda: None)})

    def append(self, table: Any) -> None:
        self.appended.append(table)

    def scan(self, **kwargs):
        data = self._data
        class FakeScan:
            def to_arrow(self):
                import pyarrow as pa
                if data is not None:
                    return data if hasattr(data, "schema") else pa.Table.from_pydict(data)
                return pa.table({"col": [1]})
        return FakeScan()


class FakeCatalog:
    def __init__(
        self,
        namespaces: dict[str, list[str]] | None = None,
        table_snapshots: dict[str, int] | None = None,
        table_data: dict[str, Any] | None = None,
    ):
        self._namespaces = namespaces or {}
        self._tables: dict[str, FakeTable] = {}
        for ns, tbls in self._namespaces.items():
            for t in tbls:
                full_name = f"{ns}.{t}"
                snap_id = (table_snapshots or {}).get(full_name, 100)
                data = (table_data or {}).get(full_name, None)
                self._tables[full_name] = FakeTable(full_name, snap_id, data=data)

        self.dropped_tables: list[str] = []
        self.dropped_namespaces: list[str] = []
        self.created_namespaces: list[str] = []

    def list_namespaces(self) -> list[tuple[str]]:
        return [(ns,) for ns in self._namespaces.keys()]

    def list_tables(self, namespace: str | tuple[str, ...]) -> list[tuple[str, str]]:
        ns_str = namespace[0] if isinstance(namespace, tuple) else namespace
        return [(ns_str, t) for t in self._namespaces.get(ns_str, [])]

    def load_table(self, identifier: str | tuple[str, ...]) -> FakeTable:
        full_name = ".".join(identifier) if isinstance(identifier, tuple) else str(identifier)
        if full_name not in self._tables:
            self._tables[full_name] = FakeTable(full_name, 100)
        return self._tables[full_name]

    def drop_table(self, identifier: str | tuple[str, ...]) -> None:
        full_name = ".".join(identifier) if isinstance(identifier, tuple) else str(identifier)
        self.dropped_tables.append(full_name)
        if full_name in self._tables:
            del self._tables[full_name]
        ns = full_name.split(".")[0]
        tbl = full_name.split(".")[-1]
        if ns in self._namespaces and tbl in self._namespaces[ns]:
            self._namespaces[ns].remove(tbl)

    def drop_namespace(self, namespace: str | tuple[str, ...]) -> None:
        ns_str = namespace[0] if isinstance(namespace, tuple) else namespace
        self.dropped_namespaces.append(ns_str)
        if ns_str in self._namespaces:
            del self._namespaces[ns_str]

    def create_namespace(self, namespace: str | tuple[str, ...]) -> None:
        ns_str = namespace[0] if isinstance(namespace, tuple) else namespace
        self.created_namespaces.append(ns_str)
        self._namespaces.setdefault(ns_str, [])

    def create_namespace_if_not_exists(self, namespace: str | tuple[str, ...]) -> None:
        self.create_namespace(namespace)


class MockCommandRunner:
    def __init__(self, fail_for_commands: list[str] | None = None, fail_output: str = "Mock error failure"):
        self.executed_commands: list[list[str]] = []
        self.executed_envs: list[dict[str, str] | None] = []
        self.fail_for_commands = fail_for_commands or []
        self.fail_output = fail_output

    def __call__(self, cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        self.executed_commands.append(cmd)
        self.executed_envs.append(env)
        cmd_str = " ".join(cmd)
        for pattern in self.fail_for_commands:
            if pattern in cmd_str:
                raise subprocess.CalledProcessError(returncode=1, cmd=cmd, output=self.fail_output)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="OK", stderr="")


class FakeS3Client:
    def __init__(self) -> None:
        self.uploaded_files: list[tuple[str, str, str]] = []
        self.deleted_objects: list[tuple[str, list[str]]] = []
        self.objects: dict[str, dict[str, bytes]] = {}

    def upload_file(self, filename: str, bucket: str, key: str, **kwargs: Any) -> None:
        self.uploaded_files.append((filename, bucket, key))
        try:
            self.objects.setdefault(bucket, {})[key] = Path(filename).read_bytes()
        except Exception:
            self.objects.setdefault(bucket, {})[key] = b""

    def put_object(self, Bucket: str, Key: str, Body: bytes | str = b"", **kwargs: Any) -> dict[str, Any]:
        data = Body.encode("utf-8") if isinstance(Body, str) else Body
        self.objects.setdefault(Bucket, {})[Key] = data
        return {"ETag": "mock"}

    def get_paginator(self, operation_name: str) -> Any:
        client = self

        class FakePaginator:
            def paginate(self, Bucket: str, Prefix: str = ""):
                bucket_objs = client.objects.get(Bucket, {})
                keys = [k for k in bucket_objs.keys() if k.startswith(Prefix)]
                yield {"Contents": [{"Key": k} for k in keys]}

        return FakePaginator()

    def list_objects_v2(self, Bucket: str, Prefix: str = "", **kwargs: Any) -> dict[str, Any]:
        bucket_objs = self.objects.get(Bucket, {})
        keys = [k for k in bucket_objs.keys() if k.startswith(Prefix)]
        return {"Contents": [{"Key": k} for k in keys]}

    def delete_objects(self, Bucket: str, Delete: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        keys = [obj["Key"] for obj in Delete.get("Objects", [])]
        self.deleted_objects.append((Bucket, keys))
        for k in keys:
            if Bucket in self.objects and k in self.objects[Bucket]:
                del self.objects[Bucket][k]
        return {"Deleted": [{"Key": k} for k in keys]}

    def delete_object(self, Bucket: str, Key: str, **kwargs: Any) -> dict[str, Any]:
        self.deleted_objects.append((Bucket, [Key]))
        if Bucket in self.objects and Key in self.objects[Bucket]:
            del self.objects[Bucket][Key]
        return {"DeleteMarker": True}


@pytest.fixture(autouse=True)
def mock_s3_environment(monkeypatch: pytest.MonkeyPatch) -> FakeS3Client:
    fake_s3 = FakeS3Client()
    monkeypatch.setattr("tests.replay.run_replay.get_s3_client", lambda: fake_s3)
    return fake_s3


def test_drop_fixture_namespace_refuses_non_fx_namespaces() -> None:
    catalog = FakeCatalog(namespaces={"raw": ["raw_sharadar_sep"], "standardize": ["std_cm_trading_day"]})

    for forbidden in ["raw", "standardize", "curated", "default", "prod_raw", "lakehouse"]:
        with pytest.raises(ValueError, match="không bắt đầu bằng 'fx'"):
            drop_fixture_namespace(catalog, forbidden)

    catalog._namespaces["fx_raw"] = ["raw_sharadar_stocks"]
    drop_fixture_namespace(catalog, "fx_raw")
    assert "fx_raw" in catalog.dropped_namespaces
    assert "fx_raw.raw_sharadar_stocks" in catalog.dropped_tables


class FakeThriftHMSClient:
    def __init__(self, tables_by_db: dict[str, list[str]] | None = None) -> None:
        self.tables_by_db = {k: list(v) for k, v in (tables_by_db or {}).items()}
        self.dropped_tables: list[dict[str, Any]] = []

    def __enter__(self) -> "FakeThriftHMSClient":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass

    def get_all_tables(self, db_name: str) -> list[str]:
        return list(self.tables_by_db.get(db_name, []))

    def drop_table(self, dbname: str, name: str, deleteData: bool = False) -> None:
        self.dropped_tables.append({"dbname": dbname, "name": name, "deleteData": deleteData})
        if dbname in self.tables_by_db and name in self.tables_by_db[dbname]:
            self.tables_by_db[dbname].remove(name)


def test_drop_fixture_namespace_cleans_views_via_hms_client() -> None:
    catalog = FakeCatalog(namespaces={"fx_std": ["std_table_1"]})
    hms_client = FakeThriftHMSClient(tables_by_db={"fx_std": ["std_cm_rewrite_floor_probe"], "standardize": ["prod_view"]})
    catalog._client = hms_client

    for forbidden in ["raw", "standardize", "curated", "default"]:
        with pytest.raises(ValueError, match="không bắt đầu bằng 'fx'"):
            drop_fixture_namespace(catalog, forbidden)
    assert len(hms_client.dropped_tables) == 0

    drop_fixture_namespace(catalog, "fx_std")
    assert "fx_std.std_table_1" in catalog.dropped_tables
    assert "fx_std" in catalog.dropped_namespaces
    assert {"dbname": "fx_std", "name": "std_cm_rewrite_floor_probe", "deleteData": False} in hms_client.dropped_tables


def test_setup_fixture_namespaces_workflow() -> None:
    catalog = FakeCatalog()

    with pytest.raises(ValueError, match="không bắt đầu bằng 'fx'"):
        setup_fixture_namespaces(catalog, "prod")

    raw_ns, std_ns, cur_ns = setup_fixture_namespaces(catalog, "fx")
    assert (raw_ns, std_ns, cur_ns) == ("fx_raw", "fx_std", "fx_cur")
    assert set(catalog.created_namespaces) == {"fx_raw", "fx_std", "fx_cur"}


def test_external_snapshot_guard_detects_snapshot_change() -> None:
    catalog = FakeCatalog(
        namespaces={
            "raw": ["raw_load_log"],
            "standardize": ["std_cm_trading_day"],
            "fx_raw": ["raw_sharadar_stocks"],
        },
        table_snapshots={
            "raw.raw_load_log": 100,
            "standardize.std_cm_trading_day": 200,
            "fx_raw.raw_sharadar_stocks": 300,
        },
    )

    baseline = record_external_snapshots(catalog)
    assert "raw.raw_load_log" in baseline
    assert "standardize.std_cm_trading_day" in baseline
    assert "fx_raw.raw_sharadar_stocks" not in baseline

    verify_external_snapshots(catalog, baseline)

    catalog._tables["raw.raw_load_log"]._snapshot_id = 101
    with pytest.raises(RuntimeError, match="REVIEW FOCUS 2 VI PHẠM"):
        verify_external_snapshots(catalog, baseline)


def test_external_snapshot_guard_detects_new_table_outside_fx() -> None:
    catalog = FakeCatalog(namespaces={"raw": ["raw_load_log"]})
    baseline = record_external_snapshots(catalog)

    catalog._namespaces["curated"] = ["curated_leak"]
    catalog._tables["curated.curated_leak"] = FakeTable("curated.curated_leak", 500)

    with pytest.raises(RuntimeError, match="Phát hiện bảng mới ngoài fx*"):
        verify_external_snapshots(catalog, baseline)


def test_build_dbt_command_contains_dbt_schema_and_env_vars() -> None:
    dbt_vars = compute_dbt_vars(prefix="fx_test")
    assert dbt_vars["env_raw"] == "fx_test_raw"
    assert dbt_vars["env_standardize"] == "fx_test_std"
    assert dbt_vars["env_curated"] == "fx_test_cur"
    assert "universe" in dbt_vars
    assert "settle_window_days" in dbt_vars

    vars_json = json.dumps(dbt_vars, ensure_ascii=False)

    cmd = build_dbt_command(
        prefix="fx_test",
        select=["standardize"],
        exclude=["curated+"],
        vars_json=vars_json,
    )

    cmd_str = " ".join(cmd)
    assert "-e DBT_SCHEMA=fx_test_std" in cmd_str
    assert "--exclude-resource-type unit_test" in cmd_str
    assert "--no-partial-parse" in cmd_str
    assert "--full-refresh" not in cmd_str
    assert "docker compose --env-file .env -f infra/docker-compose.yml run --rm" in cmd_str

    idx = cmd.index("--vars")
    parsed_vars = json.loads(cmd[idx + 1])
    assert parsed_vars["env_raw"] == "fx_test_raw"
    assert parsed_vars["env_standardize"] == "fx_test_std"
    assert parsed_vars["env_curated"] == "fx_test_cur"


def test_build_raw_command_parameters() -> None:
    cmd = build_raw_command(
        landing_root="file:///workspace/tests/replay/_landing",
        target_namespace="fx_raw",
        run_date="2026-11-06",
        contracts=["/workspace/contracts/raw/sharadar/raw_sharadar_stocks.schema.yaml"],
    )
    cmd_str = " ".join(cmd)
    assert "--target-namespace fx_raw" in cmd_str
    assert "--landing-root file:///workspace/tests/replay/_landing" in cmd_str
    assert "--create-missing-as-empty" in cmd_str
    assert "--skip-missing-landing" in cmd_str
    assert "--run-date 2026-11-06" in cmd_str
    assert "--contract /workspace/contracts/raw/sharadar/raw_sharadar_stocks.schema.yaml" in cmd_str

    cmd_dag = build_raw_command(
        landing_root="file:///workspace/tests/replay/_landing",
        target_namespace="fx_raw",
        run_date="2026-11-06",
    )
    cmd_dag_str = " ".join(cmd_dag)
    assert "--target-namespace fx_raw" in cmd_dag_str
    assert "--landing-root file:///workspace/tests/replay/_landing" in cmd_dag_str
    assert "--create-missing-as-empty" in cmd_dag_str
    assert "--skip-missing-landing" in cmd_dag_str
    assert "--run-date 2026-11-06" in cmd_dag_str
    assert "--source sharadar" in cmd_dag_str
    assert "--source fred" in cmd_dag_str
    assert "--source alpaca" in cmd_dag_str
    assert "--contract" not in cmd_dag

    assert "--force" not in cmd
    assert "--force" not in cmd_dag


def test_compute_dbt_vars_includes_publication() -> None:
    dbt_vars = compute_dbt_vars(prefix="fx_pub_test")
    assert "publication" in dbt_vars
    publication = dbt_vars["publication"]
    assert "sharadar.fundamentals" in publication
    assert "sharadar.stocks" in publication


def test_curated_selection_covers_singular_test_parents() -> None:
    assert CURATED_SELECT == ["curated"]
    assert "curated_pit_test+" in CURATED_EXCLUDE


def test_fixture_universe_has_all_engine_baskets() -> None:
    import yaml
    from pipelines.modeling.universe_vars import build_vars

    universe_path = Path(__file__).resolve().parent / "universe.yaml"
    universe = yaml.safe_load(universe_path.read_text(encoding="utf-8"))
    dbt_vars = build_vars(universe)
    assert "universe_baskets" in dbt_vars
    basket_cols = [b["column"] for b in dbt_vars["universe_baskets"]]
    expected_cols = ["in_top3000", "in_top2000", "in_top1000", "in_top500", "in_top200"]
    for col in expected_cols:
        assert col in basket_cols, f"Thiếu cột rổ '{col}' trong universe_baskets: {basket_cols}"


def test_stepwise_command_order_and_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog = FakeCatalog()
    runner = MockCommandRunner()

    monkeypatch.setattr(
        "tests.replay.run_replay.plan_build_step",
        lambda *args, **kwargs: {
            "recompute_from": "2026-11-01",
            "rewrite_floors": {},
            "applied_through": "2026-11-06",
            "run_date": "2026-11-06",
            "standardize_flags": "",
        },
    )

    landing_dir = tmp_path / "landing"
    res = run_stepwise(
        landing_dir=landing_dir,
        ns_prefix="fx",
        catalog=catalog,
        runner=runner,
        runs=[RUN_R0, RUN_R1],
    )

    cmds = runner.executed_commands
    assert len(cmds) == 11

    for i in range(3):
        assert "minio" in " ".join(cmds[i]) and "mc rm" in " ".join(cmds[i])

    r0_cmd = " ".join(cmds[3])
    assert "pipelines/raw/run_batch.py" in r0_cmd
    assert "--run-date 2026-11-06" in r0_cmd
    assert "--landing-root s3a://lakehouse/fixture-landing/fx" in r0_cmd
    assert "--create-missing-as-empty" in r0_cmd
    assert "--skip-missing-landing" in r0_cmd
    assert "--source sharadar" in r0_cmd
    assert "--source fred" in r0_cmd
    assert "--source alpaca" in r0_cmd
    assert "--contract" not in cmds[3]
    assert "dbt build" in " ".join(cmds[4]) and "standardize" in " ".join(cmds[4])
    assert "assert_known_from_not_in_future" in cmds[4]
    assert "dbt build" in " ".join(cmds[5]) and "curated" in " ".join(cmds[5])
    assert "assert_known_from_not_in_future" in cmds[5]
    assert "assert_price_returns_match_vendor_adjusted_close" in cmds[5]
    assert "pipelines.modeling.stamp_build_id" in " ".join(cmds[6])

    r1_cmd = " ".join(cmds[7])
    assert "pipelines/raw/run_batch.py" in r1_cmd
    assert "--run-date 2026-11-09" in r1_cmd
    assert "--landing-root s3a://lakehouse/fixture-landing/fx" in r1_cmd
    assert "--create-missing-as-empty" in r1_cmd
    assert "--skip-missing-landing" in r1_cmd
    assert "--source sharadar" in r1_cmd
    assert "--source fred" in r1_cmd
    assert "--source alpaca" in r1_cmd
    assert "--contract" not in cmds[7]
    assert "dbt build" in " ".join(cmds[8]) and "standardize" in " ".join(cmds[8])
    assert "assert_known_from_not_in_future" in cmds[8]
    assert "dbt build" in " ".join(cmds[9]) and "curated" in " ".join(cmds[9])
    assert "assert_known_from_not_in_future" in cmds[9]
    assert "assert_price_returns_match_vendor_adjusted_close" in cmds[9]
    assert "pipelines.modeling.stamp_build_id" in " ".join(cmds[10])

    runs_file = landing_dir / "runs.json"
    assert runs_file.is_file()
    runs_data = json.loads(runs_file.read_text(encoding="utf-8"))
    assert "R0" in runs_data["runs"]
    assert "R1" in runs_data["runs"]
    assert runs_data["runs"]["R0"]["gate"]["reasons"] == []


def test_stepwise_incremental_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog = FakeCatalog()
    runner = MockCommandRunner()

    monkeypatch.setattr(
        "tests.replay.run_replay.plan_build_step",
        lambda *args, **kwargs: {
            "recompute_from": "2026-11-01",
            "rewrite_floors": {},
            "applied_through": "2026-11-06",
            "run_date": "2026-11-06",
            "standardize_flags": "",
        },
    )

    landing_dir = tmp_path / "landing_incr"
    res = run_stepwise(
        landing_dir=landing_dir,
        ns_prefix="fx",
        catalog=catalog,
        runner=runner,
        runs=[RUN_R0, RUN_R1],
    )

    dbt_cmds = [cmd for cmd in runner.executed_commands if "dbt" in cmd and "build" in cmd]
    assert len(dbt_cmds) == 4
    for cmd in dbt_cmds:
        assert "--full-refresh" not in cmd


def test_replay_command_order_and_flow(tmp_path: Path) -> None:
    catalog = FakeCatalog()
    runner = MockCommandRunner()

    landing_dir = tmp_path / "landing_replay"
    run_replay(
        landing_dir=landing_dir,
        ns_prefix="fx2",
        catalog=catalog,
        runner=runner,
        runs=[RUN_R0, RUN_R1],
    )

    cmds = runner.executed_commands
    assert len(cmds) == 8

    for i in range(3):
        assert "minio" in " ".join(cmds[i]) and "mc rm" in " ".join(cmds[i])

    r0_rep_cmd = " ".join(cmds[3])
    assert "pipelines/raw/run_batch.py" in r0_rep_cmd and "--run-date 2026-11-06" in r0_rep_cmd
    assert "--landing-root s3a://lakehouse/fixture-landing/fx2" in r0_rep_cmd
    assert "--create-missing-as-empty" in r0_rep_cmd
    assert "--skip-missing-landing" in r0_rep_cmd
    assert "--source sharadar" in r0_rep_cmd
    assert "--source fred" in r0_rep_cmd
    assert "--source alpaca" in r0_rep_cmd
    assert "--contract" not in cmds[3]

    r1_rep_cmd = " ".join(cmds[4])
    assert "pipelines/raw/run_batch.py" in r1_rep_cmd and "--run-date 2026-11-09" in r1_rep_cmd
    assert "--landing-root s3a://lakehouse/fixture-landing/fx2" in r1_rep_cmd
    assert "--create-missing-as-empty" in r1_rep_cmd
    assert "--skip-missing-landing" in r1_rep_cmd
    assert "--source sharadar" in r1_rep_cmd
    assert "--source fred" in r1_rep_cmd
    assert "--source alpaca" in r1_rep_cmd
    assert "--contract" not in cmds[4]

    assert "dbt build" in " ".join(cmds[5]) and "standardize" in " ".join(cmds[5]) and "--full-refresh" not in " ".join(cmds[5])
    assert "assert_known_from_not_in_future" in cmds[5]
    assert "dbt build" in " ".join(cmds[6]) and "curated" in " ".join(cmds[6]) and "--full-refresh" not in " ".join(cmds[6])
    assert "assert_known_from_not_in_future" in cmds[6]
    assert "assert_price_returns_match_vendor_adjusted_close" in cmds[6]
    assert "pipelines.modeling.stamp_build_id" in " ".join(cmds[7])

    assert (landing_dir / "runs_replay.json").is_file()


def test_fixture_dbt_commands_exclude_assert_known_from_not_in_future(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog = FakeCatalog()
    runner = MockCommandRunner()

    monkeypatch.setattr(
        "tests.replay.run_replay.plan_build_step",
        lambda *args, **kwargs: {
            "recompute_from": "2026-11-01",
            "rewrite_floors": {},
            "applied_through": "2026-11-06",
            "run_date": "2026-11-06",
            "standardize_flags": "",
        },
    )

    run_stepwise(
        landing_dir=tmp_path / "landing_ex",
        ns_prefix="fx_ex",
        catalog=catalog,
        runner=runner,
        runs=[RUN_R0],
    )

    stepwise_dbt_cmds = [cmd for cmd in runner.executed_commands if "dbt" in cmd and "build" in cmd]
    assert len(stepwise_dbt_cmds) == 2
    for cmd in stepwise_dbt_cmds:
        assert "--exclude" in cmd
        assert "assert_known_from_not_in_future" in cmd
    assert "assert_price_returns_match_vendor_adjusted_close" in stepwise_dbt_cmds[1]

    runner_replay = MockCommandRunner()
    run_replay(
        landing_dir=tmp_path / "landing_rep_ex",
        ns_prefix="fx_rep_ex",
        catalog=catalog,
        runner=runner_replay,
        runs=[RUN_R0],
    )

    replay_dbt_cmds = [cmd for cmd in runner_replay.executed_commands if "dbt" in cmd and "build" in cmd]
    assert len(replay_dbt_cmds) == 2
    for cmd in replay_dbt_cmds:
        assert "--exclude" in cmd
        assert "assert_known_from_not_in_future" in cmd
    assert "assert_price_returns_match_vendor_adjusted_close" in replay_dbt_cmds[1]


def test_assert_table_contents_equal_same_with_excluded_columns() -> None:
    t1 = {
        "permaticker": [10001, 10002],
        "close": [150.0, 250.0],
        "valid_from_run": ["2026-11-27", "2026-11-27"],
        "applied_at": ["2026-11-27T10:00:00Z", "2026-11-27T10:00:00Z"],
        "ingested_at": ["2026-11-27T09:59:00Z", "2026-11-27T09:59:00Z"],
    }
    t2 = {
        "permaticker": [10002, 10001],
        "close": [250.0, 150.0],
        "valid_from_run": ["2026-11-27", "2026-11-27"],
        "applied_at": ["2026-11-27T10:05:00Z", "2026-11-27T10:05:00Z"],
        "ingested_at": ["2026-11-27T10:04:00Z", "2026-11-27T10:04:00Z"],
    }
    tbl1 = FakeTable("fx_raw.raw_sharadar_stocks", data=t1)
    tbl2 = FakeTable("fx_raw.raw_sharadar_stocks", data=t2)
    assert_table_contents_equal(tbl1, tbl2, table_name="fx_raw.raw_sharadar_stocks")


def test_assert_table_contents_equal_diff_business_value() -> None:
    t1 = {
        "permaticker": [10001],
        "close": [150.0],
        "valid_from_run": ["2026-11-27"],
        "applied_at": ["2026-11-27T10:00:00Z"],
    }
    t2 = {
        "permaticker": [10001],
        "close": [150.5],
        "valid_from_run": ["2026-11-27"],
        "applied_at": ["2026-11-27T10:00:00Z"],
    }
    tbl1 = FakeTable("fx_raw.raw_sharadar_stocks", data=t1)
    tbl2 = FakeTable("fx_raw.raw_sharadar_stocks", data=t2)
    with pytest.raises(RuntimeError, match="Lệch nội dung bảng 'fx_raw.raw_sharadar_stocks'"):
        assert_table_contents_equal(tbl1, tbl2, table_name="fx_raw.raw_sharadar_stocks")


def test_assert_table_contents_equal_diff_row_count() -> None:
    t1 = {"id": [1, 2], "val": ["a", "b"]}
    t2 = {"id": [1], "val": ["a"]}
    with pytest.raises(RuntimeError, match="số dòng trước=2, sau=1"):
        assert_table_contents_equal(t1, t2, table_name="test_tbl")


def test_assert_table_contents_equal_diff_columns() -> None:
    t1 = {"id": [1], "val": ["a"]}
    t2 = {"id": [1], "other": ["a"]}
    with pytest.raises(RuntimeError, match="tập cột khác nhau"):
        assert_table_contents_equal(t1, t2, table_name="test_tbl")


def test_execute_raw_crash_simulation() -> None:
    stocks_data = {
        "permaticker": [10001, 10002],
        "date": ["2026-11-27", "2026-11-27"],
        "close": [150.0, 250.0],
        "valid_from_run": ["2026-11-27", "2026-11-27"],
        "valid_to_run": [None, None],
        "attr_hash": ["h1", "h2"],
    }
    log_data_initial = {
        "target_table": ["fx_raw.raw_sharadar_stocks"],
        "run_date": ["2026-11-27"],
        "mode": ["incremental"],
        "rows_delivered": [2],
        "applied_at": ["2026-11-27T10:00:00Z"],
    }
    catalog = FakeCatalog(
        namespaces={"fx_raw": ["raw_sharadar_stocks", "raw_load_log"]},
        table_snapshots={"fx_raw.raw_sharadar_stocks": 100, "fx_raw.raw_load_log": 200},
        table_data={
            "fx_raw.raw_sharadar_stocks": stocks_data,
            "fx_raw.raw_load_log": log_data_initial,
        },
    )

    class CrashingRecoveryRunner:
        def __init__(self, cat: FakeCatalog):
            self.cat = cat
            self.executed_commands: list[list[str]] = []

        def __call__(self, cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
            self.executed_commands.append(cmd)
            stocks_tbl = self.cat.load_table("fx_raw.raw_sharadar_stocks")
            stocks_tbl._snapshot_id = 101
            stocks_tbl._data = stocks_data

            log_tbl = self.cat.load_table("fx_raw.raw_load_log")
            log_tbl._snapshot_id = 201
            log_tbl._data = {
                "target_table": ["fx_raw.raw_sharadar_stocks"],
                "run_date": ["2026-11-27"],
                "mode": ["incremental"],
                "rows_delivered": [2],
                "applied_at": ["2026-11-27T10:05:00Z"],
            }
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="OK", stderr="")

    runner = CrashingRecoveryRunner(catalog)

    res = execute_raw_crash_simulation(
        catalog=catalog,
        prefix="fx",
        landing_root="file:///workspace/landing",
        runner=runner,
    )
    assert res["status"] == "PASSED"
    assert res["verified_tables"] == 2
    log_tbl = catalog.load_table("fx_raw.raw_load_log")
    assert any("2026-11-27" in f for f in log_tbl.deleted_filters)


def test_execute_raw_crash_simulation_fails_on_undeleted_log() -> None:
    log_data = {
        "target_table": ["fx_raw.raw_sharadar_stocks"],
        "run_date": ["2026-11-27"],
        "mode": ["incremental"],
        "applied_at": ["2026-11-27T10:00:00Z"],
    }
    catalog = FakeCatalog(
        namespaces={"fx_raw": ["raw_load_log"]},
        table_data={"fx_raw.raw_load_log": log_data},
    )
    log_tbl = catalog.load_table("fx_raw.raw_load_log")
    log_tbl.delete = lambda f: None

    with pytest.raises(RuntimeError, match="vẫn còn 1 dòng với run_date = '2026-11-27' sau khi delete"):
        execute_raw_crash_simulation(
            catalog=catalog,
            prefix="fx",
            landing_root="file:///workspace/landing",
            runner=MockCommandRunner(),
        )


def test_execute_raw_crash_simulation_fails_on_content_mismatch() -> None:
    stocks_data = {
        "permaticker": [10001],
        "close": [150.0],
        "valid_from_run": ["2026-11-27"],
        "applied_at": ["2026-11-27T10:00:00Z"],
    }
    log_data = {
        "target_table": ["fx_raw.raw_sharadar_stocks"],
        "run_date": ["2026-11-27"],
        "mode": ["incremental"],
        "applied_at": ["2026-11-27T10:00:00Z"],
    }
    catalog = FakeCatalog(
        namespaces={"fx_raw": ["raw_sharadar_stocks", "raw_load_log"]},
        table_data={
            "fx_raw.raw_sharadar_stocks": stocks_data,
            "fx_raw.raw_load_log": log_data,
        },
    )

    def bad_runner(cmd, env):
        stocks = catalog.load_table("fx_raw.raw_sharadar_stocks")
        stocks._data = {
            "permaticker": [10001],
            "close": [999.0],
            "valid_from_run": ["2026-11-27"],
            "applied_at": ["2026-11-27T10:05:00Z"],
        }
        log = catalog.load_table("fx_raw.raw_load_log")
        log._data = log_data
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="OK", stderr="")

    with pytest.raises(RuntimeError, match="Lệch nội dung bảng 'fx_raw.raw_sharadar_stocks'"):
        execute_raw_crash_simulation(
            catalog=catalog,
            prefix="fx",
            landing_root="file:///workspace/landing",
            runner=bad_runner,
        )


def test_execute_rerun_decision_simulations() -> None:
    stocks_data = {
        "permaticker": [10001, 10002],
        "date": ["2026-11-27", "2026-11-27"],
        "close": [150.0, 250.0],
        "valid_from_run": ["2026-11-27", "2026-11-27"],
        "valid_to_run": [None, None],
        "attr_hash": ["h1", "h2"],
    }
    log_data = {
        "target_table": ["fx_raw.raw_sharadar_stocks"],
        "run_date": ["2026-11-27"],
        "mode": ["incremental"],
        "rows_delivered": [2],
        "applied_at": ["2026-11-27T10:00:00Z"],
    }
    catalog = FakeCatalog(
        namespaces={"fx_raw": ["raw_sharadar_stocks", "raw_load_log"]},
        table_snapshots={"fx_raw.raw_sharadar_stocks": 100, "fx_raw.raw_load_log": 200},
        table_data={
            "fx_raw.raw_sharadar_stocks": stocks_data,
            "fx_raw.raw_load_log": log_data,
        },
    )
    runner = MockCommandRunner(fail_for_commands=[])

    res = execute_rerun_decision_simulations(
        catalog=catalog,
        prefix="fx",
        landing_root="file:///workspace/landing",
        runner=runner,
    )
    assert res["rerun_r5"] == "PASSED"
    assert res["rerun_r3"] == "PASSED"

    r5_cmds = [cmd for cmd in runner.executed_commands if "2026-11-27" in " ".join(cmd)]
    assert len(r5_cmds) == 1 and "--force" not in r5_cmds[0]
    r3_cmds = [cmd for cmd in runner.executed_commands if "2026-11-22" in " ".join(cmd)]
    assert len(r3_cmds) == 1 and "--force" not in r3_cmds[0]


def test_execute_rerun_decision_simulations_fails_if_r3_rerun_errors() -> None:
    catalog = FakeCatalog(
        namespaces={"fx_raw": ["raw_sharadar_stocks", "raw_load_log"]},
        table_data={
            "fx_raw.raw_sharadar_stocks": {"permaticker": [10001], "close": [150.0]},
            "fx_raw.raw_load_log": {
                "target_table": ["fx_raw.raw_sharadar_stocks"],
                "run_date": ["2026-11-27"],
                "applied_at": ["2026-11-27T10:00:00Z"],
            },
        },
    )

    def runner(cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        if "2026-11-22" in " ".join(cmd):
            raise subprocess.CalledProcessError(returncode=1, cmd=cmd, output="boom")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="OK", stderr="")

    with pytest.raises(subprocess.CalledProcessError):
        execute_rerun_decision_simulations(
            catalog=catalog,
            prefix="fx",
            landing_root="file:///workspace/landing",
            runner=runner,
        )


def test_execute_rerun_decision_simulations_fails_on_duplicate_log() -> None:
    stocks_data = {
        "permaticker": [10001],
        "close": [150.0],
        "valid_from_run": ["2026-11-27"],
    }
    log_data = {
        "target_table": ["fx_raw.raw_sharadar_stocks"],
        "run_date": ["2026-11-27"],
        "mode": ["incremental"],
        "applied_at": ["2026-11-27T10:00:00Z"],
    }
    catalog = FakeCatalog(
        namespaces={"fx_raw": ["raw_sharadar_stocks", "raw_load_log"]},
        table_data={
            "fx_raw.raw_sharadar_stocks": stocks_data,
            "fx_raw.raw_load_log": log_data,
        },
    )

    class DuplicateLogRunner:
        def __init__(self, cat: FakeCatalog):
            self.cat = cat

        def __call__(self, cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
            if "2026-11-27" in " ".join(cmd):
                dup_log = {
                    "target_table": ["fx_raw.raw_sharadar_stocks", "fx_raw.raw_sharadar_stocks"],
                    "run_date": ["2026-11-27", "2026-11-27"],
                    "mode": ["incremental", "incremental"],
                    "applied_at": ["2026-11-27T10:00:00Z", "2026-11-27T10:05:00Z"],
                }
                self.cat._tables["fx_raw.raw_load_log"]._data = dup_log
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="OK", stderr="")
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="OK", stderr="")

    runner = DuplicateLogRunner(catalog)
    with pytest.raises(RuntimeError, match="không đúng một bộ dòng, bị nhân đôi hoặc thiếu"):
        execute_rerun_decision_simulations(
            catalog=catalog,
            prefix="fx",
            landing_root="file:///workspace/landing",
            runner=runner,
        )


def test_execute_rerun_decision_simulations_fails_on_content_mismatch() -> None:
    stocks_data = {
        "permaticker": [10001],
        "close": [150.0],
        "valid_from_run": ["2026-11-27"],
    }
    log_data = {
        "target_table": ["fx_raw.raw_sharadar_stocks"],
        "run_date": ["2026-11-27"],
        "mode": ["incremental"],
        "applied_at": ["2026-11-27T10:00:00Z"],
    }
    catalog = FakeCatalog(
        namespaces={"fx_raw": ["raw_sharadar_stocks", "raw_load_log"]},
        table_data={
            "fx_raw.raw_sharadar_stocks": stocks_data,
            "fx_raw.raw_load_log": log_data,
        },
    )

    class DataModifyingRunner:
        def __init__(self, cat: FakeCatalog):
            self.cat = cat

        def __call__(self, cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
            if "2026-11-27" in " ".join(cmd):
                mod_data = {
                    "permaticker": [10001],
                    "close": [999.0],
                    "valid_from_run": ["2026-11-27"],
                }
                self.cat._tables["fx_raw.raw_sharadar_stocks"]._data = mod_data
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="OK", stderr="")
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="OK", stderr="")

    runner = DataModifyingRunner(catalog)
    with pytest.raises(RuntimeError, match="Lệch nội dung bảng 'fx_raw.raw_sharadar_stocks'"):
        execute_rerun_decision_simulations(
            catalog=catalog,
            prefix="fx",
            landing_root="file:///workspace/landing",
            runner=runner,
        )


def _clashing_catalog(tmp_stocks: dict[str, list[Any]]) -> "FakeCatalog":
    return FakeCatalog(
        namespaces={"fx_raw": ["raw_sharadar_stocks", "raw_apply_intent"]},
        table_snapshots={"fx_raw.raw_sharadar_stocks": 100},
        table_data={
            "fx_raw.raw_sharadar_stocks": tmp_stocks,
            "fx_raw.raw_apply_intent": {"target_table": ["fx_raw.raw_other"]},
        },
    )


class _ClashingThenRecoverRunner:
    def __init__(self, catalog: "FakeCatalog", recovered: dict[str, list[Any]], close_intent: bool = True):
        self.catalog = catalog
        self.recovered = recovered
        self.close_intent = close_intent
        self.executed_commands: list[list[str]] = []

    def __call__(self, cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        self.executed_commands.append(cmd)
        stocks = self.catalog.load_table("fx_raw.raw_sharadar_stocks")
        intents = self.catalog.load_table("fx_raw.raw_apply_intent")
        if "fx_clashing" in " ".join(cmd):
            stocks._data = {"permaticker": [], "close": []}
            intents._data = {"target_table": ["fx_raw.raw_other", "fx_raw.raw_sharadar_stocks"]}
            raise subprocess.CalledProcessError(
                returncode=1, cmd=cmd, output="ContractViolation: same key, different content"
            )
        stocks._data = self.recovered
        if self.close_intent:
            intents._data = {"target_table": ["fx_raw.raw_other"]}
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="OK", stderr="")


def test_execute_clashing_keys_simulation(tmp_path: Path) -> None:
    stocks = {"permaticker": [10001], "close": [150.0]}
    catalog = _clashing_catalog(stocks)
    runner = _ClashingThenRecoverRunner(catalog, recovered=stocks)

    res = execute_clashing_keys_simulation(
        catalog=catalog,
        prefix="fx",
        landing_dir=tmp_path / "landing",
        runner=runner,
        landing_root="file:///workspace/landing",
    )
    assert res == {"clashing_keys_rejected": True, "recovered": True}
    assert len(runner.executed_commands) == 2
    assert "--force" not in runner.executed_commands[0]
    assert "file:///workspace/landing" in runner.executed_commands[1]


def test_execute_clashing_keys_simulation_fails_if_intent_not_closed(tmp_path: Path) -> None:
    stocks = {"permaticker": [10001], "close": [150.0]}
    catalog = _clashing_catalog(stocks)
    with pytest.raises(RuntimeError, match="không đóng ý định"):
        execute_clashing_keys_simulation(
            catalog=catalog,
            prefix="fx",
            landing_dir=tmp_path / "landing",
            runner=_ClashingThenRecoverRunner(catalog, recovered=stocks, close_intent=False),
            landing_root="file:///workspace/landing",
        )


def test_execute_clashing_keys_simulation_fails_if_not_recovered(tmp_path: Path) -> None:
    catalog = _clashing_catalog({"permaticker": [10001], "close": [150.0]})
    with pytest.raises(RuntimeError, match="Lệch nội dung bảng 'fx_raw.raw_sharadar_stocks'"):
        execute_clashing_keys_simulation(
            catalog=catalog,
            prefix="fx",
            landing_dir=tmp_path / "landing",
            runner=_ClashingThenRecoverRunner(catalog, recovered={"permaticker": [10001], "close": [999.0]}),
            landing_root="file:///workspace/landing",
        )


def test_execute_clashing_keys_simulation_fails_if_error_message_missing(tmp_path: Path) -> None:
    catalog = FakeCatalog(
        namespaces={"fx_raw": ["raw_sharadar_stocks"]},
        table_snapshots={"fx_raw.raw_sharadar_stocks": 100},
    )
    runner = MockCommandRunner(
        fail_for_commands=["--contract /workspace/contracts/raw/sharadar/raw_sharadar_stocks.schema.yaml"],
        fail_output="Generic failure without expected violation",
    )

    with pytest.raises(RuntimeError, match="same key, different content"):
        execute_clashing_keys_simulation(
            catalog=catalog,
            prefix="fx",
            landing_dir=tmp_path / "landing",
            runner=runner,
            landing_root="file:///workspace/landing",
        )


def test_execute_clashing_keys_simulation_fails_if_command_succeeds(tmp_path: Path) -> None:
    catalog = FakeCatalog(
        namespaces={"fx_raw": ["raw_sharadar_stocks"]},
        table_snapshots={"fx_raw.raw_sharadar_stocks": 100},
    )
    runner = MockCommandRunner(fail_for_commands=[])

    with pytest.raises(RuntimeError, match="Lệnh không bị báo lỗi!"):
        execute_clashing_keys_simulation(
            catalog=catalog,
            prefix="fx",
            landing_dir=tmp_path / "landing",
            runner=runner,
            landing_root="file:///workspace/landing",
        )


def test_default_command_runner_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.replay.run_replay import default_command_runner

    recorded_timeouts = []

    def mock_subprocess_run(cmd, **kwargs):
        timeout = kwargs.get("timeout")
        recorded_timeouts.append((cmd, timeout))
        if "timeout_trigger" in cmd:
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", mock_subprocess_run)

    default_command_runner(["docker", "compose", "run", "dbt", "build"])
    assert recorded_timeouts[-1][1] == 1800

    default_command_runner(["docker", "exec", "spark-master", "spark-submit", "foo.py"])
    assert recorded_timeouts[-1][1] == 1800

    default_command_runner(["python", "-m", "pipelines.modeling.stamp_build_id"])
    assert recorded_timeouts[-1][1] == 600

    with pytest.raises(TimeoutError, match="vượt quá thời gian chờ cho phép"):
        default_command_runner(["timeout_trigger"])


def test_build_stamp_command_uses_sys_executable() -> None:
    import sys
    from tests.replay.run_replay import build_stamp_command

    cmd = build_stamp_command(prefix="fx_test", applied_through="2026-11-06", run_date="2026-11-06")
    assert cmd[0] == sys.executable
    assert cmd[1:3] == ["-m", "pipelines.modeling.stamp_build_id"]
    assert "--curated-namespace" in cmd
    assert "fx_test_cur" in cmd


def test_symbol_to_security_id_mapping() -> None:
    from tests.replay.test_replay import _build_symbol_to_security_id_map

    listing_data = {
        "security_id": ["S001", "S002"],
        "symbol": ["FXA", "FXC_NEW"],
    }
    ident_data = {
        "security_id": ["S002", "S002", "S001"],
        "scheme": ["ticker", "ticker", "sharadar_permaticker"],
        "identifier_value": ["FXC", "FXC_NEW", "900001"],
    }

    catalog = FakeCatalog()
    catalog._tables["fx_std.std_ar_listing"] = FakeTable("fx_std.std_ar_listing", data=listing_data)
    catalog._tables["fx_std.std_pd_security_identifier"] = FakeTable("fx_std.std_pd_security_identifier", data=ident_data)

    sym_map = _build_symbol_to_security_id_map(catalog, "fx")
    assert sym_map["FXA"] == "S001"
    assert sym_map["FXC_NEW"] == "S002"
    assert sym_map["FXC"] == "S002"
    assert sym_map["900001"] == "S001"


def test_compare_expected_subset_with_symbol_map() -> None:
    import polars as pl
    from tests.replay.test_replay import _compare_expected_subset

    df = pl.DataFrame({
        "security_id": ["S_HASH_FXA", "S_HASH_FXC"],
        "trade_date": ["2026-11-06", "2026-11-06"],
        "raw_close": [100.0, 50.0],
    })

    expected_rows = [
        {"security_id": "FXA", "trade_date": "2026-11-06", "raw_close": "100.0"},
        {"security_id": "FXC", "trade_date": "2026-11-06", "raw_close": "50.0"},
    ]

    sym_map = {"FXA": "S_HASH_FXA", "FXC": "S_HASH_FXC"}
    _compare_expected_subset(
        df=df,
        expected_rows=expected_rows,
        key_cols=["security_id", "trade_date"],
        symbol_map=sym_map,
        table_name="std_tx_daily_price_bar",
    )


def test_compare_expected_subset_asserts_missing_column() -> None:
    import polars as pl
    from tests.replay.test_replay import _compare_expected_subset

    df = pl.DataFrame({
        "security_id": ["S001"],
        "trade_date": ["2026-11-06"],
    })
    expected_rows = [
        {"security_id": "S001", "trade_date": "2026-11-06", "nonexistent_col": "123"},
    ]

    with pytest.raises(AssertionError, match="Thiếu cột 'nonexistent_col'"):
        _compare_expected_subset(
            df=df,
            expected_rows=expected_rows,
            key_cols=["security_id", "trade_date"],
            table_name="mock_table",
        )


def test_session_teardown_cleans_namespaces_and_warehouse(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.replay.conftest import replay_execution

    dropped_namespaces = []
    minio_rm_calls = []
    deleted_landing_prefixes = []

    def mock_drop(catalog, ns, rm_runner=None):
        dropped_namespaces.append(ns)
        if rm_runner:
            minio_rm_calls.append(ns)

    monkeypatch.setattr("tests.replay.run_replay.drop_fixture_namespace", mock_drop)
    monkeypatch.setattr(
        "tests.replay.run_replay.delete_fixture_landing_prefix",
        lambda p, **kw: deleted_landing_prefixes.append(p),
    )
    monkeypatch.setattr("tests.replay.conftest.run_stepwise", lambda **kwargs: {"runs": {}})
    monkeypatch.setattr("tests.replay.conftest.run_replay", lambda **kwargs: {})

    catalog = FakeCatalog()

    monkeypatch.delenv("REPLAY_KEEP", raising=False)
    gen = replay_execution.__wrapped__(None, catalog)
    res = next(gen)
    assert "stepwise" in res
    try:
        next(gen)
    except StopIteration:
        pass

    assert "fx_raw" in dropped_namespaces
    assert "fx_std" in dropped_namespaces
    assert "fx_cur" in dropped_namespaces
    assert "fx2_raw" in dropped_namespaces
    assert len(minio_rm_calls) == 6
    assert "fixture-landing/fx" in deleted_landing_prefixes
    assert "fixture-landing/fx2" in deleted_landing_prefixes

    dropped_namespaces.clear()
    deleted_landing_prefixes.clear()
    monkeypatch.setenv("REPLAY_KEEP", "1")
    gen2 = replay_execution.__wrapped__(None, catalog)
    next(gen2)
    try:
        next(gen2)
    except StopIteration:
        pass
    assert len(dropped_namespaces) == 0
    assert len(deleted_landing_prefixes) == 0


def test_delete_fixture_landing_prefix_security() -> None:
    fake_s3 = FakeS3Client()

    for forbidden in ["", "   ", "landing/", "landing", "warehouse/", "warehouse", "production/", "raw/fx"]:
        with pytest.raises(ValueError, match="từ chối xoá"):
            delete_fixture_landing_prefix(forbidden, s3_client=fake_s3)

    fake_s3.objects["lakehouse"] = {
        "fixture-landing/fx/sharadar/stocks/dt=2026-11-06/page-0.csv": b"1",
        "fixture-landing/fx/sharadar/stocks/dt=2026-11-06/_SUCCESS.json": b"2",
        "fixture-landing/fx2/sharadar/stocks/dt=2026-11-06/page-0.csv": b"3",
    }

    deleted_fx = delete_fixture_landing_prefix("fixture-landing/fx", bucket="lakehouse", s3_client=fake_s3)
    assert deleted_fx == 2
    assert "fixture-landing/fx/sharadar/stocks/dt=2026-11-06/page-0.csv" not in fake_s3.objects["lakehouse"]
    assert "fixture-landing/fx2/sharadar/stocks/dt=2026-11-06/page-0.csv" in fake_s3.objects["lakehouse"]

    deleted_fx2 = delete_fixture_landing_prefix("fixture-landing/fx2/", bucket="lakehouse", s3_client=fake_s3)
    assert deleted_fx2 == 1
    assert "fixture-landing/fx2/sharadar/stocks/dt=2026-11-06/page-0.csv" not in fake_s3.objects["lakehouse"]


def test_upload_run_landing_to_minio_order_and_path(tmp_path: Path) -> None:
    from tests.replay.build_landing import build_all_landing

    fake_s3 = FakeS3Client()
    landing_dir = tmp_path / "landing"
    build_all_landing(landing_dir, runs=[RUN_R0])

    uploaded_keys = upload_run_landing_to_minio(
        landing_dir=landing_dir,
        run_spec=RUN_R0,
        ns_prefix="fx",
        bucket="lakehouse",
        s3_client=fake_s3,
    )

    assert len(uploaded_keys) > 0
    for k in uploaded_keys:
        assert k.startswith("fixture-landing/fx/")

    success_keys = [k for k in uploaded_keys if k.endswith("_SUCCESS.json")]
    assert len(success_keys) > 0
    for sk in success_keys:
        endpoint_dir = sk.rsplit("/", 1)[0]
        endpoint_files = [k for k in uploaded_keys if k.startswith(endpoint_dir)]
        assert endpoint_files[-1] == sk, f"_SUCCESS.json ({sk}) không phải là file cuối cùng được upload của {endpoint_dir}"


def _correction_catalog(rows_delivered: int) -> "FakeCatalog":
    return FakeCatalog(
        namespaces={"fx_corr_corr_raw": ["raw_load_log"]},
        table_data={
            "fx_corr_corr_raw.raw_load_log": {
                "target_table": ["fx_corr_corr_raw.raw_sharadar_stocks"],
                "run_date": ["2026-11-25"],
                "mode": ["correction"],
                "rows_delivered": [rows_delivered],
            },
        },
    )


def test_execute_correction_landing_simulation(tmp_path: Path) -> None:
    from tests.replay.run_replay import build_all_landing, execute_correction_landing_simulation
    from tests.replay.scenario import RUN_R4_CORRECTION

    landing = tmp_path / "landing_corr"
    build_all_landing(landing, runs=[RUN_R4_CORRECTION])
    delivered = len(RUN_R4_CORRECTION.deliveries[("sharadar", "stocks")])
    runner = MockCommandRunner(fail_for_commands=[])

    res = execute_correction_landing_simulation(
        catalog=_correction_catalog(delivered),
        prefix="fx_corr",
        landing_path=landing,
        runner=runner,
        s3_client=mock.MagicMock(),
    )
    assert res == {"correction_applied": True}
    assert "fx_corr_corr_raw" in " ".join(runner.executed_commands[0])

    with pytest.raises(RuntimeError, match="đúng một dòng stocks"):
        execute_correction_landing_simulation(
            catalog=_correction_catalog(delivered + 1),
            prefix="fx_corr",
            landing_path=landing,
            runner=MockCommandRunner(fail_for_commands=[]),
            s3_client=mock.MagicMock(),
        )


def test_compare_two_dataframes_with_tolerance_key_sorting() -> None:
    import datetime as dt
    import polars as pl
    from tests.replay.test_replay import _compare_two_dataframes_with_tolerance

    d1 = dt.date(2026, 11, 1)
    d2 = dt.date(2026, 11, 2)

    df_step = pl.DataFrame({
        "date": [d1, d1],
        "security_id": ["S1", "S2"],
        "val": [10.0000000001, 10.0],
    })
    df_rep = pl.DataFrame({
        "date": [d1, d1],
        "security_id": ["S1", "S2"],
        "val": [10.0, 10.0000000001],
    })
    _compare_two_dataframes_with_tolerance(df_step, df_rep, table_name="fx_cur.curated_fields_price_daily")

    df_macro1 = pl.DataFrame({
        "date": [d1, d2],
        "rate": [5.25, 4.15],
    })
    df_macro2 = pl.DataFrame({
        "date": [d2, d1],
        "rate": [4.15, 5.25],
    })
    _compare_two_dataframes_with_tolerance(df_macro1, df_macro2, table_name="fx_cur.curated_macro_daily")

    df_rep_diff_key = pl.DataFrame({
        "date": [d1, d1],
        "security_id": ["S1", "S3"],
        "val": [10.0, 10.0],
    })
    with pytest.raises(AssertionError, match="Tập khoá.*khác nhau"):
        _compare_two_dataframes_with_tolerance(df_step, df_rep_diff_key, table_name="fx_cur.curated_fields_price_daily")

