from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Mapping, Protocol

import requests


FAILURE_STATES = {"failed", "upstream_failed"}


class TaskInstanceLike(Protocol):
    task_id: str
    state: Any


def summarize_task_instances(
    task_instances: list[TaskInstanceLike],
    current_task_id: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    outputs: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for task_instance in task_instances:
        if task_instance.task_id == current_task_id:
            continue
        entry = {"task_id": task_instance.task_id, "state": task_instance.state}
        outputs.append(entry)
        if task_instance.state in FAILURE_STATES:
            failures.append(dict(entry))
    return outputs, failures


def api_token_request(environ: Mapping[str, str]) -> dict[str, str]:
    if "AIRFLOW_API_CLIENT_SECRET" in environ:
        return {
            "grant_type": "client_credentials",
            "client_id": "airflow",
            "client_secret": environ["AIRFLOW_API_CLIENT_SECRET"],
        }
    return {"username": "admin", "password": environ["AIRFLOW_API_ADMIN_PASSWORD"]}


def fetch_task_instances(
    base_url: str,
    dag_id: str,
    run_id: str,
    token_request: dict[str, str],
) -> list[TaskInstanceLike]:
    token_response = requests.post(
        f"{base_url}/auth/token",
        json=token_request,
        timeout=30,
    )
    token_response.raise_for_status()
    token = token_response.json()["access_token"]

    ti_response = requests.get(
        f"{base_url}/api/v2/dags/{dag_id}/dagRuns/{run_id}/taskInstances",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
    ti_response.raise_for_status()
    return [
        SimpleNamespace(task_id=ti["task_id"], state=ti["state"])
        for ti in ti_response.json()["task_instances"]
    ]


def build_plan_metrics(plan: dict[str, Any] | None, gate: dict[str, Any] | None) -> dict[str, str]:
    if not plan:
        return {}
    metrics: dict[str, str] = {}
    if "run_date" in plan and plan["run_date"] is not None:
        metrics["build_plan:run_date"] = str(plan["run_date"])

    plan_reasons = plan.get("reasons") or []
    gate_reasons = (gate.get("reasons") or []) if gate else []
    all_reasons = [str(r) for r in list(plan_reasons) + list(gate_reasons) if r]
    metrics["build_plan:reasons"] = "; ".join(all_reasons)

    metrics["build_plan:recompute_from"] = str(plan.get("recompute_from") or "")

    changed_endpoints = plan.get("changed_endpoints") or []
    if isinstance(changed_endpoints, (list, tuple, set)) and changed_endpoints:
        metrics["build_plan:changed_endpoints"] = ",".join(str(x) for x in changed_endpoints)
    elif changed_endpoints:
        metrics["build_plan:changed_endpoints"] = str(changed_endpoints)

    allow_missing = plan.get("allow_missing") or []
    if isinstance(allow_missing, (list, tuple, set)):
        metrics["build_plan:allow_missing"] = ",".join(str(x) for x in allow_missing)
    elif allow_missing is not None:
        metrics["build_plan:allow_missing"] = str(allow_missing)

    missing_allowed = plan.get("missing_allowed") or []
    if isinstance(missing_allowed, (list, tuple, set)):
        metrics["build_plan:missing_allowed"] = ",".join(str(x) for x in missing_allowed)
    elif missing_allowed is not None:
        metrics["build_plan:missing_allowed"] = str(missing_allowed)

    for endpoint, cols in (plan.get("load_log") or {}).items():
        if isinstance(cols, dict):
            for col, val in cols.items():
                if val is not None:
                    metrics[f"raw_load_log:{endpoint}:{col}"] = str(val)
    return metrics
