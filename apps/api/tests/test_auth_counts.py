import pytest

from app.crud.user import count_user_alphas, count_user_simulations


@pytest.mark.asyncio
async def test_counts_use_plain_sql(monkeypatch):
    seen = []

    class FakeConn:
        async def fetchval(self, sql, *args):
            seen.append((sql, args))
            return 3

    assert await count_user_alphas(FakeConn(), 7) == 3
    assert await count_user_simulations(FakeConn(), 7) == 3
    assert all("select count(*)" in s.lower() for s, _ in seen)
    assert all(args == (7,) for _, args in seen)


@pytest.mark.asyncio
async def test_me_endpoint_returns_user_counts(authed_client):
    response = await authed_client.get("/api/v1/auth/me")
    assert response.status_code == 200
    data = response.json()
    assert "alphas_count" in data
    assert "simulations_count" in data
    assert data["alphas_count"] == 0
    assert data["simulations_count"] == 0

