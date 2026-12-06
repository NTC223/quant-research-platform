from __future__ import annotations

import json
from typing import Any

import pendulum
from airflow.decorators import task
from airflow.exceptions import AirflowSkipException
from airflow.models import DAG
from airflow.operators.bash import BashOperator
from airflow.operators.empty import EmptyOperator
from airflow.sdk import Asset
from airflow.timetables.trigger import CronTriggerTimetable
from alerting import default_args, failure_callback

POOL_DAY_DONE = Asset("dataset://pool/day_complete")
PLAN_REQUIRED_KEYS = ("skip", "session_d", "run_no", "batches", "build_id")
GATHER_FINALIZE_REQUIRED_KEYS = ("held", "late", "session_d", "trade_date", "build_id")


def runner_cmd(module: str, args: str) -> str:
    return f"docker exec pool-runner python -m {module} {args}"


def parse_runner_json(
    raw_output: str,
    required_keys: tuple[str, ...] | set[str] | list[str] | None = None,
) -> dict[str, Any]:
    if not isinstance(raw_output, str) or not raw_output.strip():
        raise ValueError("Lệnh runner không trả stdout nào để parse JSON")

    lines = raw_output.strip().splitlines()
    candidate_errors: list[str] = []

    for line in reversed(lines):
        line_str = line.strip()
        if not (line_str.startswith("{") and line_str.endswith("}")):
            continue
        try:
            data = json.loads(line_str)
        except Exception as e:
            candidate_errors.append(f"JSON decode error: {e}")
            continue

        if not isinstance(data, dict):
            continue

        if required_keys:
            missing = set(required_keys) - set(data.keys())
            if missing:
                candidate_errors.append(f"JSON thiếu các khoá bắt buộc: {sorted(missing)}")
                continue

        return data

    msg = "Không tìm thấy dòng JSON hợp lệ từ output runner."
    if candidate_errors:
        msg += f" Chi tiết lỗi: {'; '.join(candidate_errors)}."
    msg += f" Output gốc: {raw_output!r}"
    raise ValueError(msg)


class RunnerBashOperator(BashOperator):
    def __init__(
        self,
        *,
        required_keys: tuple[str, ...] | None = None,
        parse_json: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.required_keys = required_keys
        self.parse_json = parse_json or (required_keys is not None) or kwargs.get("do_xcom_push", False)

    def execute(self, context: Any) -> Any:
        res = super().execute(context)
        if self.parse_json:
            return parse_runner_json(res, self.required_keys)
        return res


class BatchBashOperator(BashOperator):
    template_fields = tuple(set(BashOperator.template_fields) | {"batch_no"})

    def __init__(self, *, batch_no: int | str = 0, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.batch_no = batch_no


def _alert_if_held_or_late(res: dict[str, Any], context: dict[str, Any]) -> None:
    held = bool(res.get("held"))
    late = bool(res.get("late"))
    reason = res.get("reason", "unknown")
    session_d = res.get("session_d", "unknown")
    alert_ctx = dict(context)
    alert_ctx["exception"] = (
        f"[Pool Finalize] session_d={session_d} "
        f"{'HELD (danh mục bị giữ) ' if held else ''}"
        f"{'LATE (hoàn tất sau 09:30 ET) ' if late else ''}"
        f"reason={reason}"
    )
    failure_callback(alert_ctx)


with DAG(
    dag_id="pool_finalize",
    schedule=CronTriggerTimetable("5 9 * * *", timezone="America/New_York"),
    start_date=pendulum.datetime(2026, 10, 20, tz="America/New_York"),
    catchup=False,
    max_active_runs=1,
    default_args=default_args(timeout_minutes=60, retries=0),
    tags=["pool", "finalize"],
    is_paused_upon_creation=False,
) as dag:
    plan_finalize = RunnerBashOperator(
        task_id="plan_finalize",
        bash_command=runner_cmd("app.pool.night_cli", "plan --mode finalize"),
        do_xcom_push=True,
        required_keys=PLAN_REQUIRED_KEYS,
        pool="pool_night",
    )

    @task.branch(task_id="check_skip")
    def check_skip(plan: dict[str, Any] | None, **context: Any) -> str:
        if not plan or plan.get("skip"):
            if plan and (plan.get("held") or plan.get("late")):
                _alert_if_held_or_late(plan, context)
            return "skip_end"
        batches = plan.get("batches") or []
        if not batches:
            return "gather_finalize"
        return "batch_list_finalize"

    skip_branch = check_skip(plan_finalize.output)
    skip_end = EmptyOperator(task_id="skip_end")

    @task(task_id="batch_list_finalize", pool="pool_night")
    def batch_list_finalize(plan: dict[str, Any] | None) -> list[int]:
        if not plan or plan.get("skip"):
            return []
        batches = plan.get("batches") or []
        return [int(b) for b in batches]

    batches = batch_list_finalize(plan_finalize.output)

    batch = BatchBashOperator.partial(
        task_id="batch",
        bash_command=runner_cmd(
            "app.pool.night_cli",
            "batch --session-d {{ (ti.xcom_pull(task_ids='plan_finalize') or {}).get('session_d', '') }} "
            "--run-no {{ (ti.xcom_pull(task_ids='plan_finalize') or {}).get('run_no', '') }} "
            "--batch-no {{ task.batch_no }}",
        ),
        pool="pool_batch",
    ).expand(batch_no=batches)

    gather_finalize = RunnerBashOperator(
        task_id="gather_finalize",
        bash_command=runner_cmd(
            "app.pool.night_cli",
            "gather --mode finalize --session-d {{ (ti.xcom_pull(task_ids='plan_finalize') or {}).get('session_d', '') }} "
            "--run-no {{ (ti.xcom_pull(task_ids='plan_finalize') or {}).get('run_no', '') }}",
        ),
        do_xcom_push=True,
        required_keys=GATHER_FINALIZE_REQUIRED_KEYS,
        trigger_rule="none_failed_min_one_success",
        pool="pool_night",
    )

    pool_mega_pnl = RunnerBashOperator(
        task_id="pool_mega_pnl",
        bash_command=runner_cmd(
            "app.pool.mega_cli",
            "--phase pnl "
            "--logical-date {{ ti.xcom_pull(task_ids='gather_finalize')['session_d'] }} "
            "--data-build-id {{ ti.xcom_pull(task_ids='gather_finalize')['build_id'] }}",
        ),
        pool="pool_night",
    )

    pool_stop = RunnerBashOperator(
        task_id="pool_stop",
        bash_command=runner_cmd(
            "app.pool.mega_cli",
            "--phase stop "
            "--logical-date {{ ti.xcom_pull(task_ids='gather_finalize')['session_d'] }} "
            "--data-build-id {{ ti.xcom_pull(task_ids='gather_finalize')['build_id'] }}",
        ),
        pool="pool_night",
    )

    @task.branch(task_id="check_held")
    def check_held(gather_res: dict[str, Any] | None, **context: Any) -> str:
        if not gather_res:
            return "held_end"
        held = bool(gather_res.get("held"))
        late = bool(gather_res.get("late"))
        if held or late:
            _alert_if_held_or_late(gather_res, context)
        if held:
            return "held_end"
        return "pool_mega"

    held_branch = check_held(gather_finalize.output)
    held_end = EmptyOperator(task_id="held_end")

    pool_mega = RunnerBashOperator(
        task_id="pool_mega",
        bash_command=runner_cmd(
            "app.pool.mega_cli",
            "--phase mega "
            "--trade-date {{ ti.xcom_pull(task_ids='gather_finalize')['trade_date'] }} "
            "--data-build-id {{ ti.xcom_pull(task_ids='gather_finalize')['build_id'] }}",
        ),
        pool="pool_night",
    )

    @task(
        task_id="publish_pool_day",
        trigger_rule="all_success",
        outlets=[POOL_DAY_DONE],
    )
    def publish_pool_day(**context: Any) -> None:
        ti = context["ti"]
        gather_res = ti.xcom_pull(task_ids="gather_finalize")
        if not gather_res:
            raise AirflowSkipException("Không có kết quả gather_finalize -- không có pool day để công bố")
        if gather_res.get("held"):
            raise AirflowSkipException("Phiên bị held -- không phát asset POOL_DAY_DONE")
        session_d = gather_res.get("session_d")
        if not session_d:
            raise ValueError("gather_finalize không trả session_d hợp lệ")
        context["outlet_events"][POOL_DAY_DONE].extra = {"run_date": session_d}

    plan_finalize >> skip_branch >> [batches, gather_finalize, skip_end]
    batches >> batch >> gather_finalize >> pool_mega_pnl >> pool_stop >> held_branch >> [pool_mega, held_end]
    pool_mega >> publish_pool_day()
