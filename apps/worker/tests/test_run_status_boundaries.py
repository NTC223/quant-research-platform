import datetime as dt
import os
import uuid

import pytest
import pytest_asyncio

from app.db.pool import SEARCH_PATH, create_pool
from app.db.writer import claim_run, fail_active_run, set_run_status, upsert_os_run, write_result


class RecordingConn:
    def __init__(self):
        self.calls = []

    async def execute(self, sql, *args):
        self.calls.append(("execute", sql.strip().split()[0].lower(), args))

    async def fetchrow(self, sql, *args):
        self.calls.append(("fetchrow", sql.strip().split()[0].lower(), args))
        return {"id": 1, "run_id": 1, "alpha_id": 1, "created_at": None}

    async def fetchval(self, sql, *args):
        self.calls.append(("fetchval", sql.strip().split()[0].lower(), args))
        return 1

    def transaction(self):
        conn = self

        class _Tx:
            async def __aenter__(self):
                conn.calls.append(("tx", "begin", ()))

            async def __aexit__(self, *_a):
                conn.calls.append(("tx", "end", ()))

        return _Tx()


@pytest.mark.asyncio
async def test_status_update_commits_on_its_own():
    conn = RecordingConn()
    await set_run_status(conn, 1, "running")
    assert ("tx", "begin", ()) not in conn.calls


@pytest.mark.asyncio
async def test_result_write_is_wrapped_in_one_transaction():
    conn = RecordingConn()
    await write_result(conn, run_id=1, row={"sharpe": 1.0, "is_gate_pass": True})
    assert conn.calls[0] == ("tx", "begin", ())
    assert conn.calls[-1] == ("tx", "end", ())


@pytest.mark.asyncio
async def test_upsert_os_run_does_not_double_encode_settings():
    conn = RecordingConn()
    settings = {"book_size": 20_000_000.0, "universe": "TOP3000"}
    jid = uuid.uuid4()
    await upsert_os_run(
        conn,
        alpha_id=1,
        job_id=jid,
        universe="TOP3000",
        settings=settings,
        start=dt.date(2020, 1, 1),
        end=dt.date(2020, 12, 31),
    )
    sql, args = conn.calls[-1][1], conn.calls[-1][2]
    assert "settings" not in sql
    assert args == (1, jid)


TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test")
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


async def _seed_run(conn, status: str) -> int:
    u_id = await conn.fetchval(
        "INSERT INTO users (email, username, keycloak_id) "
        "VALUES ($1, $2, $3) RETURNING id",
        f"user_{uuid.uuid4().hex[:8]}@example.com",
        f"user_{uuid.uuid4().hex[:8]}",
        str(uuid.uuid4()),
    )
    alpha_id = await conn.fetchval(
        "INSERT INTO research.alpha (user_id, name, expression, settings) "
        "VALUES ($1, $2, 'rank(close)', '{}') RETURNING id",
        u_id,
        f"alpha-{uuid.uuid4().hex[:6]}",
    )
    return await conn.fetchval(
        "INSERT INTO alpha_runs (alpha_id, trigger_type, status, job_id) "
        "VALUES ($1, 'manual', $2, $3) RETURNING id",
        alpha_id,
        status,
        str(uuid.uuid4()),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["running", "queued"])
async def test_fail_active_run_modifies_active_runs(conn, status):
    run_id = await _seed_run(conn, status)
    err = "Execution error"
    changed = await fail_active_run(conn, run_id, err)
    assert changed is True

    row = await conn.fetchrow(
        "SELECT status, error_msg, ended_at FROM alpha_runs WHERE id = $1", run_id
    )
    assert row["status"] == "failed"
    assert row["error_msg"] == err
    assert row["ended_at"] is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["success", "failed", "cancelled"])
async def test_fail_active_run_does_not_modify_terminal_runs(conn, status):
    run_id = await _seed_run(conn, status)
    err = "Late error"
    changed = await fail_active_run(conn, run_id, err)
    assert changed is False

    row = await conn.fetchrow(
        "SELECT status, error_msg FROM alpha_runs WHERE id = $1", run_id
    )
    assert row["status"] == status
    if status != "failed":
        assert row["error_msg"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["queued", "running"])
async def test_claim_run_takes_unfinished_runs(conn, status):
    run_id = await _seed_run(conn, status)
    assert await claim_run(conn, run_id) is True
    row = await conn.fetchrow("SELECT status, started_at, ended_at FROM alpha_runs WHERE id = $1", run_id)
    assert row["status"] == "running"
    assert row["started_at"] is not None
    assert row["ended_at"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["success", "failed", "cancelled"])
async def test_claim_run_leaves_finished_runs(conn, status):
    run_id = await _seed_run(conn, status)
    await conn.execute(
        "UPDATE alpha_runs SET started_at = now() - interval '5 minutes', "
        "ended_at = now() - interval '1 minute' WHERE id = $1",
        run_id,
    )
    before = await conn.fetchrow("SELECT status, started_at, ended_at FROM alpha_runs WHERE id = $1", run_id)
    assert await claim_run(conn, run_id) is False
    after = await conn.fetchrow("SELECT status, started_at, ended_at FROM alpha_runs WHERE id = $1", run_id)
    assert dict(after) == dict(before)
