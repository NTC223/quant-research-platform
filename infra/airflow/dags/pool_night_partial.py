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
from alerting import default_args


PLAN_REQUIRED_KEYS = ("skip", "session_d", "run_no", "batches", "build_id")
GATHER_REQUIRED_KEYS = ("status", "session_d", "run_no")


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


with DAG(
    dag_id="pool_night_partial",
    schedule=[Asset("dataset://curated/build")],
    start_date=pendulum.datetime(2026, 10, 20, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    default_args=default_args(timeout_minutes=60, retries=0),
    tags=["pool", "partial"],
    is_paused_upon_creation=False,
) as dag:
    plan_partial = RunnerBashOperator(
        task_id="plan_partial",
        bash_command=runner_cmd("app.pool.night_cli", "plan --mode partial"),
        do_xcom_push=True,
        required_keys=PLAN_REQUIRED_KEYS,
        pool="pool_night",
    )

    @task.branch(task_id="check_skip")
    def check_skip(plan: dict[str, Any] | None) -> str:
        if not plan or plan.get("skip"):
            return "skip_end"
        batches = plan.get("batches") or []
        if not batches:
            return "gather_partial"
        return "batch_list_partial"

    skip_branch = check_skip(plan_partial.output)
    skip_end = EmptyOperator(task_id="skip_end")

    @task(task_id="batch_list_partial", pool="pool_night")
    def batch_list_partial(plan: dict[str, Any] | None) -> list[int]:
        if not plan or plan.get("skip"):
            return []
        batches = plan.get("batches") or []
        return [int(b) for b in batches]

    batches = batch_list_partial(plan_partial.output)

    batch = BatchBashOperator.partial(
        task_id="batch",
        bash_command=runner_cmd(
            "app.pool.night_cli",
            "batch --session-d {{ (ti.xcom_pull(task_ids='plan_partial') or {}).get('session_d', '') }} "
            "--run-no {{ (ti.xcom_pull(task_ids='plan_partial') or {}).get('run_no', '') }} "
            "--batch-no {{ task.batch_no }}",
        ),
        pool="pool_batch",
    ).expand(batch_no=batches)

    gather_partial = RunnerBashOperator(
        task_id="gather_partial",
        bash_command=runner_cmd(
            "app.pool.night_cli",
            "gather --mode partial --session-d {{ (ti.xcom_pull(task_ids='plan_partial') or {}).get('session_d', '') }} "
            "--run-no {{ (ti.xcom_pull(task_ids='plan_partial') or {}).get('run_no', '') }}",
        ),
        do_xcom_push=True,
        required_keys=GATHER_REQUIRED_KEYS,
        trigger_rule="none_failed_min_one_success",
        pool="pool_night",
    )

    plan_partial >> skip_branch >> [batches, gather_partial, skip_end]
    batches >> batch >> gather_partial
