from pathlib import Path

import pytest

pytest.importorskip("airflow")

from airflow.models import DagBag

DAGS = Path(__file__).resolve().parents[3] / "infra" / "airflow" / "dags"


def _dag():
    bag = DagBag(dag_folder=str(DAGS))
    assert bag.import_errors == {}, bag.import_errors
    dag = bag.dags.get("pool_ranking_daily")
    assert dag is not None, "DAG pool_ranking_daily not found"
    return dag


def test_dag_parses():
    dag = _dag()
    assert dag.dag_id == "pool_ranking_daily"


def test_dag_parses_and_is_dataset_triggered_by_pool_day_complete():
    dag = _dag()
    if hasattr(dag, "asset_triggers"):
        uris = {d.uri for d in dag.asset_triggers}
    elif hasattr(dag.timetable, "assets"):
        uris = {d.uri for d in dag.timetable.assets}
    elif hasattr(dag.timetable, "asset_condition"):
        uris = {d.uri for d in dag.timetable.asset_condition.objects}
    elif hasattr(dag, "dataset_triggers"):
        uris = {d.uri for d in dag.dataset_triggers}
    elif hasattr(dag.timetable, "datasets"):
        uris = {d.uri for d in dag.timetable.datasets}
    elif hasattr(dag.timetable, "dataset_condition"):
        uris = {d.uri for d in dag.timetable.dataset_condition.objects}
    else:
        uris = set()
    assert uris == {"dataset://pool/day_complete"}


def test_rank_job_calls_the_wrapper_with_logical_date_only():
    task = _dag().get_task("rank_job")
    assert task.bash_command.startswith("docker exec pool-runner python -m app.pool.")
    assert "app.pool.rank_cli --logical-date" in task.bash_command
    assert "triggering_asset_events" in task.bash_command
    assert "run_date" in task.bash_command
    assert "{{ ds }}" not in task.bash_command
    assert "--data-build-id" not in task.bash_command


def test_rank_job_emits_ranking_complete():
    task = _dag().get_task("rank_job")
    assert {d.uri for d in task.outlets} == {"dataset://pool/ranking_complete"}


def test_serial_backfill():
    assert _dag().max_active_runs == 1
