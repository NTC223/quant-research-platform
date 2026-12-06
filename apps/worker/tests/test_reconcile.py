import datetime as dt
import json
import os
import uuid
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio

from app.db.pool import SEARCH_PATH, create_pool
from app.services.reconcile import (
    RECONCILE_STALE_AFTER,
    STALE_RUN_ERROR_MESSAGE,
    fail_stale_runs,
    find_stuck_versions,
    republish_stuck,
)
from app.services.redis_state import RedisState

TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test_os_p2t8")
DSN = f"postgresql://alpha:alpha_password@localhost:5432/{TEST_DB}"


@pytest_asyncio.fixture
async def conn():
    pool = await create_pool(DSN, SEARCH_PATH)
    async with pool.acquire() as c:
        tx = c.transaction()
        await tx.start()
        try:
            yield c
        finally:
            await tx.rollback()
    await pool.close()


async def _seed_user(conn) -> int:
    return await conn.fetchval(
        "INSERT INTO users (email, username, keycloak_id) "
        "VALUES ($1, $2, $3) RETURNING id",
        f"user_{uuid.uuid4().hex[:8]}@example.com",
        f"user_{uuid.uuid4().hex[:8]}",
        str(uuid.uuid4()),
    )


async def _seed_version(
    conn,
    *,
    status: str = "submitted",
    stale_hours: float = 2.0,
    job_id: uuid.UUID | None = None,
    last_error: str | None = None,
) -> tuple[int, uuid.UUID | None]:
    u_id = await _seed_user(conn)
    v_id = await conn.fetchval(
        "INSERT INTO research.alpha (user_id, name, expression, compiled_artifact, settings) "
        "VALUES ($1, $2, 'close', '{}'::jsonb, '{}'::jsonb) RETURNING id",
        u_id,
        f"alpha-{uuid.uuid4().hex[:6]}",
    )

    pinned_job_id = None
    if status in ("submitted", "os_testing", "live", "rejected", "decommissioned"):
        pinned_job_id = job_id or uuid.uuid4()
        is_run_id = await conn.fetchval(
            "INSERT INTO alpha_runs (alpha_id, trigger_type, status, job_id) "
            "VALUES ($1, 'manual', 'success', $2) RETURNING id",
            v_id,
            str(uuid.uuid4()),
        )
        stage = "os" if status == "os_testing" else ("pool" if status in ("live", "decommissioned") else "is")
        verdict = "rejected" if status == "rejected" else ("admitted" if status in ("live", "decommissioned") else None)
        await conn.execute(
            """
            INSERT INTO research.alpha_submission (
                alpha_id, submitted_at, job_id, is_run_id, stage, verdict, last_error, updated_at
            )
            VALUES ($1, now() - interval '3 hours', $2, $3, $4, $5, $6, now() - ($7 * interval '1 hour'))
            """,
            v_id,
            pinned_job_id,
            is_run_id,
            stage,
            verdict,
            last_error,
            stale_hours,
        )
        if status == "live":
            await conn.execute(
                "INSERT INTO pool.member (alpha_id, admitted_on) VALUES ($1, CURRENT_DATE) ON CONFLICT DO NOTHING",
                v_id,
            )
        elif status == "decommissioned":
            await conn.execute(
                "INSERT INTO pool.member (alpha_id, admitted_on, left_on, left_reason) VALUES ($1, CURRENT_DATE, CURRENT_DATE, '{\"stage\":\"pool\",\"rule\":\"test\"}'::jsonb) ON CONFLICT DO NOTHING",
                v_id,
            )

    return v_id, pinned_job_id


@pytest.mark.asyncio
async def test_finds_only_stale_submitted_or_os_testing(conn):
    v1, j1 = await _seed_version(conn, status="submitted", stale_hours=2.0)
    v2, j2 = await _seed_version(conn, status="os_testing", stale_hours=1.5)
    v3, j3 = await _seed_version(conn, status="submitted", stale_hours=0.1)
    v4, j4 = await _seed_version(conn, status="os_testing", stale_hours=0.5)

    stuck = await find_stuck_versions(conn)
    stuck_vids = {s["alpha_id"] for s in stuck}

    assert v1 in stuck_vids
    assert v2 in stuck_vids
    assert v3 not in stuck_vids
    assert v4 not in stuck_vids


@pytest.mark.asyncio
async def test_uses_pinned_submission_job_id(conn):
    pinned_uuid = uuid.uuid4()
    v_id, _ = await _seed_version(conn, status="submitted", stale_hours=2.0, job_id=pinned_uuid)

    stuck = await find_stuck_versions(conn)
    matching = [s for s in stuck if s["alpha_id"] == v_id]
    assert len(matching) == 1
    assert matching[0]["job_id"] == str(pinned_uuid)

    producer = AsyncMock()
    redis = AsyncMock()
    redis.is_locked = AsyncMock(return_value=False)

    count = await republish_stuck(conn, producer, redis, topic="submission.jobs")
    assert count >= 1

    calls = [
        c for c in producer.send_and_wait.call_args_list
        if c.kwargs.get("key") == str(pinned_uuid) or (len(c.args) > 1 and c.args[1] == str(pinned_uuid))
    ]
    assert len(calls) == 1
    kwargs = calls[0].kwargs if calls[0].kwargs else {}
    val = kwargs.get("value") or (calls[0].args[2] if len(calls[0].args) > 2 else calls[0].kwargs.get("value"))
    assert val["job_id"] == str(pinned_uuid)
    assert val["data"]["job_id"] == str(pinned_uuid)
    assert val["data"]["alpha_id"] == v_id


@pytest.mark.asyncio
async def test_skips_version_with_held_lock(conn):
    v_locked, j_locked = await _seed_version(conn, status="submitted", stale_hours=2.0)
    v_free, j_free = await _seed_version(conn, status="os_testing", stale_hours=2.0)

    producer = AsyncMock()
    redis = AsyncMock()

    async def mock_is_locked(lock_id: str) -> bool:
        if lock_id == f"submission-{v_locked}":
            return True
        return False

    redis.is_locked = AsyncMock(side_effect=mock_is_locked)

    count = await republish_stuck(conn, producer, redis, topic="submission.jobs")

    published_keys = [
        c.kwargs.get("key") or (c.args[1] if len(c.args) > 1 else None)
        for c in producer.send_and_wait.call_args_list
    ]
    assert str(j_locked) not in published_keys
    assert str(j_free) in published_keys


@pytest.mark.asyncio
async def test_terminal_statuses_never_republished(conn):
    v_live, _ = await _seed_version(conn, status="live", stale_hours=3.0)
    v_rej, _ = await _seed_version(conn, status="rejected", stale_hours=3.0)
    v_decom, _ = await _seed_version(conn, status="decommissioned", stale_hours=3.0)
    v_draft, _ = await _seed_version(conn, status="draft", stale_hours=3.0)
    v_sim, _ = await _seed_version(conn, status="simulated", stale_hours=3.0)

    stuck = await find_stuck_versions(conn)
    stuck_vids = {s["alpha_id"] for s in stuck}

    assert v_live not in stuck_vids
    assert v_rej not in stuck_vids
    assert v_decom not in stuck_vids
    assert v_draft not in stuck_vids
    assert v_sim not in stuck_vids


@pytest.mark.asyncio
async def test_build_missing_never_republished(conn):
    v_bm1, _ = await _seed_version(
        conn,
        status="submitted",
        stale_hours=2.0,
        last_error="build_missing: 2026-01-01T00-00-00Z: Snapshot not found in build",
    )
    v_bm2, _ = await _seed_version(
        conn,
        status="os_testing",
        stale_hours=2.0,
        last_error="build_missing: b123: not found in curated_build_log",
    )
    v_other_err, _ = await _seed_version(
        conn,
        status="os_testing",
        stale_hours=2.0,
        last_error="InsufficientHistoryError: insufficient history",
    )

    stuck = await find_stuck_versions(conn)
    stuck_vids = {s["alpha_id"] for s in stuck}

    assert v_bm1 not in stuck_vids
    assert v_bm2 not in stuck_vids
    assert v_other_err in stuck_vids


@pytest.mark.asyncio
async def test_envelope_matches_publish_submission_job(conn):
    job_uuid = uuid.uuid4()
    v_id, _ = await _seed_version(conn, status="submitted", stale_hours=2.0, job_id=job_uuid)

    published = []

    async def mock_send(topic, key=None, value=None):
        published.append({"topic": topic, "key": key, "value": value})

    producer = AsyncMock()
    producer.send_and_wait = AsyncMock(side_effect=mock_send)
    redis = AsyncMock()
    redis.is_locked = AsyncMock(return_value=False)

    await republish_stuck(conn, producer, redis, topic="submission.jobs")

    matched = [p for p in published if p["value"].get("job_id") == str(job_uuid)]
    assert len(matched) == 1
    entry = matched[0]
    assert entry["topic"] == "submission.jobs"
    assert entry["key"] == str(job_uuid)

    event = entry["value"]
    assert event["event_type"] == "submission.created"
    assert event["job_id"] == str(job_uuid)
    assert "timestamp" in event
    dt.datetime.fromisoformat(event["timestamp"])

    assert event["data"] == {
        "alpha_id": v_id,
        "job_id": str(job_uuid),
    }

    from app.consumer import SimulationConsumer
    consumer = SimulationConsumer()
    consumer._redis = AsyncMock()
    consumer._redis.acquire_lock = AsyncMock(return_value=False)
    await consumer._handle_submission(event)
    consumer._redis.acquire_lock.assert_awaited_once_with(f"submission-{v_id}")


@pytest.mark.asyncio
async def test_redis_state_is_locked():
    redis_state = RedisState()
    assert await redis_state.is_locked("test-1") is False

    mock_client = AsyncMock()
    mock_client.exists = AsyncMock(return_value=1)
    redis_state._client = mock_client

    assert await redis_state.is_locked("submission-42") is True
    mock_client.exists.assert_awaited_once_with("lock:simulation:submission-42")

    mock_client.exists = AsyncMock(return_value=0)
    assert await redis_state.is_locked("submission-99") is False


@pytest.mark.asyncio
async def test_consumer_startup_reconcile_and_loop():
    from app.consumer import SimulationConsumer
    consumer = SimulationConsumer()

    mock_consumer = AsyncMock()
    mock_producer = AsyncMock()
    mock_redis = AsyncMock()

    with (
        patch("app.consumer.AIOKafkaConsumer", return_value=mock_consumer),
        patch("app.consumer.AIOKafkaProducer", return_value=mock_producer),
        patch("app.consumer.RedisState", return_value=mock_redis),
        patch("app.consumer.BacktestService"),
        patch("app.consumer.republish_stuck", new_callable=AsyncMock) as mock_repub,
        patch("app.consumer.get_conn") as mock_gc,
    ):
        mock_consumer.start = AsyncMock()
        mock_consumer.stop = AsyncMock()
        mock_producer.start = AsyncMock()
        mock_producer.stop = AsyncMock()
        mock_redis.connect = AsyncMock()
        mock_redis.disconnect = AsyncMock()
        mock_gc.return_value.__aenter__ = AsyncMock()
        mock_gc.return_value.__aexit__ = AsyncMock()
        mock_repub.return_value = 2

        await consumer.start()

        mock_repub.assert_awaited_once()
        assert consumer._reconcile_task is not None
        assert not consumer._reconcile_task.done()

        await consumer.stop()
        assert consumer._reconcile_task is None
        assert consumer._running is False


@pytest.mark.asyncio
async def test_consumer_startup_reconcile_error_does_not_crash():
    from app.consumer import SimulationConsumer
    consumer = SimulationConsumer()

    mock_consumer = AsyncMock()
    mock_producer = AsyncMock()
    mock_redis = AsyncMock()

    with (
        patch("app.consumer.AIOKafkaConsumer", return_value=mock_consumer),
        patch("app.consumer.AIOKafkaProducer", return_value=mock_producer),
        patch("app.consumer.RedisState", return_value=mock_redis),
        patch("app.consumer.BacktestService"),
        patch("app.consumer.republish_stuck", side_effect=RuntimeError("DB down")),
        patch("app.consumer.get_conn") as mock_gc,
    ):
        mock_consumer.start = AsyncMock()
        mock_consumer.stop = AsyncMock()
        mock_producer.start = AsyncMock()
        mock_producer.stop = AsyncMock()
        mock_redis.connect = AsyncMock()
        mock_redis.disconnect = AsyncMock()
        mock_gc.return_value.__aenter__ = AsyncMock()
        mock_gc.return_value.__aexit__ = AsyncMock()

        await consumer.start()
        assert consumer._running is True

        await consumer.stop()


@pytest.mark.asyncio
async def test_consumer_k8s_startup_reconcile_and_loop():
    from app.consumer_k8s import SimulationConsumer
    consumer = SimulationConsumer()

    mock_consumer = AsyncMock()
    mock_producer = AsyncMock()
    mock_redis = AsyncMock()

    with (
        patch("app.consumer_k8s._kafka_sasl_kwargs", return_value={}),
        patch("app.consumer_k8s.AIOKafkaConsumer", return_value=mock_consumer),
        patch("app.consumer_k8s.AIOKafkaProducer", return_value=mock_producer),
        patch("app.consumer_k8s.RedisState", return_value=mock_redis),
        patch("app.consumer_k8s.BacktestService"),
        patch("app.consumer_k8s.republish_stuck", new_callable=AsyncMock) as mock_repub,
        patch("app.consumer_k8s.get_conn") as mock_gc,
    ):
        mock_consumer.start = AsyncMock()
        mock_consumer.stop = AsyncMock()
        mock_producer.start = AsyncMock()
        mock_producer.stop = AsyncMock()
        mock_redis.connect = AsyncMock()
        mock_redis.disconnect = AsyncMock()
        mock_gc.return_value.__aenter__ = AsyncMock()
        mock_gc.return_value.__aexit__ = AsyncMock()
        mock_repub.return_value = 1

        await consumer.start()

        mock_repub.assert_awaited_once()
        assert consumer._reconcile_task is not None
        assert not consumer._reconcile_task.done()

        await consumer.stop()
        assert consumer._reconcile_task is None
        assert consumer._running is False


async def _seed_test_run(
    conn,
    alpha_id: int,
    *,
    status: str = "running",
    trigger_type: str = "manual",
    stale_hours: float = 2.0,
) -> int:
    return await conn.fetchval(
        """
        INSERT INTO alpha_runs (
            alpha_id, trigger_type, status, job_id, started_at
        )
        VALUES ($1, $2, $3, $4, now() - ($5 * interval '1 hour'))
        RETURNING id
        """,
        alpha_id,
        trigger_type,
        status,
        str(uuid.uuid4()),
        stale_hours,
    )


@pytest.mark.asyncio
async def test_fails_only_stale_manual_running(conn):
    v_id, _ = await _seed_version(conn)
    r_stale = await _seed_test_run(conn, v_id, status="running", trigger_type="manual", stale_hours=2.0)
    r_fresh = await _seed_test_run(conn, v_id, status="running", trigger_type="manual", stale_hours=0.01)
    r_success = await _seed_test_run(conn, v_id, status="success", trigger_type="manual", stale_hours=2.0)

    failed = await fail_stale_runs(conn, None, older_than=dt.timedelta(hours=1))
    assert failed == [r_stale]

    row_stale = await conn.fetchrow("SELECT status, ended_at, error_msg FROM alpha_runs WHERE id = $1", r_stale)
    assert row_stale["status"] == "failed"
    assert row_stale["ended_at"] is not None
    assert row_stale["error_msg"] == STALE_RUN_ERROR_MESSAGE

    row_fresh = await conn.fetchrow("SELECT status, ended_at FROM alpha_runs WHERE id = $1", r_fresh)
    assert row_fresh["status"] == "running"
    assert row_fresh["ended_at"] is None

    row_success = await conn.fetchrow("SELECT status FROM alpha_runs WHERE id = $1", r_success)
    assert row_success["status"] == "success"


@pytest.mark.asyncio
async def test_skips_os_validation_and_schedule(conn):
    v_id, _ = await _seed_version(conn)
    r_os = await _seed_test_run(conn, v_id, status="running", trigger_type="os_validation", stale_hours=2.0)
    r_sched = await _seed_test_run(conn, v_id, status="running", trigger_type="schedule", stale_hours=2.0)

    failed = await fail_stale_runs(conn, None, older_than=dt.timedelta(hours=1))
    assert failed == []

    assert await conn.fetchval("SELECT status FROM alpha_runs WHERE id = $1", r_os) == "running"
    assert await conn.fetchval("SELECT status FROM alpha_runs WHERE id = $1", r_sched) == "running"


@pytest.mark.asyncio
async def test_second_call_returns_empty(conn):
    v_id, _ = await _seed_version(conn)
    r_stale = await _seed_test_run(conn, v_id, status="running", trigger_type="manual", stale_hours=2.0)

    res1 = await fail_stale_runs(conn, None, older_than=dt.timedelta(hours=1))
    assert res1 == [r_stale]

    res2 = await fail_stale_runs(conn, None, older_than=dt.timedelta(hours=1))
    assert res2 == []


@pytest.mark.asyncio
async def test_redis_failure_does_not_block_db_update(conn):
    v_id, _ = await _seed_version(conn)
    r_stale = await _seed_test_run(conn, v_id, status="running", trigger_type="manual", stale_hours=2.0)

    mock_redis = AsyncMock()
    mock_redis.set_job_status.side_effect = RuntimeError("Redis unavailable")

    failed = await fail_stale_runs(conn, mock_redis, older_than=dt.timedelta(hours=1))
    assert failed == [r_stale]

    status = await conn.fetchval("SELECT status FROM alpha_runs WHERE id = $1", r_stale)
    assert status == "failed"


