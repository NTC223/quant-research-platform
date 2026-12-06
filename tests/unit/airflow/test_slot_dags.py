from __future__ import annotations

import os
from pathlib import Path
import pytest

import pendulum
from airflow.timetables.base import TimeRestriction
from airflow.timetables.trigger import CronTriggerTimetable

from infra.airflow.dags.factory import (
    RAW_COMPLETE_DATASET,
    SLOT_RUN_DATE_EXPR,
    build_slot_dags,
    compute_et_run_date,
    format_cron_weekdays,
)


class FakeTaskInstance:
    def __init__(self, run_date: str = "2026-10-17", xcom_store: dict | None = None, task_id: str = "test"):
        self.task_id = task_id
        self._run_date = run_date
        self._xcom_store = xcom_store if xcom_store is not None else {}

    def xcom_pull(self, task_ids=None, key=None):
        if task_ids == "get_run_date" and (key is None or key == "return_value"):
            return self._run_date
        if key is not None:
            return self._xcom_store.get(key)
        if task_ids in self._xcom_store:
            return self._xcom_store[task_ids]
        return self._run_date

    def xcom_push(self, key, value):
        self._xcom_store[key] = value


@pytest.fixture
def slot_dags():
    return build_slot_dags()


def test_build_slot_dags_count_and_ids(slot_dags):
    assert len(slot_dags) == 10, f"Kỳ vọng 10 DAGs, thực tế: {len(slot_dags)}"

    dag_ids = {d.dag_id for d in slot_dags}
    expected_ids = {
        "ingest_alpaca_0030",
        "ingest_sharadar_0215",
        "ingest_sharadar_0415",
        "ingest_fred_0815",
        "ingest_fred_0845",
        "ingest_fred_0952",
        "ingest_fred_1141",
        "ingest_fred_1630",
        "ingest_sharadar_1745",
        "ingest_fred_2018",
    }
    assert dag_ids == expected_ids


def test_slot_cron_follows_dst(slot_dags):
    by_id = {d.dag_id: d for d in slot_dags}
    dag_1745 = by_id["ingest_sharadar_1745"]

    assert isinstance(dag_1745.timetable, CronTriggerTimetable)
    assert str(dag_1745.timetable._timezone) == "America/New_York"

    earliest_summer = pendulum.parse("2026-10-14T00:00:00").in_timezone("America/New_York")
    info_summer = dag_1745.timetable.next_dagrun_info(
        last_automated_data_interval=None,
        restriction=TimeRestriction(earliest=earliest_summer, latest=None, catchup=True),
    )
    assert info_summer is not None
    logical_summer = info_summer.logical_date
    assert logical_summer.hour == 3, f"Kỳ vọng 3h UTC, thực tế: {logical_summer.hour}h"
    assert logical_summer.minute == 45
    assert logical_summer.in_timezone("America/New_York").hour == 23
    assert logical_summer.in_timezone("America/New_York").minute == 45

    earliest_winter = pendulum.parse("2026-11-04T00:00:00").in_timezone("America/New_York")
    info_winter = dag_1745.timetable.next_dagrun_info(
        last_automated_data_interval=None,
        restriction=TimeRestriction(earliest=earliest_winter, latest=None, catchup=True),
    )
    assert info_winter is not None
    logical_winter = info_winter.logical_date
    assert logical_winter.hour == 4, f"Kỳ vọng 4h UTC, thực tế: {logical_winter.hour}h"
    assert logical_winter.minute == 45
    assert logical_winter.in_timezone("America/New_York").hour == 23
    assert logical_winter.in_timezone("America/New_York").minute == 45


def test_slot_0030_runs_tuesday_through_saturday(slot_dags):
    by_id = {d.dag_id: d for d in slot_dags}
    dag_0030 = by_id["ingest_alpaca_0030"]

    assert isinstance(dag_0030.timetable, CronTriggerTimetable)
    assert dag_0030.timetable.summary == "30 0 * * 2-6"
    assert str(dag_0030.timetable._timezone) == "America/New_York"


def test_all_slot_dags_catchup_false(slot_dags):
    for dag in slot_dags:
        assert dag.catchup is False, f"DAG {dag.dag_id} có catchup != False"


def test_raw_tasks_use_spark_raw_pool(slot_dags):
    raw_tasks_found = 0
    for dag in slot_dags:
        for task in dag.tasks:
            if task.task_id.startswith("raw_") and task.task_id != "raw_complete":
                assert task.pool == "spark_raw", (
                    f"Task {task.task_id} trong DAG {dag.dag_id} có pool={task.pool}, kỳ vọng 'spark_raw'"
                )
                raw_tasks_found += 1
    assert raw_tasks_found > 0, "Phải tìm thấy ít nhất 1 raw task"


def test_every_slot_waits_full_build(slot_dags):
    from unittest.mock import MagicMock

    for dag in slot_dags:
        assert "wait_full_build" in dag.task_dict, f"DAG {dag.dag_id} thiếu task wait_full_build"
        task = dag.get_task("wait_full_build")
        assert getattr(task, "mode", None) == "reschedule"
        assert getattr(task, "timeout", None) == 23 * 3600
        get_run_date_task = dag.get_task("get_run_date")
        assert task in get_run_date_task.upstream_list or "wait_full_build" in get_run_date_task.upstream_task_ids

        fake_ti_idle = MagicMock()
        fake_ti_idle.get_dr_count.return_value = 0
        callable_fn = getattr(task, "python_callable", task)
        res = callable_fn(ti=fake_ti_idle)
        assert res is True or getattr(res, "is_done", False) is True
        fake_ti_idle.get_dr_count.assert_called_once()
        _, kwargs_idle = fake_ti_idle.get_dr_count.call_args
        assert kwargs_idle.get("dag_id") == "lakehouse_bootstrap"
        states_idle = kwargs_idle.get("states", [])
        assert "queued" in states_idle and "running" in states_idle

        fake_ti_busy = MagicMock()
        fake_ti_busy.get_dr_count.return_value = 1
        res = callable_fn(ti=fake_ti_busy)
        assert res is False or getattr(res, "is_done", True) is False
        fake_ti_busy.get_dr_count.assert_called_once()
        _, kwargs_busy = fake_ti_busy.get_dr_count.call_args
        assert kwargs_busy.get("dag_id") == "lakehouse_bootstrap"
        states_busy = kwargs_busy.get("states", [])
        assert "queued" in states_busy and "running" in states_busy


def test_wait_full_build_does_not_use_orm():
    factory_path = Path(__file__).resolve().parents[3] / "infra" / "airflow" / "dags" / "factory.py"
    content = factory_path.read_text(encoding="utf-8")
    assert "def wait_full_build" in content
    start_idx = content.find("def wait_full_build")
    end_idx = content.find("wait_full_build_task = wait_full_build()", start_idx)
    assert end_idx > start_idx
    body = content[start_idx:end_idx]
    assert "airflow.models" not in body
    assert "DagRun.find" not in body


def test_alpaca_sensor_accepts_any_slot(slot_dags):
    from unittest.mock import patch

    by_id = {d.dag_id: d for d in slot_dags}
    alpaca_dag = by_id["ingest_alpaca_0030"]

    task_ids = {t.task_id for t in alpaca_dag.tasks}
    assert "wait_landing_tickers" in task_ids
    assert "landing_alpaca_daily_bars" in task_ids

    sensor_task = alpaca_dag.get_task("wait_landing_tickers")
    landing_task = alpaca_dag.get_task("landing_alpaca_daily_bars")

    assert getattr(sensor_task, "mode", None) == "reschedule"
    assert getattr(sensor_task, "timeout", None) == 23 * 3600
    assert sensor_task in landing_task.upstream_list

    fake_ti = FakeTaskInstance(run_date="2026-10-31")
    context = {"ti": fake_ti, "task_instance": fake_ti}

    with patch("pipelines.landing.files.list_keys", return_value=["landing/sharadar/tickers/dt=2026-10-30/slot=manual/backfill/_SUCCESS.json"]):
        res = sensor_task.poke(context) if hasattr(sensor_task, "poke") else sensor_task.python_callable(ti=fake_ti)
        assert res is True or getattr(res, "is_done", False) is True

    with patch("pipelines.landing.files.list_keys", return_value=[]):
        res = sensor_task.poke(context) if hasattr(sensor_task, "poke") else sensor_task.python_callable(ti=fake_ti)
        assert res is False or getattr(res, "is_done", True) is False


def test_0215_0415_wait_raw_tickers(slot_dags):
    from unittest.mock import patch

    by_id = {d.dag_id: d for d in slot_dags}
    for slot_id in ("ingest_sharadar_0215", "ingest_sharadar_0415"):
        dag = by_id[slot_id]
        assert "wait_raw_tickers" in dag.task_dict, f"DAG {dag.dag_id} thiếu wait_raw_tickers"
        sensor_task = dag.get_task("wait_raw_tickers")
        assert getattr(sensor_task, "mode", None) == "reschedule"
        assert getattr(sensor_task, "timeout", None) == 23 * 3600

        raw_tasks = [t for t in dag.tasks if t.task_id.startswith("raw_raw_")]
        assert len(raw_tasks) > 0
        for rt in raw_tasks:
            assert sensor_task in rt.upstream_list or "wait_raw_tickers" in rt.upstream_task_ids

        fake_ti = FakeTaskInstance(run_date="2026-10-31")
        context = {"ti": fake_ti, "task_instance": fake_ti}

        with patch("pipelines.modeling.build_inputs.tickers_unit_applied", return_value=True), \
             patch("pyiceberg.catalog.load_catalog"):
            res = sensor_task.poke(context) if hasattr(sensor_task, "poke") else sensor_task.python_callable(ti=fake_ti)
            assert res is True or getattr(res, "is_done", False) is True

        with patch("pipelines.modeling.build_inputs.tickers_unit_applied", return_value=False), \
             patch("pyiceberg.catalog.load_catalog"):
            res = sensor_task.poke(context) if hasattr(sensor_task, "poke") else sensor_task.python_callable(ti=fake_ti)
            assert res is False or getattr(res, "is_done", True) is False


def test_1745_raw_parallel_after_tickers(slot_dags):
    by_id = {d.dag_id: d for d in slot_dags}
    dag_1745 = by_id["ingest_sharadar_1745"]
    tickers_raw = dag_1745.get_task("raw_raw_sharadar_tickers")

    other_raw = [
        t for t in dag_1745.tasks
        if t.task_id.startswith("raw_raw_") and t.task_id != "raw_raw_sharadar_tickers"
    ]
    assert len(other_raw) == 7, f"Kỳ vọng 7 raw tasks còn lại, tìm thấy {len(other_raw)}"
    for t in other_raw:
        assert t.upstream_task_ids == {"raw_raw_sharadar_tickers"}, (
            f"Task {t.task_id} có upstream_task_ids={t.upstream_task_ids}, kỳ vọng chỉ {{'raw_raw_sharadar_tickers'}}"
        )


def test_1745_reapply_dependents_before_raw_complete(slot_dags):
    by_id = {d.dag_id: d for d in slot_dags}
    dag_1745 = by_id["ingest_sharadar_1745"]

    assert "reapply_dependents" in dag_1745.task_dict
    reapply_task = dag_1745.get_task("reapply_dependents")
    assert reapply_task.trigger_rule == "all_success"
    assert "raw_raw_sharadar_tickers" in reapply_task.upstream_task_ids
    assert "reapply_dependents" in dag_1745.get_task("raw_complete").upstream_task_ids
    assert reapply_task.pool == "spark_raw"


def test_raw_spark_submit_conf(slot_dags):
    for dag in slot_dags:
        raw_tasks = [t for t in dag.tasks if t.task_id.startswith("raw_raw_")]
        for task in raw_tasks:
            cmd = task.bash_command
            assert "--conf spark.executor.cores=2" in cmd, f"Task {task.task_id} thiếu executor.cores=2"
            assert "--conf spark.cores.max=2" in cmd, f"Task {task.task_id} thiếu cores.max=2"
            assert "--conf spark.executor.memory=" in cmd, f"Task {task.task_id} thiếu executor.memory"
            assert "--driver-memory 512m" in cmd, f"Task {task.task_id} thiếu driver-memory 512m"
            assert "--slot-id " in cmd, f"Task {task.task_id} thiếu --slot-id"
            assert "--force" not in cmd, f"Task {task.task_id} không được chứa --force"


def test_raw_complete_terminal_task_emits_dataset(slot_dags):
    from unittest.mock import MagicMock
    from infra.airflow.dags.factory import load_slot_descriptors

    slots_by_id = {s.slot_id: s for s in load_slot_descriptors()}

    for dag in slot_dags:
        assert "raw_complete" in dag.task_dict
        terminal = dag.get_task("raw_complete")
        assert len(terminal.outlets) == 1
        assert terminal.outlets[0].uri == "dataset://ingestion/raw_complete"

        slot_id = dag.dag_id.replace("ingest_", "", 1)
        expected_slot = slots_by_id[slot_id]

        mock_event = MagicMock()
        outlet_events = {RAW_COMPLETE_DATASET: mock_event}
        test_run_date = "2026-10-20"
        fake_ti = FakeTaskInstance(run_date=test_run_date)

        terminal.python_callable(ti=fake_ti, outlet_events=outlet_events)

        assert mock_event.extra is not None
        assert set(mock_event.extra.keys()) == {"slot_id", "endpoints", "run_date"}
        assert mock_event.extra == {
            "slot_id": slot_id,
            "endpoints": list(expected_slot.endpoints),
            "run_date": test_run_date,
        }


def test_format_cron_weekdays():
    assert format_cron_weekdays((1, 2, 3, 4, 5)) == "1-5"
    assert format_cron_weekdays((2, 3, 4, 5, 6)) == "2-6"
    assert format_cron_weekdays((1, 3, 5)) == "1,3,5"
    assert format_cron_weekdays((1, 2, 4, 5)) == "1,2,4,5"
    assert format_cron_weekdays((1,)) == "1"
    assert format_cron_weekdays(()) == "1-5"
    assert format_cron_weekdays(None) == "1-5"


def test_slot_dag_cron_with_non_continuous_weekdays(monkeypatch):
    from datetime import time
    from infra.airflow.dags.factory import SlotDescriptor
    import infra.airflow.dags.factory as factory_mod

    dummy_slot = SlotDescriptor(
        slot_id="fred_custom",
        run_time_et=time(10, 15),
        weekdays=(1, 3, 5),
        source="fred",
        endpoints=("series_observations",),
        series=("DUMMY",),
    )
    monkeypatch.setattr(factory_mod, "load_slot_descriptors", lambda *args, **kwargs: [dummy_slot])
    dags = factory_mod.build_slot_dags(
        config_root=Path(__file__).resolve().parents[3] / "configs",
        contract_root=Path(__file__).resolve().parents[3] / "contracts" / "raw",
    )
    assert len(dags) == 1
    assert isinstance(dags[0].timetable, CronTriggerTimetable)
    assert dags[0].timetable.summary == "15 10 * * 1,3,5"


def test_run_date_same_value_for_all_tasks_in_dagrun(slot_dags):
    from unittest.mock import MagicMock

    mock_run_date = "2026-10-17"

    for dag in slot_dags:
        assert "get_run_date" in dag.task_dict, f"DAG {dag.dag_id} thiếu task get_run_date"
        get_run_date_task = dag.get_task("get_run_date")

        landing_tasks = [t for t in dag.tasks if t.task_id.startswith("landing_")]
        assert len(landing_tasks) > 0, f"DAG {dag.dag_id} thiếu landing task"
        for lt in landing_tasks:
            all_upstream = lt.get_flat_relatives(upstream=True)
            assert get_run_date_task in all_upstream, (
                f"Task {lt.task_id} trong {dag.dag_id} không có get_run_date là upstream"
            )

        bash_tasks = [t for t in dag.tasks if hasattr(t, "bash_command")]
        for bt in bash_tasks:
            assert "{{ ds }}" not in bt.bash_command, (
                f"Task {bt.task_id} trong {dag.dag_id} vẫn dùng '{{{{ ds }}}}'"
            )
            assert SLOT_RUN_DATE_EXPR in bt.bash_command, (
                f"Task {bt.task_id} trong {dag.dag_id} không dùng SLOT_RUN_DATE_EXPR"
            )

        fake_ti = FakeTaskInstance(run_date=mock_run_date)
        context = {"ti": fake_ti, "task_instance": fake_ti, "logical_date": None}

        for bt in bash_tasks:
            rendered = bt.render_template(bt.bash_command, context)
            assert f"--run-date {mock_run_date}" in rendered, (
                f"Task {bt.task_id} trong {dag.dag_id} render ra: {rendered}"
            )

        terminal = dag.get_task("raw_complete")
        mock_event = MagicMock()
        terminal.python_callable(ti=fake_ti, outlet_events={RAW_COMPLETE_DATASET: mock_event})
        assert mock_event.extra["run_date"] == mock_run_date


def test_slot_2018_et_resolves_to_et_date_not_utc_date(slot_dags):
    from datetime import datetime, timezone
    from unittest.mock import patch

    utc_dt = datetime(2026, 10, 18, 0, 18, 0, tzinfo=timezone.utc)

    resolved_et = compute_et_run_date(utc_dt)
    assert resolved_et == "2026-10-17", f"Kỳ vọng 2026-10-17, thực tế: {resolved_et}"

    by_id = {d.dag_id: d for d in slot_dags}
    dag_2018 = by_id["ingest_fred_2018"]
    get_run_date_task = dag_2018.get_task("get_run_date")

    with patch("infra.airflow.dags.factory.compute_et_run_date", return_value="2026-10-17"):
        run_date_val = get_run_date_task.python_callable()
        assert run_date_val == "2026-10-17"


def test_render_templates_without_logical_date(slot_dags):
    fake_ti = FakeTaskInstance(run_date="2026-10-17")
    context = {
        "ti": fake_ti,
        "task_instance": fake_ti,
        "logical_date": None,
        "params": {},
    }

    for dag in slot_dags:
        bash_tasks = [t for t in dag.tasks if hasattr(t, "bash_command")]
        for bt in bash_tasks:
            rendered = bt.render_template(bt.bash_command, context)
            assert "--run-date 2026-10-17" in rendered


def test_get_run_date_manual_override(slot_dags):
    from unittest.mock import MagicMock

    dag = slot_dags[0]
    get_run_date_task = dag.get_task("get_run_date")

    assert get_run_date_task.python_callable(params={"run_date": "2026-10-15"}) == "2026-10-15"

    mock_dag_run = MagicMock()
    mock_dag_run.conf = {"run_date": "2026-10-14"}
    assert get_run_date_task.python_callable(dag_run=mock_dag_run) == "2026-10-14"

    assert get_run_date_task.python_callable(run_date="2026-10-13") == "2026-10-13"


def test_price_slot_waits_for_tickers_second_drop():
    import yaml
    from datetime import time
    from infra.airflow.dags.factory import load_slot_descriptors, DEFAULT_CONFIG_ROOT

    slots_path = Path(DEFAULT_CONFIG_ROOT) / "airflow" / "slots.yaml"
    if not slots_path.is_file():
        slots_path = Path(__file__).resolve().parents[3] / "configs" / "airflow" / "slots.yaml"
    raw_slots = yaml.safe_load(slots_path.read_text(encoding="utf-8"))
    if isinstance(raw_slots, dict) and "slots" in raw_slots:
        raw_slots = raw_slots["slots"]

    stock_slots_raw = [s for s in raw_slots if "stocks" in s.get("endpoints", [])]
    assert len(stock_slots_raw) == 1, f"Kỳ vọng đúng 1 slot chứa 'stocks', tìm thấy: {len(stock_slots_raw)}"
    slot_raw = stock_slots_raw[0]

    assert sorted(slot_raw.get("endpoints", [])) == ["actions", "daily", "events", "fundamentals", "funds", "sp500", "stocks", "tickers"]

    raw_time_str = str(slot_raw.get("run_time_et"))
    assert raw_time_str >= "23:30", f"run_time_et của slot chứa stocks phải >= '23:30', thực tế: {raw_time_str}"

    descriptors = load_slot_descriptors()
    sharadar_slots = [s for s in descriptors if s.source == "sharadar"]
    stock_slots = [s for s in sharadar_slots if "stocks" in s.endpoints]
    assert len(stock_slots) == 1
    stock_slot = stock_slots[0]

    assert stock_slot.run_time_et >= time(23, 30)

    sharadar_times = [s.run_time_et for s in sharadar_slots]
    assert len(sharadar_times) == len(set(sharadar_times)), (
        f"Có slot sharadar bị trùng giờ (vi phạm serialize_tasks): {sharadar_times}"
    )


def test_sharadar_pull_slot_config():
    from datetime import time
    from infra.airflow.dags.factory import load_slot_descriptors

    descriptors = load_slot_descriptors()
    by_id = {s.slot_id: s for s in descriptors}
    assert "sharadar_1745" in by_id
    slot = by_id["sharadar_1745"]
    assert slot.run_time_et == time(23, 45)
    assert slot.slot_id == "sharadar_1745"
    assert sorted(slot.endpoints) == ["actions", "daily", "events", "fundamentals", "funds", "sp500", "stocks", "tickers"]


def test_slot_build_conflicting_slot_id_raises_value_error():
    from pipelines.landing.slots import build_slots

    fake_sources = {
        "sharadar": {
            "endpoints": {
                "stocks": {
                    "enabled": True,
                    "publication": {"time_et": "17:30"},
                    "pull": {"time_et": "23:45", "slot_id": "sharadar_1745"},
                },
                "tickers": {
                    "enabled": True,
                    "publication": {"time_et": "17:30"},
                    "pull": {"time_et": "23:45", "slot_id": "sharadar_conflict"},
                },
            }
        }
    }
    with pytest.raises(ValueError, match="có slot_id khác nhau"):
        build_slots(sources_cfg={"sources": fake_sources}, macro_seed_rows=[])


def test_get_run_date_uses_logical_date_when_run_late(slot_dags):
    from datetime import datetime, timezone
    from unittest.mock import patch

    by_id = {d.dag_id: d for d in slot_dags}
    get_run_date_task = by_id["ingest_sharadar_1745"].get_task("get_run_date")
    logical = datetime(2026, 10, 29, 3, 45, tzinfo=timezone.utc)
    with patch("infra.airflow.dags.factory.compute_et_run_date", wraps=compute_et_run_date) as spy:
        assert get_run_date_task.python_callable(logical_date=logical) == "2026-10-28"
        spy.assert_called_once_with(logical)


def test_sharadar_slots_check_unresolved_without_blocking_raw_complete(slot_dags):
    for dag in slot_dags:
        if not dag.dag_id.startswith("ingest_sharadar_"):
            assert "check_unresolved" not in dag.task_dict
            continue
        check = dag.get_task("check_unresolved")
        assert check.retries == 0
        assert check.trigger_rule == "all_done"
        raw_ids = {t.task_id for t in dag.tasks if t.task_id.startswith("raw_raw_")}
        assert raw_ids and raw_ids <= check.upstream_task_ids
        assert "raw_complete" not in check.downstream_task_ids
