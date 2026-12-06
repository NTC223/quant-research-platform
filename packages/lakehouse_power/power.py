from collections.abc import Callable
from datetime import datetime, timezone, timedelta
import logging
import os
import time
from typing import Any
from urllib.error import URLError

from lakehouse_power.activity import (
    Activity,
    spark_activity,
    trino_activity,
    should_sleep,
)
from lakehouse_power.components import (
    ANNOTATION_WOKE_AT,
    COMPONENTS,
    SPARK_MASTER_JSON_URL,
    SPARK_THRIFT_APPS_URL,
    SPARK_THRIFT_HOST,
    SPARK_THRIFT_PORT,
    TRINO_BASE_URL,
)
from lakehouse_power.http import Http
from lakehouse_power.kube import Kube, NotFound
from lakehouse_power.keep_awake import Window, in_window

logger = logging.getLogger(__name__)


class WakeTimeout(RuntimeError):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def read_activity(name: str, http: Http) -> Activity:
    if name == "trino":
        user = os.environ.get("TRINO_USER", "alpha")
        headers = {"X-Trino-User": user}
        queries = http.get_json(f"{TRINO_BASE_URL}/v1/query", headers=headers)
        return trino_activity(queries)

    if name == "spark":
        master_json = http.get_json(SPARK_MASTER_JSON_URL)
        apps = http.get_json(SPARK_THRIFT_APPS_URL)
        thrift_jobs: list[dict[str, Any]] = []
        if isinstance(apps, list) and apps:
            app_id = apps[0].get("id")
            if app_id:
                jobs_url = f"{SPARK_THRIFT_APPS_URL}/{app_id}/jobs"
                thrift_jobs = http.get_json(jobs_url)
        return spark_activity(master_json, thrift_jobs)

    raise ValueError(f"Unknown component: {name}")


def _wait_probe_spark(
    http: Http,
    deadline: datetime,
    poll_s: float,
    now: Callable[[], datetime],
    sleep: Callable[[float], None],
) -> None:
    while True:
        if now() > deadline:
            raise WakeTimeout("timed out waiting for spark probe: master aliveworkers >= 1 or tcp 10000 open")
        try:
            m = http.get_json(SPARK_MASTER_JSON_URL)
            status_ok = m.get("status") == "ALIVE" and int(m.get("aliveworkers", 0)) >= 1
            if status_ok and http.tcp_open(SPARK_THRIFT_HOST, SPARK_THRIFT_PORT):
                return
        except Exception:
            pass
        sleep(poll_s)


def _wait_probe_trino(
    http: Http,
    deadline: datetime,
    poll_s: float,
    now: Callable[[], datetime],
    sleep: Callable[[float], None],
) -> None:
    user = os.environ.get("TRINO_USER", "alpha")
    headers = {"X-Trino-User": user}

    while True:
        if now() > deadline:
            raise WakeTimeout("timed out waiting for trino probe: SELECT 1 FINISHED")
        try:
            res = http.post_json(f"{TRINO_BASE_URL}/v1/statement", body="SELECT 1", headers=headers)
            next_uri = res.get("nextUri")
            curr = res
            while next_uri:
                if now() > deadline:
                    raise WakeTimeout("timed out waiting for trino probe statement poll")
                sleep(poll_s)
                curr = http.get_json(next_uri, headers=headers)
                next_uri = curr.get("nextUri")

            state = curr.get("stats", {}).get("state")
            has_error = "error" in curr
            if state == "FINISHED" and not has_error:
                return
        except WakeTimeout:
            raise
        except Exception:
            pass
        sleep(poll_s)


def wake(
    name: str,
    kube: Kube,
    http: Http,
    *,
    timeout_s: int = 300,
    poll_s: float = 5,
    now: Callable[[], datetime] = utcnow,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    if name not in COMPONENTS:
        raise ValueError(f"Unknown component: {name}")

    comp = COMPONENTS[name]
    start_time = now()
    deadline = start_time + timedelta(seconds=timeout_s)

    first_target = comp.targets[0]
    kube.set_annotation(first_target, ANNOTATION_WOKE_AT, start_time.isoformat())

    for target in comp.targets:
        cur_replicas = kube.replicas(target)
        if cur_replicas < target.awake_replicas:
            kube.scale(target, target.awake_replicas)

        while True:
            if now() > deadline:
                raise WakeTimeout(f"timed out waiting for {target.kind}/{target.name} ready")
            if kube.replicas(target) < target.awake_replicas:
                kube.scale(target, target.awake_replicas)
            ready = kube.ready_replicas(target)
            if ready >= target.awake_replicas:
                break
            sleep(poll_s)

    if name == "spark":
        _wait_probe_spark(http, deadline, poll_s, now, sleep)
    elif name == "trino":
        _wait_probe_trino(http, deadline, poll_s, now, sleep)


def reap(
    name: str,
    kube: Kube,
    http: Http,
    *,
    idle_minutes: int,
    force: bool = False,
    keep_awake: Window | None = None,
    now: Callable[[], datetime] = utcnow,
) -> str:
    if name not in COMPONENTS:
        raise ValueError(f"Unknown component: {name}")

    comp = COMPONENTS[name]
    first_target = comp.targets[0]

    try:
        if kube.replicas(first_target) == 0:
            return "asleep"
    except NotFound:
        return "absent"

    current_time = now()

    if force:
        for target in reversed(comp.targets):
            kube.scale(target, 0)
        return "slept"

    if keep_awake is not None and in_window(keep_awake, current_time):
        return "keep-awake"

    woke_at_str = kube.get_annotation(first_target, ANNOTATION_WOKE_AT)
    if not woke_at_str:
        kube.set_annotation(first_target, ANNOTATION_WOKE_AT, current_time.isoformat())
        return "annotated"

    try:
        woke_at = datetime.fromisoformat(woke_at_str)
        if woke_at.tzinfo is None:
            woke_at = woke_at.replace(tzinfo=timezone.utc)
        else:
            woke_at = woke_at.astimezone(timezone.utc)
    except Exception:
        kube.set_annotation(first_target, ANNOTATION_WOKE_AT, current_time.isoformat())
        return "annotated"

    try:
        act = read_activity(name, http)
    except (URLError, TimeoutError, OSError) as e:
        logger.warning("Failed to reach %s HTTP API: %s. Keeping awake.", name, e)
        return "unreachable"

    if act.busy:
        return "busy"

    if not should_sleep(act, woke_at, current_time, idle_minutes):
        return "idle-wait"

    latest_woke_at_str = kube.get_annotation(first_target, ANNOTATION_WOKE_AT)
    if latest_woke_at_str != woke_at_str:
        return "idle-wait"

    for target in reversed(comp.targets):
        kube.scale(target, 0)
    return "slept"


def status(
    name: str,
    kube: Kube,
    http: Http,
    *,
    idle_minutes: int,
    keep_awake: Window | None = None,
    now: Callable[[], datetime] = utcnow,
) -> dict[str, Any]:
    if name not in COMPONENTS:
        raise ValueError(f"Unknown component: {name}")

    comp = COMPONENTS[name]
    first_target = comp.targets[0]
    awake = kube.replicas(first_target) > 0
    in_keep_awake = keep_awake is not None and in_window(keep_awake, now())

    if not awake:
        return {
            "awake": False,
            "woke_at": None,
            "busy": False,
            "last_activity": None,
            "minutes_left": 0,
            "keep_awake": in_keep_awake,
        }

    current_time = now()
    woke_at_str = kube.get_annotation(first_target, ANNOTATION_WOKE_AT)
    woke_at: datetime | None = None
    if woke_at_str:
        try:
            woke_at = datetime.fromisoformat(woke_at_str)
            if woke_at.tzinfo is None:
                woke_at = woke_at.replace(tzinfo=timezone.utc)
            else:
                woke_at = woke_at.astimezone(timezone.utc)
        except Exception:
            woke_at = None

    busy = False
    last_act_dt: datetime | None = None
    try:
        act = read_activity(name, http)
        busy = act.busy
        last_act_dt = act.last_activity
    except Exception:
        pass

    minutes_left = 0
    if not busy and woke_at is not None:
        ref = max(woke_at, last_act_dt or woke_at)
        elapsed = current_time - ref
        limit = timedelta(minutes=idle_minutes)
        if elapsed < limit:
            minutes_left = int((limit - elapsed).total_seconds() / 60)
        else:
            minutes_left = 0

    return {
        "awake": True,
        "woke_at": woke_at.isoformat() if woke_at else None,
        "busy": busy,
        "last_activity": last_act_dt.isoformat() if last_act_dt else None,
        "minutes_left": minutes_left,
        "keep_awake": in_keep_awake,
    }
