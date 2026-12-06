from __future__ import annotations

import os

from airflow.models import DagBag
from airflow.sdk.definitions.timetables.assets import AssetTriggeredTimetable

DAGS_FOLDER = os.environ.get("AIRFLOW__CORE__DAGS_FOLDER", "/opt/airflow/dags")


def test_modeling_dag_loads_with_expected_tasks():
    dags = DagBag(dag_folder=DAGS_FOLDER)
    assert not dags.import_errors, dags.import_errors
    dag = dags.get_dag("market_data_modeling")
    assert dag is not None

    task_ids = set(dag.task_ids)
    assert {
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
    } <= task_ids


def test_modeling_dag_stamps_all_4_engine_curated_tables():
    from infra.airflow.dags.market_data_modeling import ALL_ENGINE_CURATED_TABLES

    assert set(ALL_ENGINE_CURATED_TABLES) == {
        "curated.curated_fields_price_daily",
        "curated.curated_fields_vwap_daily",
        "curated.curated_fields_fundamental_daily",
        "curated.curated_fields_group_daily",
        "curated.curated_fields_ratios_daily",
        "curated.curated_fields_rolling_daily",
        "curated.curated_macro_daily",
        "curated.curated_universe_membership",
        "curated.curated_dim_date",
    }


def test_modeling_dag_task_order():
    dags = DagBag(dag_folder=DAGS_FOLDER)
    dag = dags.get_dag("market_data_modeling")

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
    for upstream, downstream in zip(EXPECTED_ORDER, EXPECTED_ORDER[1:]):
        assert downstream in dag.get_task(upstream).downstream_task_ids, (upstream, downstream)


def test_modeling_dag_manifest_task_trigger_rule_is_all_done():
    dags = DagBag(dag_folder=DAGS_FOLDER)
    dag = dags.get_dag("market_data_modeling")

    task = dag.get_task("write_run_manifest")
    assert task.trigger_rule == "all_done"


def test_modeling_dag_manifest_task_depends_on_everything():
    dags = DagBag(dag_folder=DAGS_FOLDER)
    dag = dags.get_dag("market_data_modeling")

    for task in dag.tasks:
        if task.task_id == "write_run_manifest":
            continue
        downstream_ids = task.get_flat_relative_ids(upstream=False)
        assert "write_run_manifest" in downstream_ids, (
            f"{task.task_id} never reaches write_run_manifest — it could "
            "fail without ever being recorded in the run manifest."
        )


def test_modeling_dag_is_dataset_scheduled():
    dags = DagBag(dag_folder=DAGS_FOLDER)
    dag = dags.get_dag("market_data_modeling")

    assert isinstance(dag.timetable, AssetTriggeredTimetable)


def test_slot_dags_load_with_expected_tasks():
    from pathlib import Path
    import yaml
    from pipelines.landing.slots import build_slots

    dags = DagBag(dag_folder=DAGS_FOLDER)
    assert not dags.import_errors, dags.import_errors

    slots = build_slots()
    assert slots, "build_slots() phải trả về ít nhất 1 slot"

    contract_root = Path(os.environ.get("CONTRACT_ROOT", "/workspace/contracts/raw"))
    if not contract_root.is_dir():
        contract_root = Path(__file__).resolve().parents[3] / "contracts" / "raw"
    raw_by_source_ep: dict[tuple[str, str], list[str]] = {}
    for p in sorted(contract_root.glob("*/*.schema.yaml")):
        with p.open(encoding="utf-8") as f:
            c = yaml.safe_load(f) or {}
            raw_by_source_ep.setdefault((c["source"], c["source_endpoint"]), []).append(c["dataset"])

    for slot in slots:
        dag = dags.get_dag(f"ingest_{slot.slot_id}")
        assert dag is not None, f"DAG ingest_{slot.slot_id} không tìm thấy trong DagBag"

        task_ids = set(dag.task_ids)

        expected_landing = {f"landing_{slot.source}_{ep}" for ep in slot.endpoints}
        assert expected_landing <= task_ids, (
            f"DAG {dag.dag_id} thiếu landing task: {expected_landing - task_ids}"
        )

        expected_raw: set[str] = set()
        for ep in slot.endpoints:
            for dataset in raw_by_source_ep.get((slot.source, ep), []):
                expected_raw.add(f"raw_{dataset}")
        assert expected_raw <= task_ids, (
            f"DAG {dag.dag_id} thiếu raw task: {expected_raw - task_ids}"
        )

        assert "raw_complete" in task_ids
        assert "landing_complete" not in task_ids, "landing_complete đã được thay bằng raw_complete"

        assert "wait_full_build" in task_ids

        if slot.source == "alpaca":
            assert "wait_landing_tickers" in task_ids
            assert "check_landing_tickers" not in task_ids

        if slot.slot_id in ("sharadar_0215", "sharadar_0415"):
            assert "wait_raw_tickers" in task_ids

        if slot.slot_id == "sharadar_1745":
            assert "reapply_dependents" in task_ids

        assert "get_run_date" in task_ids

        expected_all = expected_landing | expected_raw | {"raw_complete", "get_run_date", "wait_full_build"}
        if slot.source == "alpaca":
            expected_all.add("wait_landing_tickers")
        if slot.slot_id in ("sharadar_0215", "sharadar_0415"):
            expected_all.add("wait_raw_tickers")
        if slot.slot_id == "sharadar_1745":
            expected_all.add("reapply_dependents")
        if slot.source == "sharadar":
            expected_all.add("check_unresolved")
        assert task_ids == expected_all, (
            f"DAG {dag.dag_id} có task không khớp: thừa={task_ids - expected_all}, thiếu={expected_all - task_ids}"
        )


def test_slot_dags_is_cron_et_without_catchup():
    from airflow.timetables.trigger import CronTriggerTimetable
    from pipelines.landing.slots import build_slots

    dags = DagBag(dag_folder=DAGS_FOLDER)
    slots = build_slots()
    assert slots

    for slot in slots:
        dag = dags.get_dag(f"ingest_{slot.slot_id}")
        assert dag is not None

        assert not isinstance(dag.timetable, AssetTriggeredTimetable)
        assert isinstance(dag.timetable, CronTriggerTimetable)
        expected_weekdays = f"{min(slot.weekdays)}-{max(slot.weekdays)}" if slot.weekdays else "1-5"
        expected_cron = f"{slot.run_time_et.minute} {slot.run_time_et.hour} * * {expected_weekdays}"
        summary = getattr(dag.timetable, "summary", getattr(dag.timetable, "_expression", None))
        assert summary == expected_cron, (
            f"DAG {dag.dag_id} cron mismatch: {summary} != {expected_cron}"
        )
        assert str(dag.timetable._timezone) == "America/New_York"
        assert dag.catchup is False, (
            f"DAG {dag.dag_id} có catchup=on: re-fetches identical data for every endpoint here "
            "-- see docs/superpowers/specs/2026-09-12-airflow-celery-rework-design.md §2"
        )
        assert dag.max_active_runs == 1


def test_slot_dags_start_date_covers_the_configured_backfill_window():
    import datetime as dt
    from pathlib import Path
    import yaml
    from pipelines.landing.slots import build_slots

    universe_path = Path("/workspace/configs/universes/universe.yaml")
    if not universe_path.is_file():
        universe_path = Path(__file__).resolve().parents[3] / "configs" / "universes" / "universe.yaml"
    universe = yaml.safe_load(universe_path.open(encoding="utf-8"))
    configured = dt.date.fromisoformat(str(universe["start_date"]))

    dags = DagBag(dag_folder=DAGS_FOLDER)
    slots = build_slots()
    assert slots

    for slot in slots:
        dag = dags.get_dag(f"ingest_{slot.slot_id}")
        assert dag is not None
        assert dag.start_date.date() == configured, (
            f"DAG {dag.dag_id} start_date {dag.start_date.date()} != {configured}"
        )


def test_slot_dags_tasks_use_the_data_interval_as_run_date():
    from infra.airflow.dags.factory import SLOT_RUN_DATE_EXPR
    from pipelines.landing.slots import build_slots

    dags = DagBag(dag_folder=DAGS_FOLDER)
    slots = build_slots()
    assert slots

    for slot in slots:
        dag = dags.get_dag(f"ingest_{slot.slot_id}")
        assert dag is not None
        batch_tasks = [t for t in dag.tasks if hasattr(t, "bash_command")]
        assert batch_tasks, f"DAG {dag.dag_id} không có bash task nào"
        for task in batch_tasks:
            assert f"--run-date {SLOT_RUN_DATE_EXPR}" in task.bash_command, (
                f"Task {task.task_id} trong DAG {dag.dag_id} thiếu '--run-date {SLOT_RUN_DATE_EXPR}'"
            )
            assert "{{ ds }}" not in task.bash_command, (
                f"Task {task.task_id} trong DAG {dag.dag_id} không được dùng '{{{{ ds }}}}'"
            )


def test_slot_dags_have_exactly_one_outlet_task():
    from pipelines.landing.slots import build_slots

    dags = DagBag(dag_folder=DAGS_FOLDER)
    slots = build_slots()
    assert slots

    for slot in slots:
        dag = dags.get_dag(f"ingest_{slot.slot_id}")
        assert dag is not None

        tasks_with_outlets = [task for task in dag.tasks if task.outlets]
        assert len(tasks_with_outlets) == 1, (
            f"DAG {dag.dag_id} có {len(tasks_with_outlets)} tasks có outlets, kỳ vọng 1: "
            f"{[t.task_id for t in tasks_with_outlets]}"
        )

        terminal_task = tasks_with_outlets[0]
        assert terminal_task.task_id == "raw_complete"
        dataset_uris = {dataset.uri for dataset in terminal_task.outlets}
        assert dataset_uris == {"dataset://ingestion/raw_complete"}


def test_slot_sharadar_1745_tickers_is_upstream_of_other_sharadar_tasks():
    dags = DagBag(dag_folder=DAGS_FOLDER)
    dag = dags.get_dag("ingest_sharadar_1745")
    assert dag is not None

    tickers_raw = dag.get_task("raw_raw_sharadar_tickers")
    sharadar_other_raw = [
        t for t in dag.tasks
        if t.task_id.startswith("raw_raw_sharadar_") and t.task_id != "raw_raw_sharadar_tickers"
    ]
    assert len(sharadar_other_raw) == 7
    for task in sharadar_other_raw:
        assert tickers_raw in task.upstream_list

    assert dag.get_task("raw_raw_sharadar_daily") in tickers_raw.downstream_list
    assert dag.get_task("raw_raw_sharadar_events") in tickers_raw.downstream_list
    assert dag.get_task("raw_raw_sharadar_sp500") in tickers_raw.downstream_list

    landing_tasks = [t for t in dag.tasks if t.task_id.startswith("landing_sharadar_")]
    assert len(landing_tasks) == 8
    for lt in landing_tasks:
        assert lt in tickers_raw.upstream_list


def test_slot_dags_have_no_empty_table_task_while_every_active_endpoint_is_enabled():
    from pipelines.landing.slots import build_slots

    dags = DagBag(dag_folder=DAGS_FOLDER)
    slots = build_slots()
    assert slots

    all_raw_tasks = []
    for slot in slots:
        dag = dags.get_dag(f"ingest_{slot.slot_id}")
        assert dag is not None
        raw_tasks = [
            task for task in dag.tasks
            if hasattr(task, "bash_command") and task.task_id.startswith("raw_")
        ]
        all_raw_tasks.extend(raw_tasks)

    assert all_raw_tasks, "Phải tìm thấy ít nhất 1 raw task trong các DAG slot"
    for task in all_raw_tasks:
        assert "--create-missing-as-empty" not in task.bash_command, (
            f"Task {task.task_id} mang cờ --create-missing-as-empty trong khi endpoint đang enabled"
        )


def test_slot_dags_terminal_task_depends_on_everything():
    from pipelines.landing.slots import build_slots

    dags = DagBag(dag_folder=DAGS_FOLDER)
    slots = build_slots()
    assert slots

    for slot in slots:
        dag = dags.get_dag(f"ingest_{slot.slot_id}")
        assert dag is not None

        for task in dag.tasks:
            if task.task_id in ("raw_complete", "check_unresolved"):
                continue
            downstream_ids = task.get_flat_relative_ids(upstream=False)
            assert "raw_complete" in downstream_ids, (
                f"{task.task_id} trong DAG {dag.dag_id} never reaches raw_complete — "
                "it could still be running when the Dataset outlet fires."
            )


def test_maintenance_dag_uniform_retention():
    from infra.airflow.dags.iceberg_maintenance import retention_cutoff
    import datetime as dt

    assert retention_cutoff(dt.date(2027, 1, 1)) == dt.date(2026, 1, 1)
    assert retention_cutoff(dt.date(2026, 12, 31)) == dt.date(2025, 1, 1)


def test_maintenance_dag_loads_with_expected_tasks():
    dags = DagBag(dag_folder=DAGS_FOLDER)
    assert not dags.import_errors, dags.import_errors
    dag = dags.get_dag("iceberg_maintenance")
    assert dag is not None

    task_ids = set(dag.task_ids)
    assert task_ids == {"maintain_iceberg_tables"}


def test_maintenance_dag_is_weekly_scheduled():
    dags = DagBag(dag_folder=DAGS_FOLDER)
    dag = dags.get_dag("iceberg_maintenance")

    assert not isinstance(dag.timetable, AssetTriggeredTimetable)
    assert getattr(dag.timetable, "summary", getattr(dag.timetable, "expression", None)) in {"@weekly", "0 0 * * 0"}


def test_maintenance_dag_task_count_matches_discovered_tables():
    dags = DagBag(dag_folder=DAGS_FOLDER)
    dag = dags.get_dag("iceberg_maintenance")
    assert len(dag.task_ids) == 1


