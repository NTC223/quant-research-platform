import datetime as dt
import uuid
import pytest

from app.db import profile as profile_repo
from app.db.alpha import submit_guard


async def _create_user(conn, username="test_u"):
    return await conn.fetchval(
        "INSERT INTO users (username, email, keycloak_id) "
        "VALUES ($1, $2, $1) RETURNING id",
        username, f"{username}@example.com",
    )


async def _create_alpha_and_version(conn, user_id, status="simulated"):
    aid = await conn.fetchval(
        "INSERT INTO research.alpha (user_id, name, expression, settings) VALUES ($1, 'test_alpha', 'rank(close)', '{}') RETURNING id",
        user_id,
    )
    return aid, aid


async def _create_run(conn, vid, *, trigger="manual", status="success", created_at=None, rule_resim=False):
    trigger_type = "rule_resim" if rule_resim else trigger
    created_at_clause = "$4" if created_at else "NOW()"
    params = [vid, trigger_type, status]
    if created_at:
        params.append(created_at)
    return await conn.fetchval(
        f"""
        INSERT INTO alpha_runs (
            alpha_id, trigger_type, status, created_at
        )
        VALUES ($1, $2, $3, {created_at_clause})
        RETURNING id
        """,
        *params,
    )


async def _create_backtest_info(conn, rid, vid, *, is_gate_pass=True, sc_passed=True):
    import json
    gate = [{"name": "Sharpe", "status": "PASS" if is_gate_pass else "FAIL"}]
    await conn.execute(
        "INSERT INTO research.run_result (run_id, is_gate) VALUES ($1, $2::jsonb)",
        rid, json.dumps(gate),
    )
    if sc_passed is not None:
        await conn.execute(
            "INSERT INTO research.self_correlation_check (run_id, request_id, checked_at, passed) "
            "VALUES ($1, gen_random_uuid(), NOW(), $2)",
            rid, sc_passed,
        )


@pytest.mark.asyncio
async def test_profile_simulated_count_ignores_rule_resim(conn):
    uid = await _create_user(conn, "u_prof_resim")
    _, vid = await _create_alpha_and_version(conn, uid)
    day = dt.datetime(2026, 10, 1, 10, 0, tzinfo=dt.timezone.utc)

    await _create_run(conn, vid, trigger="manual", created_at=day, rule_resim=False)
    await _create_run(conn, vid, trigger="manual", created_at=day + dt.timedelta(hours=2), rule_resim=True)

    counts = await profile_repo.simulated_by_day(conn, uid, "UTC")
    assert counts == {dt.date(2026, 10, 1): 1}


@pytest.mark.asyncio
async def test_submit_guard_reads_rule_resim_run_as_latest(conn):
    uid = await _create_user(conn, "u_sg_resim")
    _, vid = await _create_alpha_and_version(conn, uid, status="simulated")

    r_old = await _create_run(
        conn, vid, trigger="manual", status="success",
        created_at=dt.datetime(2026, 10, 1, 10, 0, tzinfo=dt.timezone.utc),
        rule_resim=False,
    )
    await _create_backtest_info(conn, r_old, vid, is_gate_pass=True, sc_passed=True)

    r_new = await _create_run(
        conn, vid, trigger="manual", status="success",
        created_at=dt.datetime(2026, 10, 1, 12, 0, tzinfo=dt.timezone.utc),
        rule_resim=True,
    )
    await _create_backtest_info(conn, r_new, vid, is_gate_pass=True, sc_passed=True)

    job_id = uuid.uuid4()
    res = await submit_guard(conn, vid, user_id=uid, job_id=job_id)

    assert res == (vid, r_new)

    sub_row = await conn.fetchrow(
        "SELECT stage, is_run_id AS submitted_run_id, job_id FROM research.alpha_submission WHERE alpha_id = $1",
        vid,
    )
    st = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert st == "submitted"
    assert sub_row["submitted_run_id"] == r_new
    assert sub_row["job_id"] == job_id


@pytest.mark.asyncio
async def test_rule_resim_is_trigger_type(conn):
    import importlib.util
    from pathlib import Path
    _pnl_path = Path(__file__).resolve().parents[2] / "apps" / "worker" / "app" / "db" / "pnl.py"
    _spec = importlib.util.spec_from_file_location("_worker_db_pnl", _pnl_path)
    _pnl = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_pnl)
    load_trial_family = _pnl.load_trial_family

    uid = await _create_user(conn, "u_resim_trig")
    aid, vid = await _create_alpha_and_version(conn, uid, status="simulated")

    r_manual = await conn.fetchval(
        """
        INSERT INTO alpha_runs (alpha_id, trigger_type, status, anchor_date, created_at)
        VALUES ($1, 'manual', 'success', '2026-10-29', NOW() - interval '2 hours')
        RETURNING id
        """,
        vid,
    )
    await conn.execute(
        "INSERT INTO research.run_result (run_id, sharpe, daily_returns) "
        "VALUES ($1, 1.5, '{\"dates\": [\"2019-01-02\"], \"values\": [0.01]}'::jsonb)",
        r_manual,
    )

    r_resim = await conn.fetchval(
        """
        INSERT INTO alpha_runs (alpha_id, trigger_type, status, anchor_date, created_at)
        VALUES ($1, 'rule_resim', 'success', '2026-10-29', NOW() - interval '1 hour')
        RETURNING id
        """,
        vid,
    )
    await conn.execute(
        "INSERT INTO research.run_result (run_id, sharpe, daily_returns) "
        "VALUES ($1, 2.0, '{\"dates\": [\"2019-01-02\"], \"values\": [0.02]}'::jsonb)",
        r_resim,
    )

    trig = await conn.fetchval("SELECT trigger_type FROM alpha_runs WHERE id = $1", r_resim)
    assert trig == "rule_resim"

    now = dt.datetime.now(dt.timezone.utc)
    trials = await load_trial_family(
        conn, uid, now, is_start_date=dt.date(2019, 1, 2), is_end_date=dt.date(2023, 12, 29)
    )
    run_ids = [t[0] for t in trials]
    assert r_manual in run_ids
    assert r_resim not in run_ids

