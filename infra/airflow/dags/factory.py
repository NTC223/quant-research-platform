from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pendulum
import yaml
from airflow.decorators import dag, task
from airflow.models import DAG
from airflow.operators.bash import BashOperator
from airflow.sdk import Asset
from airflow.timetables.trigger import CronTriggerTimetable
from alerting import default_args
from lakehouse_power import wake_cmd
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class SlotDescriptor:
    slot_id: str
    run_time_et: time
    weekdays: tuple[int, ...]
    source: str
    endpoints: tuple[str, ...]
    series: tuple[str, ...]


Slot = SlotDescriptor

LANDING_COMPLETE_DATASET = Asset("dataset://ingestion/landing_complete")
RAW_COMPLETE_DATASET = Asset("dataset://ingestion/raw_complete")

DEFAULT_CONFIG_ROOT = "/workspace/configs"
DEFAULT_CONTRACT_ROOT = "/workspace/contracts/raw"

FALLBACK_START_DATE = pendulum.datetime(2020, 1, 1, tz="UTC")

SPARK_EXEC_PREFIX = os.environ.get("SPARK_EXEC_PREFIX", "docker exec spark-master")
RAW_EXECUTOR_MEMORY = os.environ.get("RAW_EXECUTOR_MEMORY", "4g")


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as file:
        return yaml.safe_load(file) or {}


def discover_landing_tasks(config_root: str | Path) -> list[dict[str, Any]]:
    config_root = Path(config_root)
    data_sources_path = config_root / "sources" / "data_sources.yaml"
    config = _load_yaml(data_sources_path)

    tasks: list[dict[str, Any]] = []
    for source_name, source_config in (config.get("sources") or {}).items():
        endpoints = (source_config or {}).get("endpoints") or {}
        for endpoint_name, endpoint_config in endpoints.items():
            if not (endpoint_config or {}).get("enabled", False):
                continue
            modes = (endpoint_config or {}).get("modes") or {}
            tasks.append(
                {
                    "source": source_name,
                    "endpoint": endpoint_name,
                    "has_modes": bool(modes),
                    "backfill_schedule": (modes.get("backfill") or {}).get("schedule"),
                    "serialize": bool((source_config or {}).get("serialize_tasks", False)),
                }
            )
    return tasks


def is_reference_contract(contract_or_path: dict[str, Any] | str | Path) -> bool:
    if isinstance(contract_or_path, (str, Path)):
        try:
            contract = _load_yaml(Path(contract_or_path))
        except Exception:
            return False
    else:
        contract = contract_or_path
    return bool((contract.get("scd2") or {}).get("reference", False))


def discover_raw_tasks(
    contract_root: str | Path,
) -> list[dict[str, Any]]:
    contract_root = Path(contract_root)
    tasks: list[dict[str, Any]] = []
    for contract_path in sorted(contract_root.glob("*/*.schema.yaml")):
        contract = _load_yaml(contract_path)
        tasks.append(
            {
                "dataset": contract["dataset"],
                "source": contract["source"],
                "source_endpoint": contract["source_endpoint"],
                "path": str(contract_path),
                "is_reference": is_reference_contract(contract),
            }
        )
    return tasks


def landing_mode_expr(descriptor: dict[str, Any]) -> str | None:
    if not descriptor.get("has_modes"):
        return None
    schedule = descriptor.get("backfill_schedule")
    if schedule is None:
        return "incremental"
    if schedule == "weekly":
        return '$([ "$(date -u -d \'{{ ds }}\' +%u)" = "7" ] && echo backfill || echo incremental)'
    raise ValueError(f"unsupported backfill schedule: {schedule!r}")


def resolve_start_date(config_root: str | Path) -> pendulum.DateTime:
    universe_path = Path(config_root) / "universes" / "universe.yaml"
    if not universe_path.is_file():
        return FALLBACK_START_DATE
    raw_start_date = (_load_yaml(universe_path) or {}).get("start_date")
    if not raw_start_date:
        return FALLBACK_START_DATE
    try:
        parsed = pendulum.parse(str(raw_start_date))
    except Exception:
        return FALLBACK_START_DATE
    return pendulum.datetime(parsed.year, parsed.month, parsed.day, tz="UTC")


LANDING_RUN_DATE_EXPR = "{{ (triggering_asset_events.values() | first | first).extra['run_date'] }}"

SLOT_RUN_DATE_EXPR = "{{ ti.xcom_pull(task_ids='get_run_date') }}"


def compute_et_run_date(now: Any = None) -> str:
    tz = ZoneInfo("America/New_York")
    if now is None:
        dt = datetime.now(tz)
    elif getattr(now, "tzinfo", None) is None:
        dt = now.replace(tzinfo=tz)
    else:
        dt = now.astimezone(tz)
    return dt.date().isoformat()


def build_landing_dag(config_root: str | Path = DEFAULT_CONFIG_ROOT) -> DAG:
    config_root = Path(config_root)
    data_sources_config_path = config_root / "sources" / "data_sources.yaml"

    landing_descriptors = discover_landing_tasks(config_root)

    @dag(
        dag_id="market_data_ingestion",
        schedule=CronTriggerTimetable("30 0 * * *", timezone="America/New_York"),
        start_date=resolve_start_date(config_root),
        catchup=False,
        max_active_runs=1,
        is_paused_upon_creation=True,
        default_args=default_args(timeout_minutes=360, retries=2),
        tags=["ingestion", "landing"],
    )
    def market_data_ingestion():
        landing_tasks: list[BashOperator] = []
        previous_in_chain: dict[str, BashOperator] = {}
        for descriptor in landing_descriptors:
            source = descriptor["source"]
            endpoint = descriptor["endpoint"]
            mode = landing_mode_expr(descriptor)
            mode_flag = f"--mode {mode} " if mode else ""
            chained = descriptor["serialize"] and source in previous_in_chain
            landing_task = BashOperator(
                task_id=f"landing_{source}_{endpoint}",
                bash_command=(
                    "cd /workspace && python -m pipelines.landing.run_batch "
                    f"--config {data_sources_config_path} "
                    f"--source {source} --endpoint {endpoint} "
                    f"{mode_flag}"
                    "--run-date {{ ds }}"
                ),
                trigger_rule="all_done" if chained else "all_success",
            )
            if chained:
                previous_in_chain[source] >> landing_task
            if descriptor["serialize"]:
                previous_in_chain[source] = landing_task
            landing_tasks.append(landing_task)

        @task(task_id="landing_complete", outlets=[LANDING_COMPLETE_DATASET])
        def landing_complete(ds=None, outlet_events=None):
            outlet_events[LANDING_COMPLETE_DATASET].extra = {"run_date": ds}

        terminal_task = landing_complete()
        for landing_task in landing_tasks:
            landing_task >> terminal_task

    return market_data_ingestion()


def build_raw_dag(
    config_root: str | Path = DEFAULT_CONFIG_ROOT,
    contract_root: str | Path = DEFAULT_CONTRACT_ROOT,
) -> DAG:
    config_root = Path(config_root)
    contract_root = Path(contract_root)

    enabled_landing_keys = {
        (d["source"], d["endpoint"]) for d in discover_landing_tasks(config_root)
    }
    raw_descriptors = discover_raw_tasks(contract_root)

    @dag(
        dag_id="market_data_raw",
        default_args=default_args(timeout_minutes=180, retries=0),
        schedule=[LANDING_COMPLETE_DATASET],
        start_date=resolve_start_date(config_root),
        catchup=False,
        max_active_runs=1,
        is_paused_upon_creation=False,
        tags=["ingestion", "raw"],
    )
    def market_data_raw():
        raw_tasks: list[BashOperator] = []
        source_ref_tasks: dict[str, list[BashOperator]] = {}
        source_other_tasks: dict[str, list[BashOperator]] = {}
        for descriptor in raw_descriptors:
            key = (descriptor["source"], descriptor["source_endpoint"])
            extra_flags = "" if key in enabled_landing_keys else "--create-missing-as-empty --skip-missing-landing "
            task_op = BashOperator(
                task_id=f"raw_{descriptor['dataset']}",
                bash_command=(
                    wake_cmd("spark")
                    + f"{SPARK_EXEC_PREFIX} spark-submit "
                    "--master spark://spark-master:7077 "
                    "--conf spark.cores.max=1 "
                    f"--conf spark.executor.memory={RAW_EXECUTOR_MEMORY} "
                    "--driver-memory 512m "
                    "/workspace/pipelines/raw/run_batch.py "
                    f"--contracts-root {contract_root} "
                    f"--contract {descriptor['path']} "
                    f"{extra_flags}"
                    f"--run-date {LANDING_RUN_DATE_EXPR}"
                ),
                pool="spark_raw",
            )
            raw_tasks.append(task_op)

            source = descriptor["source"]
            is_ref = descriptor.get("is_reference")
            if is_ref is None:
                is_ref = is_reference_contract(descriptor.get("path", ""))
            if is_ref:
                source_ref_tasks.setdefault(source, []).append(task_op)
            else:
                source_other_tasks.setdefault(source, []).append(task_op)

        for source, ref_tasks in source_ref_tasks.items():
            for ref_task in ref_tasks:
                for other_task in source_other_tasks.get(source, []):
                    ref_task >> other_task

        @task(task_id="raw_complete", outlets=[RAW_COMPLETE_DATASET])
        def raw_complete(triggering_asset_events=None, outlet_events=None):
            event = next(iter(triggering_asset_events.values()))[0]
            outlet_events[RAW_COMPLETE_DATASET].extra = {"run_date": event.extra["run_date"]}

        terminal_task = raw_complete()
        for raw_task in raw_tasks:
            raw_task >> terminal_task

    return market_data_raw()


def format_cron_weekdays(weekdays: tuple[int, ...] | list[int] | None) -> str:
    if not weekdays:
        return "1-5"
    sorted_days = sorted(set(weekdays))
    if len(sorted_days) > 1 and sorted_days == list(range(sorted_days[0], sorted_days[-1] + 1)):
        return f"{sorted_days[0]}-{sorted_days[-1]}"
    return ",".join(map(str, sorted_days))


def load_slot_descriptors(config_root: str | Path = DEFAULT_CONFIG_ROOT) -> list[SlotDescriptor]:
    config_root = Path(config_root)
    slots_path = config_root / "airflow" / "slots.yaml"
    if not slots_path.is_file():
        fallback = Path("/workspace/configs/airflow/slots.yaml")
        if fallback.is_file():
            slots_path = fallback
        else:
            repo_configs = Path(__file__).resolve().parents[3] / "configs" / "airflow" / "slots.yaml"
            if repo_configs.is_file():
                slots_path = repo_configs

    if not slots_path.is_file():
        raise FileNotFoundError(
            f"Không tìm thấy file {slots_path}. "
            "Chạy 'python -m pipelines.landing.slots --write configs/airflow/slots.yaml' để sinh file."
        )

    raw_data = _load_yaml(slots_path)
    if isinstance(raw_data, dict) and "slots" in raw_data:
        items = raw_data["slots"]
    elif isinstance(raw_data, list):
        items = raw_data
    else:
        items = []

    slots: list[SlotDescriptor] = []
    for item in items:
        run_time_raw = item["run_time_et"]
        if isinstance(run_time_raw, str):
            run_time = time.fromisoformat(run_time_raw)
        elif isinstance(run_time_raw, int):
            run_time = time(run_time_raw // 60, run_time_raw % 60)
        elif isinstance(run_time_raw, time):
            run_time = run_time_raw
        else:
            raise ValueError(f"Invalid run_time_et: {run_time_raw}")
        slots.append(
            SlotDescriptor(
                slot_id=item["slot_id"],
                run_time_et=run_time,
                weekdays=tuple(item.get("weekdays") or ()),
                source=item["source"],
                endpoints=tuple(item.get("endpoints") or ()),
                series=tuple(item.get("series") or ()),
            )
        )
    return slots


build_slots = load_slot_descriptors


def bootstrap_run_date(now: Any = None) -> str:
    today = datetime.fromisoformat(compute_et_run_date(now)).date()
    return (today - timedelta(days=1)).isoformat()


def in_tickers_gap(now: Any = None) -> bool:
    et = (now or datetime.now(ZoneInfo("America/New_York"))).astimezone(ZoneInfo("America/New_York"))
    return et.weekday() < 5 and time(17, 30) <= et.time() < time(23, 45)


def landing_has_deliveries(keys: list[str]) -> bool:
    return any(key.endswith("/_SUCCESS.json") for key in keys)


def build_bootstrap_dag(
    config_root: str | Path = DEFAULT_CONFIG_ROOT,
    contract_root: str | Path = DEFAULT_CONTRACT_ROOT,
) -> DAG:
    config_root = Path(config_root)
    contract_root = Path(contract_root)
    data_sources_config_path = config_root / "sources" / "data_sources.yaml"

    landing_descriptors = discover_landing_tasks(config_root)
    enabled_landing_keys = {(d["source"], d["endpoint"]) for d in landing_descriptors}
    raw_descriptors = discover_raw_tasks(contract_root)

    with DAG(
        dag_id="lakehouse_bootstrap",
        schedule="@once",
        start_date=resolve_start_date(config_root),
        catchup=False,
        max_active_runs=1,
        is_paused_upon_creation=True,
        default_args=default_args(timeout_minutes=720, retries=2),
        tags=["ingestion", "bootstrap"],
    ) as dag_obj:
        @task.short_circuit(task_id="check_landing_empty")
        def check_landing_empty() -> bool:
            from pipelines.landing.files import list_keys

            write_target = os.environ.get(
                "WRITE_TARGET",
                "minio" if os.environ.get("AWS_ENDPOINT_URL") else "local",
            )
            landing_root = os.environ.get("LANDING_ROOT", "/tmp/lakehouse-landing")
            keys = list_keys(
                write_target=write_target,
                landing_root=landing_root,
                bucket="lakehouse",
                prefix="landing/",
            )
            return not landing_has_deliveries(keys)

        @task(task_id="get_run_date")
        def get_run_date(dag_run=None) -> str:
            if in_tickers_gap():
                raise RuntimeError(
                    "Danh bạ tickers chưa cập nhật phiên hôm nay (đợt 23:30 ET); chạy lại sau 23:45 ET."
                )
            if dag_run and getattr(dag_run, "conf", None) and dag_run.conf.get("run_date"):
                return str(dag_run.conf["run_date"])
            return bootstrap_run_date()

        run_date_task = get_run_date()
        check_landing_empty() >> run_date_task

        ordered = sorted(landing_descriptors, key=lambda d: d["endpoint"] != "tickers")
        landing_tasks: dict[tuple[str, str], BashOperator] = {}
        previous_in_chain: dict[str, BashOperator] = {}
        for descriptor in ordered:
            source, endpoint = descriptor["source"], descriptor["endpoint"]
            mode_flag = "--mode backfill " if descriptor["has_modes"] else ""
            landing_task = BashOperator(
                task_id=f"landing_{source}_{endpoint}",
                bash_command=(
                    "cd /workspace && python -m pipelines.landing.run_batch "
                    f"--config {data_sources_config_path} "
                    f"--source {source} --endpoint {endpoint} "
                    f"{mode_flag}"
                    "--slot-id manual "
                    f"--run-date {SLOT_RUN_DATE_EXPR}"
                ),
            )
            if descriptor["serialize"] and source in previous_in_chain:
                previous_in_chain[source] >> landing_task
            else:
                run_date_task >> landing_task
            if descriptor["serialize"]:
                previous_in_chain[source] = landing_task
            landing_tasks[(source, endpoint)] = landing_task

        tickers_landing = landing_tasks[("sharadar", "tickers")]
        tickers_landing >> landing_tasks[("alpaca", "daily_bars")]

        reference_raw: list[BashOperator] = []
        other_raw: list[BashOperator] = []
        for descriptor in raw_descriptors:
            key = (descriptor["source"], descriptor["source_endpoint"])
            extra_flags = "" if key in enabled_landing_keys else "--create-missing-as-empty --skip-missing-landing "
            raw_task = BashOperator(
                task_id=f"raw_{descriptor['dataset']}",
                bash_command=(
                    wake_cmd("spark")
                    + f"{SPARK_EXEC_PREFIX} spark-submit "
                    "--master spark://spark-master:7077 "
                    "--conf spark.executor.cores=2 "
                    "--conf spark.cores.max=2 "
                    f"--conf spark.executor.memory={RAW_EXECUTOR_MEMORY} "
                    "--driver-memory 512m "
                    "/workspace/pipelines/raw/run_batch.py "
                    f"--contracts-root {contract_root} "
                    f"--contract {descriptor['path']} "
                    f"{extra_flags}"
                    "--slot-id manual "
                    f"--run-date {SLOT_RUN_DATE_EXPR}"
                ),
                pool="spark_raw",
            )
            (reference_raw if descriptor["is_reference"] else other_raw).append(raw_task)
            if key in landing_tasks:
                landing_tasks[key] >> raw_task

        for ref_task in reference_raw[1:]:
            reference_raw[0] >> ref_task
        for ref_task in reference_raw:
            ref_task >> other_raw

        @task(task_id="raw_complete", outlets=[RAW_COMPLETE_DATASET])
        def raw_complete(ti=None, outlet_events=None, _endpoints=sorted(e for _, e in enabled_landing_keys)):
            outlet_events[RAW_COMPLETE_DATASET].extra = {
                "slot_id": "manual",
                "endpoints": list(_endpoints),
                "run_date": str(ti.xcom_pull(task_ids="get_run_date")),
            }

        terminal_task = raw_complete()
        for raw_task in reference_raw + other_raw:
            raw_task >> terminal_task

    return dag_obj


def build_slot_dags(
    config_root: str | Path = DEFAULT_CONFIG_ROOT,
    contract_root: str | Path = DEFAULT_CONTRACT_ROOT,
) -> list[DAG]:
    config_root = Path(config_root)
    contract_root = Path(contract_root)
    data_sources_config_path = config_root / "sources" / "data_sources.yaml"

    slots = load_slot_descriptors(config_root)

    landing_descriptors = discover_landing_tasks(config_root)
    landing_map = {(d["source"], d["endpoint"]): d for d in landing_descriptors}
    enabled_landing_keys = set(landing_map.keys())

    raw_descriptors = discover_raw_tasks(contract_root)

    dags: list[DAG] = []

    for slot in slots:
        cron_weekdays = format_cron_weekdays(slot.weekdays)
        cron_expr = f"{slot.run_time_et.minute} {slot.run_time_et.hour} * * {cron_weekdays}"

        dag_obj = DAG(
            dag_id=f"ingest_{slot.slot_id}",
            schedule=CronTriggerTimetable(cron_expr, timezone="America/New_York"),
            start_date=resolve_start_date(config_root),
            catchup=False,
            max_active_runs=1,
            is_paused_upon_creation=True,
            default_args=default_args(timeout_minutes=360, retries=2),
            tags=["ingestion", "slot", slot.source, slot.slot_id],
        )

        with dag_obj:
            @task.sensor(
                task_id="wait_full_build",
                mode="reschedule",
                poke_interval=60,
                timeout=23 * 3600,
            )
            def wait_full_build(ti=None) -> bool:
                try:
                    count = ti.get_dr_count(dag_id="lakehouse_bootstrap", states=["queued", "running"])
                    return count == 0
                except Exception as exc:
                    from pipelines.transient import is_transient

                    if is_transient(exc):
                        return False
                    raise

            wait_full_build_task = wait_full_build()

            @task(task_id="get_run_date")
            def get_run_date(run_date=None, params=None, dag_run=None, logical_date=None) -> str:
                if run_date:
                    return str(run_date)
                if params and params.get("run_date"):
                    return str(params["run_date"])
                if dag_run and getattr(dag_run, "conf", None) and dag_run.conf.get("run_date"):
                    return str(dag_run.conf["run_date"])
                if logical_date is not None:
                    return compute_et_run_date(logical_date)
                return compute_et_run_date()

            run_date_task = get_run_date()
            wait_full_build_task >> run_date_task

            alpaca_sensor: Any = None
            if slot.source == "alpaca":
                @task.sensor(
                    task_id="wait_landing_tickers",
                    mode="reschedule",
                    poke_interval=60,
                    timeout=23 * 3600,
                )
                def wait_landing_tickers(run_date=None, ti=None) -> bool:
                    try:
                        from datetime import date, timedelta
                        from pipelines.landing.files import list_keys

                        effective_run_date = (
                            run_date
                            or (ti.xcom_pull(task_ids="get_run_date") if ti else None)
                        )
                        if not effective_run_date:
                            raise ValueError("run_date must be provided via get_run_date task or argument")
                        run_d = date.fromisoformat(str(effective_run_date))
                        prev_d = (run_d - timedelta(days=1)).isoformat()
                        write_target = os.environ.get(
                            "WRITE_TARGET",
                            "minio" if os.environ.get("AWS_ENDPOINT_URL") else "local",
                        )
                        landing_root = os.environ.get("LANDING_ROOT", "/tmp/lakehouse-landing")
                        bucket = "lakehouse"
                        search_prefix = f"landing/sharadar/tickers/dt={prev_d}/"
                        keys = list_keys(
                            write_target=write_target,
                            landing_root=landing_root,
                            bucket=bucket,
                            prefix=search_prefix,
                        )
                        return any(k.endswith("_SUCCESS.json") for k in keys)
                    except Exception as exc:
                        from pipelines.transient import is_transient

                        if is_transient(exc):
                            return False
                        raise

                alpaca_sensor = wait_landing_tickers()
                run_date_task >> alpaca_sensor

            raw_tickers_sensor: Any = None
            if slot.slot_id in ("sharadar_0215", "sharadar_0415"):
                @task.sensor(
                    task_id="wait_raw_tickers",
                    mode="reschedule",
                    poke_interval=60,
                    timeout=23 * 3600,
                )
                def wait_raw_tickers(run_date=None, ti=None) -> bool:
                    try:
                        from datetime import date, timedelta
                        from pyiceberg.catalog import load_catalog
                        from pipelines.modeling.build_inputs import tickers_unit_applied

                        effective_run_date = (
                            run_date
                            or (ti.xcom_pull(task_ids="get_run_date") if ti else None)
                        )
                        if not effective_run_date:
                            raise ValueError("run_date must be provided via get_run_date task or argument")
                        run_d = date.fromisoformat(str(effective_run_date))
                        prev_d = run_d - timedelta(days=1)
                        catalog = load_catalog("default")
                        return tickers_unit_applied(catalog, prev_d)
                    except Exception as exc:
                        from pipelines.transient import is_transient

                        if is_transient(exc):
                            return False
                        raise

                raw_tickers_sensor = wait_raw_tickers()
                run_date_task >> raw_tickers_sensor

            landing_tasks: list[BashOperator] = []
            previous_in_chain: dict[str, BashOperator] = {}

            for endpoint in slot.endpoints:
                descriptor = landing_map.get((slot.source, endpoint), {})
                mode = landing_mode_expr(descriptor)
                mode_flag = f"--mode {mode} " if mode else ""
                chained = descriptor.get("serialize", False) and slot.source in previous_in_chain
                if slot.source == "fred":
                    series_flags = " ".join(f"--series-id {s}" for s in slot.series)
                    series_param = f"{series_flags} " if series_flags else ""
                    bash_cmd = (
                        "cd /workspace && python -m pipelines.landing.run_batch "
                        f"--config {data_sources_config_path} "
                        f"--source {slot.source} --endpoint {endpoint} "
                        f"--slot-id {slot.slot_id} "
                        f"{series_param}"
                        f"--run-date {SLOT_RUN_DATE_EXPR}"
                    )
                else:
                    bash_cmd = (
                        "cd /workspace && python -m pipelines.landing.run_batch "
                        f"--config {data_sources_config_path} "
                        f"--source {slot.source} --endpoint {endpoint} "
                        f"{mode_flag}"
                        f"--slot-id {slot.slot_id} "
                        f"--run-date {SLOT_RUN_DATE_EXPR}"
                    )
                landing_task = BashOperator(
                    task_id=f"landing_{slot.source}_{endpoint}",
                    bash_command=bash_cmd,
                    trigger_rule="all_done" if chained else "all_success",
                )
                if alpaca_sensor is not None:
                    alpaca_sensor >> landing_task
                else:
                    run_date_task >> landing_task
                if chained:
                    previous_in_chain[slot.source] >> landing_task
                if descriptor.get("serialize", False):
                    previous_in_chain[slot.source] = landing_task
                landing_tasks.append(landing_task)

            raw_tasks: list[BashOperator] = []
            source_ref_tasks: list[BashOperator] = []
            source_other_tasks: list[BashOperator] = []

            slot_raw_descriptors = [
                d for d in raw_descriptors
                if d["source"] == slot.source and d["source_endpoint"] in slot.endpoints
            ]

            for descriptor in slot_raw_descriptors:
                key = (descriptor["source"], descriptor["source_endpoint"])
                extra_flags = "" if key in enabled_landing_keys else "--create-missing-as-empty --skip-missing-landing "
                task_op = BashOperator(
                    task_id=f"raw_{descriptor['dataset']}",
                    bash_command=(
                        wake_cmd("spark")
                        + f"{SPARK_EXEC_PREFIX} spark-submit "
                        "--master spark://spark-master:7077 "
                        "--conf spark.executor.cores=2 "
                        "--conf spark.cores.max=2 "
                        f"--conf spark.executor.memory={RAW_EXECUTOR_MEMORY} "
                        "--driver-memory 512m "
                        "/workspace/pipelines/raw/run_batch.py "
                        f"--contracts-root {contract_root} "
                        f"--contract {descriptor['path']} "
                        f"{extra_flags}"
                        f"--slot-id {slot.slot_id} "
                        f"--run-date {SLOT_RUN_DATE_EXPR}"
                    ),
                    pool="spark_raw",
                )
                raw_tasks.append(task_op)
                is_ref = descriptor.get("is_reference")
                if is_ref is None:
                    is_ref = is_reference_contract(descriptor.get("path", ""))
                if is_ref:
                    source_ref_tasks.append(task_op)
                else:
                    source_other_tasks.append(task_op)

            reapply_dependents_task: Any = None
            if slot.slot_id == "sharadar_1745":
                @task(task_id="reapply_dependents", trigger_rule="all_success", pool="spark_raw")
                def reapply_dependents(ti=None, run_date=None):
                    import os
                    import subprocess
                    from pyiceberg.catalog import load_catalog
                    from pipelines.modeling.build_inputs import open_intent_tables
                    from lakehouse_power import wake_cmd

                    catalog = load_catalog("default")
                    open_tables = set(open_intent_tables(catalog))

                    effective_run_date = (
                        run_date
                        or (ti.xcom_pull(task_ids="get_run_date") if ti else None)
                    )
                    if not effective_run_date:
                        effective_run_date = compute_et_run_date()

                    dependent_contracts = [
                        ("raw_sharadar_insiders", f"{contract_root}/sharadar/raw_sharadar_insiders.schema.yaml"),
                        ("raw_sharadar_holdings_ticker", f"{contract_root}/sharadar/raw_sharadar_holdings_ticker.schema.yaml"),
                    ]
                    for tbl_name, contract_path in dependent_contracts:
                        if any(tbl_name in t for t in open_tables):
                            cmd = (
                                wake_cmd("spark")
                                + f"{SPARK_EXEC_PREFIX} spark-submit "
                                "--master spark://spark-master:7077 "
                                "--conf spark.executor.cores=2 "
                                "--conf spark.cores.max=2 "
                                f"--conf spark.executor.memory={RAW_EXECUTOR_MEMORY} "
                                "--driver-memory 512m "
                                "/workspace/pipelines/raw/run_batch.py "
                                f"--contracts-root {contract_root} "
                                f"--contract {contract_path} "
                                "--slot-id sharadar_1745 "
                                f"--run-date {effective_run_date}"
                            )
                            subprocess.run(cmd, shell=True, check=True, executable="/bin/bash")

                reapply_dependents_task = reapply_dependents()

            if source_ref_tasks:
                for ref_task in source_ref_tasks:
                    for other_task in source_other_tasks:
                        ref_task >> other_task
                    for landing_task in landing_tasks:
                        landing_task >> ref_task
                if reapply_dependents_task is not None and source_ref_tasks:
                    source_ref_tasks[0] >> reapply_dependents_task
            else:
                for landing_task in landing_tasks:
                    for raw_task in raw_tasks:
                        landing_task >> raw_task
                if raw_tickers_sensor is not None:
                    for raw_task in raw_tasks:
                        raw_tickers_sensor >> raw_task

            @task(task_id="raw_complete", outlets=[RAW_COMPLETE_DATASET])
            def raw_complete(
                run_date=None,
                ti=None,
                outlet_events=None,
                _endpoints=slot.endpoints,
                _slot_id=slot.slot_id,
            ):
                effective_run_date = (
                    run_date
                    or (ti.xcom_pull(task_ids="get_run_date") if ti else None)
                )
                if not effective_run_date:
                    raise ValueError("run_date must be provided via get_run_date task or argument")
                outlet_events[RAW_COMPLETE_DATASET].extra = {
                    "slot_id": _slot_id,
                    "endpoints": list(_endpoints),
                    "run_date": str(effective_run_date),
                }

            terminal_task = raw_complete()
            if raw_tasks:
                for raw_task in raw_tasks:
                    raw_task >> terminal_task
            elif landing_tasks:
                for landing_task in landing_tasks:
                    landing_task >> terminal_task
            else:
                run_date_task >> terminal_task

            if reapply_dependents_task is not None:
                reapply_dependents_task >> terminal_task

            if slot.source == "sharadar":
                @task(task_id="check_unresolved", retries=0, trigger_rule="all_done")
                def check_unresolved(ti=None, _slot_id=slot.slot_id):
                    from datetime import date

                    from pyiceberg.catalog import load_catalog

                    from pipelines.modeling.build_inputs import read_load_log
                    from pipelines.raw.unresolved_alert import unresolved_alerts

                    run_d = date.fromisoformat(str(ti.xcom_pull(task_ids="get_run_date")))
                    alerts = unresolved_alerts(read_load_log(load_catalog("default")), run_d, _slot_id)
                    if alerts:
                        lines = [
                            f"  - {a.target_table}: {a.rows_unresolved}/{a.rows_delivered} dòng "
                            f"({a.share:.1%} > {a.max_share:.0%})"
                            for a in alerts
                        ]
                        raise ValueError(f"__unresolved vượt ngưỡng, lượt {run_d} {_slot_id}:\n" + "\n".join(lines))
                    print(f"__unresolved trong ngưỡng: lượt {run_d} {_slot_id}")

                check_task = check_unresolved()
                for raw_task in raw_tasks:
                    raw_task >> check_task

        dags.append(dag_obj)

    return dags
