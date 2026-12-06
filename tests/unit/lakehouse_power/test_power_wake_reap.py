from datetime import datetime, timezone, timedelta
import json
from typing import Any
from urllib.error import URLError
import pytest

from lakehouse_power.components import (
    COMPONENTS,
    Target,
    ANNOTATION_WOKE_AT,
    SPARK_MASTER_JSON_URL,
    SPARK_THRIFT_APPS_URL,
    TRINO_BASE_URL,
)
from lakehouse_power.kube import Kube, NotFound
from lakehouse_power.power import (
    WakeTimeout,
    wake,
    reap,
    status,
)


class FakeKube:
    def __init__(self, objects: dict[str, dict] | None = None, ready_after: dict[str, int] | None = None):
        self.objects: dict[str, dict] = objects or {}
        self.ready_after: dict[str, int] = ready_after or {}
        self._poll_counts: dict[str, int] = {}
        self.scale_log: list[tuple[str, int]] = []
        self.call_log: list[tuple[str, str]] = []

    def _key(self, t: Target) -> str:
        return f"{t.kind}/{t.name}"

    def replicas(self, t: Target) -> int:
        k = self._key(t)
        return self.objects.get(k, {}).get("replicas", 0)

    def ready_replicas(self, t: Target) -> int:
        k = self._key(t)
        self.call_log.append(("ready_replicas", t.name))
        obj = self.objects.get(k, {})
        target_replicas = obj.get("replicas", 0)
        if target_replicas == 0:
            return 0

        req = self.ready_after.get(t.name, 0)
        c = self._poll_counts.get(t.name, 0) + 1
        self._poll_counts[t.name] = c
        if c >= req:
            return target_replicas
        return 0

    def scale(self, t: Target, n: int) -> None:
        k = self._key(t)
        self.scale_log.append((t.name, n))
        self.call_log.append(("scale", t.name))
        if k not in self.objects:
            self.objects[k] = {"replicas": n, "ready_replicas": 0, "annotations": {}}
        else:
            self.objects[k]["replicas"] = n

    def get_annotation(self, t: Target, key: str) -> str | None:
        k = self._key(t)
        return self.objects.get(k, {}).get("annotations", {}).get(key)

    def set_annotation(self, t: Target, key: str, value: str) -> None:
        k = self._key(t)
        if k not in self.objects:
            self.objects[k] = {"replicas": 0, "ready_replicas": 0, "annotations": {}}
        self.objects[k].setdefault("annotations", {})[key] = value


class FakeHttp:
    def __init__(
        self,
        responses: dict[str, Any] | None = None,
        responses_seq: dict[str, list[Any]] | None = None,
        tcp_open_flags: dict[tuple[str, int], bool | list[bool]] | None = None,
    ):
        self.responses: dict[str, Any] = responses or {}
        self.responses_seq: dict[str, list[Any]] = responses_seq or {}
        self.tcp_open_flags = tcp_open_flags or {}
        self.post_log: list[tuple[str, str]] = []

    def get_json(self, url: str, headers: dict[str, str] | None = None):
        if url in self.responses_seq:
            seq = self.responses_seq[url]
            item = seq.pop(0) if len(seq) > 1 else seq[0]
            if isinstance(item, Exception):
                raise item
            return item
        if url in self.responses:
            val = self.responses[url]
            if isinstance(val, Exception):
                raise val
            return val
        raise URLError(f"Unknown mock URL: {url}")

    def post_json(self, url: str, body: str, headers: dict[str, str] | None = None):
        self.post_log.append((url, body))
        if url in self.responses:
            val = self.responses[url]
            if isinstance(val, list):
                if len(val) > 1:
                    item = val.pop(0)
                else:
                    item = val[0]
            else:
                item = val
            if isinstance(item, Exception):
                raise item
            return item
        raise URLError(f"Unknown mock POST URL: {url}")

    def tcp_open(self, host: str, port: int) -> bool:
        key = (host, port)
        if key in self.tcp_open_flags:
            val = self.tcp_open_flags[key]
            if isinstance(val, list):
                if len(val) > 1:
                    return val.pop(0)
                return val[0]
            return val
        return True


class MockClock:
    def __init__(self, start: datetime):
        self.current = start

    def now(self) -> datetime:
        return self.current

    def sleep(self, seconds: float) -> None:
        self.current += timedelta(seconds=seconds)


def test_wake_scales_in_order_and_annotates():
    kube = FakeKube({
        "statefulset/spark-master": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
        "statefulset/spark-worker": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
        "deployment/spark-thriftserver": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
    })
    http = FakeHttp(
        responses={
            SPARK_MASTER_JSON_URL: {"status": "ALIVE", "aliveworkers": 1},
        },
        tcp_open_flags={("spark-thriftserver.data.svc.cluster.local", 10000): True},
    )
    clock = MockClock(datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc))

    wake("spark", kube, http, timeout_s=30, poll_s=1, now=clock.now, sleep=clock.sleep)

    assert kube.scale_log == [
        ("spark-master", 1),
        ("spark-worker", 3),
        ("spark-thriftserver", 1),
    ]
    woke_at_str = kube.get_annotation(COMPONENTS["spark"].targets[0], ANNOTATION_WOKE_AT)
    assert woke_at_str is not None
    parsed = datetime.fromisoformat(woke_at_str)
    assert parsed.tzinfo is not None


def test_wake_waits_ready_before_next():
    kube = FakeKube(
        objects={
            "statefulset/spark-master": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
            "statefulset/spark-worker": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
            "deployment/spark-thriftserver": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
        },
        ready_after={"spark-master": 3},
    )
    http = FakeHttp(
        responses={SPARK_MASTER_JSON_URL: {"status": "ALIVE", "aliveworkers": 1}},
        tcp_open_flags={("spark-thriftserver.data.svc.cluster.local", 10000): True},
    )
    clock = MockClock(datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc))

    wake("spark", kube, http, timeout_s=30, poll_s=1, now=clock.now, sleep=clock.sleep)

    worker_scale_idx = kube.call_log.index(("scale", "spark-worker"))
    master_ready_checks = [i for i, call in enumerate(kube.call_log) if call == ("ready_replicas", "spark-master")]
    assert len(master_ready_checks) >= 3
    assert max(master_ready_checks) < worker_scale_idx


def test_wake_waits_spark_probe():
    kube = FakeKube({
        "statefulset/spark-master": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
        "statefulset/spark-worker": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
        "deployment/spark-thriftserver": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
    })
    http = FakeHttp(
        responses_seq={
            SPARK_MASTER_JSON_URL: [
                {"status": "ALIVE", "aliveworkers": 0},
                {"status": "ALIVE", "aliveworkers": 0},
                {"status": "ALIVE", "aliveworkers": 1},
            ],
        },
        tcp_open_flags={
            ("spark-thriftserver.data.svc.cluster.local", 10000): [False, True],
        },
    )
    clock = MockClock(datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc))

    wake("spark", kube, http, timeout_s=30, poll_s=1, now=clock.now, sleep=clock.sleep)
    assert clock.now() > datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc)


def test_wake_trino_probe_select1():
    kube = FakeKube({
        "deployment/alpha-data-trino-coordinator": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
    })
    next_uri = f"{TRINO_BASE_URL}/v1/statement/queued/123"
    http = FakeHttp(
        responses={
            f"{TRINO_BASE_URL}/v1/statement": {"nextUri": next_uri},
            next_uri: {"stats": {"state": "FINISHED"}},
        }
    )
    clock = MockClock(datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc))

    wake("trino", kube, http, timeout_s=30, poll_s=1, now=clock.now, sleep=clock.sleep)
    assert kube.scale_log == [("alpha-data-trino-coordinator", 1)]
    assert len(http.post_log) == 1
    assert "select 1" in http.post_log[0][1].lower()


def test_wake_idempotent_when_awake():
    kube = FakeKube({
        "statefulset/spark-master": {"replicas": 1, "ready_replicas": 1, "annotations": {ANNOTATION_WOKE_AT: "2026-10-08T01:00:00+00:00"}},
        "statefulset/spark-worker": {"replicas": 3, "ready_replicas": 3, "annotations": {}},
        "deployment/spark-thriftserver": {"replicas": 1, "ready_replicas": 1, "annotations": {}},
    })
    http = FakeHttp(
        responses={SPARK_MASTER_JSON_URL: {"status": "ALIVE", "aliveworkers": 1}},
        tcp_open_flags={("spark-thriftserver.data.svc.cluster.local", 10000): True},
    )
    now_dt = datetime(2026, 10, 8, 2, 30, tzinfo=timezone.utc)
    clock = MockClock(now_dt)

    wake("spark", kube, http, timeout_s=30, poll_s=1, now=clock.now, sleep=clock.sleep)
    assert kube.scale_log == []
    woke_at_str = kube.get_annotation(COMPONENTS["spark"].targets[0], ANNOTATION_WOKE_AT)
    assert woke_at_str == now_dt.isoformat()


def test_wake_timeout_names_step():
    kube = FakeKube(
        objects={
            "statefulset/spark-master": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
            "statefulset/spark-worker": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
            "deployment/spark-thriftserver": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
        },
        ready_after={"spark-worker": 999},
    )
    http = FakeHttp()
    clock = MockClock(datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc))

    with pytest.raises(WakeTimeout) as exc_info:
        wake("spark", kube, http, timeout_s=30, poll_s=5, now=clock.now, sleep=clock.sleep)
    assert "statefulset/spark-worker" in str(exc_info.value)


def test_reap_asleep_noop():
    kube = FakeKube({
        "statefulset/spark-master": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
    })
    http = FakeHttp()
    result = reap("spark", kube, http, idle_minutes=20)
    assert result == "asleep"
    assert kube.scale_log == []


def test_reap_missing_annotation_sets_and_skips():
    kube = FakeKube({
        "deployment/alpha-data-trino-coordinator": {"replicas": 1, "ready_replicas": 1, "annotations": {}},
    })
    http = FakeHttp()
    now_dt = datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc)
    result = reap("trino", kube, http, idle_minutes=20, now=lambda: now_dt)
    assert result == "annotated"
    assert kube.scale_log == []
    assert kube.get_annotation(COMPONENTS["trino"].targets[0], ANNOTATION_WOKE_AT) == now_dt.isoformat()


def test_reap_unreachable_keeps_awake():
    woke_at = (datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc) - timedelta(hours=3)).isoformat()
    kube = FakeKube({
        "deployment/alpha-data-trino-coordinator": {
            "replicas": 1,
            "ready_replicas": 1,
            "annotations": {ANNOTATION_WOKE_AT: woke_at},
        },
    })
    http = FakeHttp(responses={
        f"{TRINO_BASE_URL}/v1/query": URLError("connection refused"),
    })
    now_dt = datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc)
    result = reap("trino", kube, http, idle_minutes=20, now=lambda: now_dt)
    assert result == "unreachable"
    assert kube.scale_log == []


def test_reap_busy():
    woke_at = (datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc) - timedelta(hours=1)).isoformat()
    kube = FakeKube({
        "deployment/alpha-data-trino-coordinator": {
            "replicas": 1,
            "ready_replicas": 1,
            "annotations": {ANNOTATION_WOKE_AT: woke_at},
        },
    })
    http = FakeHttp(responses={
        f"{TRINO_BASE_URL}/v1/query": [{"state": "RUNNING", "queryStats": {}}],
    })
    now_dt = datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc)
    result = reap("trino", kube, http, idle_minutes=20, now=lambda: now_dt)
    assert result == "busy"
    assert kube.scale_log == []


def test_reap_idle_wait():
    now_dt = datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc)
    woke_at = (now_dt - timedelta(hours=1)).isoformat()
    kube = FakeKube({
        "deployment/alpha-data-trino-coordinator": {
            "replicas": 1,
            "ready_replicas": 1,
            "annotations": {ANNOTATION_WOKE_AT: woke_at},
        },
    })
    last_act = (now_dt - timedelta(minutes=10)).isoformat()
    http = FakeHttp(responses={
        f"{TRINO_BASE_URL}/v1/query": [
            {"state": "FINISHED", "queryStats": {"endTime": last_act}}
        ],
    })
    result = reap("trino", kube, http, idle_minutes=20, now=lambda: now_dt)
    assert result == "idle-wait"
    assert kube.scale_log == []


def test_reap_idle_sleeps_reverse_order():
    now_dt = datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc)
    woke_at = (now_dt - timedelta(hours=2)).isoformat()
    kube = FakeKube({
        "statefulset/spark-master": {"replicas": 1, "ready_replicas": 1, "annotations": {ANNOTATION_WOKE_AT: woke_at}},
        "statefulset/spark-worker": {"replicas": 1, "ready_replicas": 1, "annotations": {}},
        "deployment/spark-thriftserver": {"replicas": 1, "ready_replicas": 1, "annotations": {}},
    })
    last_ms = int((now_dt - timedelta(minutes=30)).timestamp() * 1000)
    http = FakeHttp(responses={
        SPARK_MASTER_JSON_URL: {
            "activeapps": [{"name": "Thrift JDBC/ODBC Server"}],
            "completedapps": [{"starttime": last_ms, "duration": 0}],
        },
        SPARK_THRIFT_APPS_URL: [{"id": "app-123"}],
        "http://spark-thriftserver.data.svc.cluster.local:4040/api/v1/applications/app-123/jobs": [],
    })
    result = reap("spark", kube, http, idle_minutes=20, now=lambda: now_dt)
    assert result == "slept"
    assert kube.scale_log == [
        ("spark-thriftserver", 0),
        ("spark-worker", 0),
        ("spark-master", 0),
    ]


def test_reap_force_sleeps_even_busy():
    now_dt = datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc)
    woke_at = now_dt.isoformat()
    kube = FakeKube({
        "deployment/alpha-data-trino-coordinator": {
            "replicas": 1,
            "ready_replicas": 1,
            "annotations": {ANNOTATION_WOKE_AT: woke_at},
        },
    })
    http = FakeHttp(responses={
        f"{TRINO_BASE_URL}/v1/query": [{"state": "RUNNING", "queryStats": {}}],
    })
    result = reap("trino", kube, http, idle_minutes=20, force=True, now=lambda: now_dt)
    assert result == "slept"
    assert kube.scale_log == [("alpha-data-trino-coordinator", 0)]


def test_kube_exact_args():
    commands = []

    def recorder(args: list[str]) -> str:
        commands.append(args)
        if "get" in args:
            return json.dumps({
                "spec": {"replicas": 2},
                "status": {"readyReplicas": 2},
                "metadata": {"annotations": {"foo": "bar"}},
            })
        return ""

    k = Kube(runner=recorder, namespace="data")
    t = Target("statefulset", "spark-master", 1)

    assert k.replicas(t) == 2
    assert commands[-1] == ["-n", "data", "get", "statefulset/spark-master", "-o", "json"]

    assert k.ready_replicas(t) == 2
    assert commands[-1] == ["-n", "data", "get", "statefulset/spark-master", "-o", "json"]

    k.scale(t, 0)
    assert commands[-1] == ["-n", "data", "scale", "statefulset/spark-master", "--replicas=0"]

    assert k.get_annotation(t, "foo") == "bar"

    k.set_annotation(t, "key", "val")
    assert commands[-1] == ["-n", "data", "annotate", "--overwrite", "statefulset/spark-master", "key=val"]


def test_wake_rescales_if_reaped_midway():
    class MidwayReapedKube(FakeKube):
        def __init__(self, objects: dict[str, dict] | None = None, ready_after: dict[str, int] | None = None):
            super().__init__(objects, ready_after)
            self._master_poll_count = 0

        def ready_replicas(self, t: Target) -> int:
            if t.name == "spark-master":
                self._master_poll_count += 1
                if self._master_poll_count == 1:
                    self.objects[self._key(t)]["replicas"] = 0
                    return 0
            return super().ready_replicas(t)

    kube = MidwayReapedKube(
        objects={
            "statefulset/spark-master": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
            "statefulset/spark-worker": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
            "deployment/spark-thriftserver": {"replicas": 0, "ready_replicas": 0, "annotations": {}},
        },
        ready_after={"spark-master": 2},
    )
    http = FakeHttp(
        responses={
            SPARK_MASTER_JSON_URL: {"status": "ALIVE", "aliveworkers": 1},
        },
        tcp_open_flags={("spark-thriftserver.data.svc.cluster.local", 10000): True},
    )
    clock = MockClock(datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc))

    wake("spark", kube, http, timeout_s=30, poll_s=1, now=clock.now, sleep=clock.sleep)

    master_scales = [call for call in kube.scale_log if call == ("spark-master", 1)]
    assert len(master_scales) == 2
    assert kube.scale_log == [
        ("spark-master", 1),
        ("spark-master", 1),
        ("spark-worker", 3),
        ("spark-thriftserver", 1),
    ]


def test_reap_aborts_if_woken_midway():
    now_dt = datetime(2026, 10, 8, 2, 0, tzinfo=timezone.utc)
    old_woke_at = (now_dt - timedelta(hours=2)).isoformat()
    new_woke_at = now_dt.isoformat()

    class WakeRaceKube(FakeKube):
        def __init__(self, objects: dict[str, dict] | None = None):
            super().__init__(objects)
            self._get_annotation_count = 0

        def get_annotation(self, t: Target, key: str) -> str | None:
            if key == ANNOTATION_WOKE_AT:
                self._get_annotation_count += 1
                if self._get_annotation_count > 1:
                    return new_woke_at
                return old_woke_at
            return super().get_annotation(t, key)

    kube = WakeRaceKube({
        "deployment/alpha-data-trino-coordinator": {
            "replicas": 1,
            "ready_replicas": 1,
            "annotations": {ANNOTATION_WOKE_AT: old_woke_at},
        },
    })
    last_act = (now_dt - timedelta(minutes=30)).isoformat()
    http = FakeHttp(responses={
        f"{TRINO_BASE_URL}/v1/query": [
            {"state": "FINISHED", "queryStats": {"endTime": last_act}}
        ],
    })

    result = reap("trino", kube, http, idle_minutes=20, now=lambda: now_dt)
    assert result == "idle-wait"
    assert kube.scale_log == []


def test_reap_absent_when_not_found():
    class NotFoundKube(FakeKube):
        def replicas(self, t: Target) -> int:
            raise NotFound(f"{t.kind}/{t.name} not found")

    kube = NotFoundKube()
    http = FakeHttp()
    result = reap("trino", kube, http, idle_minutes=20)
    assert result == "absent"
    assert kube.scale_log == []
