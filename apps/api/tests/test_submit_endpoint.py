import asyncio
from contextlib import asynccontextmanager
import json
import uuid
import pytest
from httpx import AsyncClient

from app.events.kafka_producer import get_kafka_producer
from app.main import app


class StandInKafka:
    def __init__(self):
        self.published: list[dict] = []

    async def publish_submission_job(self, job_id: str, data: dict):
        self.published.append(data)


async def _setup_alpha(
    conn,
    *,
    universe: str = "TOP3000",
    status: str = "simulated",
    gate: bool = True,
    sc_passed: bool | None = True,
    sc_checked_at: str | None = "now()",
    fitness: float | None = 1.10,
):
    import json
    settings_json = json.dumps({"universe": universe})
    user_id = await conn.fetchval("select id from users where username = 'authedfixtureuser'")
    aid = await conn.fetchval(
        "insert into research.alpha (user_id, name, expression, settings) values ($1, 'test_alpha', 'rank(close)', $2::jsonb) returning id",
        user_id, settings_json,
    )
    vid = aid
    rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status, anchor_date) "
        "values ($1, 'manual', 'success', '2026-10-29') returning id",
        vid,
    )
    import json
    is_gate = [{"name": "Sharpe", "status": "PASS" if gate else "FAIL"}]
    await conn.execute(
        "insert into research.run_result (run_id, fitness, is_gate) values ($1, $2, $3::jsonb)",
        rid, fitness, json.dumps(is_gate),
    )
    if sc_passed is not None or sc_checked_at is not None:
        if sc_checked_at == "now()":
            checked_expr = "now()"
        elif sc_checked_at is None:
            checked_expr = "null"
        else:
            checked_expr = sc_checked_at

        if checked_expr != "null":
            await conn.execute(
                f"insert into research.self_correlation_check (run_id, request_id, checked_at, passed) "
                f"values ($1, gen_random_uuid(), {checked_expr}, $2)",
                rid, sc_passed,
            )
    return aid, vid, rid, user_id


@pytest.mark.asyncio
async def test_submit_returns_202_and_publishes_payload_with_split_settings_thresholds(
    authed_client: AsyncClient,
    conn,
    monkeypatch,
):
    import app.api.v1.endpoints.alphas as alphas_mod

    class _MockPoolConn:
        async def fetchrow(self, query, *args):
            return await conn.fetchrow(query, *args)

        async def execute(self, query, *args):
            return await conn.execute(query, *args)

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockPoolConn()

    monkeypatch.setattr(alphas_mod, "get_pool", lambda: _MockPool())

    aid, vid, rid, user_id = await _setup_alpha(conn, universe="TOP3000", gate=True, sc_passed=True)
    stand_in = StandInKafka()
    app.dependency_overrides[get_kafka_producer] = lambda: stand_in

    try:
        resp = await authed_client.post(f"/api/v1/alphas/{aid}/submit")
        assert resp.status_code == 202
        body = resp.json()
        assert body["alpha_id"] == vid
        assert body["is_run_id"] == rid
        assert body["status"] == "submitted"
        uuid.UUID(body["job_id"])

        if alphas_mod._background_tasks:
            await asyncio.gather(*list(alphas_mod._background_tasks))

        assert len(stand_in.published) == 1
        msg = stand_in.published[0]
        assert msg["job_id"] == body["job_id"]
        assert msg["alpha_id"] == vid
        assert msg["is_run_id"] == rid
        assert msg["submitted_by"] == str(user_id)
        assert msg["settings"]["universe"] == "TOP3000"
        assert msg["thresholds"]["min_overlap_days"] == 252
        assert msg["thresholds"]["min_instruments"] == 100
        assert msg["thresholds"]["min_days_ratio"] == 0.80
        assert "universe" not in msg["thresholds"]

        db_row = await conn.fetchrow(
            "select stage, submitted_at, is_run_id as submitted_run_id, job_id::text as job_id "
            "from research.alpha_submission where alpha_id = $1",
            vid,
        )
        st = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid)
        assert st == "submitted"
        assert db_row["submitted_at"] is not None
        assert db_row["submitted_run_id"] == rid
        assert db_row["job_id"] == body["job_id"]
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "gate,sc_passed,expected_error",
    [
        (False, True, "is_gate_failed"),
        (True, None, "self_correlation_missing"),
        (True, False, "self_correlation_failed"),
    ],
)
async def test_submit_guard_loss_is_409_and_publishes_nothing(
    authed_client: AsyncClient,
    conn,
    gate,
    sc_passed,
    expected_error,
):
    aid, vid, rid, user_id = await _setup_alpha(conn, universe="TOP3000", gate=gate, sc_passed=sc_passed)
    stand_in = StandInKafka()
    app.dependency_overrides[get_kafka_producer] = lambda: stand_in

    try:
        resp = await authed_client.post(f"/api/v1/alphas/{aid}/submit")
        assert resp.status_code == 409
        body = resp.json()
        assert body["detail"]["error"] == expected_error
        assert len(stand_in.published) == 0
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)


@pytest.mark.asyncio
async def test_submit_twice_returns_409_already_submitted(
    authed_client: AsyncClient,
    conn,
    monkeypatch,
):
    import app.api.v1.endpoints.alphas as alphas_mod

    class _MockPoolConn:
        async def fetchrow(self, query, *args):
            return await conn.fetchrow(query, *args)

        async def execute(self, query, *args):
            return await conn.execute(query, *args)

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockPoolConn()

    monkeypatch.setattr(alphas_mod, "get_pool", lambda: _MockPool())

    aid, vid, rid, user_id = await _setup_alpha(conn, universe="TOP3000", gate=True, sc_passed=True)
    stand_in = StandInKafka()
    app.dependency_overrides[get_kafka_producer] = lambda: stand_in

    try:
        resp1 = await authed_client.post(f"/api/v1/alphas/{aid}/submit")
        assert resp1.status_code == 202
        if alphas_mod._background_tasks:
            await asyncio.gather(*list(alphas_mod._background_tasks))
        assert len(stand_in.published) == 1

        resp2 = await authed_client.post(f"/api/v1/alphas/{aid}/submit")
        assert resp2.status_code == 409
        assert resp2.json()["detail"]["error"] == "already_submitted"
        assert len(stand_in.published) == 1
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)


@pytest.mark.asyncio
async def test_submit_forbidden_for_non_owner(
    authed_client: AsyncClient,
    conn,
):
    other_uid = await conn.fetchval(
        "insert into users (username, email, keycloak_id) "
        "values ('other_user', 'other@example.com', 'kc-other') returning id"
    )
    aid = await conn.fetchval(
        "insert into research.alpha (user_id, name, expression, settings) values ($1, 'other_alpha', 'rank(close)', '{}') returning id",
        other_uid,
    )
    vid = aid
    rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) "
        "values ($1, 'manual', 'success') returning id",
        vid,
    )
    await conn.execute(
        "insert into research.run_result (run_id, fitness, is_gate) "
        "values ($1, 1.10, '[{\"name\": \"Sharpe\", \"status\": \"PASS\"}]'::jsonb)",
        rid,
    )
    await conn.execute(
        "insert into research.self_correlation_check (run_id, request_id, checked_at, passed) "
        "values ($1, gen_random_uuid(), now(), true)",
        rid,
    )

    stand_in = StandInKafka()
    app.dependency_overrides[get_kafka_producer] = lambda: stand_in

    try:
        resp = await authed_client.post(f"/api/v1/alphas/{aid}/submit")
        assert resp.status_code == 403
        assert len(stand_in.published) == 0
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)


@pytest.mark.asyncio
async def test_submit_unknown_universe_returns_422(
    authed_client: AsyncClient,
    conn,
):
    aid, vid, rid, user_id = await _setup_alpha(conn, universe="NON_EXISTENT_UNIVERSE", gate=True, sc_passed=True)
    stand_in = StandInKafka()
    app.dependency_overrides[get_kafka_producer] = lambda: stand_in

    try:
        resp = await authed_client.post(f"/api/v1/alphas/{aid}/submit")
        assert resp.status_code == 422
        body = resp.json()
        assert body["detail"]["error"] == "unknown_universe"
        assert len(stand_in.published) == 0

        row = await conn.fetchrow("select state from research.alpha_state where alpha_id = $1", vid)
        assert row["state"] == "simulated"
        sub_cnt = await conn.fetchval("select count(*) from research.alpha_submission where alpha_id = $1", vid)
        assert sub_cnt == 0
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)


@pytest.mark.asyncio
async def test_get_submission_returns_validation_result_and_status(
    authed_client: AsyncClient,
    conn,
):
    aid, vid, rid, user_id = await _setup_alpha(conn, universe="TOP3000", gate=True)

    resp = await authed_client.get(f"/api/v1/alphas/{aid}/submission")
    assert resp.status_code == 200
    assert resp.json() == {"status": "simulated", "validation_result": None, "os_visible": False}

    val_res = {"decision": "rejected", "reason": "os_failed"}
    os_rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) "
        "values ($1, 'os_validation', 'failed') returning id",
        vid,
    )
    await conn.execute(
        """
        insert into research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, os_run_id, stage, verdict, reason, updated_at
        ) values ($1, now(), gen_random_uuid(), $2, $3, 'os', 'rejected', $4::jsonb, now())
        """,
        vid, rid, os_rid, json.dumps(val_res),
    )

    resp = await authed_client.get(f"/api/v1/alphas/{aid}/submission")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "rejected"
    assert body["os_visible"] is False
    vr = body["validation_result"]
    assert vr["decision"] == "rejected"
    assert vr["reason"] == "os_failed"
    assert vr["os"] is None and vr["correlation"] is None
    assert vr["settings_used"] == {} and vr["checks"] == []


@pytest.mark.asyncio
async def test_os_hidden_below_gold(
    authed_client: AsyncClient,
    conn,
):
    aid, vid, rid, user_id = await _setup_alpha(conn, universe="TOP3000", gate=True)

    await conn.execute(
        """
        insert into challenge_points (
            user_id, et_date, points_raw, formula_version
        ) values ($1, '2026-10-16', 10000.0, 'p3-v2')
        """,
        user_id,
    )

    val_res = {
        "decision": "admitted",
        "reason": None,
        "stage": 2,
        "os": {"sharpe": 1.5, "returns": 0.2},
        "correlation": {"max": 0.1, "against": None},
        "checks": [
            {"stage": 1, "name": "POOL_CORRELATION_IS", "status": "pass", "value": 0.1, "threshold": 0.7},
            {"stage": 2, "name": "OS_SHARPE", "status": "pass", "value": 1.5, "threshold": 0.5},
        ],
    }
    os_rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) "
        "values ($1, 'os_validation', 'success') returning id",
        vid,
    )
    await conn.execute(
        """
        insert into research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, os_run_id, stage, verdict, reason, updated_at
        ) values ($1, now(), gen_random_uuid(), $2, $3, 'os', 'admitted', $4::jsonb, now())
        """,
        vid, rid, os_rid, json.dumps(val_res),
    )

    resp = await authed_client.get(f"/api/v1/alphas/{aid}/submission")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "simulated"
    assert body["os_visible"] is False
    vr = body["validation_result"]
    assert vr is not None
    assert vr["os"] is None
    assert vr["correlation"] is not None
    assert vr["decision"] == "admitted"
    c_stage1 = next(c for c in vr["checks"] if c["name"] == "POOL_CORRELATION_IS")
    assert c_stage1["status"] == "pass"
    assert c_stage1["value"] == 0.1

    c_stage2 = next(c for c in vr["checks"] if c["name"] == "OS_SHARPE")
    assert c_stage2["status"] == "pending"
    assert c_stage2["value"] is None
    assert c_stage2["threshold"] is None


@pytest.mark.asyncio
async def test_os_visible_for_gold(
    authed_client: AsyncClient,
    conn,
):
    aid, vid, rid, user_id = await _setup_alpha(conn, universe="TOP3000", gate=True)

    await conn.execute(
        """
        insert into challenge_points (
            user_id, et_date, points_raw, formula_version
        ) values ($1, '2026-10-16', 10001.0, 'p3-v2')
        """,
        user_id,
    )

    val_res = {
        "decision": "admitted",
        "reason": None,
        "os": {"sharpe": 1.5, "returns": 0.2},
        "correlation": {"max": 0.1, "against": None},
    }
    os_rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) "
        "values ($1, 'os_validation', 'success') returning id",
        vid,
    )
    await conn.execute(
        """
        insert into research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, os_run_id, stage, verdict, reason, updated_at
        ) values ($1, now(), gen_random_uuid(), $2, $3, 'os', 'admitted', $4::jsonb, now())
        """,
        vid, rid, os_rid, json.dumps(val_res),
    )

    resp = await authed_client.get(f"/api/v1/alphas/{aid}/submission")
    assert resp.status_code == 200
    body = resp.json()
    assert body["os_visible"] is True
    vr = body["validation_result"]
    assert vr is not None
    assert vr["os"] is not None
    assert vr["os"]["sharpe"] == 1.5
    assert vr["os"]["returns"] == 0.2
    assert vr["decision"] == "admitted"


@pytest.mark.asyncio
async def test_get_submission_forbidden_for_non_owner(
    authed_client: AsyncClient,
    conn,
):
    other_uid = await conn.fetchval(
        "insert into users (username, email, keycloak_id) "
        "values ('other_user', 'other@example.com', 'kc-other') returning id"
    )
    aid = await conn.fetchval(
        "insert into research.alpha (user_id, name, expression, settings) values ($1, 'other_alpha', 'rank(close)', '{}') returning id",
        other_uid,
    )
    vid = aid
    rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) "
        "values ($1, 'manual', 'success') returning id",
        vid,
    )
    await conn.execute(
        "insert into research.run_result (run_id, is_gate) "
        "values ($1, '[{\"name\": \"Sharpe\", \"status\": \"PASS\"}]'::jsonb)",
        rid,
    )

    resp = await authed_client.get(f"/api/v1/alphas/{aid}/submission")
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_submit_does_not_write_points_row(
    authed_client: AsyncClient,
    conn,
    monkeypatch,
):
    import app.api.v1.endpoints.alphas as alphas_mod

    class _MockPoolConn:
        async def fetchrow(self, query, *args):
            return await conn.fetchrow(query, *args)

        async def execute(self, query, *args):
            return await conn.execute(query, *args)

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockPoolConn()

    monkeypatch.setattr(alphas_mod, "get_pool", lambda: _MockPool())

    aid, vid, rid, user_id = await _setup_alpha(conn, universe="TOP1000", gate=True, sc_passed=True)
    await conn.execute("update research.run_result set fitness = 1.10 where run_id = $1", rid)
    stand_in = StandInKafka()
    app.dependency_overrides[get_kafka_producer] = lambda: stand_in

    resp = await authed_client.post(f"/api/v1/alphas/{aid}/submit")
    assert resp.status_code == 202

    pts_count = await conn.fetchval("select count(*) from challenge_points where user_id = $1", user_id)
    assert pts_count == 0


@pytest.mark.asyncio
async def test_get_submission_stage1_reject_reads_is_run(
    authed_client: AsyncClient,
    conn,
):
    aid, vid, rid, user_id = await _setup_alpha(conn, universe="TOP3000", status="rejected", gate=True)
    stage1_vr = {
        "decision": "rejected",
        "reason": "correlated_with:12",
        "stage": 1,
        "correlation": {"max": 0.85, "against": 12, "correlated": [12], "skipped": False},
        "settings_used": {"universe": "TOP3000"},
        "checks": [
            {
                "stage": 1,
                "name": "POOL_CORRELATION_IS",
                "status": "fail",
                "value": 0.85,
                "threshold": 0.70,
                "detail": {"against": 12},
            }
        ],
    }
    sub_job_id = uuid.uuid4()
    await conn.execute(
        """
        insert into research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, verdict, reason, decided_at, updated_at
        ) values ($1, now(), $2, $3, 'is', 'rejected', $4::jsonb, now(), now())
        """,
        vid, sub_job_id, rid, json.dumps(stage1_vr),
    )

    resp = await authed_client.get(f"/api/v1/alphas/{aid}/submission")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "rejected"
    vr = body["validation_result"]
    assert vr is not None
    assert vr["decision"] == "rejected"
    assert vr["stage"] == 1
    assert len(vr["checks"]) == 1
    c = vr["checks"][0]
    assert c["name"] == "POOL_CORRELATION_IS"
    assert c["status"] == "fail"
    assert c["value"] == 0.85


@pytest.mark.asyncio
async def test_submit_requires_latest_self_corr_passed(
    authed_client: AsyncClient,
    conn,
):
    aid, vid, rid, user_id = await _setup_alpha(conn, universe="TOP3000", gate=True, sc_passed=None, sc_checked_at=None)

    stand_in = StandInKafka()
    app.dependency_overrides[get_kafka_producer] = lambda: stand_in

    try:
        await conn.execute(
            "insert into research.self_correlation_check (run_id, request_id, checked_at, passed) "
            "values ($1, gen_random_uuid(), now() - interval '10 seconds', true)",
            rid,
        )
        await conn.execute(
            "insert into research.self_correlation_check (run_id, request_id, checked_at, passed) "
            "values ($1, gen_random_uuid(), now(), false)",
            rid,
        )
        resp1 = await authed_client.post(f"/api/v1/alphas/{aid}/submit")
        assert resp1.status_code == 409
        body1 = resp1.json()
        assert body1["detail"]["error"] == "self_correlation_failed"
        assert body1["detail"]["message"] == "Self-correlation check failed"

        await conn.execute(
            "insert into research.self_correlation_check (run_id, request_id, checked_at, passed) "
            "values ($1, gen_random_uuid(), now() + interval '5 seconds', true)",
            rid,
        )
        resp2 = await authed_client.post(f"/api/v1/alphas/{aid}/submit")
        assert resp2.status_code == 202
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)


def test_is_gate_passes_none():
    from app.services.submit_rules import is_gate_passes
    assert is_gate_passes(None) is False
    assert is_gate_passes([]) is False
    assert is_gate_passes({}) is False
    assert is_gate_passes([{"status": "PASS"}]) is True
    assert is_gate_passes([{"status": "FAIL"}]) is False


@pytest.mark.asyncio
async def test_submit_run_without_run_result_rejected(
    authed_client: AsyncClient,
    conn,
):
    user_id = await conn.fetchval("select id from users where username = 'authedfixtureuser'")
    aid = await conn.fetchval(
        "insert into research.alpha (user_id, name, expression, settings) values ($1, 'no_rr_alpha', 'rank(close)', '{}') returning id",
        user_id,
    )
    rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) "
        "values ($1, 'manual', 'success') returning id",
        aid,
    )
    await conn.execute(
        "insert into research.self_correlation_check (run_id, request_id, checked_at, passed) "
        "values ($1, gen_random_uuid(), now(), true)",
        rid,
    )

    resp = await authed_client.post(f"/api/v1/alphas/{aid}/submit")
    assert resp.status_code == 409
    body = resp.json()
    assert body["detail"]["error"] == "is_gate_failed"
    assert body["detail"]["message"] == "In-sample gate validation failed"


