import httpx
import pytest

from iam import main
from iam.config import Settings


class FakePool:
    async def close(self):
        pass

    def acquire(self):
        return self

    async def __aenter__(self):
        return object()

    async def __aexit__(self, *exc):
        return False


@pytest.mark.asyncio
async def test_lifespan_dung_pool_nho_mac_dinh(monkeypatch):
    captured = {}

    async def fake_create_pool(dsn, **kwargs):
        captured.update(kwargs)
        return FakePool()

    async def noop_migrate(conn):
        pass

    monkeypatch.setattr(main.asyncpg, "create_pool", fake_create_pool)
    monkeypatch.setattr(main, "migrate", noop_migrate)
    settings = Settings(
        database_url="postgresql://x",
        keycloak_base_url="http://kc",
        keycloak_client_secret="s",
        oauth2_auth_url="http://oauth2proxy/oauth2/auth",
    )
    app = main.create_app(settings, kc=object(), http=httpx.AsyncClient())
    async with app.router.lifespan_context(app):
        pass
    assert captured["min_size"] == 1
    assert captured["max_size"] == 4
