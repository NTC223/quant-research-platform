import pytest
from httpx import AsyncClient

from app.crud.simulation import resolve_alpha_id


@pytest.mark.asyncio
async def test_resolve_alpha_id():
    assert await resolve_alpha_id(None, alpha_id=5) == 5


@pytest.mark.asyncio
async def test_alpha_without_id_raises():
    with pytest.raises(ValueError):
        await resolve_alpha_id(None, alpha_id=None)


@pytest.mark.asyncio
async def test_simulate_same_settings_same_alpha_id(authed_client: AsyncClient):
    r_create = await authed_client.post(
        "/api/v1/alphas/",
        json={"name": "alpha-same-settings", "raw_code": "rank(close)", "tags": []},
    )
    assert r_create.status_code in (200, 201)
    alpha_id = r_create.json()["id"]

    r_sim1 = await authed_client.post(
        "/api/v1/simulations/",
        json={
            "alpha_id": alpha_id,
            "start_date": "2020-01-01",
            "end_date": "2020-12-31",
            "settings": {"decay": 0},
        },
    )
    assert r_sim1.status_code == 201
    run1 = r_sim1.json()
    assert run1["alpha_id"] == alpha_id

    r_sim2 = await authed_client.post(
        "/api/v1/simulations/",
        json={
            "alpha_id": alpha_id,
            "start_date": "2020-01-01",
            "end_date": "2020-12-31",
            "settings": {"decay": 0},
        },
    )
    assert r_sim2.status_code == 201
    run2 = r_sim2.json()
    assert run2["alpha_id"] == alpha_id


@pytest.mark.asyncio
async def test_simulate_different_settings_different_alpha_id(authed_client: AsyncClient, conn):
    from app.db.alpha import get_alpha

    r_create = await authed_client.post(
        "/api/v1/alphas/",
        json={
            "name": "alpha-diff-settings",
            "raw_code": "rank(open)",
            "settings": {"decay": 0},
            "tags": [],
        },
    )
    assert r_create.status_code in (200, 201)
    orig_id = r_create.json()["id"]

    r_sim = await authed_client.post(
        "/api/v1/simulations/",
        json={
            "alpha_id": orig_id,
            "start_date": "2020-01-01",
            "end_date": "2020-12-31",
            "settings": {"decay": 5},
        },
    )
    assert r_sim.status_code == 201
    run = r_sim.json()
    new_alpha_id = run["alpha_id"]
    assert new_alpha_id != orig_id

    orig_alpha = await get_alpha(conn, orig_id)
    assert orig_alpha is not None
    assert orig_alpha.settings["decay"] == 0

    new_alpha = await get_alpha(conn, new_alpha_id)
    assert new_alpha is not None
    assert new_alpha.settings["decay"] == 5


@pytest.mark.asyncio
async def test_post_alphas_twice_same_formula_and_settings_returns_same_id(authed_client: AsyncClient):
    body = {
        "name": "alpha-dedup-test",
        "raw_code": "rank(high)",
        "settings": {"decay": 2, "delay": 1},
        "tags": ["tag1"],
    }
    r1 = await authed_client.post("/api/v1/alphas/", json=body)
    assert r1.status_code == 201
    id1 = r1.json()["id"]

    r2 = await authed_client.post("/api/v1/alphas/", json=body)
    assert r2.status_code == 200
    id2 = r2.json()["id"]

    assert id1 == id2
