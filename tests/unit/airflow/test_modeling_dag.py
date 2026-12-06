import pytest

pytest.importorskip("airflow")

DAGS_FOLDER = "/opt/airflow/dags"


def _modeling_dag():
    from airflow.models import DagBag

    return DagBag(DAGS_FOLDER).dags["market_data_modeling"]


def _modeling_source() -> str:
    import pathlib

    return pathlib.Path(DAGS_FOLDER, "market_data_modeling.py").read_text(encoding="utf-8")


def test_a_failed_curated_build_makes_the_dag_run_fail():
    source = _modeling_source()

    assert "if failures:" in source, "write_run_manifest không kiểm tra failures trước khi kết thúc"
    tail = source[source.index("if failures:") :]
    assert "raise RuntimeError" in tail, "có kiểm tra failures nhưng không re-raise -> DagRun vẫn xanh"


def test_the_manifest_is_written_before_the_re_raise():
    source = _modeling_source()

    assert source.index("manifest.write(") < source.index("raise RuntimeError")


def test_the_audit_trail_task_still_runs_when_an_upstream_task_fails():
    dag = _modeling_dag()

    assert dag.get_task("write_run_manifest").trigger_rule == "all_done"


def test_the_curated_complete_outlet_survives():
    dag = _modeling_dag()

    uris = {d.uri for task in dag.tasks for d in (task.outlets or [])}
    assert "dataset://modeling/curated_complete" in uris


def test_run_manifest_records_the_build_id_and_pinned_snapshots():
    source = _modeling_source()
    stamp_src = source[source.index("def stamp_readiness") : source.index("def catalog_curated_guard")]
    assert "return" in stamp_src and "build_id" in stamp_src
    manifest_src = source[source.index("def write_run_manifest") :]
    assert 'xcom_pull(task_ids="check_sources_and_plan_build"' in manifest_src
    assert "data_build_id" in manifest_src and "snapshot" in manifest_src


def test_every_dbt_command_receives_the_universe_vars():
    dag = _modeling_dag()

    command = dag.get_task("dbt_incremental_standardize").bash_command
    assert "python -m pipelines.modeling.universe_vars" in command
    assert '--vars "$VARS"' in command
    assert command.index("universe_vars") < command.index("&& dbt ")


def test_standardize_build_includes_its_seeds_but_not_the_curated_pit_seeds():
    command = _modeling_dag().get_task("dbt_incremental_standardize").bash_command

    assert "resource_type:seed" in command
    assert "--exclude path:seeds/curated_pit" in command


def test_curated_tasks_follow_the_dbt_project_flag():
    import pathlib

    import yaml

    project = yaml.safe_load(
        pathlib.Path("/workspace/analytics/dbt/dbt_project.yml").read_text(encoding="utf-8")
    )
    curated_enabled_in_dbt = project["models"]["alpha_lakehouse_dbt"]["curated"].get("+enabled", True)

    command = _modeling_dag().get_task("dbt_build_curated").bash_command
    assert ("exit 99" in command) == (not curated_enabled_in_dbt)
    assert ("build --select" in command and "cur_select" in command) == curated_enabled_in_dbt


def test_curated_build_selects_the_curated_path_only():
    command = _modeling_dag().get_task("dbt_build_curated").bash_command
    assert "dbt build --select" in command
    assert "cur_select" in command
    assert "--exclude curated_pit_test+" in command
    assert "--exclude-resource-type unit_test" in command
    assert "curated_pit_test+" in command
    assert command.index("curated_pit_test+") > command.index("--exclude")
    assert "curated_pit_test+" not in command[: command.index("--exclude")]
    assert "exit 99" not in command


def test_operational_dbt_test_skips_the_pit_fixture_tests():
    command = _modeling_dag().get_task("dbt_test").bash_command
    assert "dbt test --select" in command
    assert "selection_all" in command
    assert "--exclude curated_pit_test+" in command
    assert "--exclude-resource-type unit_test" in command
    assert '--vars "$VARS"' in command


def test_every_dbt_command_parses_from_scratch():
    dag = _modeling_dag()

    for task_id in ("dbt_incremental_standardize", "dbt_build_curated", "dbt_test", "dbt_test_coverage_guard"):
        assert "--no-partial-parse" in dag.get_task(task_id).bash_command, task_id


def test_standardize_build_also_runs_source_tests_and_root_singular_tests():
    command = _modeling_dag().get_task("dbt_incremental_standardize").bash_command
    selected = command[command.index("--select") : command.index("--exclude")]

    assert "source:raw" in selected
    assert "path:tests" in selected


def test_build_steps_keep_their_run_results_without_masking_the_dbt_exit_code():
    dag = _modeling_dag()

    for task_id, step in (("dbt_incremental_standardize", "dbt_build_standardize"), ("dbt_build_curated", "dbt_build_curated")):
        command = dag.get_task(task_id).bash_command
        assert f"/tmp/dbt-step-results/{step}.json" in command
        assert command.index("rc=$?") < command.index("cp ")
        assert command.rstrip().endswith("exit $rc")

    assert dag.get_task("dbt_incremental_standardize").bash_command.startswith("rm -rf /tmp/dbt-step-results;")


def test_coverage_guard_compares_a_clean_parse_with_both_build_steps():
    command = _modeling_dag().get_task("dbt_test_coverage_guard").bash_command

    assert "dbt parse --target-path /tmp/dbt-target-guard" in command
    assert "python -m pipelines.modeling.test_coverage_guard" in command
    assert "--manifest /tmp/dbt-target-guard/manifest.json" in command
    assert "/tmp/dbt-step-results/dbt_build_standardize.json" in command
    assert "/tmp/dbt-step-results/dbt_build_curated.json" in command


def test_a_build_with_unrun_tests_is_not_stamped():
    dag = _modeling_dag()

    assert "stamp_readiness" in dag.get_task("dbt_test_coverage_guard").get_flat_relative_ids(upstream=False)


def test_skipping_curated_does_not_count_as_a_failure():
    from pipelines.modeling.run_manifest_summary import FAILURE_STATES

    assert "skipped" not in FAILURE_STATES


EXPECTED_ORDER = [
    "check_sources_and_plan_build",
    "dbt_incremental_standardize",
    "branch_on_selection",
    "dbt_build_curated",
    "dbt_test",
    "dbt_test_coverage_guard",
    "stamp_readiness",
    "catalog_curated_guard",
    "record_build",
    "write_run_manifest",
]


def test_the_chain_starts_with_the_build_plan_and_its_gates():
    dag = _modeling_dag()
    for upstream, downstream in zip(EXPECTED_ORDER, EXPECTED_ORDER[1:]):
        assert downstream in dag.get_task(upstream).downstream_task_ids, (upstream, downstream)


def test_dag_params_for_the_admin():
    params = _modeling_dag().params
    assert "full_refresh" not in params
    assert params["run_date"] is None


def test_dbt_commands_take_the_plan_through_extra_vars_and_flags():
    dag = _modeling_dag()
    std = dag.get_task("dbt_incremental_standardize").bash_command
    assert "--extra-vars '{{ ti.xcom_pull(task_ids='check_sources_and_plan_build', key='plan')['standardize_vars'] }}'" in std
    assert "standardize_flags" not in std
    cur = dag.get_task("dbt_build_curated").bash_command
    assert "--extra-vars '{{ ti.xcom_pull(task_ids='branch_on_selection', key='gate')['curated_vars'] }}'" in cur
    assert "curated_flags" not in cur


class _FakeRenderTaskInstance:
    def __init__(self, plan: dict | None = None, gate: dict | None = None):
        self._plan = plan or {}
        self._gate = gate or {}

    def xcom_pull(self, task_ids=None, key=None):
        if key == "plan" or task_ids == "check_sources_and_plan_build":
            return self._plan
        if key == "gate" or task_ids == "branch_on_selection":
            return self._gate
        return None


def test_rendered_dbt_commands_for_empty_warehouse():
    dag = _modeling_dag()
    ti = _FakeRenderTaskInstance(
        plan={
            "std_select": "std_a std_b",
            "cur_select": "curated_macro_daily",
            "standardize_vars": "{}",
            "empty_warehouse": True,
        },
        gate={
            "reasons": [],
            "curated_vars": "{}",
        },
    )
    context = {"ti": ti}

    std_task = dag.get_task("dbt_incremental_standardize")
    std_cmd = std_task.render_template(std_task.bash_command, context)
    assert '--vars "$VARS"' in std_cmd
    assert "--extra-vars '{}'" in std_cmd
    assert "--select std_a std_b" in std_cmd
    assert "--full-refresh" not in std_cmd

    cur_task = dag.get_task("dbt_build_curated")
    cur_cmd = cur_task.render_template(cur_task.bash_command, context)
    assert '--vars "$VARS"' in cur_cmd
    assert "--extra-vars '{}'" in cur_cmd
    assert "--select curated_macro_daily" in cur_cmd
    assert "--full-refresh" not in cur_cmd


def test_rendered_dbt_commands_for_recompute_from():
    dag = _modeling_dag()
    ti = _FakeRenderTaskInstance(
        plan={
            "std_select": "std_a std_b",
            "cur_select": "curated_macro_daily curated_fact_stock_price",
            "standardize_vars": '{"rewrite_floors": {"std_k": "2026-10-15"}}',
            "empty_warehouse": False,
        },
        gate={
            "reasons": [],
            "curated_vars": '{"recompute_from": "2026-10-15"}',
        },
    )
    context = {"ti": ti}

    std_task = dag.get_task("dbt_incremental_standardize")
    std_cmd = std_task.render_template(std_task.bash_command, context)
    assert '--vars "$VARS"' in std_cmd
    assert "--extra-vars '{\"rewrite_floors\": {\"std_k\": \"2026-10-15\"}}'" in std_cmd
    assert "--select std_a std_b" in std_cmd
    assert "--full-refresh" not in std_cmd

    cur_task = dag.get_task("dbt_build_curated")
    cur_cmd = cur_task.render_template(cur_task.bash_command, context)
    assert '--vars "$VARS"' in cur_cmd
    assert "--extra-vars '{\"recompute_from\": \"2026-10-15\"}'" in cur_cmd
    assert "--select curated_macro_daily curated_fact_stock_price" in cur_cmd
    assert "--full-refresh" not in cur_cmd


def test_operational_builds_do_not_run_dbt_unit_tests():
    dag = _modeling_dag()
    for task_id in ("dbt_incremental_standardize", "dbt_build_curated", "dbt_test"):
        assert "--exclude-resource-type unit_test" in dag.get_task(task_id).bash_command, task_id


def test_stamp_carries_the_raw_watermark():
    source = _modeling_source()
    record_src = source[source.index("def record_build") : source.index("def write_run_manifest")]
    assert "endpoint_watermark" in record_src
    assert 'xcom_pull(task_ids="check_sources_and_plan_build"' in record_src


def test_manifest_records_the_build_plan_and_allowed_missing_sources():
    manifest_src = _modeling_source()[_modeling_source().index("def write_run_manifest") :]
    assert 'xcom_pull(task_ids="check_sources_and_plan_build"' in manifest_src
    assert 'xcom_pull(task_ids="branch_on_selection"' in manifest_src
    assert "build_plan_metrics(" in manifest_src


def test_dag_has_no_full_refresh_param():
    dag = _modeling_dag()
    assert "full_refresh" not in dag.params


def test_no_task_or_command_can_full_refresh():
    dag = _modeling_dag()
    for task_id, task in dag.task_dict.items():
        assert "full" not in task_id, f"task {task_id} contains 'full'"
        if hasattr(task, "bash_command") and task.bash_command:
            assert "--full-refresh" not in task.bash_command, f"task {task_id} bash_command contains '--full-refresh'"


def test_dag_source_has_no_gates():
    source = _modeling_source()
    for keyword in ("calendar_change_before", "new_scope_securities", "full_refresh"):
        assert keyword not in source, f"DAG source contains forbidden '{keyword}'"


def test_templates_reference_only_existing_keys():
    import re
    dag = _modeling_dag()
    source = _modeling_source()
    pattern = re.compile(r"xcom_pull\s*\(\s*task_ids=['\"]([^'\"]+)['\"]\s*,\s*key=['\"]([^'\"]+)['\"]\s*\)\s*\[\s*['\"]([^'\"]+)['\"]\s*\]")
    matches = pattern.findall(source)
    assert matches, "No xcom_pull subscript templates found"
    valid_task_ids = set(dag.task_ids)
    valid_plan_keys = {
        "nothing_to_build",
        "build_id",
        "run_date",
        "changed_endpoints",
        "endpoint_watermarks",
        "selection_standardize",
        "selection_curated",
        "selection_all",
        "std_select",
        "cur_select",
        "recompute_from",
        "applied_through",
        "empty_warehouse",
        "standardize_vars",
        "load_log",
        "reasons",
    }
    for task_id, key, field in matches:
        assert task_id in valid_task_ids, f"Task {task_id} does not exist in DAG"
        if key == "plan":
            assert field in valid_plan_keys, f"plan key has unexpected field '{field}'"
        elif key == "gate":
            assert field in ("reasons", "curated_vars"), f"gate key has unexpected field '{field}'"


def test_unbackfilled_endpoint_fails_the_plan_task():
    import pathlib
    import pendulum
    from unittest.mock import MagicMock, patch
    from pipelines.modeling.build_plan import UnbackfilledEndpointError

    dag = _modeling_dag()
    check_task = dag.get_task("check_sources_and_plan_build")

    mock_ti = MagicMock()
    mock_dag_run = MagicMock()
    mock_dag_run.run_after.date.return_value = pendulum.date(2026, 10, 28)
    mock_context = {
        "ti": mock_ti,
        "task_instance": mock_ti,
        "params": {},
        "dag_run": mock_dag_run,
    }

    raw_run = MagicMock(
        source="sharadar",
        endpoint="funds",
        run_date=pendulum.date(2026, 10, 28),
        applied_at=pendulum.datetime(2026, 10, 28, 12, 0, tz="UTC"),
        mode="incremental",
    )

    real_exists = pathlib.Path.exists
    real_read_text = pathlib.Path.read_text

    def fake_exists(self, *args, **kwargs):
        if "manifest.json" in str(self):
            return True
        return real_exists(self, *args, **kwargs)

    def fake_read_text(self, *args, **kwargs):
        if "manifest.json" in str(self):
            return '{"nodes": {}, "sources": {}}'
        return real_read_text(self, *args, **kwargs)

    with patch.dict(check_task.python_callable.__globals__, {"get_current_context": lambda: mock_context}), \
         patch("pyiceberg.catalog.load_catalog"), \
         patch("pipelines.modeling.build_inputs.read_load_log", return_value=[]), \
         patch("pipelines.modeling.build_inputs.to_runs", return_value=[raw_run]), \
         patch("pipelines.modeling.build_inputs.read_watermark", return_value={"sharadar.stocks": (pendulum.datetime(2026, 10, 27, tz="UTC"), pendulum.date(2026, 10, 27))}), \
         patch.object(pathlib.Path, "exists", fake_exists), \
         patch.object(pathlib.Path, "read_text", fake_read_text), \
         patch("pipelines.modeling.build_plan.plan_build", side_effect=UnbackfilledEndpointError(["sharadar.funds"])):
        from airflow.exceptions import AirflowFailException

        with pytest.raises(AirflowFailException) as exc_info:
            check_task.python_callable()
        assert type(exc_info.value.__cause__) is UnbackfilledEndpointError
        mock_ti.xcom_push.assert_not_called()


def test_dbt_tasks_use_dbt_thrift_pool():
    dag = _modeling_dag()
    for task_id in (
        "dbt_incremental_standardize",
        "dbt_build_curated",
        "dbt_test",
        "dbt_test_coverage_guard",
    ):
        task = dag.get_task(task_id)
        assert task.pool == "dbt_thrift", f"Task {task_id} có pool={task.pool}, kỳ vọng 'dbt_thrift'"


def test_dbt_commands_go_through_retry_wrapper():
    dag = _modeling_dag()
    for task_id in ("dbt_incremental_standardize", "dbt_build_curated", "dbt_test"):
        cmd = dag.get_task(task_id).bash_command
        assert "python -m pipelines.modeling.dbt_retry" in cmd, (
            f"Task {task_id} không chạy qua pipelines.modeling.dbt_retry: {cmd}"
        )


def test_python_tasks_retry_transient_only():
    import datetime as dt

    dag = _modeling_dag()
    python_task_ids = [
        "check_sources_and_plan_build",
        "branch_on_selection",
        "stamp_readiness",
        "catalog_curated_guard",
        "record_build",
        "write_run_manifest",
    ]
    source = _modeling_source()
    for task_id in python_task_ids:
        task = dag.get_task(task_id)
        assert task.retries == 2, f"Task {task_id} có retries={task.retries}, kỳ vọng 2"
        assert task.retry_delay == dt.timedelta(minutes=2), (
            f"Task {task_id} có retry_delay={task.retry_delay}, kỳ vọng 2 phút"
        )

    assert "@transient_only" in source, "market_data_modeling.py thiếu decorator @transient_only"


