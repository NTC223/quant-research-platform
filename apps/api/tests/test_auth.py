import sys
from pathlib import Path
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

import pytest
from httpx import AsyncClient
from conftest import make_test_token, _OTHER_PRIVATE_PEM


@pytest.mark.asyncio
async def test_health_check(client: AsyncClient):
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


@pytest.mark.asyncio
async def test_me_without_token_returns_401(client: AsyncClient):
    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["detail"] == "Not authenticated"


@pytest.mark.asyncio
async def test_me_with_valid_keycloak_token_creates_user_and_returns_200(client: AsyncClient, conn):
    sub = "kc-user-test-1"
    token = make_test_token(
        sub=sub,
        email="kc_user1@example.com",
        username="kc_user1",
    )
    response = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["email"] == "kc_user1@example.com"
    assert data["username"] == "kc_user1"
    assert "id" in data

    count = await conn.fetchval("select count(*) from users where keycloak_id = $1", sub)
    assert count == 1


@pytest.mark.asyncio
async def test_me_with_invalid_signature_returns_401(client: AsyncClient):
    token = make_test_token(
        sub="kc-user-fake",
        email="fake@example.com",
        username="fake_user",
        private_pem=_OTHER_PRIVATE_PEM,
    )
    response = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid token"


@pytest.mark.asyncio
async def test_me_with_expired_token_returns_401(client: AsyncClient):
    token = make_test_token(
        sub="kc-user-expired",
        email="expired@example.com",
        username="expired_user",
        expires_in=-3600,
    )
    response = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid token"


@pytest.mark.asyncio
async def test_me_returns_roles_from_token_claim(client: AsyncClient, conn):
    from app.db.users import upsert_user_from_claims
    from conftest import make_test_token

    claims = {
        "sub": "roles-fixture-sub", "email": "roles@example.com",
        "preferred_username": "rolesfixture", "email_verified": True,
    }
    await upsert_user_from_claims(conn, claims)
    token = make_test_token(
        sub=claims["sub"], email=claims["email"], username=claims["preferred_username"],
        roles=["researcher", "de"],
    )
    client.headers["Authorization"] = f"Bearer {token}"

    resp = await client.get("/api/v1/auth/me")

    assert resp.status_code == 200
    assert resp.json()["roles"] == ["researcher", "de"]


@pytest.mark.asyncio
async def test_me_returns_empty_roles_when_claim_absent(authed_client: AsyncClient):
    resp = await authed_client.get("/api/v1/auth/me")

    assert resp.status_code == 200
    assert resp.json()["roles"] == []
