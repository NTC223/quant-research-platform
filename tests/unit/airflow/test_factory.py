from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from infra.airflow.dags.factory import (
    FALLBACK_START_DATE,
    LANDING_COMPLETE_DATASET,
    RAW_COMPLETE_DATASET,
    RAW_EXECUTOR_MEMORY,
    build_landing_dag,
    build_raw_dag,
    discover_landing_tasks,
    discover_raw_tasks,
    resolve_start_date,
)


def test_factory_discovers_enabled_endpoints(tmp_path):
    (tmp_path / "sources").mkdir()
    (tmp_path / "sources" / "data_sources.yaml").write_text(
        "sources:\n  sharadar:\n    endpoints:\n"
        "      ohlcv: {enabled: true}\n      old: {enabled: false}\n"
    )
    tasks = discover_landing_tasks(tmp_path)
    names = {t["endpoint"] for t in tasks}
    assert "ohlcv" in names and "old" not in names


def test_factory_discovers_enabled_endpoints_across_sources(tmp_path):
    (tmp_path / "sources").mkdir()
    (tmp_path / "sources" / "data_sources.yaml").write_text(
        "sources:\n"
        "  sharadar:\n    endpoints:\n      ohlcv: {enabled: true}\n"
        "  fred:\n    endpoints:\n      series_observations: {enabled: true}\n"
    )
    tasks = discover_landing_tasks(tmp_path)
    pairs = {(t["source"], t["endpoint"]) for t in tasks}
    assert ("sharadar", "ohlcv") in pairs
    assert ("fred", "series_observations") in pairs


def _write_contract(root: Path, source: str, dataset: str, source_endpoint: str) -> Path:
    source_dir = root / source
    source_dir.mkdir(parents=True, exist_ok=True)
    contract_path = source_dir / f"{dataset}.schema.yaml"
    contract_path.write_text(
        f"dataset: {dataset}\n"
        f"source: {source}\n"
        f"source_endpoint: {source_endpoint}\n"
        f"target_table: lakehouse.raw.{dataset}\n"
    )
    return contract_path


def test_factory_discovers_raw_contracts(tmp_path):
    _write_contract(tmp_path, "sharadar", "raw_sharadar_ohlcv", "ohlcv")
    _write_contract(tmp_path, "fred", "raw_fred_series", "series_observations")

    tasks = discover_raw_tasks(tmp_path)
    keys = {(t["source"], t["source_endpoint"], t["dataset"]) for t in tasks}
    assert ("sharadar", "ohlcv", "raw_sharadar_ohlcv") in keys
    assert ("fred", "series_observations", "raw_fred_series") in keys


@pytest.fixture
def mini_config_root(tmp_path) -> Path:
    config_root = tmp_path / "configs"
    (config_root / "sources").mkdir(parents=True)
    (config_root / "sources" / "data_sources.yaml").write_text(
        "sources:\n"
        "  sharadar:\n"
        "    endpoints:\n"
        "      ohlcv: {enabled: true}\n"
        "      ratios: {enabled: false}\n"
    )
    return config_root


@pytest.fixture
def mini_contract_root(tmp_path) -> Path:
    contract_root = tmp_path / "contracts_raw"
    contract_root.mkdir()
    _write_contract(contract_root, "sharadar", "raw_sharadar_ohlcv", "ohlcv")
    _write_contract(contract_root, "sharadar", "raw_sharadar_ratios", "ratios")
    return contract_root


def test_build_landing_dag_creates_one_task_per_enabled_endpoint(mini_config_root):
    dag = build_landing_dag(mini_config_root)

    task_ids = set(dag.task_ids)
    assert "landing_sharadar_ohlcv" in task_ids
    assert "landing_sharadar_ratios" not in task_ids


def test_build_landing_dag_has_exactly_one_outlet_task(mini_config_root):
    dag = build_landing_dag(mini_config_root)

    tasks_with_outlets = [task for task in dag.tasks if task.outlets]
    assert len(tasks_with_outlets) == 1, (
        "Exactly one task must carry outlets=[...] — Airflow fires the "
        "Dataset-triggered consumer DAG on EACH outlet-carrying task's "
        "success, not once all producers finish."
    )

    terminal_task = tasks_with_outlets[0]
    assert terminal_task.task_id == "landing_complete"
    dataset_uris = {dataset.uri for dataset in terminal_task.outlets}
    assert dataset_uris == {LANDING_COMPLETE_DATASET.uri}
    assert dataset_uris == {"dataset://ingestion/landing_complete"}


def test_build_landing_dag_terminal_task_depends_on_everything(mini_config_root):
    dag = build_landing_dag(mini_config_root)

    tasks_with_outlets = [task for task in dag.tasks if task.outlets]
    terminal_task_id = tasks_with_outlets[0].task_id

    for task in dag.tasks:
        if task.task_id == terminal_task_id:
            continue
        downstream_ids = task.get_flat_relative_ids(upstream=False)
        assert terminal_task_id in downstream_ids, (
            f"{task.task_id} does not transitively reach {terminal_task_id} — "
            "it could still be running when the Dataset outlet fires."
        )


def test_build_landing_dag_is_daily_with_catchup(mini_config_root):
    from airflow.timetables.trigger import CronTriggerTimetable

    dag = build_landing_dag(mini_config_root)

    assert isinstance(dag.timetable, CronTriggerTimetable)
    assert dag.timetable.summary == "30 0 * * *"
    assert str(dag.timetable._timezone) == "America/New_York"
    assert dag.catchup is False
    assert dag.max_active_runs == 1


@pytest.mark.parametrize(
    "earliest_str,expected_et_date,expected_utc_hour",
    [
        ("2026-10-16T00:00:00", "2026-10-16", 4),
        ("2026-12-16T00:00:00", "2026-12-16", 5),
    ],
)
def test_build_landing_dag_run_date_renders_et_date(
    mini_config_root, earliest_str, expected_et_date, expected_utc_hour
):
    import pendulum
    from airflow.timetables.base import TimeRestriction

    dag = build_landing_dag(mini_config_root)
    earliest = pendulum.parse(earliest_str).in_timezone("America/New_York")
    info = dag.timetable.next_dagrun_info(
        last_automated_data_interval=None,
        restriction=TimeRestriction(earliest=earliest, latest=None, catchup=True),
    )
    assert info is not None
    logical_date = info.logical_date
    assert logical_date.hour == expected_utc_hour
    assert logical_date.minute == 30
    assert logical_date.in_timezone("America/New_York").to_date_string() == expected_et_date
    ds_rendered = logical_date.strftime("%Y-%m-%d")
    assert ds_rendered == expected_et_date

    batch_tasks = [t for t in dag.tasks if hasattr(t, "bash_command")]
    assert batch_tasks
    for task in batch_tasks:
        rendered = task.render_template(task.bash_command, {"ds": ds_rendered})
        assert f"--run-date {expected_et_date}" in rendered


def test_build_landing_dag_start_date_comes_from_the_config_root(mini_config_root):
    (mini_config_root / "universes").mkdir()
    (mini_config_root / "universes" / "universe.yaml").write_text('start_date: "2019-06-03"\n')

    dag = build_landing_dag(mini_config_root)

    assert (dag.start_date.year, dag.start_date.month, dag.start_date.day) == (2019, 6, 3)


def test_resolve_start_date_reads_the_universe_config(tmp_path):
    (tmp_path / "universes").mkdir()
    (tmp_path / "universes" / "universe.yaml").write_text(
        'start_date: "2020-01-01"\nend_date: "2025-12-31"\n'
    )
    start_date = resolve_start_date(tmp_path)
    assert (start_date.year, start_date.month, start_date.day) == (2020, 1, 1)
    assert start_date.tzinfo is not None


@pytest.mark.parametrize(
    "contents",
    [None, "symbols: [AAPL]\n", 'start_date: "not-a-date"\n'],
    ids=["missing-file", "no-start-date", "unparseable"],
)
def test_resolve_start_date_falls_back_when_config_is_unusable(tmp_path, contents):
    if contents is not None:
        (tmp_path / "universes").mkdir()
        (tmp_path / "universes" / "universe.yaml").write_text(contents)
    assert resolve_start_date(tmp_path) == FALLBACK_START_DATE


def test_build_raw_dag_wires_only_contracts_matching_enabled_endpoints(
    mini_config_root, mini_contract_root
):
    dag = build_raw_dag(mini_config_root, mini_contract_root)

    task_ids = set(dag.task_ids)
    assert "raw_raw_sharadar_ohlcv" in task_ids


def test_build_raw_dag_still_builds_a_task_for_disabled_endpoint_but_as_empty_table(
    mini_config_root, mini_contract_root
):
    dag = build_raw_dag(mini_config_root, mini_contract_root)

    task_ids = set(dag.task_ids)
    assert "raw_raw_sharadar_ratios" in task_ids

    task = dag.get_task("raw_raw_sharadar_ratios")
    assert "--create-missing-as-empty" in task.bash_command
    assert "--skip-missing-landing" in task.bash_command

    enabled_task = dag.get_task("raw_raw_sharadar_ohlcv")
    assert "--create-missing-as-empty" not in enabled_task.bash_command
    assert "--skip-missing-landing" not in enabled_task.bash_command


def test_build_raw_dag_has_no_landing_tasks(mini_config_root, mini_contract_root):
    dag = build_raw_dag(mini_config_root, mini_contract_root)

    assert not any(task_id.startswith("landing_") for task_id in dag.task_ids)


def test_build_raw_dag_has_exactly_one_outlet_task(mini_config_root, mini_contract_root):
    dag = build_raw_dag(mini_config_root, mini_contract_root)

    tasks_with_outlets = [task for task in dag.tasks if task.outlets]
    assert len(tasks_with_outlets) == 1

    terminal_task = tasks_with_outlets[0]
    assert terminal_task.task_id == "raw_complete"
    dataset_uris = {dataset.uri for dataset in terminal_task.outlets}
    assert dataset_uris == {RAW_COMPLETE_DATASET.uri}
    assert dataset_uris == {"dataset://ingestion/raw_complete"}


def test_build_raw_dag_terminal_task_depends_on_everything(mini_config_root, mini_contract_root):
    dag = build_raw_dag(mini_config_root, mini_contract_root)

    tasks_with_outlets = [task for task in dag.tasks if task.outlets]
    terminal_task_id = tasks_with_outlets[0].task_id

    for task in dag.tasks:
        if task.task_id == terminal_task_id:
            continue
        downstream_ids = task.get_flat_relative_ids(upstream=False)
        assert terminal_task_id in downstream_ids, (
            f"{task.task_id} does not transitively reach {terminal_task_id} — "
            "it could still be running when the Dataset outlet fires."
        )


def test_build_raw_dag_is_scheduled_by_landing_complete(mini_config_root, mini_contract_root):
    from airflow.sdk.definitions.timetables.assets import AssetTriggeredTimetable

    dag = build_raw_dag(mini_config_root, mini_contract_root)

    assert isinstance(dag.timetable, AssetTriggeredTimetable)
    assert dag.catchup is False
    assert dag.max_active_runs == 1


def test_build_raw_dag_tasks_use_the_landing_run_date_expr_not_ds(
    mini_config_root, mini_contract_root
):
    dag = build_raw_dag(mini_config_root, mini_contract_root)

    raw_tasks = [t for t in dag.tasks if getattr(t, "bash_command", None)]
    assert raw_tasks
    for task in raw_tasks:
        assert "--run-date {{ ds }}" not in task.bash_command, task.task_id
        assert "triggering_asset_events" in task.bash_command, task.task_id
        assert "extra['run_date']" in task.bash_command, task.task_id


def test_build_raw_dag_tasks_cap_driver_memory_and_share_spark_raw_pool(
    mini_config_root, mini_contract_root
):
    dag = build_raw_dag(mini_config_root, mini_contract_root)

    raw_tasks = [t for t in dag.tasks if getattr(t, "bash_command", None)]
    assert raw_tasks
    for task in raw_tasks:
        assert "--driver-memory 512m" in task.bash_command, task.task_id
        assert task.pool == "spark_raw", task.task_id


def test_raw_tasks_declare_executor_memory(mini_config_root, mini_contract_root):
    dag = build_raw_dag(mini_config_root, mini_contract_root)

    raw_tasks = [t for t in dag.tasks if getattr(t, "bash_command", None)]
    assert raw_tasks
    assert RAW_EXECUTOR_MEMORY == "4g"
    for task in raw_tasks:
        assert "--conf spark.executor.memory=4g " in task.bash_command, task.task_id
        assert "--conf spark.cores.max=1 " in task.bash_command, task.task_id


from infra.airflow.dags.factory import landing_mode_expr  # noqa: E402

SHARADAR_YAML = (
    "sources:\n"
    "  sharadar:\n"
    "    serialize_tasks: true\n"
    "    endpoints:\n"
    "      tickers:\n"
    "        enabled: true\n"
    "        modes:\n"
    "          backfill: {scope: bulk_file, params: {years: 10}}\n"
    "          incremental: {scope: bulk_file, params: {years: 10}}\n"
    "      stocks:\n"
    "        enabled: true\n"
    "        modes:\n"
    "          backfill: {scope: bulk_file, params: {years: 10}, schedule: weekly}\n"
    "          incremental: {scope: filtered_pages, params: {limit: 10000}}\n"
    "  fred:\n"
    "    endpoints:\n"
    "      series_observations: {enabled: true, scope: macro_series, params: {}}\n"
)


@pytest.fixture
def sharadar_config_root(tmp_path) -> Path:
    config_root = tmp_path / "configs"
    (config_root / "sources").mkdir(parents=True)
    (config_root / "sources" / "data_sources.yaml").write_text(SHARADAR_YAML)
    return config_root


@pytest.fixture
def sharadar_contract_root(tmp_path) -> Path:
    contract_root = tmp_path / "contracts_raw"
    contract_root.mkdir()
    _write_contract(contract_root, "sharadar", "raw_sharadar_stocks", "stocks")
    _write_contract(contract_root, "fred", "raw_fred_series_observations", "series_observations")
    return contract_root


def test_every_enabled_endpoint_is_discovered(mini_config_root):
    assert {task["endpoint"] for task in discover_landing_tasks(mini_config_root)} == {"ohlcv"}


def test_descriptors_carry_modes_schedule_and_serialize(sharadar_config_root):
    by_endpoint = {task["endpoint"]: task for task in discover_landing_tasks(sharadar_config_root)}

    assert (by_endpoint["tickers"]["has_modes"], by_endpoint["tickers"]["backfill_schedule"]) == (True, None)
    assert by_endpoint["stocks"]["backfill_schedule"] == "weekly"
    assert by_endpoint["stocks"]["serialize"] is True
    assert (by_endpoint["series_observations"]["has_modes"], by_endpoint["series_observations"]["serialize"]) == (False, False)


def test_landing_mode_expr():
    assert landing_mode_expr({"has_modes": False, "backfill_schedule": None}) is None
    assert landing_mode_expr({"has_modes": True, "backfill_schedule": None}) == "incremental"
    weekly = landing_mode_expr({"has_modes": True, "backfill_schedule": "weekly"})
    assert "{{ ds }}" in weekly and "backfill" in weekly and "incremental" in weekly


def test_landing_mode_expr_rejects_an_unknown_schedule():
    with pytest.raises(ValueError, match="unsupported backfill schedule"):
        landing_mode_expr({"has_modes": True, "backfill_schedule": "hourly"})


def test_weekly_mode_expr_picks_backfill_only_on_sunday():
    template = landing_mode_expr({"has_modes": True, "backfill_schedule": "weekly"})
    assert template is not None

    expr_sun = template.replace("{{ ds }}", "2026-10-04")
    res_sun = subprocess.run(["bash", "-c", f"echo {expr_sun}"], capture_output=True, text=True, check=True)
    assert res_sun.stdout.strip() == "backfill"

    expr_mon = template.replace("{{ ds }}", "2026-10-05")
    res_mon = subprocess.run(["bash", "-c", f"echo {expr_mon}"], capture_output=True, text=True, check=True)
    assert res_mon.stdout.strip() == "incremental"

    expr_sat = template.replace("{{ ds }}", "2026-10-10")
    res_sat = subprocess.run(["bash", "-c", f"echo {expr_sat}"], capture_output=True, text=True, check=True)
    assert res_sat.stdout.strip() == "incremental"


def test_sharadar_tasks_pass_mode_and_fred_does_not(sharadar_config_root):
    dag = build_landing_dag(sharadar_config_root)

    assert "--mode incremental" in dag.get_task("landing_sharadar_tickers").bash_command
    assert "--mode $(" in dag.get_task("landing_sharadar_stocks").bash_command
    assert "--mode" not in dag.get_task("landing_fred_series_observations").bash_command


def test_serialized_source_tasks_run_one_after_another(sharadar_config_root):
    dag = build_landing_dag(sharadar_config_root)
    sharadar = [dag.get_task(task_id) for task_id in sorted(dag.task_ids) if task_id.startswith("landing_sharadar_")]

    root_sharadar = [task for task in sharadar if not any(up.task_id.startswith("landing_sharadar_") for up in task.upstream_list)]
    assert len(root_sharadar) == 1
    assert root_sharadar[0].trigger_rule == "all_success"

    chained = [task for task in sharadar if any(up.task_id.startswith("landing_sharadar_") for up in task.upstream_list)]
    assert len(chained) == len(sharadar) - 1
    assert all(task.trigger_rule == "all_done" for task in chained)
    fred = dag.get_task("landing_fred_series_observations")
    assert not any(up.task_id.startswith("landing_") for up in fred.upstream_list)


def test_landing_complete_still_requires_every_landing_task(sharadar_config_root):
    dag = build_landing_dag(sharadar_config_root)
    terminal = dag.get_task("landing_complete")

    assert {up.task_id for up in terminal.upstream_list} == {
        "landing_sharadar_tickers", "landing_sharadar_stocks", "landing_fred_series_observations",
    }
    assert terminal.trigger_rule == "all_success"


def test_raw_dag_has_no_task_for_an_inactive_source(sharadar_config_root, sharadar_contract_root):
    dag = build_raw_dag(sharadar_config_root, sharadar_contract_root)

    assert set(dag.task_ids) == {"raw_raw_sharadar_stocks", "raw_raw_fred_series_observations", "raw_complete"}


def test_raw_complete_passes_the_landing_run_date_on(mini_config_root, mini_contract_root):
    import inspect

    from infra.airflow.dags import factory

    dag = build_raw_dag(mini_config_root, mini_contract_root)
    assert dag.get_task("raw_complete").outlets
    source = inspect.getsource(factory.build_raw_dag)
    assert 'outlet_events[RAW_COMPLETE_DATASET].extra = {"run_date":' in source
    assert "triggering_asset_events" in source


def test_build_raw_dag_orders_reference_contract_before_other_same_source_tasks_real_contracts():
    dag = build_raw_dag()

    tickers_task = dag.get_task("raw_raw_sharadar_tickers")
    sharadar_other_tasks = [
        t
        for t in dag.tasks
        if t.task_id.startswith("raw_raw_sharadar_") and t.task_id != "raw_raw_sharadar_tickers"
    ]
    assert len(sharadar_other_tasks) == 9, f"Expected 9 other Sharadar tasks, got {[t.task_id for t in sharadar_other_tasks]}"

    for task in sharadar_other_tasks:
        assert tickers_task in task.upstream_list, (
            f"raw_raw_sharadar_tickers must be a direct upstream of {task.task_id}"
        )
        assert task in tickers_task.downstream_list

    fred_task = dag.get_task("raw_raw_fred_series_observations")
    assert tickers_task not in fred_task.upstream_list
    assert tickers_task.task_id not in fred_task.get_flat_relative_ids(upstream=True)

    alpaca_task = dag.get_task("raw_raw_alpaca_daily_bars")
    assert tickers_task not in alpaca_task.upstream_list
    assert tickers_task.task_id not in alpaca_task.get_flat_relative_ids(upstream=True)


def test_build_raw_dag_orders_reference_contract_with_synthetic_contracts(tmp_path):
    config_root = tmp_path / "configs"
    (config_root / "sources").mkdir(parents=True)
    (config_root / "sources" / "data_sources.yaml").write_text(
        "sources:\n"
        "  sharadar:\n"
        "    endpoints:\n"
        "      tickers: {enabled: true}\n"
        "      stocks: {enabled: true}\n"
        "  fred:\n"
        "    endpoints:\n"
        "      series_observations: {enabled: true}\n"
    )
    contract_root = tmp_path / "contracts_raw"
    contract_root.mkdir()

    tickers_path = contract_root / "sharadar" / "raw_sharadar_tickers.schema.yaml"
    tickers_path.parent.mkdir(parents=True, exist_ok=True)
    tickers_path.write_text(
        "dataset: raw_sharadar_tickers\n"
        "source: sharadar\n"
        "source_endpoint: tickers\n"
        "target_table: lakehouse.raw.raw_sharadar_tickers\n"
        "scd2:\n"
        "  reference: true\n"
    )
    _write_contract(contract_root, "sharadar", "raw_sharadar_stocks", "stocks")
    _write_contract(contract_root, "fred", "raw_fred_series_observations", "series_observations")

    dag = build_raw_dag(config_root, contract_root)

    t_tickers = dag.get_task("raw_raw_sharadar_tickers")
    t_stocks = dag.get_task("raw_raw_sharadar_stocks")
    t_fred = dag.get_task("raw_raw_fred_series_observations")

    assert t_tickers in t_stocks.upstream_list
    assert t_tickers not in t_fred.upstream_list


