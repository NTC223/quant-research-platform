import datetime as dt
import asyncpg
import pytest

from app.db import alpha as alpha_repo
from app.db import pool_dag as repo
from app.db import users as users_repo

D = dt.date(2026, 10, 29)


async def _night(conn, d: dt.date, state: str = "open", alpha_ids: list[int] | None = None) -> None:
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $2, $3) ON CONFLICT (session_d) DO NOTHING",
        d, d + dt.timedelta(days=1), state,
    )
    if alpha_ids:
        await conn.execute(
            "INSERT INTO users (id, username, email, keycloak_id) VALUES (98000, 'dag_u', 'd_u@e.com', 'kc_d_u') ON CONFLICT (id) DO NOTHING"
        )
        for aid in alpha_ids:
            await conn.execute(
                "INSERT INTO research.alpha (id, user_id, name, expression, settings) VALUES ($1, 98000, $2, $3, '{}') ON CONFLICT (id) DO NOTHING",
                aid,
                f"alpha_{aid}",
                f"close + {aid}",
            )
            await conn.execute(
                "INSERT INTO pool.member (alpha_id, admitted_on) VALUES ($1, CURRENT_DATE) ON CONFLICT (alpha_id) DO NOTHING",
                aid,
            )
            await conn.execute(
                "INSERT INTO pool.night_alpha (session_d, alpha_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                d,
                aid,
            )


@pytest.mark.asyncio
async def test_list_nights_newest_first_and_limited(conn):
    for i in range(35):
        await _night(conn, D - dt.timedelta(days=i))
    rows = await repo.list_nights(conn)
    assert len(rows) == 30
    assert rows[0]["session_d"] == D
    assert rows[-1]["session_d"] == D - dt.timedelta(days=29)


@pytest.mark.asyncio
async def test_get_night_missing_is_none(conn):
    assert await repo.get_night(conn, D) is None
    await _night(conn, D, state="closed", alpha_ids=[5])
    row = await repo.get_night(conn, D)
    assert row["state"] == "closed" and list(row["alpha_ids"]) == [5]


@pytest.mark.asyncio
async def test_load_alpha_rows_ignores_status(conn):
    user = await users_repo.create_user(conn, email="r@e.com", username="repo_u")
    alpha, _ = await alpha_repo.create_or_get_alpha(conn, user_id=user.id, name="ten-alpha", description=None, tags=[], expression="close", settings={"expr": "close"})
    await conn.execute("INSERT INTO pool.member (alpha_id, admitted_on, left_on, left_reason) VALUES ($1, CURRENT_DATE, CURRENT_DATE, '{\"stage\":\"pool\",\"rule\":\"test\"}'::jsonb) ON CONFLICT (alpha_id) DO UPDATE SET left_on = EXCLUDED.left_on", alpha.id)

    rows = await repo.load_alpha_rows(conn, [alpha.id, 999999999])

    assert [(r["id"], r["name"]) for r in rows] == [(alpha.id, "ten-alpha")]
    assert "artifact" in rows[0]["code"]


@pytest.mark.asyncio
async def test_node_states_and_batches(conn):
    await _night(conn, D)
    await conn.execute("INSERT INTO pool.night_run (session_d, run_no, kind, build_id) VALUES ($1, 2, 'partial', 'b') ON CONFLICT DO NOTHING", D)
    await conn.execute(
        "INSERT INTO pool.night_batch (session_d, run_no, batch_no, est_ram_gb, tail_rows, state, error) "
        "VALUES ($1, 2, 1, 0.1, '{}'::jsonb, 'failed', 'hỏng') ON CONFLICT DO NOTHING",
        D,
    )
    await conn.execute(
        "INSERT INTO pool.night_node (session_d, node_id, state, waiting_on, run_no, batch_no, updated_at) "
        "VALUES ($1, 'n', 'waiting', $2, 2, 1, now()) ON CONFLICT (session_d, node_id) DO UPDATE SET state = EXCLUDED.state",
        D, {"families": {"macro": None}, "fields": []},
    )
    states = await repo.node_states(conn, D)
    assert states["n"]["state"] == "waiting"
    assert states["n"]["waiting_on"] == {"families": {"macro": None}, "fields": []}
    batches = await repo.batches(conn, D)
    assert [(b["run_no"], b["batch_no"], b["state"], b["error"]) for b in batches] == [(2, 1, "failed", "hỏng")]
    assert await repo.node_states(conn, D - dt.timedelta(days=1)) == {}


@pytest.mark.asyncio
async def test_partial_runs_counted_from_night_run(conn):
    d = dt.date(2026, 11, 2)
    await _night(conn, d)
    await conn.execute("INSERT INTO pool.night_run (session_d, run_no, kind, build_id) VALUES ($1, 1, 'partial', 'b1')", d)
    await conn.execute(
        "INSERT INTO pool.night_batch (session_d, run_no, batch_no, est_ram_gb, tail_rows, state) "
        "VALUES ($1, 1, 1, 0.5, '{}'::jsonb, 'done')",
        d,
    )
    await conn.execute("INSERT INTO pool.night_run (session_d, run_no, kind, build_id) VALUES ($1, 2, 'partial', 'b2')", d)
    await conn.execute("INSERT INTO pool.night_run (session_d, run_no, kind, build_id) VALUES ($1, 3, 'finalize', 'b3')", d)

    row = await repo.get_night(conn, d)
    assert row["partial_runs"] == 2

    next_run = await conn.fetchval(
        "SELECT coalesce(max(run_no), 0) + 1 FROM pool.night_run WHERE session_d = $1",
        d,
    )
    assert next_run == 4


@pytest.mark.asyncio
async def test_night_alpha_fk(conn):
    d = dt.date(2026, 11, 3)
    await _night(conn, d)
    non_existent_alpha_id = 999888777
    with pytest.raises(asyncpg.exceptions.ForeignKeyViolationError):
        await conn.execute(
            "INSERT INTO pool.night_alpha (session_d, alpha_id) VALUES ($1, $2)",
            d,
            non_existent_alpha_id,
        )


@pytest.mark.asyncio
async def test_batch_alpha_fk_outside_night_alpha_fails(conn):
    d = dt.date(2026, 11, 4)
    await _night(conn, d, alpha_ids=[1001])
    await conn.execute(
        "INSERT INTO research.alpha (id, user_id, name, expression, settings) VALUES (1002, 98000, 'a1002', 'close + 1002', '{}') ON CONFLICT DO NOTHING"
    )
    await conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on) VALUES (1002, CURRENT_DATE) ON CONFLICT DO NOTHING"
    )

    await conn.execute("INSERT INTO pool.night_run (session_d, run_no, kind, build_id) VALUES ($1, 1, 'partial', 'b1')", d)
    await conn.execute(
        "INSERT INTO pool.night_batch (session_d, run_no, batch_no, est_ram_gb, tail_rows, state) "
        "VALUES ($1, 1, 1, 0.5, '{}'::jsonb, 'planned')",
        d,
    )
    with pytest.raises(asyncpg.exceptions.ForeignKeyViolationError):
        await conn.execute(
            "INSERT INTO pool.night_batch_alpha (session_d, run_no, batch_no, alpha_id) VALUES ($1, 1, 1, 1002)",
            d,
        )


@pytest.mark.asyncio
async def test_batch_alpha_unique_same_alpha_two_batches_fails(conn):
    d = dt.date(2026, 11, 5)
    await _night(conn, d, alpha_ids=[2001])
    await conn.execute("INSERT INTO pool.night_run (session_d, run_no, kind, build_id) VALUES ($1, 1, 'partial', 'b1')", d)
    await conn.execute(
        "INSERT INTO pool.night_batch (session_d, run_no, batch_no, est_ram_gb, tail_rows, state) "
        "VALUES ($1, 1, 1, 0.5, '{}'::jsonb, 'planned')",
        d,
    )
    await conn.execute(
        "INSERT INTO pool.night_batch (session_d, run_no, batch_no, est_ram_gb, tail_rows, state) "
        "VALUES ($1, 1, 2, 0.5, '{}'::jsonb, 'planned')",
        d,
    )
    await conn.execute(
        "INSERT INTO pool.night_batch_alpha (session_d, run_no, batch_no, alpha_id) VALUES ($1, 1, 1, 2001)",
        d,
    )
    with pytest.raises(asyncpg.exceptions.UniqueViolationError):
        await conn.execute(
            "INSERT INTO pool.night_batch_alpha (session_d, run_no, batch_no, alpha_id) VALUES ($1, 1, 2, 2001)",
            d,
        )
