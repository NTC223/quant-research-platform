import pytest

pytest.importorskip("airflow")

DAGS_FOLDER = "/opt/airflow/dags"


def _dags():
    from airflow.models import DagBag

    bag = DagBag(DAGS_FOLDER)
    assert bag.import_errors == {}, bag.import_errors
    return bag.dags


def _callbacks(task) -> list:
    raw = getattr(task, "on_failure_callback", None)
    if raw is None:
        return []
    return list(raw) if isinstance(raw, (list, tuple)) else [raw]


@pytest.mark.parametrize("dag_id", sorted(_dags()))
def test_every_task_reports_its_failure(dag_id):
    dag = _dags()[dag_id]

    missing = [task.task_id for task in dag.tasks if not _callbacks(task)]
    assert not missing, f"{dag_id}: task không có on_failure_callback: {missing}"


@pytest.mark.parametrize("dag_id", sorted(_dags()))
def test_no_task_can_hang_forever(dag_id):
    dag = _dags()[dag_id]

    missing = [task.task_id for task in dag.tasks if task.execution_timeout is None]
    assert not missing, f"{dag_id}: task không có execution_timeout: {missing}"


def test_market_data_modeling_task_retries():
    dag = _dags()["market_data_modeling"]

    dbt_tasks = [
        task
        for task in dag.tasks
        if type(task).__name__ == "BashOperator" and "dbt" in getattr(task, "bash_command", "")
    ]
    python_tasks = [task for task in dag.tasks if hasattr(task, "python_callable")]

    assert dbt_tasks, "market_data_modeling phải có task BashOperator chạy dbt"
    for task in dbt_tasks:
        assert task.retries == 0, (
            f"{task.task_id} retry {task.retries} lần -- dbt không nên retry (wrapper dbt_retry lo retry)"
        )

    assert python_tasks, "market_data_modeling phải có task Python"
    for task in python_tasks:
        assert task.retries == 2, (
            f"{task.task_id} retry {task.retries} lần -- task Python phải retries == 2 (spec §4.9)"
        )
        wrapper = getattr(task, "python_callable", None)
        assert type(wrapper).__name__ == "_TransientWrapper", (
            f"{task.task_id} callable {type(wrapper).__name__} không được bọc transient_only"
        )


def test_freshness_check_is_not_asset_triggered():
    dag = _dags()["curated_freshness_check"]

    assert "Cron" in type(dag.timetable).__name__, type(dag.timetable).__name__
    assert not getattr(dag, "asset_triggers", None), "phải là cron thuần, không nhận asset"


def test_freshness_check_reads_the_pinned_snapshot():
    import pathlib

    source = pathlib.Path(DAGS_FOLDER, "curated_freshness_check.py").read_text(encoding="utf-8")

    assert "dict(build_row.snapshot_ids)" in source
    assert "macro_latest_value_dates(" in source and "macro_snap" in source
    assert "curated_fields_price_daily" in source
