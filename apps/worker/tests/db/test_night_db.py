from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import time

import asyncpg
import pytest

from app.pool.batch_plan import BatchPlan
from app.pool.night_db import (
    NIGHT_LOCK_BASE,
    begin_finalize,
    bump_partial,
    close_night,
    get_night,
    mark_batch,
    night_lock,
    open_night,
    purge_node_states,
    read_batch_plan,
    record_skipped_alphas,
    safe_write_node_states,
    start_run,
    write_batch_plan,
    write_node_states,
)
from app.pool.node_state import NodeState

TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test_n5")
DSN = f"postgresql://alpha:alpha_password@localhost:5432/{TEST_DB}"


async def _ensure_member(conn, alpha_id: int) -> int:
    await conn.execute(
        "INSERT INTO users (id, username, email, keycloak_id) VALUES (98000, 'night_test_u', 'n_t@e.com', 'kc_n_t') ON CONFLICT (id) DO NOTHING"
    )
    await conn.execute(
        "INSERT INTO research.alpha (id, user_id, name, expression, settings) VALUES ($1, 98000, $2, $3, '{}') ON CONFLICT (id) DO NOTHING",
        alpha_id,
        f"alpha_{alpha_id}",
        f"close + {alpha_id}",
    )
    await conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on) VALUES ($1, CURRENT_DATE) ON CONFLICT (alpha_id) DO NOTHING",
        alpha_id,
    )
    return alpha_id


async def _ensure_members(conn, alpha_ids: list[int]) -> None:
    for aid in alpha_ids:
        await _ensure_member(conn, aid)


@pytest.mark.asyncio
async def test_alpha_set_frozen_at_open(conn):
    session_d = dt.date(2026, 10, 21)
    target = dt.date(2026, 10, 22)
    alpha_ids_initial = [101, 102, 103]
    await _ensure_members(conn, [101, 102, 103, 104, 105])

    night = await open_night(conn, session_d, target, alpha_ids=alpha_ids_initial)
    assert night is not None
    assert night.session_d == session_d
    assert night.trade_date == target
    assert night.state == "open"
    assert night.alpha_ids == alpha_ids_initial

    night_second = await open_night(conn, session_d, target, alpha_ids=[101, 102, 103, 104, 105])
    assert night_second.alpha_ids == alpha_ids_initial

    read = await get_night(conn, session_d)
    assert read is not None
    assert read.alpha_ids == alpha_ids_initial


@pytest.mark.asyncio
async def test_partial_exits_when_finalizing(conn):
    session_d = dt.date(2026, 10, 22)
    target = dt.date(2026, 10, 23)

    await _ensure_members(conn, [201, 202])
    await open_night(conn, session_d, target, alpha_ids=[201])
    await begin_finalize(conn, session_d, target=target)

    night = await get_night(conn, session_d)
    assert night.state == "finalizing"

    night_reopen = await open_night(conn, session_d, target, alpha_ids=[201, 202])
    assert night_reopen.state == "finalizing"
    assert night_reopen.alpha_ids == [201]

    await close_night(conn, session_d)
    night_closed = await open_night(conn, session_d, target, alpha_ids=[201])
    assert night_closed.state == "closed"


@pytest.mark.asyncio
async def test_finalize_waits_for_lock():
    session_d = dt.date(2026, 10, 23)
    conn1 = await asyncpg.connect(DSN)
    conn2 = await asyncpg.connect(DSN)

    events: list[str] = []

    async def worker_1():
        async with night_lock(conn1, session_d):
            events.append("c1_locked")
            await asyncio.sleep(0.15)
            events.append("c1_unlocking")

    async def worker_2():
        await asyncio.sleep(0.05)
        events.append("c2_requesting")
        async with night_lock(conn2, session_d):
            events.append("c2_locked")

    try:
        await asyncio.gather(worker_1(), worker_2())
        assert events == ["c1_locked", "c2_requesting", "c1_unlocking", "c2_locked"]
    finally:
        await conn1.close()
        await conn2.close()


@pytest.mark.asyncio
async def test_close_is_idempotent(conn):
    session_d = dt.date(2026, 10, 24)
    target = dt.date(2026, 10, 25)

    await _ensure_member(conn, 301)
    await open_night(conn, session_d, target, alpha_ids=[301])
    await begin_finalize(conn, session_d)

    await close_night(
        conn,
        session_d,
        held=True,
        held_reason="missing_price",
        data_build_id="b_20261024",
        filled_fields={"alpha_301": ["close"]},
        timings={"phase_a_ms": 120},
        finalized_late=False,
    )

    night = await get_night(conn, session_d)
    assert night.state == "closed"
    assert night.held is True
    assert night.held_reason == "missing_price"
    assert night.data_build_id == "b_20261024"
    assert night.filled_fields == {"alpha_301": ["close"]}
    assert night.timings == {"phase_a_ms": 120}

    row_types = await conn.fetchrow(
        "SELECT jsonb_typeof(filled_fields) AS ff, jsonb_typeof(timings) AS tm FROM pool.night WHERE session_d = $1",
        session_d,
    )
    assert row_types["ff"] == "object"
    assert row_types["tm"] == "object"

    await close_night(conn, session_d, held=True, held_reason="missing_price")
    night2 = await get_night(conn, session_d)
    assert night2.state == "closed"
    assert night2.held is True


@pytest.mark.asyncio
async def test_batch_plan_roundtrip(conn):
    session_d = dt.date(2026, 10, 25)
    run_no = 1
    await _ensure_members(conn, [401, 402, 403])
    await open_night(conn, session_d, session_d + dt.timedelta(days=1), alpha_ids=[401, 402, 403])
    await start_run(conn, session_d, kind="partial", build_id="b_test")
    batches = [
        BatchPlan(batch_no=1, alpha_ids=[401, 402], node_ids=["node_x", "node_y"], est_ram_gb=1.75),
        BatchPlan(batch_no=2, alpha_ids=[403], node_ids=["node_z"], est_ram_gb=0.85),
    ]

    await write_batch_plan(conn, session_d, run_no, batches, build_id="b_test")
    read = await read_batch_plan(conn, session_d, run_no)

    assert len(read) == 2
    assert read == batches
    assert read[0].batch_no == 1
    assert read[0].alpha_ids == [401, 402]
    assert read[0].node_ids == ["node_x", "node_y"]
    assert pytest.approx(read[0].est_ram_gb) == 1.75
    assert isinstance(read[0], BatchPlan)


@pytest.mark.asyncio
async def test_mark_batch_idempotent(conn):
    session_d = dt.date(2026, 10, 26)
    run_no = 2
    await _ensure_member(conn, 501)
    await open_night(conn, session_d, session_d + dt.timedelta(days=1), alpha_ids=[501])
    await start_run(conn, session_d, kind="partial")
    await start_run(conn, session_d, kind="partial", build_id="b_run2")
    batches = [
        BatchPlan(batch_no=1, alpha_ids=[501], node_ids=["n1"], est_ram_gb=0.5),
    ]

    await write_batch_plan(conn, session_d, run_no, batches, build_id="b_run2")
    await mark_batch(conn, session_d, run_no, 1, "done", drafts_written=1)

    row = await conn.fetchrow(
        "SELECT state, drafts_written, finished_at FROM pool.night_batch WHERE session_d = $1 AND run_no = $2 AND batch_no = $3",
        session_d,
        run_no,
        1,
    )
    assert row["state"] == "done"
    assert row["drafts_written"] == 1
    assert row["finished_at"] is not None

    await mark_batch(conn, session_d, run_no, 1, "done", drafts_written=1)

    with pytest.raises(ValueError, match="Trạng thái lô không hợp lệ"):
        await mark_batch(conn, session_d, run_no, 1, "invalid_state")


@pytest.mark.asyncio
async def test_begin_finalize_marks_abandoned_batches(conn):
    session_d = dt.date(2026, 10, 27)
    target = dt.date(2026, 10, 28)

    await _ensure_members(conn, [601, 602])
    await open_night(conn, session_d, target, alpha_ids=[601, 602])
    await start_run(conn, session_d, kind="partial", build_id="b_part1")

    batches_run1 = [
        BatchPlan(batch_no=1, alpha_ids=[601], node_ids=["n1"], est_ram_gb=1.0),
        BatchPlan(batch_no=2, alpha_ids=[602], node_ids=["n2"], est_ram_gb=1.0),
    ]
    await write_batch_plan(conn, session_d, 1, batches_run1, build_id="b_part1")
    await mark_batch(conn, session_d, 1, 1, "done", drafts_written=1)

    await begin_finalize(conn, session_d)

    r1 = await conn.fetchval(
        "SELECT state FROM pool.night_batch WHERE session_d = $1 AND run_no = 1 AND batch_no = 1",
        session_d,
    )
    r2 = await conn.fetchval(
        "SELECT state FROM pool.night_batch WHERE session_d = $1 AND run_no = 1 AND batch_no = 2",
        session_d,
    )
    assert r1 == "done"
    assert r2 == "abandoned"
    assert r2 == "abandoned"


@pytest.mark.asyncio
async def test_bump_partial(conn):
    session_d = dt.date(2026, 10, 28)
    target = dt.date(2026, 10, 29)

    await _ensure_member(conn, 701)
    await open_night(conn, session_d, target, alpha_ids=[701])
    await start_run(conn, session_d, kind="partial")

    p1 = await bump_partial(conn, session_d, data_build_id="build_1")
    assert p1 == 1

    night1 = await get_night(conn, session_d)
    assert night1.partial_runs == 1
    assert night1.data_build_id == "build_1"

    await start_run(conn, session_d, kind="partial")
    p2 = await bump_partial(conn, session_d, data_build_id="build_2")
    assert p2 == 2

    night2 = await get_night(conn, session_d)
    assert night2.partial_runs == 2
    assert night2.data_build_id == "build_2"


@pytest.mark.asyncio
async def test_bump_partial_fails_and_preserves_build_id_when_not_open(conn):
    session_d = dt.date(2026, 10, 29)
    target = dt.date(2026, 10, 30)

    await _ensure_member(conn, 801)
    await open_night(conn, session_d, target, alpha_ids=[801])
    await start_run(conn, session_d, kind="partial")
    await bump_partial(conn, session_d, data_build_id="build_open")

    await begin_finalize(conn, session_d)
    with pytest.raises(RuntimeError, match="không ở trạng thái 'open'"):
        await bump_partial(conn, session_d, data_build_id="build_finalizing")

    night = await get_night(conn, session_d)
    assert night.data_build_id == "build_open"
    assert night.partial_runs == 1

    await close_night(conn, session_d, data_build_id="build_closed")
    with pytest.raises(RuntimeError, match="không ở trạng thái 'open'"):
        await bump_partial(conn, session_d, data_build_id="build_closed_override")

    night_closed = await get_night(conn, session_d)
    assert night_closed.data_build_id == "build_closed"
    assert night_closed.partial_runs == 1


@pytest.mark.asyncio
async def test_mark_batch_preserves_existing_finished_at(conn):
    session_d = dt.date(2026, 10, 30)
    target = dt.date(2026, 10, 31)
    run_no = 1
    await _ensure_member(conn, 901)
    await open_night(conn, session_d, target, alpha_ids=[901])
    await start_run(conn, session_d, kind="partial")
    batches = [BatchPlan(batch_no=1, alpha_ids=[901], node_ids=["n1"], est_ram_gb=1.0)]

    await write_batch_plan(conn, session_d, run_no, batches, build_id="b1")
    await mark_batch(conn, session_d, run_no, 1, "done", drafts_written=1)

    row1 = await conn.fetchrow(
        "SELECT finished_at FROM pool.night_batch WHERE session_d = $1 AND run_no = $2 AND batch_no = 1",
        session_d,
        run_no,
    )
    t1 = row1["finished_at"]
    assert t1 is not None

    await asyncio.sleep(0.05)

    await mark_batch(conn, session_d, run_no, 1, "done", drafts_written=2, finished_at=None)
    row2 = await conn.fetchrow(
        "SELECT finished_at, drafts_written FROM pool.night_batch WHERE session_d = $1 AND run_no = $2 AND batch_no = 1",
        session_d,
        run_no,
    )
    assert row2["finished_at"] == t1
    assert row2["drafts_written"] == 2

    t_explicit = dt.datetime(2026, 10, 30, 12, 0, tzinfo=dt.timezone.utc)
    await mark_batch(conn, session_d, run_no, 1, "done", finished_at=t_explicit)
    row3 = await conn.fetchrow(
        "SELECT finished_at FROM pool.night_batch WHERE session_d = $1 AND run_no = $2 AND batch_no = 1",
        session_d,
        run_no,
    )
    assert row3["finished_at"] == t_explicit


@pytest.mark.asyncio
async def test_begin_finalize_never_reopens_closed_night(conn):
    session_d = dt.date(2026, 10, 31)
    target = dt.date(2026, 11, 1)

    await _ensure_members(conn, [701, 702])
    await open_night(conn, session_d, target, alpha_ids=[701])
    await close_night(conn, session_d, data_build_id="b_closed_initial")

    night_before = await get_night(conn, session_d)
    assert night_before.state == "closed"
    assert night_before.data_build_id == "b_closed_initial"

    res = await begin_finalize(conn, session_d, target=target, alpha_ids=[701, 702])
    assert res.state == "closed"
    assert res.data_build_id == "b_closed_initial"
    assert res.alpha_ids == [701]

    night_after = await get_night(conn, session_d)
    assert night_after.state == "closed"
    assert night_after.data_build_id == "b_closed_initial"
    assert night_after.alpha_ids == [701]


@pytest.mark.asyncio
async def test_batch_plan_roundtrip_tail_rows(conn):
    session_d = dt.date(2026, 10, 25)
    target = dt.date(2026, 10, 26)
    run_no = 2
    await _ensure_member(conn, 401)
    await open_night(conn, session_d, target, alpha_ids=[401])
    await start_run(conn, session_d, kind="partial")
    await start_run(conn, session_d, kind="partial")
    batches = [
        BatchPlan(
            batch_no=1,
            alpha_ids=[401],
            node_ids=["n1", "n2"],
            est_ram_gb=1.5,
            tail_rows={"n1": 3, "n2": 12},
        ),
    ]

    await write_batch_plan(conn, session_d, run_no, batches, build_id="b_test_tr")
    read = await read_batch_plan(conn, session_d, run_no)

    assert len(read) == 1
    assert read[0].tail_rows == {"n1": 3, "n2": 12}
    assert read == batches


@pytest.mark.asyncio
async def test_record_skipped_alphas_merges(conn):
    session_d = dt.date(2026, 10, 29)
    target = dt.date(2026, 10, 30)

    await _ensure_members(conn, [7, 9, 10])
    await open_night(conn, session_d, target, alpha_ids=[7, 9, 10])

    await record_skipped_alphas(conn, session_d, {7: 5.1})
    night1 = await get_night(conn, session_d)
    assert night1.skipped_alphas == {"7": 5.1}

    await record_skipped_alphas(conn, session_d, {9: 6.0})
    night2 = await get_night(conn, session_d)
    assert night2.skipped_alphas == {"7": 5.1, "9": 6.0}

    await record_skipped_alphas(conn, session_d, {7: 5.1})
    night3 = await get_night(conn, session_d)
    assert night3.skipped_alphas == {"7": 5.1, "9": 6.0}


_NODE_D = dt.date(2026, 10, 22)


async def _setup_node_d(conn):
    await _ensure_member(conn, 1)
    await open_night(conn, _NODE_D, _NODE_D + dt.timedelta(days=1), alpha_ids=[1])
    for r in (1, 2, 3):
        await conn.execute(
            "INSERT INTO pool.night_run (session_d, run_no, kind, build_id) VALUES ($1, $2, 'partial', 'b') ON CONFLICT (session_d, run_no) DO NOTHING",
            _NODE_D,
            r,
        )
    for b in (4, 5):
        await conn.execute(
            """
            INSERT INTO pool.night_batch (session_d, run_no, batch_no, est_ram_gb, tail_rows, state)
            VALUES ($1, 1, $2, 1.0, '{}'::jsonb, 'planned')
            ON CONFLICT (session_d, run_no, batch_no) DO NOTHING
            """,
            _NODE_D,
            b,
        )


async def _node(conn, node_id: str):
    return await conn.fetchrow(
        "SELECT * FROM pool.night_node WHERE session_d = $1 AND node_id = $2", _NODE_D, node_id
    )


@pytest.mark.asyncio
async def test_write_node_states_inserts(conn):
    await _setup_node_d(conn)
    await write_node_states(conn, _NODE_D, [
        NodeState("a", "waiting", 1, waiting_on={"families": {"macro": None}, "fields": ["fed_funds_rate"]}),
        NodeState("b", "failed", 1, batch_no=4, error="ZeroDivisionError: x"),
    ])
    a = await _node(conn, "a")
    assert a["state"] == "waiting" and a["batch_no"] is None
    waiting_on = a["waiting_on"] if isinstance(a["waiting_on"], dict) else json.loads(a["waiting_on"])
    assert waiting_on == {"families": {"macro": None}, "fields": ["fed_funds_rate"]}
    b = await _node(conn, "b")
    assert (b["state"], b["batch_no"], b["error"]) == ("failed", 4, "ZeroDivisionError: x")


@pytest.mark.asyncio
async def test_write_node_states_same_run_keeps_worst(conn):
    await _setup_node_d(conn)
    await write_node_states(conn, _NODE_D, [NodeState("a", "failed", 3, error="x")])
    await write_node_states(conn, _NODE_D, [NodeState("a", "computed", 3)])
    assert (await _node(conn, "a"))["state"] == "failed"
    await write_node_states(conn, _NODE_D, [NodeState("b", "waiting", 3)])
    await write_node_states(conn, _NODE_D, [NodeState("b", "not_run", 3)])
    assert (await _node(conn, "b"))["state"] == "not_run"


@pytest.mark.asyncio
async def test_write_node_states_same_run_same_batch_overrides(conn):
    await _setup_node_d(conn)
    await write_node_states(conn, _NODE_D, [NodeState("a", "failed", 1, batch_no=4, error="x")])
    await write_node_states(conn, _NODE_D, [NodeState("a", "computed", 1, batch_no=4)])
    assert (await _node(conn, "a"))["state"] == "computed"

    await write_node_states(conn, _NODE_D, [NodeState("b", "failed", 1, batch_no=4, error="y")])
    await write_node_states(conn, _NODE_D, [NodeState("b", "computed", 1, batch_no=5)])
    assert (await _node(conn, "b"))["state"] == "failed"


@pytest.mark.asyncio
async def test_write_node_states_newer_run_overrides(conn):
    await _setup_node_d(conn)
    await write_node_states(conn, _NODE_D, [NodeState("a", "failed", 1, error="cũ")])
    await write_node_states(conn, _NODE_D, [NodeState("a", "computed", 2)])
    row = await _node(conn, "a")
    assert (row["state"], row["run_no"], row["error"]) == ("computed", 2, None)
    await write_node_states(conn, _NODE_D, [NodeState("a", "failed", 1, error="muộn")])
    assert (await _node(conn, "a"))["state"] == "computed"


@pytest.mark.asyncio
async def test_write_node_states_empty_is_noop(conn):
    await _setup_node_d(conn)
    await write_node_states(conn, _NODE_D, [])


@pytest.mark.asyncio
async def test_safe_write_swallows_and_keeps_transaction_usable(conn):
    await _setup_node_d(conn)
    bad = [NodeState("a", "bogus", 1)]
    await safe_write_node_states(conn, _NODE_D, bad)
    assert await conn.fetchval("SELECT 1") == 1
    assert await _node(conn, "a") is None


@pytest.mark.asyncio
async def test_mark_batch_error(conn):
    d = dt.date(2026, 10, 23)
    await _ensure_member(conn, 1)
    await open_night(conn, d, dt.date(2026, 10, 24), alpha_ids=[1])
    await start_run(conn, d, kind="partial", build_id="b")
    await write_batch_plan(conn, d, 1, [BatchPlan(batch_no=0, alpha_ids=[1], node_ids=["n"], est_ram_gb=0.1)], build_id="b")
    await mark_batch(conn, d, 1, 0, "failed", error="OSError: hỏng")
    row = await conn.fetchrow("SELECT state, error FROM pool.night_batch WHERE session_d = $1", d)
    assert (row["state"], row["error"]) == ("failed", "OSError: hỏng")
    await mark_batch(conn, d, 1, 0, "failed")
    assert await conn.fetchval("SELECT error FROM pool.night_batch WHERE session_d = $1", d) == "OSError: hỏng"


@pytest.mark.asyncio
async def test_purge_node_states_keeps_30(conn):
    start = dt.date(2026, 1, 1)
    nights = [start + dt.timedelta(days=i) for i in range(31)]
    await _ensure_member(conn, 1)
    for d in nights:
        await open_night(conn, d, d + dt.timedelta(days=1), alpha_ids=[1])
        await start_run(conn, d, kind="partial", build_id="b")
        await write_node_states(conn, d, [NodeState("a", "computed", 1), NodeState("b", "computed", 1)])

    deleted = await purge_node_states(conn, keep_nights=30)

    assert deleted == 2
    kept = await conn.fetchval("SELECT count(DISTINCT session_d) FROM pool.night_node")
    assert kept == 30
    oldest = await conn.fetchval("SELECT min(session_d) FROM pool.night_node")
    assert oldest == nights[1]

