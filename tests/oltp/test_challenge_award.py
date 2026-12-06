from __future__ import annotations

import datetime
from decimal import Decimal
import json
import uuid

import asyncpg
import pytest

from app.db.challenge import user_ledger, user_points_summary


async def _mk_user(conn, username="ch_u", email="ch@x.io") -> int:
    return await conn.fetchval(
        "insert into users (username, email, keycloak_id) "
        "values ($1, $2, $1) returning id",
        username,
        email,
    )


@pytest.mark.asyncio
async def test_ledger_returns_both_p3_v1_and_p3_v2(conn):
    uid = await _mk_user(conn, username="u_ledger_mix", email="ledger_mix@x.io")

    d1 = datetime.date(2026, 10, 15)
    await conn.execute(
        """
        insert into challenge_points (
            user_id, et_date, points_raw, formula_version
        ) values ($1, $2, 1657.0, 'p3-v1')
        """,
        uid,
        d1,
    )

    d2 = datetime.date(2026, 10, 16)
    await conn.execute(
        """
        insert into challenge_points (
            user_id, et_date, points_raw, formula_version
        ) values ($1, $2, 2000.0, 'p3-v2')
        """,
        uid,
        d2,
    )

    rows = await user_ledger(conn, user_id=uid, limit=10, offset=0)
    assert len(rows) == 2

    row_v2 = [r for r in rows if r["formula_version"] == "p3-v2"][0]
    row_v1 = [r for r in rows if r["formula_version"] == "p3-v1"][0]

    assert row_v1["alpha_id"] is None
    assert row_v1["alpha_name"] is None
    assert row_v1["points_awarded"] == 1657
    assert row_v1["et_date"] == d1

    assert row_v2["alpha_id"] is None
    assert row_v2["alpha_name"] is None
    assert row_v2["points_awarded"] == 2000
    assert row_v2["et_date"] == d2


@pytest.mark.asyncio
async def test_user_points_summary_aggregates_both_formulas(conn):
    uid = await _mk_user(conn, username="u_summary_mix", email="sum_mix@x.io")

    d1 = datetime.date(2026, 10, 15)
    d2 = datetime.date(2026, 10, 16)

    await conn.execute(
        """
        insert into challenge_points (
            user_id, et_date, points_raw, formula_version
        ) values ($1, $2, 1000.0, 'p3-v1')
        """,
        uid,
        d1,
    )
    await conn.execute(
        """
        insert into challenge_points (
            user_id, et_date, points_raw, formula_version
        ) values ($1, $2, 2000.0, 'p3-v2')
        """,
        uid,
        d2,
    )

    total, daily = await user_points_summary(conn, user_id=uid)
    assert total == 3000
    assert len(daily) == 2
    assert daily[0]["et_date"] == d2
    assert daily[0]["points"] == 2000
    assert daily[1]["et_date"] == d1
    assert daily[1]["points"] == 1000


@pytest.mark.asyncio
async def test_p3_v2_daily_unique_constraint(conn):
    uid = await _mk_user(conn, username="u_daily_uq", email="daily_uq@x.io")
    d = datetime.date(2026, 10, 18)

    await conn.execute(
        """
        insert into challenge_points (
            user_id, et_date, points_raw, formula_version
        ) values ($1, $2, 1500.0, 'p3-v2')
        """,
        uid,
        d,
    )

    with pytest.raises(asyncpg.UniqueViolationError):
        await conn.execute(
            """
            insert into challenge_points (
                user_id, et_date, points_raw, formula_version
            ) values ($1, $2, 1800.0, 'p3-v2')
            """,
            uid,
            d,
        )


@pytest.mark.asyncio
async def test_ledger_rejects_update_and_delete(conn):
    uid = await _mk_user(conn, username="u_append_test", email="append_test@x.io")
    d = datetime.date(2026, 10, 19)

    await conn.execute(
        """
        insert into challenge_points (
            user_id, et_date, points_raw, formula_version
        ) values ($1, $2, 2000.0, 'p3-v2')
        """,
        uid,
        d,
    )

    with pytest.raises(asyncpg.RaiseError) as exc_update:
        async with conn.transaction():
            await conn.execute("update challenge_points set points_raw = 9999 where user_id = $1 and et_date = $2", uid, d)
    assert "append-only" in str(exc_update.value)

    with pytest.raises(asyncpg.RaiseError) as exc_del:
        async with conn.transaction():
            await conn.execute("delete from challenge_points where user_id = $1 and et_date = $2", uid, d)
    assert "append-only" in str(exc_del.value)


@pytest.mark.asyncio
async def test_one_row_per_user_day(conn):
    uid = await _mk_user(conn, username="u_onerow", email="onerow@x.io")
    d = datetime.date(2026, 11, 2)
    await conn.execute(
        """
        insert into challenge_points (user_id, et_date, points_raw, formula_version)
        values ($1, $2, $3, 'p3-v1')
        on conflict (user_id, et_date) do nothing
        """,
        uid, d, 100.0,
    )
    await conn.execute(
        """
        insert into challenge_points (user_id, et_date, points_raw, formula_version)
        values ($1, $2, $3, 'p3-v2')
        on conflict (user_id, et_date) do nothing
        """,
        uid, d, 200.0,
    )
    rows = await conn.fetch(
        "select user_id, et_date, points_raw, formula_version from challenge_points where user_id = $1 and et_date = $2",
        uid, d,
    )
    assert len(rows) == 1
    assert rows[0]["formula_version"] == "p3-v1"
    assert float(rows[0]["points_raw"]) == 100.0


@pytest.mark.asyncio
async def test_points_from_submissions(conn):
    from pathlib import Path
    import app
    _worker_app = Path(__file__).resolve().parents[2] / "apps" / "worker" / "app"
    if str(_worker_app) not in app.__path__:
        app.__path__.append(str(_worker_app))
    for _pkg, _sub in ((getattr(app, "db", None), "db"), (getattr(app, "services", None), "services")):
        if _pkg is not None:
            _p = str(_worker_app / _sub)
            if _p not in _pkg.__path__:
                _pkg.__path__.append(_p)

    from app.challenge.daily_points import _run_with_conn

    et_date = datetime.date(2026, 11, 10)
    sub_dt = datetime.datetime(2026, 11, 10, 15, 0, tzinfo=datetime.timezone.utc)
    uid = await _mk_user(conn, username="u_pts_sub", email="pts_sub@x.io")

    for i in (1, 2):
        aid = await conn.fetchval(
            "INSERT INTO research.alpha (user_id, name, expression, settings) "
            "VALUES ($1, $2, $2 || '_expr', '{\"universe\": \"TOP3000\"}'::jsonb) RETURNING id",
            uid, f"alpha_pts_{i}",
        )
        rid = await conn.fetchval(
            "INSERT INTO alpha_runs (alpha_id, trigger_type, status) VALUES ($1, 'manual', 'success') RETURNING id",
            aid,
        )
        await conn.execute(
            "INSERT INTO research.run_result (run_id, fitness) VALUES ($1, 1.5)",
            rid,
        )
        await conn.execute(
            "INSERT INTO research.self_correlation_check (run_id, request_id, checked_at, max_corr, passed) "
            "VALUES ($1, gen_random_uuid(), now(), 0.0, true)",
            rid,
        )
        await conn.execute(
            """
            INSERT INTO research.alpha_submission (
                alpha_id, submitted_at, job_id, is_run_id, stage, updated_at
            ) VALUES ($1, $2, $3, $4, 'is', $2)
            """,
            aid, sub_dt, uuid.uuid4(), rid,
        )

    await _run_with_conn(conn, et_date)

    row = await conn.fetchrow(
        "SELECT points_raw, formula_version FROM challenge_points WHERE user_id = $1 AND et_date = $2",
        uid, et_date,
    )
    assert row is not None
    assert row["points_raw"] == 2000.0
    assert row["formula_version"] == "p3-v2"


