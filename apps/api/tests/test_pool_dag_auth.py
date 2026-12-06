from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.v1 import build_api_router
from app.api.v1.endpoints.pool_dag.deps import PortalUser, require_portal_user
from app.main import app as public_app


def _paths(app: FastAPI) -> set[str]:
    return set(app.openapi()["paths"])


def _internal_app() -> FastAPI:
    app = FastAPI()
    app.include_router(build_api_router(pool_dag_only=True), prefix="/api/v1")
    return app


async def _get(app: FastAPI, path: str, headers: dict | None = None):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        return await ac.get(path, headers=headers or {})


@pytest.mark.asyncio
async def test_public_app_has_no_pool_dag_routes():
    assert not [p for p in _paths(public_app) if "pool-dag" in p]
    assert (await _get(public_app, "/api/v1/pool-dag/nights", {"X-Auth-Request-User": "researcher"})).status_code == 404


def test_public_router_keeps_other_routes():
    public = FastAPI()
    public.include_router(build_api_router(pool_dag_only=False), prefix="/api/v1")
    assert "/api/v1/health" in _paths(public)
    assert [p for p in _paths(public) if p.startswith("/api/v1/alphas")]


@pytest.mark.asyncio
async def test_internal_app_only_pool_dag():
    internal = _internal_app()
    routes = {p for p in _paths(internal) if p.startswith("/api/")}
    assert routes
    assert all(p.startswith("/api/v1/pool-dag") or p in {"/api/v1/health", "/api/v1/ready"} for p in routes)
    assert (await _get(internal, "/api/v1/alphas")).status_code == 404
    assert (await _get(internal, "/api/v1/users/me")).status_code == 404


def _whoami_app() -> FastAPI:
    app = FastAPI()

    @app.get("/who")
    async def who(user: PortalUser = Depends(require_portal_user)):
        return {"sub": user.sub, "username": user.username, "email": user.email, "groups": user.groups}

    return app


@pytest.mark.asyncio
async def test_missing_identity_401():
    assert (await _get(_whoami_app(), "/who")).status_code == 401


@pytest.mark.asyncio
async def test_identity_headers_accepted():
    resp = await _get(_whoami_app(), "/who", {
        "X-Auth-Request-User": "u-1",
        "X-Auth-Request-Preferred-Username": "s%E1%BB%B9",
        "X-Auth-Request-Email": "a%40b.c",
        "X-Auth-Request-Groups": "ops,a%2Cb,ops,",
    })
    assert resp.status_code == 200
    assert resp.json() == {"sub": "u-1", "username": "sỹ", "email": "a@b.c", "groups": ["ops", "a,b"]}


@pytest.mark.asyncio
async def test_internal_lifespan_skips_streaming(monkeypatch):
    import app.main as main

    monkeypatch.setattr(main.settings, "pool_dag_only", True)
    redis, kafka, supervisor = AsyncMock(), AsyncMock(), MagicMock()
    monkeypatch.setattr(main, "create_pool", AsyncMock(return_value=MagicMock(close=AsyncMock())))
    monkeypatch.setattr(main, "set_pool", MagicMock())
    monkeypatch.setattr(main, "get_pool", MagicMock(return_value=MagicMock(close=AsyncMock())))
    monkeypatch.setattr(main, "_verify_schema_with_retry", AsyncMock())
    monkeypatch.setattr(main, "get_redis_state", redis)
    monkeypatch.setattr(main, "get_kafka_producer", kafka)
    monkeypatch.setattr(main, "start_kafka_producer_supervisor", supervisor)

    fake_pool = main.create_pool.return_value
    fake_pool.acquire = MagicMock(return_value=MagicMock(__aenter__=AsyncMock(), __aexit__=AsyncMock()))

    async with main.lifespan(FastAPI()):
        pass

    redis.assert_not_called()
    kafka.assert_not_called()
    supervisor.assert_not_called()
