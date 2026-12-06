from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
from pathlib import Path
import uuid
import pytest

import app
import app.db
import app.services

_worker_app = Path(__file__).resolve().parents[2] / "apps" / "worker" / "app"
if str(_worker_app) not in app.__path__:
    app.__path__.append(str(_worker_app))
for _pkg, _sub in ((app.db, "db"), (app.services, "services")):
    _p = str(_worker_app / _sub)
    if _p not in _pkg.__path__:
        _pkg.__path__.append(_p)

from app.db.pool import SEARCH_PATH, create_pool
from app.services.stage1 import STAGE1_LOCK_KEY, Stage1Result, run_stage1
from app.services.universe_registry import load_registry

pytestmark = pytest.mark.asyncio


def _make_daily_returns(start: dt.date, days: int = 100, step: float = 0.001) -> dict:
    dates = []
    values = []
    cur = start
    while len(dates) < days:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
            values.append(step * (len(dates) % 5 + 1))
        cur += dt.timedelta(days=1)
    return {"dates": dates, "values": values}


async def _create_user(conn, prefix: str = "u") -> int:
    tag = uuid.uuid4().hex[:8]
    return await conn.fetchval(
        "insert into users (username, email, keycloak_id) "
        "values ($1, $2, $3) returning id",
        f"{prefix}_{tag}", f"{prefix}_{tag}@test.io", f"k_{tag}",
    )


async def _seed_version(
    conn,
    *,
    user_id: int,
    alpha_name: str,
    status: str,
    sharpe: float,
    daily_returns: dict,
    anchor_date: dt.date = dt.date(2025, 1, 1),
    is_start_date: dt.date = dt.date(2020, 1, 1),
    is_end_date: dt.date = dt.date(2020, 12, 31),
    last_error: str | None = None,
) -> tuple[int, int]:
    aid = await conn.fetchval(
        "insert into research.alpha (user_id, name, expression, settings) values ($1, $2, $3, '{\"universe\": \"TOP3000\"}'::jsonb) returning id",
        user_id, alpha_name, f"expr_{alpha_name}",
    )
    if status == "live":
        await conn.execute(
            "insert into pool.member (alpha_id, admitted_on) values ($1, current_date) on conflict do nothing",
            aid,
        )
    elif status == "decommissioned":
        await conn.execute(
            "insert into pool.member (alpha_id, admitted_on, left_on, left_reason) values ($1, current_date, current_date, '{\"stage\":\"pool\",\"rule\":\"test\"}'::jsonb) on conflict do nothing",
            aid,
        )
    rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, anchor_date, trigger_type, status) "
        "values ($1, $2, 'manual', 'success') returning id",
        aid, anchor_date,
    )
    await conn.execute(
        "insert into research.run_result (run_id, sharpe, daily_returns, is_gate) "
        "values ($1, $2, $3::jsonb, '[{\"name\": \"Sharpe\", \"status\": \"PASS\"}]'::jsonb)",
        rid, sharpe, json.dumps(daily_returns),
    )
    await conn.execute(
        "insert into research.self_correlation_check (run_id, request_id, checked_at, passed) "
        "values ($1, gen_random_uuid(), now(), true)",
        rid,
    )
    sub_stage = "os" if status == "os_testing" else ("pool" if status in ("live", "decommissioned") else "is")
    sub_verdict = "admitted" if status in ("live", "decommissioned") else ("rejected" if status == "rejected" else None)
    await conn.execute(
        """
        insert into research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, verdict, last_error, updated_at
        ) values ($1, now(), gen_random_uuid(), $2, $3, $4, $5, now())
        """,
        aid, rid, sub_stage, sub_verdict, last_error,
    )
    return aid, rid


async def test_duplicate_other_user_rejected(conn):
    u1 = await _create_user(conn, "u1")
    u2 = await _create_user(conn, "u2")
    pnl = _make_daily_returns(dt.date(2020, 1, 1), 100)

    vid_a, _ = await _seed_version(conn, user_id=u1, alpha_name="alpha_a", status="live", sharpe=1.5, daily_returns=pnl)
    vid_prime, _ = await _seed_version(conn, user_id=u2, alpha_name="alpha_prime", status="submitted", sharpe=1.5, daily_returns=pnl)

    universe = load_registry()["TOP3000"]
    res = await run_stage1(conn, alpha_id=vid_prime, universe=universe)

    assert res.passed is False
    assert res.against == vid_a
    assert res.rho is not None and res.rho >= 0.70
    assert len(res.checks) == 1
    assert res.checks[0]["name"] == "POOL_CORRELATION_IS"
    assert res.checks[0]["status"] == "fail"

    status_in_db = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid_prime)
    assert status_in_db == "rejected"


async def test_duplicate_with_sharpe_escape_passes(conn):
    u1 = await _create_user(conn, "u1")
    u2 = await _create_user(conn, "u2")
    pnl = _make_daily_returns(dt.date(2020, 1, 1), 100)

    vid_a, _ = await _seed_version(conn, user_id=u1, alpha_name="alpha_a", status="live", sharpe=1.0, daily_returns=pnl)
    vid_prime, _ = await _seed_version(conn, user_id=u2, alpha_name="alpha_prime", status="submitted", sharpe=1.2, daily_returns=pnl)

    universe = load_registry()["TOP3000"]
    res = await run_stage1(conn, alpha_id=vid_prime, universe=universe)

    assert res.passed is True
    assert res.against is None
    assert res.rho is not None and res.rho >= 0.70
    assert len(res.checks) == 1
    assert res.checks[0]["name"] == "POOL_CORRELATION_IS"
    assert res.checks[0]["status"] == "pass"

    status_in_db = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid_prime)
    assert status_in_db == "os_testing"


async def test_decommissioned_and_rejected_do_not_block(conn):
    u1 = await _create_user(conn, "u1")
    u_cand = await _create_user(conn, "uc")
    pnl = _make_daily_returns(dt.date(2020, 1, 1), 100)

    await _seed_version(conn, user_id=u1, alpha_name="a_decom", status="decommissioned", sharpe=2.0, daily_returns=pnl)
    await _seed_version(conn, user_id=u1, alpha_name="a_rej", status="rejected", sharpe=2.0, daily_returns=pnl)
    await _seed_version(
        conn, user_id=u1, alpha_name="a_miss", status="os_testing", sharpe=2.0, daily_returns=pnl,
        last_error="build_missing: 2026-01-01T00-00-00Z: snapshot not found",
    )

    vid_cand, _ = await _seed_version(conn, user_id=u_cand, alpha_name="cand", status="submitted", sharpe=1.0, daily_returns=pnl)

    universe = load_registry()["TOP3000"]
    res = await run_stage1(conn, alpha_id=vid_cand, universe=universe)

    assert res.passed is True
    assert res.against is None
    status_in_db = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid_cand)
    assert status_in_db == "os_testing"


async def test_no_overlap_pair_is_skipped(conn):
    u1 = await _create_user(conn, "u1")
    u2 = await _create_user(conn, "u2")

    pnl_2015 = _make_daily_returns(dt.date(2015, 1, 1), 100)
    pnl_2020 = _make_daily_returns(dt.date(2020, 1, 1), 100)

    await _seed_version(
        conn, user_id=u1, alpha_name="a_2015", status="live", sharpe=2.0,
        daily_returns=pnl_2015, is_start_date=dt.date(2015, 1, 1), is_end_date=dt.date(2015, 12, 31),
    )
    vid_cand, _ = await _seed_version(
        conn, user_id=u2, alpha_name="a_2020", status="submitted", sharpe=1.0,
        daily_returns=pnl_2020, is_start_date=dt.date(2020, 1, 1), is_end_date=dt.date(2020, 12, 31),
    )

    universe = load_registry()["TOP3000"]
    res = await run_stage1(conn, alpha_id=vid_cand, universe=universe)

    assert res.passed is True
    assert res.against is None
    status_in_db = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid_cand)
    assert status_in_db == "os_testing"


async def test_idempotent_when_already_os_testing(conn):
    u = await _create_user(conn, "u_idem")
    pnl = _make_daily_returns(dt.date(2020, 1, 1), 100)

    vid, _ = await _seed_version(conn, user_id=u, alpha_name="a_idem", status="os_testing", sharpe=1.5, daily_returns=pnl)
    orig_updated_at = await conn.fetchval("select updated_at from research.alpha_submission where alpha_id = $1", vid)

    universe = load_registry()["TOP3000"]
    res = await run_stage1(conn, alpha_id=vid, universe=universe)

    assert res.passed is True
    assert res.against is None
    new_updated_at = await conn.fetchval("select updated_at from research.alpha_submission where alpha_id = $1", vid)
    assert new_updated_at == orig_updated_at
    status_in_db = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid)
    assert status_in_db == "os_testing"

    universe = load_registry()["TOP3000"]
    res = await run_stage1(conn, alpha_id=vid, universe=universe)

    assert res.passed is True
    assert res.against is None
    new_updated_at = await conn.fetchval("select updated_at from research.alpha_submission where alpha_id = $1", vid)
    assert new_updated_at == orig_updated_at
    status_in_db = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid)
    assert status_in_db == "os_testing"


async def test_concurrent_duplicates_exactly_one_passes():
    dsn = f"postgresql://alpha:alpha_password@localhost:5432/{os.environ.get('OLTP_TEST_DB', 'research_test_os_p2t4')}"
    pool = await create_pool(dsn, SEARCH_PATH)

    u1 = None
    u2 = None
    vid_a = None
    vid_b = None
    universe = load_registry()["TOP3000"]

    try:
        async with pool.acquire() as c:
            u1 = await _create_user(c, "u_conc1")
            u2 = await _create_user(c, "u_conc2")
            pnl = _make_daily_returns(dt.date(2020, 1, 1), 100)

            vid_a, _ = await _seed_version(c, user_id=u1, alpha_name="conc_a", status="submitted", sharpe=1.5, daily_returns=pnl)
            vid_b, _ = await _seed_version(c, user_id=u2, alpha_name="conc_b", status="submitted", sharpe=1.5, daily_returns=pnl)

        async def _run_with_delay(c, vid, delay):
            return await run_stage1(c, alpha_id=vid, universe=universe, _delay_before_commit=delay)

        async with pool.acquire() as c1, pool.acquire() as c2:
            res1, res2 = await asyncio.gather(
                _run_with_delay(c1, vid_a, 0.2),
                _run_with_delay(c2, vid_b, 0.0),
            )

        results = [res1, res2]
        won = [r for r in results if r.passed]
        lost = [r for r in results if not r.passed]
        assert len(won) == 1, f"Expected 1 winner, got {len(won)}"
        assert len(lost) == 1, f"Expected 1 loser, got {len(lost)}"

        async with pool.acquire() as c_check:
            status_a = await c_check.fetchval("select state from research.alpha_state where alpha_id = $1", vid_a)
            status_b = await c_check.fetchval("select state from research.alpha_state where alpha_id = $1", vid_b)
            statuses = {status_a, status_b}
            assert statuses == {"os_testing", "rejected"}
    finally:
        async with pool.acquire() as c_clean:
            vids = [v for v in (vid_a, vid_b) if v is not None]
            if vids:
                await c_clean.execute("delete from research.run_result where run_id in (select id from alpha_runs where alpha_id = any($1))", vids)
                await c_clean.execute("delete from research.alpha_submission where alpha_id = any($1)", vids)
                await c_clean.execute("delete from alpha_runs where alpha_id = any($1)", vids)
                await c_clean.execute("delete from pool.member where alpha_id = any($1)", vids)
                await c_clean.execute("delete from research.alpha where id = any($1)", vids)
            uids = [u for u in (u1, u2) if u is not None]
            if uids:
                await c_clean.execute("delete from users where id = any($1)", uids)
        await pool.close()


async def test_empty_pnl_raises_value_error(conn):
    u = await _create_user(conn, "u_empty")
    vid, _ = await _seed_version(conn, user_id=u, alpha_name="a_empty", status="submitted", sharpe=1.5, daily_returns={"dates": [], "values": []})
    universe = load_registry()["TOP3000"]
    with pytest.raises(ValueError, match="empty PnL series"):
        await run_stage1(conn, alpha_id=vid, universe=universe)


async def test_invalid_status_raises_value_error(conn):
    u = await _create_user(conn, "u_draft")
    aid = await conn.fetchval("insert into research.alpha (user_id, name, expression, settings) values ($1, 'a_draft', 'expr_draft', '{}') returning id", u)
    universe = load_registry()["TOP3000"]
    with pytest.raises(ValueError, match="invalid status 'draft'"):
        await run_stage1(conn, alpha_id=aid, universe=universe)

