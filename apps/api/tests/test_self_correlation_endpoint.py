import datetime as dt
from unittest import mock
from httpx import AsyncClient

from app.db import alpha as alpha_repo
from app.db import users as users_repo
from app.db import runs as runs_repo
from app.db import run_result as bi_repo
from app.events.kafka_producer import get_kafka_producer
from app.main import app


async def _mk_run_with_result(conn, *, status="success"):
    u = await users_repo.create_user(
        conn, email="sc1@example.com", username="sc1",
    )
    alpha, _ = await alpha_repo.create_or_get_alpha(
        conn, user_id=u.id, name="sc-alpha", description=None, tags=[],
        expression="alpha = rank(close);", settings={"universe": "TOP1000"},
    )
    run = await runs_repo.create_run(
        conn, alpha_id=alpha.id, trigger_type="manual",
    )
    await runs_repo.set_status(conn, run.id, status)
    if status == "success":
        await bi_repo.upsert_result(
            conn, run_id=run.id, alpha_id=alpha.id,
            row={"sharpe": 1.4, "is_gate": []},
        )
    return u, run


async def test_404_when_run_not_found(authed_client: AsyncClient):
    resp = await authed_client.post("/api/v1/simulations/999999/self-correlation", json={"commit": False})
    assert resp.status_code == 404


async def test_403_when_run_belongs_to_another_user(conn, authed_client: AsyncClient):
    _other_user, run = await _mk_run_with_result(conn)
    resp = await authed_client.post(
        f"/api/v1/simulations/{run.id}/self-correlation", json={"commit": False},
    )
    assert resp.status_code == 403


async def test_400_when_run_not_completed(conn, authed_client: AsyncClient):
    _u, run = await _mk_run_with_result(conn, status="running")
    row = await conn.fetchrow("select id from users where email = $1", "authed-fixture@example.com")
    user_id = row["id"]
    await conn.execute(
        "update research.alpha set user_id = $1 where id = $2",
        user_id, run.alpha_id,
    )
    resp = await authed_client.post(
        f"/api/v1/simulations/{run.id}/self-correlation", json={"commit": False},
    )
    assert resp.status_code == 400


async def test_dispatches_kafka_event_and_returns_request_id(conn, authed_client: AsyncClient):
    _u, run = await _mk_run_with_result(conn)
    row = await conn.fetchrow("select id from users where email = $1", "authed-fixture@example.com")
    user_id = row["id"]
    await conn.execute(
        "update research.alpha set user_id = $1 where id = $2",
        user_id, run.alpha_id,
    )

    kafka = await get_kafka_producer()
    with mock.patch.object(kafka, "publish_self_correlation_requested", new=mock.AsyncMock()) as pub:
        resp = await authed_client.post(
            f"/api/v1/simulations/{run.id}/self-correlation", json={"commit": True},
        )
    assert resp.status_code == 202
    body = resp.json()
    assert "request_id" in body and len(body["request_id"]) > 0

    pub.assert_awaited_once()
    kwargs = pub.await_args.kwargs
    assert kwargs["run_id"] == run.id
    assert kwargs["commit"] is True
    assert kwargs["candidate"]["universe"] == "TOP1000"


async def test_candidate_anchor_date_comes_from_alpha_runs(conn, authed_client: AsyncClient):
    _u, run = await _mk_run_with_result(conn)
    row = await conn.fetchrow("select id from users where email = $1", "authed-fixture@example.com")
    await conn.execute(
        "update research.alpha set user_id = $1 where id = $2", row["id"], run.alpha_id,
    )
    await conn.execute(
        "update research.alpha_runs set anchor_date = $1 where id = $2", dt.date(2026, 10, 30), run.id,
    )

    kafka = await get_kafka_producer()
    with mock.patch.object(kafka, "publish_self_correlation_requested", new=mock.AsyncMock()) as pub:
        resp = await authed_client.post(
            f"/api/v1/simulations/{run.id}/self-correlation", json={"commit": True},
        )
    assert resp.status_code == 202
    assert pub.await_args.kwargs["candidate"]["anchor_date"] == "2026-10-30"
