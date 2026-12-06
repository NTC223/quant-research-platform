import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_admin_keycloak_users_route_gone():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get("/api/v1/admin/keycloak/users")
    assert resp.status_code == 404


def test_no_admin_keycloak_paths_in_openapi():
    assert not [p for p in app.openapi()["paths"] if "/admin/keycloak" in p]
