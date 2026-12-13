from __future__ import annotations

import asyncio
import logging
import os
import ssl
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Literal

import httpx

from iam.health_catalog import CHECKS, WOKE_AT_ANNOTATION, HttpCheck, K8sCheck, Workload

if TYPE_CHECKING:
    from iam.config import Settings

log = logging.getLogger("iam.health")

State = Literal["up", "sleeping", "degraded", "down", "unknown"]

_RANK: dict[str, int] = {"up": 0, "unknown": 1, "degraded": 2, "down": 3}


@dataclass(frozen=True)
class Status:
    state: State
    detail: str


def _minutes(delta: timedelta) -> int:
    return int(delta.total_seconds() // 60)


def classify(spec: int, ready: int, since: datetime | None, can_sleep: bool, now: datetime, grace: timedelta) -> Status:
    if spec == 0:
        return Status("sleeping", "Asleep (replicas=0)") if can_sleep else Status("down", "Scaled to 0")
    if ready >= spec:
        return Status("up", f"{ready}/{spec} ready")
    if ready > 0:
        return Status("degraded", f"{ready}/{spec} ready")
    if since is None:
        return Status("down", f"0/{spec} ready")
    elapsed = now - since
    if elapsed < grace:
        return Status("degraded", f"Starting (0/{spec}, {_minutes(elapsed)}m)")
    return Status("down", f"0/{spec} ready for {_minutes(elapsed)}m")


def merge(statuses: Sequence[Status]) -> Status:
    if all(s.state == "sleeping" for s in statuses):
        return statuses[0]
    awake = [s for s in statuses if s.state != "sleeping"]
    worst = max(awake, key=lambda s: _RANK[s.state])
    if len(awake) < len(statuses) and _RANK[worst.state] < _RANK["degraded"]:
        return Status("degraded", "Partially awake")
    return worst


def parse_since(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


class ServiceAccountAuth(httpx.Auth):

    def __init__(self, token_path: str):
        self.token_path = token_path

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        with open(self.token_path) as f:
            request.headers["Authorization"] = f"Bearer {f.read().strip()}"
        yield request


def k8s_client(
    sa_dir: str, host: str, timeout: float, *, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient | None:
    token = os.path.join(sa_dir, "token")
    ca = os.path.join(sa_dir, "ca.crt")
    if not (os.path.isfile(token) and os.path.isfile(ca)):
        return None
    return httpx.AsyncClient(
        base_url=host,
        verify=ssl.create_default_context(cafile=ca),
        auth=ServiceAccountAuth(token),
        timeout=timeout,
        transport=transport,
    )


def _plural(w: Workload) -> str:
    return "deployments" if w.kind == "deployment" else "statefulsets"


class _ListError(Exception):
    def __init__(self, status: Status):
        self.status = status


async def _list(client: httpx.AsyncClient, ns: str, plural: str) -> dict[str, dict]:
    try:
        r = await client.get(f"/apis/apps/v1/namespaces/{ns}/{plural}")
        if r.status_code == 403:
            log.warning("health: forbidden listing %s in namespace %s (RoleBinding missing?)", plural, ns)
            raise _ListError(Status("unknown", "Forbidden (RBAC)"))
        r.raise_for_status()
        return {i["metadata"]["name"]: i for i in r.json()["items"]}
    except _ListError:
        raise
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        log.warning("health: listing %s in namespace %s failed: %s", plural, ns, e)
        raise _ListError(Status("unknown", "k8s API error")) from e


def _available_since(item: dict) -> datetime | None:
    for c in item.get("status", {}).get("conditions") or []:
        if c.get("type") == "Available":
            return parse_since(c.get("lastTransitionTime"))
    return None


async def probe_k8s(
    client: httpx.AsyncClient | None, checks: Mapping[str, K8sCheck], now: datetime, grace: timedelta
) -> dict[str, Status]:
    if client is None:
        return {svc: Status("unknown", "k8s API unavailable") for svc in checks}

    keys = sorted({(w.namespace, _plural(w)) for c in checks.values() for w in c.workloads})
    results = await asyncio.gather(*(_list(client, ns, plural) for ns, plural in keys), return_exceptions=True)
    listed = dict(zip(keys, results))

    out: dict[str, Status] = {}
    for svc, check in checks.items():
        try:
            out[svc] = _classify_check(check, listed, now, grace)
        except Exception:
            log.exception("health: classifying %s failed", svc)
            out[svc] = Status("unknown", "Probe error")
    return out


def _classify_check(
    check: K8sCheck, listed: Mapping[tuple[str, str], object], now: datetime, grace: timedelta
) -> Status:
    statuses: list[Status] = []
    woke_at: datetime | None = None
    for i, w in enumerate(check.workloads):
        got = listed[(w.namespace, _plural(w))]
        if isinstance(got, _ListError):
            statuses.append(got.status)
            continue
        if isinstance(got, BaseException):
            statuses.append(Status("unknown", "k8s API error"))
            continue
        item = got.get(w.name)
        if item is None:
            statuses.append(Status("unknown", f"{w.name} not found"))
            continue
        if check.can_sleep and i == 0:
            woke_at = parse_since((item["metadata"].get("annotations") or {}).get(WOKE_AT_ANNOTATION))
        since = woke_at if check.can_sleep else _available_since(item)
        spec = item.get("spec", {}).get("replicas") or 0
        ready = item.get("status", {}).get("readyReplicas") or 0
        st = classify(spec, ready, since, check.can_sleep, now, grace)
        statuses.append(st if st.state == "sleeping" else Status(st.state, f"{w.name} {st.detail}"))
    return merge(statuses)


async def probe_http(client: httpx.AsyncClient, url: str) -> Status:
    try:
        r = await client.get(url)
    except httpx.TimeoutException:
        return Status("down", "Timeout")
    except httpx.HTTPError as e:
        return Status("down", f"Unreachable ({type(e).__name__})")
    ok = r.status_code < 400 or r.status_code == 401
    return Status("up" if ok else "down", f"HTTP {r.status_code}")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class HealthService:

    def __init__(
        self,
        settings: Settings,
        *,
        k8s: httpx.AsyncClient | None,
        http: httpx.AsyncClient,
        http_insecure: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] = _utcnow,
    ):
        self.settings = settings
        self.k8s = k8s
        self.http = http
        self.http_insecure = http_insecure or http
        self.clock = clock
        self._lock = asyncio.Lock()
        self._cached: tuple[datetime, dict[str, Status]] | None = None

    def _fresh(self) -> bool:
        return (
            self._cached is not None
            and (self.clock() - self._cached[0]).total_seconds() < self.settings.health_cache_seconds
        )

    async def snapshot(self) -> tuple[datetime, dict[str, Status]]:
        if self._fresh():
            return self._cached
        async with self._lock:
            if self._fresh():
                return self._cached
            now = self.clock()
            self._cached = (now, await self._probe_all(now))
            return self._cached

    async def _probe_all(self, now: datetime) -> dict[str, Status]:
        k8s_checks = {svc: c for svc, c in CHECKS.items() if isinstance(c, K8sCheck)}
        http_checks = {svc: c for svc, c in CHECKS.items() if isinstance(c, HttpCheck)}
        grace = timedelta(seconds=self.settings.health_wake_grace_seconds)

        async def one_http(check: HttpCheck) -> Status:
            try:
                client = self.http if check.verify_tls else self.http_insecure
                return await probe_http(client, getattr(self.settings, check.url_setting))
            except Exception:
                log.exception("health: http probe %s crashed", check.url_setting)
                return Status("unknown", "Probe error")

        async def all_k8s() -> dict[str, Status]:
            try:
                return await probe_k8s(self.k8s, k8s_checks, now, grace)
            except Exception:
                log.exception("health: k8s probe crashed")
                return {svc: Status("unknown", "Probe error") for svc in k8s_checks}

        k8s_result, *http_results = await asyncio.gather(all_k8s(), *(one_http(c) for c in http_checks.values()))
        return {**k8s_result, **dict(zip(http_checks, http_results))}
