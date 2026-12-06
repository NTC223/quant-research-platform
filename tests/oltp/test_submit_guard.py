import asyncio
import os
import uuid
import asyncpg
import pytest

from app.db.pool import SEARCH_PATH, create_pool
from app.db.alpha import SUBMIT_LOCK_NS, submit_guard, submit_rejection_reason


async def _mk(conn, status="simulated", username="g_u", email="g@x.io"):
    uid = await conn.fetchval(
        "insert into users (username, email, keycloak_id) "
        "values ($1, $2, $1) returning id",
        username, email,
    )
    aid = await conn.fetchval(
        "insert into research.alpha (user_id, name, expression, settings) values ($1, 'g_a', 'rank(close)', '{}') returning id",
        uid,
    )
    if status == "live":
        await conn.execute(
            "insert into pool.member (alpha_id, admitted_on) values ($1, current_date) on conflict do nothing",
            aid,
        )
    elif status in ("submitted", "os_testing"):
        dummy_run = await conn.fetchval(
            "insert into alpha_runs (alpha_id, trigger_type, status) values ($1, 'manual', 'success') returning id",
            aid,
        )
        stage = "os" if status == "os_testing" else "is"
        await conn.execute(
            "insert into research.alpha_submission (alpha_id, submitted_at, job_id, is_run_id, stage, updated_at) "
            "values ($1, now(), gen_random_uuid(), $2, $3, now())",
            aid, dummy_run, stage,
        )
    return uid, aid


async def _run(conn, vid, *, trigger="manual", gate=True, status="success",
               sc_passed=True, sc_checked_at="now()"):
    rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) "
        "values ($1, $2, $3) returning id",
        vid, trigger, status,
    )
    is_gate = [{"name": "Sharpe", "status": "PASS" if gate else "FAIL"}]
    await conn.execute(
        "insert into research.run_result (run_id, is_gate) values ($1, $2)",
        rid, is_gate,
    )
    if sc_passed is not None or sc_checked_at is not None:
        if sc_checked_at == "now()":
            checked_expr = "now()"
        elif sc_checked_at is None:
            checked_expr = "null"
        elif isinstance(sc_checked_at, str):
            checked_expr = sc_checked_at
        else:
            checked_expr = "$3"

        if checked_expr == "$3":
            await conn.execute(
                f"insert into research.self_correlation_check (run_id, request_id, checked_at, passed) "
                f"values ($1, gen_random_uuid(), {checked_expr}, $2)",
                rid, sc_passed, sc_checked_at,
            )
        elif checked_expr == "null":
            pass
        else:
            await conn.execute(
                f"insert into research.self_correlation_check (run_id, request_id, checked_at, passed) "
                f"values ($1, gen_random_uuid(), {checked_expr}, $2)",
                rid, sc_passed,
            )
    return rid


@pytest.mark.asyncio
async def test_wins_and_returns_the_pinned_run(conn):
    uid, vid = await _mk(conn)
    rid = await _run(conn, vid, gate=True, sc_passed=True)
    job_id = uuid.uuid4()
    assert await submit_guard(conn, vid, user_id=uid, job_id=job_id) == (vid, rid)
    row = await conn.fetchrow(
        "select stage, submitted_at, is_run_id, job_id "
        "from research.alpha_submission where alpha_id=$1", vid,
    )
    st = await conn.fetchval("select state from research.alpha_state where alpha_id=$1", vid)
    assert st == "submitted"
    assert row["stage"] == "is"
    assert row["submitted_at"] is not None
    assert row["is_run_id"] == rid
    assert row["job_id"] == job_id


@pytest.mark.asyncio
async def test_second_submit_loses(conn):
    uid, vid = await _mk(conn)
    await _run(conn, vid, gate=True, sc_passed=True)
    job_id = uuid.uuid4()
    assert await submit_guard(conn, vid, user_id=uid, job_id=job_id) is not None
    assert await submit_guard(conn, vid, user_id=uid, job_id=uuid.uuid4()) is None


@pytest.mark.asyncio
async def test_an_old_passing_run_does_not_rescue_a_failing_latest_run(conn):
    uid, vid = await _mk(conn)
    await _run(conn, vid, gate=True, sc_passed=True)
    await _run(conn, vid, gate=False, sc_passed=True)
    assert await submit_guard(conn, vid, user_id=uid, job_id=uuid.uuid4()) is None


@pytest.mark.asyncio
async def test_a_newer_passing_run_unblocks_a_previously_failing_version(conn):
    uid, vid = await _mk(conn)
    await _run(conn, vid, gate=False, sc_passed=True)
    rid_new = await _run(conn, vid, gate=True, sc_passed=True)
    job_id = uuid.uuid4()
    assert await submit_guard(conn, vid, user_id=uid, job_id=job_id) == (vid, rid_new)


@pytest.mark.asyncio
async def test_os_validation_row_never_blocks(conn):
    uid, vid = await _mk(conn)
    rid = await _run(conn, vid, gate=True, sc_passed=True)
    await _run(conn, vid, trigger="os_validation", gate=False)
    job_id = uuid.uuid4()
    assert await submit_guard(conn, vid, user_id=uid, job_id=job_id) == (vid, rid)


@pytest.mark.asyncio
async def test_version_never_simulated_successfully_loses(conn):
    uid, vid = await _mk(conn)
    assert await submit_guard(conn, vid, user_id=uid, job_id=uuid.uuid4()) is None
    assert await submit_rejection_reason(conn, vid, uid) == "not_simulated"


@pytest.mark.asyncio
async def test_wrong_status_loses(conn):
    uid, vid = await _mk(conn, status="submitted")
    await _run(conn, vid, gate=True, sc_passed=True)
    assert await submit_guard(conn, vid, user_id=uid, job_id=uuid.uuid4()) is None
    assert await submit_rejection_reason(conn, vid, uid) == "already_submitted"


@pytest.mark.asyncio
async def test_failed_run_is_not_eligible(conn):
    uid, vid = await _mk(conn)
    await _run(conn, vid, gate=True, sc_passed=True, status="failed")
    assert await submit_guard(conn, vid, user_id=uid, job_id=uuid.uuid4()) is None
    assert await submit_rejection_reason(conn, vid, uid) == "not_simulated"


@pytest.mark.asyncio
async def test_self_corr_null_blocks(conn):
    uid, vid = await _mk(conn)
    await _run(conn, vid, gate=True, sc_passed=None, sc_checked_at=None)
    assert await submit_guard(conn, vid, user_id=uid, job_id=uuid.uuid4()) is None
    assert await submit_rejection_reason(conn, vid, uid) == "self_correlation_missing"


@pytest.mark.asyncio
async def test_self_corr_failed_blocks(conn):
    uid, vid = await _mk(conn)
    await _run(conn, vid, gate=True, sc_passed=False)
    assert await submit_guard(conn, vid, user_id=uid, job_id=uuid.uuid4()) is None
    assert await submit_rejection_reason(conn, vid, uid) == "self_correlation_failed"


@pytest.mark.asyncio
async def test_stale_self_corr_blocks(conn):
    uid, vid_a = await _mk(conn)
    await _run(conn, vid_a, gate=True, sc_passed=True, sc_checked_at="now() - interval '1 minute'")
    aid_b = await conn.fetchval(
        "insert into research.alpha (user_id, name, expression, settings) values ($1, 'g_b', 'rank(volume)', '{}') returning id", uid
    )
    vid_b = aid_b
    rid_b = await _run(conn, vid_b, gate=True, sc_passed=True)
    assert await submit_guard(conn, vid_b, user_id=uid, job_id=uuid.uuid4()) == (vid_b, rid_b)
    assert await submit_guard(conn, vid_a, user_id=uid, job_id=uuid.uuid4()) is None
    assert await submit_rejection_reason(conn, vid_a, uid) == "self_correlation_stale"


@pytest.mark.asyncio
async def test_first_submission_of_user_is_not_stale(conn):
    uid, vid = await _mk(conn)
    rid = await _run(conn, vid, gate=True, sc_passed=True)
    assert await submit_guard(conn, vid, user_id=uid, job_id=uuid.uuid4()) == (vid, rid)


@pytest.mark.asyncio
async def test_other_users_submissions_do_not_make_stale(conn):
    uid1, vid1 = await _mk(conn, username="user1", email="u1@x.io")
    rid1 = await _run(conn, vid1, gate=True, sc_passed=True, sc_checked_at="now() - interval '1 minute'")

    uid2, vid2 = await _mk(conn, username="user2", email="u2@x.io")
    rid2 = await _run(conn, vid2, gate=True, sc_passed=True)
    assert await submit_guard(conn, vid2, user_id=uid2, job_id=uuid.uuid4()) == (vid2, rid2)

    job_id1 = uuid.uuid4()
    assert await submit_guard(conn, vid1, user_id=uid1, job_id=job_id1) == (vid1, rid1)


@pytest.mark.asyncio
async def test_resimulate_after_submit_cannot_resubmit(conn):
    uid, vid = await _mk(conn)
    rid1 = await _run(conn, vid, gate=True, sc_passed=True)
    job1 = uuid.uuid4()
    assert await submit_guard(conn, vid, user_id=uid, job_id=job1) == (vid, rid1)

    rid2 = await _run(conn, vid, gate=True, sc_passed=True)
    assert rid2 > rid1

    assert await submit_guard(conn, vid, user_id=uid, job_id=uuid.uuid4()) is None
    assert await submit_rejection_reason(conn, vid, uid) == "already_submitted"

    saved_run_id = await conn.fetchval(
        "select is_run_id from research.alpha_submission where alpha_id=$1", vid
    )
    assert saved_run_id == rid1


@pytest.mark.asyncio
async def test_reason_order_gate_before_self_corr(conn):
    uid, vid = await _mk(conn)
    await _run(conn, vid, gate=False, sc_passed=None, sc_checked_at=None)
    assert await submit_rejection_reason(conn, vid, uid) == "is_gate_failed"


@pytest.mark.asyncio
async def test_triplet_rejects_partial_row(conn):
    uid, vid = await _mk(conn)
    with pytest.raises(asyncpg.NotNullViolationError):
        await conn.execute("insert into research.alpha_submission (alpha_id, submitted_at, stage, updated_at) values ($1, now(), 'is', now())", vid)


@pytest.mark.asyncio
async def test_concurrent_submits_same_user_one_goes_stale():
    dsn = f"postgresql://alpha:alpha_password@localhost:5432/{os.environ.get('OLTP_TEST_DB', 'research_test')}"
    pool = await create_pool(dsn, SEARCH_PATH)

    uid = None
    aid1 = None
    aid2 = None
    vid_a = None
    vid_b = None
    try:
        async with pool.acquire() as c:
            uid = await c.fetchval(
                "insert into users (username, email, keycloak_id) "
                "values ('concurrent_u', 'conc@x.io', 'conc_k') returning id"
            )
            aid1 = await c.fetchval(
                "insert into research.alpha (user_id, name, expression, settings) values ($1, 'conc_a1', 'rank(close)', '{}') returning id", uid
            )
            aid2 = await c.fetchval(
                "insert into research.alpha (user_id, name, expression, settings) values ($1, 'conc_a2', 'rank(volume)', '{}') returning id", uid
            )
            vid_a = aid1
            vid_b = aid2
            await _run(c, vid_a, gate=True, sc_passed=True, sc_checked_at="now() - interval '10 seconds'")
            await _run(c, vid_b, gate=True, sc_passed=True, sc_checked_at="now() - interval '10 seconds'")

        async def _submit_with_delay(c, vid):
            async with c.transaction():
                res = await submit_guard(c, vid, user_id=uid, job_id=uuid.uuid4())
                if res is not None:
                    await asyncio.sleep(0.2)
                return res

        async with pool.acquire() as c1, pool.acquire() as c2:
            res1, res2 = await asyncio.gather(
                _submit_with_delay(c1, vid_a),
                _submit_with_delay(c2, vid_b),
            )

        results = [res1, res2]
        won = [r for r in results if r is not None]
        lost = [r for r in results if r is None]
        assert len(won) == 1, f"Expected exactly 1 winner, got {len(won)}"
        assert len(lost) == 1, f"Expected exactly 1 loser, got {len(lost)}"

        loser_vid = vid_a if res1 is None else vid_b
        async with pool.acquire() as c_check:
            reason = await submit_rejection_reason(c_check, loser_vid, uid)
            assert reason == "self_correlation_stale"
    finally:
        if uid is not None:
            async with pool.acquire() as c_clean:
                vids = [v for v in (vid_a, vid_b) if v is not None]
                if vids:
                    await c_clean.execute("delete from research.run_result where run_id in (select id from alpha_runs where alpha_id = any($1))", vids)
                    await c_clean.execute("delete from research.alpha_submission where alpha_id = any($1)", vids)
                    await c_clean.execute("delete from alpha_runs where alpha_id = any($1)", vids)
                    await c_clean.execute("delete from research.alpha where id = any($1)", vids)
                await c_clean.execute("delete from users where id = $1", uid)
        await pool.close()


@pytest.mark.asyncio
async def test_resubmit_after_rejection(conn):
    from app.db.submission import decide, submit_guard
    uid, vid = await _mk(conn)
    rid1 = await _run(conn, vid, gate=True, sc_passed=True)
    job1 = uuid.uuid4()
    won1 = await submit_guard(conn, vid, user_id=uid, job_id=job1)
    assert won1 is not None

    sub1_id = await conn.fetchval(
        "SELECT id FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1",
        vid,
    )
    assert sub1_id is not None
    await decide(conn, sub1_id, verdict="rejected", reason={"check": "OS_FAIL"})

    st_rej = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert st_rej == "rejected"

    rid2 = await _run(conn, vid, gate=True, sc_passed=True)
    job2 = uuid.uuid4()
    won2 = await submit_guard(conn, vid, user_id=uid, job_id=job2)
    assert won2 is not None

    subs = await conn.fetch(
        "SELECT id, stage, verdict, is_run_id FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id ASC",
        vid,
    )
    assert len(subs) == 2
    assert subs[0]["verdict"] == "rejected"
    assert subs[1]["verdict"] is None
    assert subs[1]["stage"] == "is"

    st_sub = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert st_sub == "submitted"

