from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Any

from lakehouse_power.components import THRIFT_APP_NAME


@dataclass(frozen=True)
class Activity:
    busy: bool
    last_activity: datetime | None


def trino_activity(queries: list[dict[str, Any]]) -> Activity:
    if not queries:
        return Activity(busy=False, last_activity=None)

    idle_states = {"FINISHED", "FAILED"}
    busy = any(q.get("state") not in idle_states for q in queries)

    last_dt: datetime | None = None
    for q in queries:
        stats = q.get("queryStats") or {}
        end_time_raw = stats.get("endTime")
        if end_time_raw:
            try:
                dt = datetime.fromisoformat(end_time_raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                else:
                    dt = dt.astimezone(timezone.utc)
                if last_dt is None or dt > last_dt:
                    last_dt = dt
            except (ValueError, TypeError):
                continue

    return Activity(busy=busy, last_activity=last_dt)


def spark_activity(master: dict[str, Any], thrift_jobs: list[dict[str, Any]]) -> Activity:
    active_apps = master.get("activeapps", [])
    has_active_raw = any(app.get("name") != THRIFT_APP_NAME for app in active_apps)
    has_running_job = any(j.get("status") == "RUNNING" for j in thrift_jobs)

    busy = has_active_raw or has_running_job

    candidates: list[datetime] = []

    for app in master.get("completedapps", []):
        st = app.get("starttime")
        dur = app.get("duration")
        if st is not None and dur is not None:
            end_ms = st + dur
            candidates.append(datetime.fromtimestamp(end_ms / 1000.0, tz=timezone.utc))

    for job in thrift_jobs:
        ctime_str = job.get("completionTime")
        if ctime_str:
            try:
                dt = datetime.strptime(ctime_str, "%Y-%m-%dT%H:%M:%S.%fGMT").replace(tzinfo=timezone.utc)
                candidates.append(dt)
            except (ValueError, TypeError):
                continue

    last_dt = max(candidates) if candidates else None
    return Activity(busy=busy, last_activity=last_dt)


def should_sleep(activity: Activity, woke_at: datetime, now: datetime, idle_minutes: int) -> bool:
    if activity.busy:
        return False
    reference_point = max(woke_at, activity.last_activity or woke_at)
    return (now - reference_point) > timedelta(minutes=idle_minutes)
