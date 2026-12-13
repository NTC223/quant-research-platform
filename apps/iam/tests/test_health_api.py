from contextlib import asynccontextmanager
from datetime import datetime, timezone

import httpx
import pytest_asyncio

from iam import store
from iam.config import Settings
from iam.health import Status
from iam.health_catalog import CHECKS
from iam.identity import encode_groups, encode_header_value
from iam.main import create_app
from tests.test_api import OneConnPool

SPARK_ONLY = {"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": ["spark:Access"], "Resource": "*"}]}
CHECKED_AT = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)


class FakeHealth:
    async def snapshot(self):
        return CHECKED_AT, {svc: Status("up", "1/1 ready") for svc in CHECKS}


def _headers(kc, uid: str) -> dict:
    u = kc.users[uid]
    return {
        "X-Auth-Request-User": encode_header_value(uid),
        "X-Auth-Request-Preferred-Username": encode_header_value(u["username"]),
        "X-Auth-Request-Email": encode_header_value(u["email"]),
        "X-Auth-Request-Groups": encode_groups(()),
    }


@pytest_asyncio.fixture
async def client(conn, kc):
    settings = Settings(
        database_url="postgresql://x",
        keycloak_base_url="http://kc",
        keycloak_client_secret="s",
        oauth2_auth_url="http://oauth2proxy/oauth2/auth",
    )
    app = create_app(settings, kc=kc, pool=OneConnPool(conn), health=FakeHealth())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://iam/api/iam") as c:
        yield c


async def test_health_filtered_by_policy(client, conn, kc):
    admin = kc.add_user("admin")
    sam = kc.add_user("sam")
    await store.attach(conn, "AdministratorAccess", "user", admin)
    await store.create_policy(conn, "SparkOnly", "", SPARK_ONLY)
    await store.attach(conn, "SparkOnly", "user", sam)

    r = await client.get("/health", headers=_headers(kc, sam))
    assert r.status_code == 200
    body = r.json()
    assert set(body["services"]) == {"spark"}
    assert body["services"]["spark"] == {"state": "up", "detail": "1/1 ready"}
    assert datetime.fromisoformat(body["checked_at"]) == CHECKED_AT

    r = await client.get("/health", headers=_headers(kc, admin))
    assert set(r.json()["services"]) == set(CHECKS)


async def test_health_requires_login(client):
    assert (await client.get("/health")).status_code == 401


class CountingPool:

    def __init__(self, conn):
        self._conn = conn
        self.held = 0

    @asynccontextmanager
    async def _acquire(self):
        self.held += 1
        try:
            yield self._conn
        finally:
            self.held -= 1

    def acquire(self):
        return self._acquire()


async def test_health_releases_db_connection_before_waiting_for_probes(conn, kc):
    pool = CountingPool(conn)
    seen: list[int] = []

    class WatchingHealth(FakeHealth):
        async def snapshot(self):
            seen.append(pool.held)
            return await super().snapshot()

    settings = Settings(
        database_url="postgresql://x",
        keycloak_base_url="http://kc",
        keycloak_client_secret="s",
        oauth2_auth_url="http://oauth2proxy/oauth2/auth",
    )
    app = create_app(settings, kc=kc, pool=pool, health=WatchingHealth())
    admin = kc.add_user("admin")
    await store.attach(conn, "AdministratorAccess", "user", admin)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://iam/api/iam") as c:
        r = await c.get("/health", headers=_headers(kc, admin))
    assert r.status_code == 200
    assert seen == [0]
