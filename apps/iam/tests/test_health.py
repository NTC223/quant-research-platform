from datetime import datetime, timedelta, timezone

from iam.health import Status, classify, merge, parse_since
from iam.health_catalog import CHECKS, Workload

NOW = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
G = timedelta(seconds=300)


def test_classify_sleeping_only_when_can_sleep():
    assert classify(0, 0, None, True, NOW, G) == Status("sleeping", "Asleep (replicas=0)")
    assert classify(0, 0, None, False, NOW, G) == Status("down", "Scaled to 0")


def test_classify_up_and_partial():
    assert classify(1, 1, None, False, NOW, G).state == "up"
    assert classify(3, 3, None, True, NOW, G) == Status("up", "3/3 ready")
    assert classify(3, 2, None, True, NOW, G) == Status("degraded", "2/3 ready")


def test_classify_starting_within_grace_then_down():
    assert classify(1, 0, NOW - timedelta(seconds=299), True, NOW, G) == Status("degraded", "Starting (0/1, 4m)")
    assert classify(1, 0, NOW - timedelta(seconds=300), True, NOW, G) == Status("down", "0/1 ready for 5m")
    assert classify(1, 0, None, False, NOW, G) == Status("down", "0/1 ready")


def test_merge():
    up, sl = Status("up", "1/1 ready"), Status("sleeping", "Asleep (replicas=0)")
    assert merge([sl, sl]) == sl
    assert merge([sl, up]) == Status("degraded", "Partially awake")
    assert merge([up, Status("unknown", "x"), Status("degraded", "d")]).state == "degraded"
    assert merge([Status("degraded", "d"), Status("down", "dn")]) == Status("down", "dn")
    assert merge([up, Status("unknown", "x")]).state == "unknown"
    assert merge([sl, Status("down", "dn")]) == Status("down", "dn")


def test_parse_since():
    assert parse_since("2026-12-13T09:58:00+00:00") == NOW - timedelta(minutes=2)
    assert parse_since("2026-12-13T09:58:00") == NOW - timedelta(minutes=2)
    assert parse_since("garbage") is None
    assert parse_since(None) is None


def test_checks_cover_tiles():
    from iam.catalog import TILES

    assert set(CHECKS) == {t.service for t in TILES}
    assert CHECKS["spark"].can_sleep and CHECKS["trino"].can_sleep
    assert not CHECKS["airflow"].can_sleep
    assert CHECKS["spark"].workloads[0] == Workload("statefulset", "data", "spark-master")
    assert CHECKS["trino"].workloads[0] == Workload("deployment", "data", "alpha-data-trino-coordinator")
    assert {w.name for w in CHECKS["superset"].workloads} == {"superset"}


import httpx
import pytest

from iam.health import k8s_client, probe_http, probe_k8s
from iam.health_catalog import K8sCheck

K8S_CHECKS = {k: v for k, v in CHECKS.items() if isinstance(v, K8sCheck)}


def _item(name: str, spec: int, ready: int | None = None, annotations: dict | None = None, available_at: str | None = None) -> dict:
    status: dict = {}
    if ready is not None:
        status["readyReplicas"] = ready
    if available_at:
        status["conditions"] = [{"type": "Available", "status": "False", "lastTransitionTime": available_at}]
    return {"metadata": {"name": name, "annotations": annotations or {}}, "spec": {"replicas": spec}, "status": status}


def _healthy() -> dict[tuple[str, str], list[dict]]:
    out: dict[tuple[str, str], list[dict]] = {}
    for check in K8S_CHECKS.values():
        for w in check.workloads:
            plural = "deployments" if w.kind == "deployment" else "statefulsets"
            out.setdefault((w.namespace, plural), []).append(_item(w.name, 1, 1))
    return out


def _replace(world: dict, ns: str, plural: str, item: dict) -> None:
    world[(ns, plural)] = [i for i in world[(ns, plural)] if i["metadata"]["name"] != item["metadata"]["name"]] + [item]


def _k8s(world: dict, *, overrides: dict | None = None, calls: list | None = None) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        parts = request.url.path.split("/")
        ns, plural = parts[5], parts[6]
        if calls is not None:
            calls.append((ns, plural))
        if overrides and ns in overrides:
            return overrides[ns]
        return httpx.Response(200, json={"items": world.get((ns, plural), [])})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://k8s")


async def test_probe_k8s_sleeping_without_ready_field():
    world = _healthy()
    for name, plural in (("spark-master", "statefulsets"), ("spark-worker", "statefulsets"),
                         ("spark-thriftserver", "deployments"), ("alpha-data-trino-coordinator", "deployments")):
        _replace(world, "data", plural, _item(name, 0))
    async with _k8s(world) as c:
        got = await probe_k8s(c, K8S_CHECKS, NOW, G)
    assert got["spark"] == Status("sleeping", "Asleep (replicas=0)")
    assert got["trino"] == Status("sleeping", "Asleep (replicas=0)")
    assert got["minio"].state == "up"


def _spark_waking(woke_at: datetime) -> dict:
    world = _healthy()
    _replace(world, "data", "statefulsets", _item("spark-master", 1, 1, {"lakehouse.power/woke-at": woke_at.isoformat()}))
    _replace(world, "data", "statefulsets", _item("spark-worker", 3))
    _replace(world, "data", "deployments", _item("spark-thriftserver", 1, 0))
    return world


async def test_probe_k8s_waking_uses_woke_at_of_first_workload():
    async with _k8s(_spark_waking(NOW - timedelta(seconds=120))) as c:
        assert (await probe_k8s(c, K8S_CHECKS, NOW, G))["spark"].state == "degraded"
    async with _k8s(_spark_waking(NOW - timedelta(seconds=400))) as c:
        spark = (await probe_k8s(c, K8S_CHECKS, NOW, G))["spark"]
    assert spark.state == "down"
    assert spark.detail.startswith("spark-worker 0/3 ready for 6m")


async def test_probe_k8s_available_condition_for_plain_deployment():
    world = _healthy()
    _replace(world, "monitoring", "deployments",
             _item("alpha-monitoring-grafana", 1, 0, available_at=(NOW - timedelta(seconds=60)).isoformat()))
    async with _k8s(world) as c:
        assert (await probe_k8s(c, K8S_CHECKS, NOW, G))["grafana"].state == "degraded"


async def test_probe_k8s_forbidden_namespace_only_affects_its_tiles():
    async with _k8s(_healthy(), overrides={"vault": httpx.Response(403, json={"kind": "Status"})}) as c:
        got = await probe_k8s(c, K8S_CHECKS, NOW, G)
    assert got["vault"] == Status("unknown", "Forbidden (RBAC)")
    assert got["grafana"].state == "up"


async def test_probe_k8s_bad_json_is_unknown():
    async with _k8s(_healthy(), overrides={"monitoring": httpx.Response(200, text="not json")}) as c:
        got = await probe_k8s(c, K8S_CHECKS, NOW, G)
    assert got["grafana"] == Status("unknown", "k8s API error")
    assert got["vault"].state == "up"


async def test_probe_k8s_missing_workload_and_no_client():
    world = _healthy()
    world[("superset", "deployments")] = []
    async with _k8s(world) as c:
        assert (await probe_k8s(c, K8S_CHECKS, NOW, G))["superset"] == Status("unknown", "superset not found")
    got = await probe_k8s(None, K8S_CHECKS, NOW, G)
    assert set(got) == set(K8S_CHECKS)
    assert all(s == Status("unknown", "k8s API unavailable") for s in got.values())


async def test_probe_k8s_one_request_per_namespace_kind():
    calls: list = []
    async with _k8s(_healthy(), calls=calls) as c:
        await probe_k8s(c, K8S_CHECKS, NOW, G)
    expected = {(w.namespace, "deployments" if w.kind == "deployment" else "statefulsets")
                for ch in K8S_CHECKS.values() for w in ch.workloads}
    assert sorted(calls) == sorted(expected)


def _http(responder) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(responder))


@pytest.mark.parametrize("code,state", [(200, "up"), (302, "up"), (401, "up"), (403, "down"), (503, "down")])
async def test_probe_http_status_codes(code, state):
    async with _http(lambda r: httpx.Response(code)) as c:
        assert await probe_http(c, "https://x/ping") == Status(state, f"HTTP {code}")


async def test_probe_http_timeout_and_unreachable():
    def timeout(r):
        raise httpx.ReadTimeout("slow", request=r)

    def refused(r):
        raise httpx.ConnectError("refused", request=r)

    async with _http(timeout) as c:
        assert await probe_http(c, "https://x") == Status("down", "Timeout")
    async with _http(refused) as c:
        assert await probe_http(c, "https://x") == Status("down", "Unreachable (ConnectError)")


async def test_service_account_auth_rereads_token(tmp_path):
    import shutil

    import certifi

    (tmp_path / "token").write_text("a")
    shutil.copy(certifi.where(), tmp_path / "ca.crt")
    seen: list[str] = []
    client = k8s_client(str(tmp_path), "https://k8s", 3.0, transport=httpx.MockTransport(
        lambda r: (seen.append(r.headers["Authorization"]), httpx.Response(200, json={"items": []}))[1]))
    async with client:
        await client.get("/x")
        (tmp_path / "token").write_text("b")
        await client.get("/x")
    assert seen == ["Bearer a", "Bearer b"]
    assert k8s_client(str(tmp_path / "nope"), "https://k8s", 3.0) is None


import asyncio

from iam import health as health_mod
from iam.config import Settings
from iam.health import HealthService

HTTP_TILES = {k for k, v in CHECKS.items() if not isinstance(v, K8sCheck)}


def _settings() -> Settings:
    return Settings(
        database_url="postgresql://x",
        keycloak_base_url="http://kc",
        keycloak_client_secret="s",
        oauth2_auth_url="http://oauth2proxy/oauth2/auth",
    )


class _Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


async def test_snapshot_caches_for_15s():
    calls: list[str] = []
    clock = _Clock()

    def handler(r):
        calls.append(str(r.url))
        return httpx.Response(200)

    async with _http(handler) as http:
        svc = HealthService(_settings(), k8s=None, http=http, clock=clock)
        at1, s1 = await svc.snapshot()
        at2, _ = await svc.snapshot()
        assert len(calls) == len(HTTP_TILES) and at1 == at2 == NOW
        clock.now = NOW + timedelta(seconds=15)
        await svc.snapshot()
        assert len(calls) == 2 * len(HTTP_TILES)
    assert set(s1) == set(CHECKS)
    assert s1["gitlab"] == Status("up", "HTTP 200")
    assert s1["spark"] == Status("unknown", "k8s API unavailable")


async def test_snapshot_concurrent_calls_share_one_round():
    calls: list[str] = []

    async def slow(r):
        calls.append(str(r.url))
        await asyncio.sleep(0.05)
        return httpx.Response(200)

    async with _http(slow) as http:
        svc = HealthService(_settings(), k8s=None, http=http, clock=_Clock())
        a, b = await asyncio.gather(svc.snapshot(), svc.snapshot())
    assert len(calls) == len(HTTP_TILES)
    assert a == b


async def test_snapshot_http_probe_crash_is_unknown(monkeypatch):
    async def boom(client, url):
        raise RuntimeError("boom")

    monkeypatch.setattr(health_mod, "probe_http", boom)
    async with _http(lambda r: httpx.Response(200)) as http:
        _, got = await HealthService(_settings(), k8s=None, http=http, clock=_Clock()).snapshot()
    assert all(got[t] == Status("unknown", "Probe error") for t in HTTP_TILES)


async def test_probe_k8s_malformed_object_only_affects_its_tile():
    world = _healthy()
    bad = _item("alpha-monitoring-grafana", 1, 1)
    bad["spec"] = None
    _replace(world, "monitoring", "deployments", bad)
    async with _k8s(world) as c:
        got = await probe_k8s(c, K8S_CHECKS, NOW, G)
    assert got["grafana"] == Status("unknown", "Probe error")
    assert got["vault"].state == "up" and got["minio"].state == "up"


def test_k8s_client_real_ca_without_deprecation(tmp_path):
    import shutil
    import warnings

    import certifi

    (tmp_path / "token").write_text("a")
    assert k8s_client(str(tmp_path), "https://k8s", 3.0) is None
    shutil.copy(certifi.where(), tmp_path / "ca.crt")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        client = k8s_client(str(tmp_path), "https://k8s", 3.0)
    assert client is not None


async def test_tls_verified_except_rancher():
    assert CHECKS["rancher"].verify_tls is False
    assert CHECKS["gitlab"].verify_tls and CHECKS["teleport"].verify_tls
    secure: list[str] = []
    insecure: list[str] = []

    def rec(bucket):
        return lambda r: (bucket.append(r.url.host), httpx.Response(200))[1]

    async with _http(rec(secure)) as http, _http(rec(insecure)) as http_insecure:
        svc = HealthService(_settings(), k8s=None, http=http, http_insecure=http_insecure, clock=_Clock())
        await svc.snapshot()
    assert sorted(secure) == ["gitlab.sunstack.org", "teleport.sunstack.org"]
    assert insecure == ["192.168.145.94"]


async def test_probe_http_tls_error_is_down():
    def bad_cert(r):
        raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate has expired", request=r)

    async with _http(bad_cert) as c:
        assert (await probe_http(c, "https://gitlab.sunstack.org/api/v4/version")).state == "down"
