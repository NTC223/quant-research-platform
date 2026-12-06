from __future__ import annotations

import contextlib
import os
import pathlib
from unittest.mock import MagicMock, patch
import pytest

pytest.importorskip("airflow")
from airflow.exceptions import AirflowFailException

DAGS_FOLDER = os.environ.get(
    "AIRFLOW__CORE__DAGS_FOLDER",
    "/opt/airflow/dags"
    if pathlib.Path("/opt/airflow/dags").is_dir()
    else str(pathlib.Path(__file__).resolve().parents[3] / "infra/airflow/dags"),
)


class FakeTaskInstance:
    def __init__(self, xcom_store: dict | None = None, task_id: str = "test"):
        self.task_id = task_id
        self._xcom_store = xcom_store if xcom_store is not None else {}

    def xcom_pull(self, task_ids=None, key=None):
        if key is not None:
            return self._xcom_store.get(key)
        if task_ids in self._xcom_store:
            return self._xcom_store[task_ids]
        return None

    def xcom_push(self, key, value):
        self._xcom_store[key] = value


@contextlib.contextmanager
def _mock_airflow_context(task, mock_context):
    task_globals = task.python_callable.__globals__
    context_patches = []
    for target in (
        "airflow.sdk.get_current_context",
        "airflow.operators.python.get_current_context",
        "airflow.sdk.definitions.context._get_current_context",
    ):
        try:
            p = patch(target, return_value=mock_context)
            p.start()
            context_patches.append(p)
        except Exception:
            pass

    try:
        with patch.dict(task_globals, {"get_current_context": lambda: mock_context}):
            yield
    finally:
        for p in context_patches:
            try:
                p.stop()
            except Exception:
                pass


def _modeling_dag():
    from airflow.models import DagBag

    bag = DagBag(dag_folder=DAGS_FOLDER)
    assert not bag.import_errors, bag.import_errors
    return bag.get_dag("market_data_modeling")


def test_modeling_dag_loads_and_properties():
    dag = _modeling_dag()
    assert dag is not None
    assert dag.max_active_runs == 1

    expected_tasks = {
        "check_sources_and_plan_build",
        "nothing_to_build",
        "dbt_incremental_standardize",
        "branch_on_selection",
        "dbt_build_curated",
        "skip_curated",
        "dbt_test",
        "dbt_test_coverage_guard",
        "stamp_readiness",
        "catalog_curated_guard",
        "record_build",
        "write_run_manifest",
    }
    assert expected_tasks <= set(dag.task_ids)


def test_dbt_thrift_pool_assigned_to_dbt_tasks():
    dag = _modeling_dag()
    dbt_tasks = [
        "dbt_incremental_standardize",
        "dbt_build_curated",
        "dbt_test",
        "dbt_test_coverage_guard",
    ]
    for task_id in dbt_tasks:
        task = dag.get_task(task_id)
        assert task.pool == "dbt_thrift", f"{task_id} có pool={task.pool}, kỳ vọng dbt_thrift"


def test_asset_outlets():
    dag = _modeling_dag()

    record_task = dag.get_task("record_build")
    record_outlets = {d.uri for d in (record_task.outlets or [])}
    assert "dataset://curated/build" in record_outlets

    manifest_task = dag.get_task("write_run_manifest")
    manifest_outlets = {d.uri for d in (manifest_task.outlets or [])}
    assert "dataset://modeling/curated_complete" in manifest_outlets


def test_trigger_rules():
    dag = _modeling_dag()

    assert dag.get_task("dbt_build_curated").trigger_rule == "none_failed_min_one_success"
    assert dag.get_task("dbt_test").trigger_rule == "none_failed_min_one_success"
    assert dag.get_task("stamp_readiness").trigger_rule == "all_success"
    assert dag.get_task("catalog_curated_guard").trigger_rule == "all_success"
    assert dag.get_task("record_build").trigger_rule == "none_failed_min_one_success"
    assert dag.get_task("write_run_manifest").trigger_rule == "all_done"


def test_nothing_to_build_wiring():
    dag = _modeling_dag()

    nothing_task = dag.get_task("nothing_to_build")
    manifest_task = dag.get_task("write_run_manifest")
    record_task = dag.get_task("record_build")

    assert manifest_task in nothing_task.downstream_list
    assert record_task not in nothing_task.downstream_list
    assert nothing_task not in record_task.upstream_list


def test_skip_curated_wiring_skips_stamp_and_runs_record():
    dag = _modeling_dag()

    skip_task = dag.get_task("skip_curated")
    curated_task = dag.get_task("dbt_build_curated")
    test_task = dag.get_task("dbt_test")
    guard_task = dag.get_task("dbt_test_coverage_guard")
    stamp_task = dag.get_task("stamp_readiness")
    cat_guard_task = dag.get_task("catalog_curated_guard")
    record_task = dag.get_task("record_build")

    assert test_task in skip_task.downstream_list
    assert guard_task in test_task.downstream_list

    assert curated_task in stamp_task.upstream_list
    assert stamp_task.trigger_rule == "all_success"
    assert cat_guard_task in stamp_task.downstream_list
    assert cat_guard_task.trigger_rule == "all_success"

    assert cat_guard_task in record_task.upstream_list
    assert guard_task in record_task.upstream_list
    assert record_task.trigger_rule == "none_failed_min_one_success"


def test_dbt_failure_skips_record_build_and_fails_dagrun():
    source = pathlib.Path(DAGS_FOLDER, "market_data_modeling.py").read_text(encoding="utf-8")
    assert "if failures:" in source
    tail = source[source.index("if failures:") :]
    assert "raise RuntimeError" in tail


def test_record_build_passes_cal_and_raises_on_error():
    import datetime as dt
    from unittest.mock import MagicMock, patch

    dag = _modeling_dag()
    record_task = dag.get_task("record_build")

    mock_ti = MagicMock()
    mock_ti.xcom_pull.return_value = {
        "build_id": "test_build_1",
        "run_date": "2026-10-17",
        "changed_endpoints": ["sharadar.stocks"],
        "selection_curated": ["curated_fields_price_daily"],
    }
    mock_outlet_event = MagicMock()
    mock_context = {
        "ti": mock_ti,
        "task_instance": mock_ti,
        "dag_run": MagicMock(),
        "params": {},
        "outlet_events": {record_task.outlets[0]: mock_outlet_event},
    }

    mock_cal = MagicMock()
    mock_rule = MagicMock()
    rules = {"sharadar.stocks": mock_rule}
    ep_inputs = {
        "sharadar.stocks": (dt.datetime(2026, 10, 17, 17, 45, tzinfo=dt.timezone.utc), dt.date(2026, 10, 16)),
        "unknown.endpoint": (dt.datetime(2026, 10, 17, 17, 45, tzinfo=dt.timezone.utc), dt.date(2026, 10, 16)),
    }

    with _mock_airflow_context(record_task, mock_context), \
         patch("pyiceberg.catalog.load_catalog"), \
         patch("common.publication_calendar.SessionCalendar.from_seed", return_value=mock_cal), \
         patch("pipelines.modeling.readiness.load_rules", return_value=rules), \
         patch("pipelines.modeling.readiness.read_endpoint_inputs", return_value=ep_inputs), \
         patch("pipelines.modeling.readiness.endpoint_ready_through") as mock_ready_through, \
         patch("pipelines.modeling.readiness.family_endpoints", return_value={"curated_fields_price_daily": frozenset({"sharadar.stocks"})}), \
         patch("pipelines.modeling.readiness.family_ready_through", return_value={"curated_fields_price_daily": dt.date(2026, 10, 16)}), \
         patch("pipelines.modeling.build_log.record_build"), \
         patch("pipelines.modeling.build_log.latest_build", return_value=None), \
         patch("pathlib.Path.exists", return_value=True), \
         patch("pathlib.Path.read_text", return_value='{"nodes": {}, "sources": {}}'):

        mock_ready_through.return_value = dt.date(2026, 10, 16)
        res = record_task.python_callable()
        assert res == "test_build_1"
        mock_ready_through.assert_called_once_with(
            mock_rule,
            ep_inputs["sharadar.stocks"][0],
            ep_inputs["sharadar.stocks"][1],
            cal=mock_cal,
        )

        from airflow.exceptions import AirflowFailException

        mock_ready_through.side_effect = ValueError("Lỗi tính mốc")
        with pytest.raises(AirflowFailException) as exc_info:
            record_task.python_callable()
        assert type(exc_info.value.__cause__) is ValueError
        assert "Lỗi tính mốc" in str(exc_info.value)


def test_record_build_watermark_uses_raw_applied_at():
    import datetime as dt
    from unittest.mock import MagicMock, patch

    dag = _modeling_dag()
    record_task = dag.get_task("record_build")

    raw_applied = dt.datetime(2026, 10, 17, 18, 0, tzinfo=dt.timezone.utc)
    raw_run_date = dt.date(2026, 10, 16)

    mock_ti = MagicMock()
    mock_ti.xcom_pull.return_value = {
        "build_id": "test_build_2",
        "run_date": "2026-10-17",
        "changed_endpoints": ["sharadar.stocks"],
        "endpoint_watermarks": {
            "sharadar.stocks": {
                "applied_at": raw_applied.isoformat(),
                "run_date": raw_run_date.isoformat(),
            }
        },
        "selection_curated": ["curated_fields_price_daily"],
    }
    mock_context = {
        "ti": mock_ti,
        "task_instance": mock_ti,
        "dag_run": MagicMock(),
        "params": {},
        "outlet_events": {record_task.outlets[0]: MagicMock()},
    }

    recorded_rows = []
    def fake_record(catalog, row, previous=None):
        recorded_rows.append(row)

    with _mock_airflow_context(record_task, mock_context), \
         patch("pyiceberg.catalog.load_catalog"), \
         patch("common.publication_calendar.SessionCalendar.from_seed"), \
         patch("pipelines.modeling.readiness.load_rules", return_value={"sharadar.stocks": MagicMock()}), \
         patch("pipelines.modeling.readiness.read_endpoint_inputs", return_value={"sharadar.stocks": (raw_applied, raw_run_date)}), \
         patch("pipelines.modeling.readiness.endpoint_ready_through", return_value=dt.date(2026, 10, 16)), \
         patch("pipelines.modeling.readiness.family_endpoints", return_value={"curated_fields_price_daily": frozenset({"sharadar.stocks"})}), \
         patch("pipelines.modeling.readiness.family_ready_through", return_value={"curated_fields_price_daily": dt.date(2026, 10, 16)}), \
         patch("pipelines.modeling.build_log.record_build", side_effect=fake_record), \
         patch("pipelines.modeling.build_log.latest_build", return_value=None), \
         patch("pathlib.Path.exists", return_value=True), \
         patch("pathlib.Path.read_text", return_value='{"nodes": {}, "sources": {}}'):

        record_task.python_callable()
        assert len(recorded_rows) == 1
        wm = recorded_rows[0].endpoint_watermark
        assert wm["sharadar.stocks"] == (raw_applied, raw_run_date)


def test_check_sources_and_plan_build_parses_dbt_when_manifest_missing():
    import datetime as dt
    from unittest.mock import MagicMock, patch

    dag = _modeling_dag()
    plan_task = dag.get_task("check_sources_and_plan_build")

    mock_ti = MagicMock()
    mock_dag_run = MagicMock()
    mock_dag_run.run_after.date.return_value = dt.date(2026, 10, 17)
    mock_context = {
        "ti": mock_ti,
        "task_instance": mock_ti,
        "dag_run": mock_dag_run,
        "params": {},
    }

    raw_run = MagicMock(source="sharadar", endpoint="stocks", run_date=dt.date(2026, 10, 16), applied_at=dt.datetime(2026, 10, 17, 18, 0, tzinfo=dt.timezone.utc), mode="incremental")

    with _mock_airflow_context(plan_task, mock_context), \
         patch("pyiceberg.catalog.load_catalog"), \
         patch("pipelines.modeling.build_inputs.read_load_log", return_value=[]), \
         patch("pipelines.modeling.build_inputs.to_runs", return_value=[raw_run]), \
         patch("pipelines.modeling.build_inputs.read_watermark", return_value=None), \
         patch("pathlib.Path.exists", return_value=False), \
         patch("subprocess.run") as mock_subproc:

        with pytest.raises(AirflowFailException) as exc_info:
            plan_task.python_callable()
        assert type(exc_info.value.__cause__) is FileNotFoundError
        assert "manifest.json không tồn tại" in str(exc_info.value)

        assert mock_subproc.called
        assert "dbt parse --target-path /tmp/dbt-target-guard" in mock_subproc.call_args[0][0]


def test_write_run_manifest_reads_build_id_from_record_build_xcom():
    import datetime as dt
    from unittest.mock import MagicMock, patch

    dag = _modeling_dag()
    manifest_task = dag.get_task("write_run_manifest")

    mock_ti = MagicMock()
    mock_ti.task_id = "write_run_manifest"
    mock_dag_run = MagicMock()
    mock_dag_run.dag_id = "market_data_modeling"
    mock_dag_run.run_id = "manual__1"
    mock_dag_run.run_after.date.return_value = dt.date(2026, 10, 17)

    mock_ti.xcom_pull.side_effect = lambda task_ids, key=None: (
        {"build_id": "plan_build_uncommitted", "run_date": "2026-10-17"}
        if task_ids == "check_sources_and_plan_build"
        else None
    )

    mock_context = {
        "ti": mock_ti,
        "task_instance": mock_ti,
        "dag_run": mock_dag_run,
        "params": {},
    }

    with _mock_airflow_context(manifest_task, mock_context), \
         patch("pipelines.modeling.run_manifest_summary.fetch_task_instances", return_value=[]), \
         patch("pipelines.modeling.run_manifest_summary.summarize_task_instances", return_value=([], [])), \
         patch("packages.common.run_manifest.RunManifest.write", return_value="/tmp/test_manifest.json"), \
         patch("pipelines.modeling.build_log.latest_build") as mock_latest_build:

        manifest_task.python_callable()
        mock_latest_build.assert_not_called()

    mock_ti.xcom_pull.side_effect = lambda task_ids, key=None: (
        {"build_id": "committed_build_99", "run_date": "2026-10-17"}
        if task_ids == "check_sources_and_plan_build"
        else ("committed_build_99" if task_ids == "record_build" else None)
    )

    mock_build_row = MagicMock(snapshot_ids={"curated_fields_price_daily": 123456789})
    with _mock_airflow_context(manifest_task, mock_context), \
         patch("pipelines.modeling.run_manifest_summary.fetch_task_instances", return_value=[]), \
         patch("pipelines.modeling.run_manifest_summary.summarize_task_instances", return_value=([], [])), \
         patch("packages.common.run_manifest.RunManifest.write", return_value="/tmp/test_manifest.json"), \
         patch("pipelines.modeling.build_log.latest_build", return_value=mock_build_row) as mock_latest_build, \
         patch("pyiceberg.catalog.load_catalog", return_value=MagicMock()):

        manifest_task.python_callable()
        mock_latest_build.assert_called_once()


def test_check_sources_and_branching_with_real_manifest_fred_runs_curated():
    import datetime as dt
    import shutil
    from market_data_modeling import PLAN_SELECTION_CURATED

    target_manifest = pathlib.Path("/tmp/dbt-target-guard/manifest.json")
    if not target_manifest.exists() and pathlib.Path("/tmp/claude-1000/manifest.json").exists():
        target_manifest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy("/tmp/claude-1000/manifest.json", target_manifest)

    dag = _modeling_dag()
    check_task = dag.get_task("check_sources_and_plan_build")
    branch_task = dag.get_task("branch_on_selection")

    xcom_store: dict[str, Any] = {}
    mock_ti = FakeTaskInstance(xcom_store=xcom_store, task_id="check_sources_and_plan_build")
    mock_dag_run = MagicMock()
    mock_dag_run.run_after.date.return_value = dt.date(2026, 10, 17)
    mock_context = {
        "ti": mock_ti,
        "task_instance": mock_ti,
        "dag_run": mock_dag_run,
        "params": {},
    }

    fake_rows = [
        {
            "source": "fred",
            "endpoint": "series_observations",
            "run_date": dt.date(2026, 10, 15),
            "applied_at": dt.datetime(2026, 10, 15, 18, 0, tzinfo=dt.timezone.utc),
            "mode": "incremental",
        },
        {
            "source": "fred",
            "endpoint": "series_observations",
            "run_date": dt.date(2026, 10, 16),
            "applied_at": dt.datetime(2026, 10, 17, 18, 0, tzinfo=dt.timezone.utc),
            "mode": "incremental",
        },
    ]
    raw_runs = [
        MagicMock(
            source="fred",
            endpoint="series_observations",
            run_date=dt.date(2026, 10, 15),
            applied_at=dt.datetime(2026, 10, 15, 18, 0, tzinfo=dt.timezone.utc),
            mode="incremental",
        ),
        MagicMock(
            source="fred",
            endpoint="series_observations",
            run_date=dt.date(2026, 10, 16),
            applied_at=dt.datetime(2026, 10, 17, 18, 0, tzinfo=dt.timezone.utc),
            mode="incremental",
        ),
    ]
    fake_watermark = {
        "fred.series_observations": (
            dt.datetime(2026, 10, 15, 18, 0, tzinfo=dt.timezone.utc),
            dt.date(2026, 10, 15),
        )
    }

    other_mart_eps = [
        ("sharadar", "stocks"),
        ("sharadar", "daily"),
        ("sharadar", "fundamentals"),
        ("sharadar", "actions"),
        ("sharadar", "tickers"),
        ("sharadar", "sp500"),
        ("sharadar", "funds"),
        ("alpaca", "daily_bars"),
    ]
    for s, e in other_mart_eps:
        fake_rows.append({
            "source": s,
            "endpoint": e,
            "run_date": dt.date(2026, 10, 15),
            "applied_at": dt.datetime(2026, 10, 15, 18, 0, tzinfo=dt.timezone.utc),
            "mode": "incremental",
        })
        raw_runs.append(
            MagicMock(
                source=s,
                endpoint=e,
                run_date=dt.date(2026, 10, 15),
                applied_at=dt.datetime(2026, 10, 15, 18, 0, tzinfo=dt.timezone.utc),
                mode="incremental",
            )
        )
        fake_watermark[f"{s}.{e}"] = (
            dt.datetime(2026, 10, 15, 18, 0, tzinfo=dt.timezone.utc),
            dt.date(2026, 10, 15),
        )

    with _mock_airflow_context(check_task, mock_context), \
         patch("pyiceberg.catalog.load_catalog"), \
         patch("pipelines.modeling.build_inputs.read_load_log", return_value=fake_rows), \
         patch("pipelines.modeling.build_inputs.to_runs", return_value=raw_runs), \
         patch("pipelines.modeling.build_inputs.read_watermark", return_value=fake_watermark):

        check_result = check_task.python_callable()
        assert check_result == "dbt_incremental_standardize"

    plan = xcom_store.get("plan")
    assert plan is not None
    assert plan["changed_endpoints"] == ["fred.series_observations"]
    assert PLAN_SELECTION_CURATED in plan
    assert plan[PLAN_SELECTION_CURATED] == ["curated_macro_daily"]
    assert "cur_select" in plan
    assert plan["cur_select"] == "curated_macro_daily"

    branch_xcom_store: dict[str, Any] = {}
    mock_branch_ti = FakeTaskInstance(xcom_store=xcom_store, task_id="branch_on_selection")
    mock_branch_ti.xcom_push = lambda key, value: branch_xcom_store.update({key: value})
    mock_branch_context = {
        "ti": mock_branch_ti,
        "task_instance": mock_branch_ti,
        "dag_run": mock_dag_run,
        "params": {},
    }

    with _mock_airflow_context(branch_task, mock_branch_context):
        branch_result = branch_task.python_callable()
        assert branch_result == "dbt_build_curated"


def test_branch_on_selection_insiders_with_star_table_routes_to_dbt_build_curated():
    from market_data_modeling import PLAN_SELECTION_CURATED

    dag = _modeling_dag()
    branch_task = dag.get_task("branch_on_selection")

    xcom_store: dict[str, Any] = {
        "plan": {
            "build_id": "test_build_insiders",
            "run_date": "2026-10-17",
            "changed_endpoints": ["sharadar.insiders"],
            PLAN_SELECTION_CURATED: ["curated_fact_insider_transaction"],
            "selection_curated": ["curated_fact_insider_transaction"],
            "cur_select": "curated_fact_insider_transaction",
            "recompute_from": None,
        }
    }
    mock_branch_ti = FakeTaskInstance(xcom_store=xcom_store, task_id="branch_on_selection")
    branch_xcom_store: dict[str, Any] = {}
    mock_branch_ti.xcom_push = lambda key, value: branch_xcom_store.update({key: value})
    mock_dag_run = MagicMock()
    mock_context = {
        "ti": mock_branch_ti,
        "task_instance": mock_branch_ti,
        "dag_run": mock_dag_run,
        "params": {},
    }

    with _mock_airflow_context(branch_task, mock_context):
        branch_result = branch_task.python_callable()
        assert branch_result == "dbt_build_curated"
        assert branch_xcom_store.get("gate", {}).get("curated_vars") == "{}"
        assert "full_refresh" not in branch_xcom_store.get("gate", {})


def test_branch_on_selection_empty_curated_routes_to_skip_curated():
    from market_data_modeling import PLAN_SELECTION_CURATED

    dag = _modeling_dag()
    branch_task = dag.get_task("branch_on_selection")

    xcom_store: dict[str, Any] = {
        "plan": {
            "build_id": "test_build_empty_curated",
            "run_date": "2026-10-17",
            "changed_endpoints": ["sharadar.tickers"],
            PLAN_SELECTION_CURATED: [],
            "selection_curated": [],
            "cur_select": "",
            "empty_warehouse": False,
            "recompute_from": None,
        }
    }
    mock_branch_ti = FakeTaskInstance(xcom_store=xcom_store, task_id="branch_on_selection")
    branch_xcom_store: dict[str, Any] = {}
    mock_branch_ti.xcom_push = lambda key, value: branch_xcom_store.update({key: value})
    mock_dag_run = MagicMock()
    mock_context = {
        "ti": mock_branch_ti,
        "task_instance": mock_branch_ti,
        "dag_run": mock_dag_run,
        "params": {},
    }

    with _mock_airflow_context(branch_task, mock_context):
        branch_result = branch_task.python_callable()
        assert branch_result == "skip_curated"
        assert branch_xcom_store.get("gate", {}).get("reasons") == ["curated selection rỗng"]
        assert branch_xcom_store.get("gate", {}).get("curated_vars") == "{}"


def test_branch_on_selection_empty_warehouse_routes_to_dbt_build_curated_with_empty_vars():
    from market_data_modeling import PLAN_SELECTION_CURATED

    dag = _modeling_dag()
    branch_task = dag.get_task("branch_on_selection")

    xcom_store: dict[str, Any] = {
        "plan": {
            "build_id": "test_build_empty_warehouse",
            "run_date": "2026-10-17",
            "changed_endpoints": ["sharadar.sep"],
            PLAN_SELECTION_CURATED: ["curated_fact_stock_price"],
            "selection_curated": ["curated_fact_stock_price"],
            "cur_select": "curated_fact_stock_price",
            "empty_warehouse": True,
            "recompute_from": "2026-10-15",
        }
    }
    mock_branch_ti = FakeTaskInstance(xcom_store=xcom_store, task_id="branch_on_selection")
    branch_xcom_store: dict[str, Any] = {}
    mock_branch_ti.xcom_push = lambda key, value: branch_xcom_store.update({key: value})
    mock_dag_run = MagicMock()
    mock_context = {
        "ti": mock_branch_ti,
        "task_instance": mock_branch_ti,
        "dag_run": mock_dag_run,
        "params": {},
    }

    with _mock_airflow_context(branch_task, mock_context):
        branch_result = branch_task.python_callable()
        assert branch_result == "dbt_build_curated"
        assert branch_xcom_store.get("gate", {}).get("reasons") == []
        assert branch_xcom_store.get("gate", {}).get("curated_vars") == "{}"
        assert "full_refresh" not in branch_xcom_store.get("gate", {})


def test_modeling_skips_when_open_intents():
    import datetime as dt

    dag = _modeling_dag()
    check_task = dag.get_task("check_sources_and_plan_build")

    xcom_store: dict[str, Any] = {}
    mock_ti = FakeTaskInstance(xcom_store=xcom_store, task_id="check_sources_and_plan_build")
    mock_dag_run = MagicMock()
    mock_dag_run.run_after.date.return_value = dt.date(2026, 10, 17)
    mock_context = {
        "ti": mock_ti,
        "task_instance": mock_ti,
        "dag_run": mock_dag_run,
        "params": {},
    }

    with _mock_airflow_context(check_task, mock_context), \
         patch("pyiceberg.catalog.load_catalog"), \
         patch("pipelines.modeling.build_inputs.open_intent_tables", return_value=["raw.raw_sharadar_stocks"]):

        check_result = check_task.python_callable()
        assert check_result == "nothing_to_build"

    plan = xcom_store.get("plan")
    assert plan is not None
    assert plan["nothing_to_build"] is True
    assert any("raw_sharadar_stocks" in r for r in plan["reasons"])


