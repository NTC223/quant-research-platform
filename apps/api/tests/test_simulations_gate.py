from httpx import AsyncClient

from app.db import alpha as alpha_repo
from app.db import users as users_repo
from app.services.dsl import ensure_fresh_valid, GateError
from app.events.kafka_producer import get_kafka_producer
from app.events.redis_state import get_redis_state
from app.main import app


async def _mk_alpha(conn, name: str, raw_code: str, code: dict):
    import json
    u = await users_repo.create_user(
        conn, email=f"{name}@example.com", username=name,
    )
    alpha, _ = await alpha_repo.create_or_get_alpha(
        conn, user_id=u.id, name=name, tags=[],
        expression=raw_code, settings={},
    )
    await conn.execute(
        "UPDATE research.alpha SET compiled_artifact = $2 WHERE id = $1",
        alpha.id, json.dumps(code),
    )
    return await alpha_repo.get_alpha(conn, alpha.id)


async def test_gate_recompiles_when_fingerprint_stale(conn):
    alpha = await _mk_alpha(
        conn, "gate1", "alpha = rank(close);",
        {"fingerprint": {"source_hash": "STALE"}, "is_valid": False},
    )
    fresh = await ensure_fresh_valid(conn, alpha)
    assert fresh["is_valid"] is True
    persisted = await alpha_repo.get_alpha(conn, alpha.id)
    assert persisted.is_valid is True


async def test_gate_blocks_invalid(conn):
    alpha = await _mk_alpha(
        conn, "gate2", "alpha = rank(",
        {"fingerprint": {"source_hash": "x"}, "is_valid": True},
    )
    try:
        await ensure_fresh_valid(conn, alpha)
        assert False, "GateError không được ném"
    except GateError:
        pass


async def test_post_simulations_returns_422_for_invalid_alpha(authed_client: AsyncClient):
    async def _override_kafka():
        return object()

    async def _override_redis():
        return object()

    app.dependency_overrides[get_kafka_producer] = _override_kafka
    app.dependency_overrides[get_redis_state] = _override_redis
    try:
        alpha_resp = await authed_client.post(
            "/api/v1/alphas/",
            json={
                "name": "Invalid Alpha",
                "code": {},
                "raw_code": "alpha = rank(",
            },
        )
        assert alpha_resp.status_code == 201
        alpha_body = alpha_resp.json()
        assert alpha_body["status"] == "draft"
        assert alpha_body["code"]["is_valid"] is False
        alpha_id = alpha_body["id"]

        sim_resp = await authed_client.post(
            "/api/v1/simulations/",
            json={
                "alpha_id": alpha_id,
                "universe": "SP500",
                "start_date": "2020-01-01",
                "end_date": "2020-12-31",
            },
        )
        assert sim_resp.status_code == 422
        detail = sim_resp.json()["detail"]
        assert detail["error"] == "alpha_invalid"
        assert detail["diagnostics"]

        list_resp = await authed_client.get("/api/v1/simulations/")
        assert list_resp.status_code == 200
        assert list_resp.json()["total"] == 0
    finally:
        del app.dependency_overrides[get_kafka_producer]
        del app.dependency_overrides[get_redis_state]
