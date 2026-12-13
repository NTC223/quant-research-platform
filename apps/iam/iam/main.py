from contextlib import asynccontextmanager

import asyncpg
import httpx
from fastapi import FastAPI

from iam import api, authz
from iam.config import Settings
from iam.health import HealthService, k8s_client
from iam.keycloak import KeycloakAdmin
from iam.store import migrate


def create_app(
    settings: Settings,
    *,
    kc=None,
    pool=None,
    http: httpx.AsyncClient | None = None,
    health: HealthService | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        owned = []
        try:
            if app.state.pool is None:
                app.state.pool = await asyncpg.create_pool(
                    settings.database_url,
                    min_size=settings.db_pool_min_size,
                    max_size=settings.db_pool_max_size,
                )
                owned.append(app.state.pool.close)
                async with app.state.pool.acquire() as conn:
                    await migrate(conn)
            if app.state.kc is None:
                app.state.kc = KeycloakAdmin(
                    settings.keycloak_base_url,
                    settings.keycloak_realm,
                    settings.keycloak_client_id,
                    settings.keycloak_client_secret,
                )
                owned.append(app.state.kc.aclose)
            if app.state.http is None:
                app.state.http = httpx.AsyncClient()
                owned.append(app.state.http.aclose)
            if app.state.health is None:
                probe_opts = {"timeout": settings.health_http_timeout_seconds, "follow_redirects": False}
                probe_http = httpx.AsyncClient(**probe_opts)
                owned.append(probe_http.aclose)
                probe_http_insecure = httpx.AsyncClient(verify=False, **probe_opts)
                owned.append(probe_http_insecure.aclose)
                k8s = k8s_client(settings.health_sa_dir, settings.health_k8s_host, settings.health_http_timeout_seconds)
                if k8s is not None:
                    owned.append(k8s.aclose)
                app.state.health = HealthService(
                    settings, k8s=k8s, http=probe_http, http_insecure=probe_http_insecure
                )
            yield
        finally:
            for close in reversed(owned):
                await close()

    app = FastAPI(lifespan=lifespan)
    app.state.settings = settings
    app.state.pool = pool
    app.state.kc = kc
    app.state.http = http
    app.state.health = health

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok"}

    app.include_router(authz.router)
    app.include_router(api.router, prefix="/api/iam")
    api.add_exception_handlers(app)
    return app


def app_factory() -> FastAPI:
    return create_app(Settings())
