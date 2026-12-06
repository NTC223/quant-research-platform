from __future__ import annotations

import datetime as dt
import json
import os
import uuid
from unittest.mock import AsyncMock, patch
import pytest
import pytest_asyncio

from app.db.pool import SEARCH_PATH, create_pool
from app.services.reconcile import publish_submission_event
from app.services.requeue_os import find_old_rule_decommissions, requeue_versions

TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test_osgate")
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


async def _create_test_version(
    conn,
    *,
    status: str = "decommissioned",
    retire_reason: dict | None = None,
    submission_job_id: uuid.UUID | None = None,
    retired_at: dt.datetime | None = None,
    last_error: str | None = None,
) -> int:
    u_id = await conn.fetchval(
        "INSERT INTO users (email, username, keycloak_id) "
        "VALUES ($1, $2, $3) RETURNING id",
        f"user_{uuid.uuid4().hex[:8]}@example.com",
        f"user_{uuid.uuid4().hex[:8]}",
        str(uuid.uuid4()),
    )
    v_id = await conn.fetchval(
        "INSERT INTO research.alpha (user_id, name, expression, compiled_artifact, settings) "
        "VALUES ($1, 'alpha-requeue-test', 'close', '{}'::jsonb, '{}'::jsonb) RETURNING id",
        u_id,
    )
    if submission_job_id is not None:
        run_id = await conn.fetchval(
            """
            INSERT INTO alpha_runs (
                alpha_id, trigger_type, status, job_id
            )
            VALUES ($1, 'manual', 'success', $2)
            RETURNING id
            """,
            v_id,
            str(uuid.uuid4()),
        )
        stage = "is" if status == "rejected" else "os"
        verdict = None if status == "os_testing" else "rejected"
        reason = {"retire_reason": retire_reason} if retire_reason is not None else None
        await conn.execute(
            """
            INSERT INTO research.alpha_submission (
                alpha_id, submitted_at, job_id, is_run_id, stage, verdict, reason, decided_at, last_error, updated_at
            )
            VALUES ($1, now(), $2, $3, $4, $5, $6, $7, $8, now())
            """,
            v_id,
            submission_job_id,
            run_id,
            stage,
            verdict,
            reason,
            retired_at if verdict is not None else None,
            last_error,
        )
    return v_id


class RecordingProducer:
    def __init__(self, method: str = "send_and_wait"):
        self.calls: list[dict] = []
        self.method = method

    async def send_and_wait(self, topic: str, key: str, value: dict):
        if self.method == "send_and_wait":
            self.calls.append({"topic": topic, "key": key, "value": value})

    async def publish(self, topic: str, key: str, value: dict):
        if self.method == "publish":
            self.calls.append({"topic": topic, "key": key, "value": value})

    async def send(self, topic: str, key: str, value: dict):
        if self.method == "send":
            self.calls.append({"topic": topic, "key": key, "value": value})


@pytest.mark.asyncio
async def test_find_old_rule_decommissions(conn):
    sub_job_1 = uuid.uuid4()
    sub_job_2 = uuid.uuid4()
    sub_job_3 = uuid.uuid4()
    sub_job_5 = uuid.uuid4()

    v1 = await _create_test_version(
        conn,
        status="decommissioned",
        retire_reason={"stage": "os_testing", "trigger": 3, "thresholds": {"degrade_ratio": 0.4}},
        submission_job_id=sub_job_1,
    )

    v2 = await _create_test_version(
        conn,
        status="decommissioned",
        retire_reason={"stage": "os_testing", "check": "DSR", "value": 0.4, "threshold": 0.95},
        submission_job_id=sub_job_2,
    )

    v3 = await _create_test_version(
        conn,
        status="rejected",
        retire_reason={"stage": "os_testing", "trigger": 3},
        submission_job_id=sub_job_3,
    )

    v4 = await _create_test_version(
        conn,
        status="decommissioned",
        retire_reason={"stage": "os_testing", "trigger": 2},
        submission_job_id=None,
    )

    v5 = await _create_test_version(
        conn,
        status="decommissioned",
        retire_reason={"stage": "pool", "rule": "drawdown_stop"},
        submission_job_id=sub_job_5,
    )

    results = await find_old_rule_decommissions(conn)
    result_vids = [r["alpha_id"] for r in results]

    assert v1 in result_vids
    assert v2 not in result_vids
    assert v3 not in result_vids
    assert v4 not in result_vids
    assert v5 not in result_vids

    v1_row = next(r for r in results if r["alpha_id"] == v1)
    assert v1_row["job_id"] == str(sub_job_1)
    assert v1_row["retire_reason"]["trigger"] == 3


@pytest.mark.asyncio
async def test_requeue_resets_and_publishes(conn):
    sub_job_id = uuid.uuid4()
    past_time = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=2)
    vid = await _create_test_version(
        conn,
        status="decommissioned",
        retire_reason={"stage": "os_testing", "trigger": 3},
        submission_job_id=sub_job_id,
        retired_at=past_time,
        last_error="old_pipeline_error",
    )

    producer = RecordingProducer()
    count = await requeue_versions(
        conn,
        producer,
        topic="submission.jobs",
        alpha_ids=[vid],
    )

    assert count == 1

    sub_row = await conn.fetchrow(
        "SELECT verdict, reason, last_error, updated_at FROM research.alpha_submission WHERE alpha_id = $1", vid
    )
    st = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert st == "os_testing"
    assert sub_row["verdict"] is None
    assert sub_row["reason"] is None
    assert sub_row["last_error"] is None
    assert sub_row["updated_at"] is not None
    assert (dt.datetime.now(dt.timezone.utc) - sub_row["updated_at"].replace(tzinfo=dt.timezone.utc)).total_seconds() < 10

    assert len(producer.calls) == 1
    call = producer.calls[0]
    assert call["topic"] == "submission.jobs"
    assert call["key"] == str(sub_job_id)
    assert call["value"]["event_type"] == "submission.created"
    assert call["value"]["job_id"] == str(sub_job_id)
    assert call["value"]["data"]["alpha_id"] == vid
    assert call["value"]["data"]["job_id"] == str(sub_job_id)


@pytest.mark.asyncio
async def test_requeue_skips_version_no_longer_decommissioned(conn):
    sub_job_id = uuid.uuid4()
    vid = await _create_test_version(
        conn,
        status="os_testing",
        submission_job_id=sub_job_id,
    )

    producer = RecordingProducer()
    count = await requeue_versions(
        conn,
        producer,
        topic="submission.jobs",
        alpha_ids=[vid],
    )

    assert count == 0
    assert len(producer.calls) == 0


@pytest.mark.asyncio
async def test_requeue_skips_missing_job_id(conn):
    vid = await _create_test_version(
        conn,
        status="decommissioned",
        retire_reason={"stage": "os_testing", "trigger": 2},
        submission_job_id=None,
    )

    producer = RecordingProducer()
    count = await requeue_versions(
        conn,
        producer,
        topic="submission.jobs",
        alpha_ids=[vid],
    )

    assert count == 0
    assert len(producer.calls) == 0
    sub_cnt = await conn.fetchval("SELECT count(*) FROM research.alpha_submission WHERE alpha_id = $1", vid)
    assert sub_cnt == 0


@pytest.mark.asyncio
async def test_publish_submission_event_three_branches():
    job_id = str(uuid.uuid4())
    vid = 42
    topic = "submission.jobs"

    class P1:
        def __init__(self):
            self.called = False
        async def send_and_wait(self, t, key, value):
            self.called = True
            assert t == topic
            assert key == job_id
            assert value["data"]["alpha_id"] == vid

    p1 = P1()
    await publish_submission_event(p1, topic=topic, alpha_id=vid, job_id=job_id)
    assert p1.called

    class P2:
        def __init__(self):
            self.called = False
        async def publish(self, topic, key, value):
            self.called = True
            assert key == job_id
            assert value["data"]["alpha_id"] == vid

    p2 = P2()
    await publish_submission_event(p2, topic=topic, alpha_id=vid, job_id=job_id)
    assert p2.called

    class P3:
        def __init__(self):
            self.called = False
        async def send(self, t, key, value):
            self.called = True
            assert t == topic
            assert key == job_id
            assert value["data"]["alpha_id"] == vid

    p3 = P3()
    await publish_submission_event(p3, topic=topic, alpha_id=vid, job_id=job_id)
    assert p3.called


@pytest.mark.asyncio
async def test_requeue_cli_dry_run(conn, capsys):
    sub_job = uuid.uuid4()
    vid = await _create_test_version(
        conn,
        status="decommissioned",
        retire_reason={"stage": "os_testing", "trigger": 2},
        submission_job_id=sub_job,
    )
    from app.services.requeue_os import run_cli

    await run_cli(["--alpha-ids", str(vid)], conn=conn)

    captured = capsys.readouterr()
    assert f"Alpha ID: {vid}" in captured.out
    assert "[DRY RUN]" in captured.out

    status = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert status == "rejected"


@pytest.mark.asyncio
async def test_requeue_cli_alpha_ids_empty_raises_system_exit():
    from app.services.requeue_os import run_cli

    with pytest.raises(SystemExit) as exc_info:
        await run_cli(["--alpha-ids"])
    assert exc_info.value.code != 0

    with pytest.raises(SystemExit) as exc_info:
        await run_cli(["--execute", "--alpha-ids"])
    assert exc_info.value.code != 0


test_requeue_cli_version_ids_empty_raises_system_exit = test_requeue_cli_alpha_ids_empty_raises_system_exit


@pytest.mark.asyncio
async def test_requeue_cli_unmatched_id_not_requeued(conn, capsys):
    from app.services.requeue_os import run_cli

    sub_job_new = uuid.uuid4()
    vid_new = await _create_test_version(
        conn,
        status="decommissioned",
        retire_reason={"stage": "os_testing", "check": "DSR", "value": 0.4},
        submission_job_id=sub_job_new,
    )

    sub_job_old = uuid.uuid4()
    vid_old = await _create_test_version(
        conn,
        status="decommissioned",
        retire_reason={"stage": "os_testing", "trigger": 3},
        submission_job_id=sub_job_old,
    )

    await run_cli(["--alpha-ids", str(vid_new)], conn=conn)
    captured = capsys.readouterr()
    assert "Found 0 decommissioned alpha(s) matching old rules:" in captured.out
    assert f"Alpha ID: {vid_new}" not in captured.out

    mock_producer = AsyncMock()
    with patch("app.services.requeue_os.AIOKafkaProducer", return_value=mock_producer):
        await run_cli(["--execute", "--alpha-ids", str(vid_new)], conn=conn)

    captured_exec = capsys.readouterr()
    assert "Successfully requeued 0 alpha(s)." in captured_exec.out

    st_new = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid_new)
    assert st_new == "rejected"
    row_new = await conn.fetchrow(
        "SELECT reason FROM research.alpha_submission WHERE alpha_id = $1",
        vid_new,
    )
    rr_new = row_new["reason"]["retire_reason"] if row_new and row_new["reason"] else None
    if isinstance(rr_new, str):
        rr_new = json.loads(rr_new)
    assert rr_new["check"] == "DSR"

    st_old = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid_old)
    assert st_old == "rejected"

    mock_producer.send_and_wait.assert_not_called()


