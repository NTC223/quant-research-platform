from __future__ import annotations

from datetime import datetime, timezone

import pytest
from airflow.sdk.definitions.timetables.simple import OnceTimetable

from infra.airflow.dags.factory import (
    RAW_COMPLETE_DATASET,
    bootstrap_run_date,
    build_bootstrap_dag,
    in_tickers_gap,
    landing_has_deliveries,
)


@pytest.fixture(scope="module")
def dag():
    return build_bootstrap_dag(config_root="configs", contract_root="contracts/raw")


def test_runs_once_and_is_paused_until_unpaused(dag):
    assert dag.dag_id == "lakehouse_bootstrap"
    assert isinstance(dag.timetable, OnceTimetable)
    assert dag.is_paused_upon_creation is True
    assert dag.catchup is False


def test_bootstrap_run_date_is_the_et_day_before_now():
    assert bootstrap_run_date(datetime(2026, 11, 3, 2, 0, tzinfo=timezone.utc)) == "2026-11-01"


@pytest.mark.parametrize(
    ("utc", "expected"),
    [
        (datetime(2026, 10, 30, 21, 29, tzinfo=timezone.utc), False),
        (datetime(2026, 10, 30, 21, 30, tzinfo=timezone.utc), True),
        (datetime(2026, 10, 31, 3, 44, tzinfo=timezone.utc), True),
        (datetime(2026, 10, 31, 3, 45, tzinfo=timezone.utc), False),
        (datetime(2026, 10, 31, 22, 0, tzinfo=timezone.utc), False),
    ],
)
def test_in_tickers_gap(utc, expected):
    assert in_tickers_gap(utc) is expected


def test_landing_has_deliveries_only_counts_success_markers():
    assert landing_has_deliveries([]) is False
    assert landing_has_deliveries(["landing/alpaca/daily_bars/dt=2026-10-27/incremental/rejected_symbols.json"]) is False
    assert landing_has_deliveries(["landing/sharadar/tickers/dt=2026-10-31/slot=manual/backfill/_SUCCESS.json"]) is True


def test_guard_runs_before_every_landing_task(dag):
    guard = dag.get_task("check_landing_empty")
    assert guard.downstream_task_ids == {"get_run_date"}
    for task in dag.tasks:
        if task.task_id.startswith("landing_"):
            assert "check_landing_empty" in task.get_flat_relative_ids(upstream=True)


def test_sharadar_landing_uses_backfill_and_fred_does_not(dag):
    assert "--mode backfill" in dag.get_task("landing_sharadar_stocks").bash_command
    assert "--mode backfill" in dag.get_task("landing_alpaca_daily_bars").bash_command
    assert "--mode" not in dag.get_task("landing_fred_series_observations").bash_command


def test_alpaca_landing_waits_for_tickers_landing(dag):
    upstream = dag.get_task("landing_alpaca_daily_bars").get_flat_relative_ids(upstream=True)
    assert "landing_sharadar_tickers" in upstream


def test_tickers_is_first_sharadar_landing(dag):
    upstream = dag.get_task("landing_sharadar_tickers").get_flat_relative_ids(upstream=True)
    assert not [task_id for task_id in upstream if task_id.startswith("landing_")]


def test_raw_tickers_runs_before_other_raw_without_waiting_for_slow_landing(dag):
    raw_tickers = dag.get_task("raw_raw_sharadar_tickers")
    upstream = raw_tickers.get_flat_relative_ids(upstream=True)
    assert "landing_sharadar_tickers" in upstream
    assert "landing_alpaca_daily_bars" not in upstream
    for task in dag.tasks:
        if task.task_id.startswith("raw_raw_") and task.task_id != raw_tickers.task_id:
            assert raw_tickers.task_id in task.get_flat_relative_ids(upstream=True)


def test_each_raw_waits_only_for_its_own_landing(dag):
    assert "landing_sharadar_stocks" in dag.get_task("raw_raw_sharadar_stocks").upstream_task_ids
    assert "landing_alpaca_daily_bars" not in dag.get_task("raw_raw_sharadar_stocks").get_flat_relative_ids(upstream=True)
    assert "landing_alpaca_daily_bars" in dag.get_task("raw_raw_alpaca_daily_bars").upstream_task_ids


def test_bootstrap_raw_parallel_after_tickers(dag):
    raw_tickers = dag.get_task("raw_raw_sharadar_tickers")
    other_raw = [t for t in dag.tasks if t.task_id.startswith("raw_raw_") and t.task_id != raw_tickers.task_id]
    assert len(other_raw) == 11
    for t in other_raw:
        assert raw_tickers.task_id in t.upstream_task_ids, f"{t.task_id} không có {raw_tickers.task_id} trong upstream"
        assert len(t.upstream_task_ids) == 2, f"{t.task_id} có upstream_task_ids={t.upstream_task_ids}, kỳ vọng đúng 2"


def test_raw_tasks_load_manual_slot_in_spark_raw_pool(dag):
    raw_tasks = [t for t in dag.tasks if t.task_id.startswith("raw_raw_")]
    assert len(raw_tasks) == 12
    for task in raw_tasks:
        assert task.pool == "spark_raw"
        assert "--slot-id manual" in task.bash_command
        cmd = task.bash_command
        assert "--conf spark.executor.cores=2" in cmd
        assert "--conf spark.cores.max=2" in cmd
        assert "--conf spark.executor.memory=" in cmd
        assert "--driver-memory 512m" in cmd
        assert "--force" not in cmd


def test_raw_complete_is_the_single_outlet_after_every_raw(dag):
    terminal = dag.get_task("raw_complete")
    assert RAW_COMPLETE_DATASET in terminal.outlets
    upstream = terminal.get_flat_relative_ids(upstream=True)
    assert {t.task_id for t in dag.tasks if t.task_id.startswith("raw_raw_")} <= upstream
    assert [t.task_id for t in dag.tasks if t.outlets] == ["raw_complete"]
