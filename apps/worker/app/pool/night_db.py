from __future__ import annotations

from collections.abc import Iterable
from contextlib import asynccontextmanager
import datetime as dt
import json
import logging
from typing import Any

import structlog

from app.pool.batch_plan import BatchPlan
from app.pool.node_state import NodeState, merge_states

logger = structlog.get_logger()
stdlib_logger = logging.getLogger(__name__)

NIGHT_LOCK_BASE: int = 8_100_100

BATCH_VALID_STATES = frozenset({"planned", "done", "failed", "abandoned"})
NIGHT_VALID_STATES = frozenset({"open", "finalizing", "closed"})


def _session_to_int(session_d: dt.date | dt.datetime | str | int) -> int:
    if isinstance(session_d, dt.datetime):
        session_d = session_d.date()
    if isinstance(session_d, dt.date):
        return int(session_d.strftime("%Y%m%d"))
    if isinstance(session_d, str):
        cleaned = session_d.replace("-", "").strip()
        if cleaned.isdigit() and len(cleaned) == 8:
            return int(cleaned)
        try:
            return int(dt.date.fromisoformat(session_d).strftime("%Y%m%d"))
        except Exception:
            return abs(hash(session_d)) % (10**8)
    return int(session_d)


@asynccontextmanager
async def night_lock(conn, session_d: dt.date | dt.datetime | str | int):
    key = _session_to_int(session_d)
    await conn.execute("SELECT pg_advisory_lock($1::int, $2::int)", NIGHT_LOCK_BASE, key)
    try:
        yield
    finally:
        await conn.execute("SELECT pg_advisory_unlock($1::int, $2::int)", NIGHT_LOCK_BASE, key)


class NightRow(dict):
    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError:
            raise AttributeError(f"'NightRow' object has no attribute '{name}'")


_NIGHT_SELECT = """
    SELECT n.session_d, n.trade_date, n.state, n.held, n.held_reason, n.filled_fields, n.timings,
           n.finalized_late, n.updated_at,
           coalesce((SELECT array_agg(na.alpha_id ORDER BY na.alpha_id) FROM pool.night_alpha na
                      WHERE na.session_d = n.session_d), '{}'::bigint[]) AS alpha_ids,
           coalesce((SELECT jsonb_object_agg(na.alpha_id::text, na.skipped_est_ram_gb) FROM pool.night_alpha na
                      WHERE na.session_d = n.session_d AND na.skipped_est_ram_gb IS NOT NULL), '{}'::jsonb)
               AS skipped_alphas,
           (SELECT count(*) FROM pool.night_run r WHERE r.session_d = n.session_d AND r.kind = 'partial')::int
               AS partial_runs,
           coalesce(
               (SELECT r.build_id FROM pool.night_run r
                 WHERE r.session_d = n.session_d AND r.kind = 'finalize' AND r.build_id IS NOT NULL
                 ORDER BY r.run_no DESC LIMIT 1),
               (SELECT r.build_id FROM pool.night_run r
                 WHERE r.session_d = n.session_d AND r.build_id IS NOT NULL
                 ORDER BY r.run_no DESC LIMIT 1)
           ) AS data_build_id
      FROM pool.night n
"""


def _format_night_row(row) -> NightRow | None:
    if row is None:
        return None
    d = dict(row)
    if isinstance(d.get("filled_fields"), str):
        try:
            d["filled_fields"] = json.loads(d["filled_fields"])
        except Exception:
            pass
    if isinstance(d.get("timings"), str):
        try:
            d["timings"] = json.loads(d["timings"])
        except Exception:
            pass
    if isinstance(d.get("skipped_alphas"), str):
        try:
            d["skipped_alphas"] = json.loads(d["skipped_alphas"])
        except Exception:
            d["skipped_alphas"] = {}
    elif d.get("skipped_alphas") is None:
        d["skipped_alphas"] = {}
    if d.get("alpha_ids") is not None:
        d["alpha_ids"] = [int(x) for x in d["alpha_ids"]]
    return NightRow(d)


async def get_night(conn, session_d: dt.date) -> NightRow | None:
    row = await conn.fetchrow(_NIGHT_SELECT + " WHERE n.session_d = $1", session_d)
    return _format_night_row(row)


async def night_alpha_ids(conn, session_d: dt.date) -> list[int]:
    rows = await conn.fetch(
        "SELECT alpha_id FROM pool.night_alpha WHERE session_d = $1 ORDER BY alpha_id", session_d
    )
    return [int(r["alpha_id"]) for r in rows]


async def skipped_alphas(conn, session_d: dt.date) -> dict[int, float]:
    rows = await conn.fetch(
        """
        SELECT alpha_id, skipped_est_ram_gb FROM pool.night_alpha
         WHERE session_d = $1 AND skipped_est_ram_gb IS NOT NULL ORDER BY alpha_id
        """,
        session_d,
    )
    return {int(r["alpha_id"]): float(r["skipped_est_ram_gb"]) for r in rows}


async def finalize_build_id(conn, session_d: dt.date) -> str | None:
    return await conn.fetchval(
        """
        SELECT build_id FROM pool.night_run
         WHERE session_d = $1 AND kind = 'finalize'
         ORDER BY run_no DESC LIMIT 1
        """,
        session_d,
    )


async def finalize_run_no(conn, session_d: dt.date) -> int | None:
    val = await conn.fetchval(
        "SELECT max(run_no) FROM pool.night_run WHERE session_d = $1 AND kind = 'finalize'", session_d
    )
    return int(val) if val is not None else None


async def _insert_night(conn, session_d: dt.date, target: dt.date, state: str, alpha_ids: list[int] | None) -> None:
    if alpha_ids is None:
        rows = await conn.fetch(
            "SELECT alpha_id AS id FROM pool.member WHERE left_on IS NULL ORDER BY alpha_id"
        )
        alpha_ids = [int(r["id"]) for r in rows]
    else:
        alpha_ids = [int(x) for x in alpha_ids]

    inserted = await conn.fetchval(
        """
        INSERT INTO pool.night (session_d, trade_date, state)
        VALUES ($1, $2, $3)
        ON CONFLICT (session_d) DO NOTHING
        RETURNING session_d
        """,
        session_d,
        target,
        state,
    )
    if inserted is not None and alpha_ids:
        await conn.execute(
            """
            INSERT INTO pool.night_alpha (session_d, alpha_id)
            SELECT $1, unnest($2::bigint[])
            ON CONFLICT DO NOTHING
            """,
            session_d,
            alpha_ids,
        )


async def open_night(
    conn,
    session_d: dt.date,
    target: dt.date,
    alpha_ids: list[int] | None = None,
) -> NightRow:
    existing = await get_night(conn, session_d)
    if existing is not None:
        return existing

    await _insert_night(conn, session_d, target, "open", alpha_ids)
    res = await get_night(conn, session_d)
    assert res is not None, f"Không thể lấy bản ghi pool.night sau khi insert {session_d}"
    return res


async def begin_finalize(
    conn,
    session_d: dt.date,
    target: dt.date | None = None,
    alpha_ids: list[int] | None = None,
) -> NightRow:
    existing = await get_night(conn, session_d)
    if existing is not None and existing.state == "closed":
        return existing

    if existing is None:
        if target is None:
            raise ValueError(f"Phiên {session_d} chưa tồn tại, cần truyền target để begin_finalize")
        await _insert_night(conn, session_d, target, "finalizing", alpha_ids)
    await conn.execute(
        """
        UPDATE pool.night
           SET state = 'finalizing',
               updated_at = now()
         WHERE session_d = $1
           AND state != 'closed'
        """,
        session_d,
    )

    await conn.execute(
        """
        UPDATE pool.night_batch
           SET state = 'abandoned',
               finished_at = now()
         WHERE session_d = $1
           AND state = 'planned'
        """,
        session_d,
    )

    res = await get_night(conn, session_d)
    assert res is not None
    return res


async def start_run(conn, session_d: dt.date, *, kind: str, build_id: str | None = None) -> int:
    if kind not in ("partial", "finalize"):
        raise ValueError(f"kind không hợp lệ: {kind}")
    val = await conn.fetchval(
        """
        INSERT INTO pool.night_run (session_d, run_no, kind, build_id)
        SELECT $1, coalesce(max(run_no), 0) + 1, $2, $3
          FROM pool.night_run WHERE session_d = $1
        RETURNING run_no
        """,
        session_d,
        kind,
        build_id,
    )
    return int(val)


async def close_night(
    conn,
    session_d: dt.date,
    *,
    held: bool = False,
    held_reason: str | None = None,
    data_build_id: str | None = None,
    filled_fields: dict | None = None,
    timings: dict | None = None,
    finalized_late: bool = False,
) -> None:
    filled_val = json.loads(filled_fields) if isinstance(filled_fields, str) else filled_fields
    timings_val = json.loads(timings) if isinstance(timings, str) else timings

    await conn.execute(
        """
        UPDATE pool.night
           SET state = 'closed',
               held = $2,
               held_reason = $3,
               filled_fields = COALESCE($4::jsonb, filled_fields),
               timings = COALESCE($5::jsonb, timings),
               finalized_late = $6,
               updated_at = now()
         WHERE session_d = $1
        """,
        session_d,
        held,
        held_reason,
        filled_val,
        timings_val,
        finalized_late,
    )
    if data_build_id is not None:
        run_no = await finalize_run_no(conn, session_d)
        if run_no is None:
            await start_run(conn, session_d, kind="finalize", build_id=data_build_id)
        else:
            await conn.execute(
                """
                UPDATE pool.night_run SET build_id = COALESCE(build_id, $3)
                 WHERE session_d = $1 AND run_no = $2
                """,
                session_d,
                run_no,
                data_build_id,
            )


async def bump_partial(
    conn,
    session_d: dt.date,
    data_build_id: str | None = None,
) -> int:
    night = await get_night(conn, session_d)
    if night is None:
        raise ValueError(f"Không tìm thấy phiên {session_d} để bump_partial")
    if night.state != "open":
        raise RuntimeError(
            f"Phiên {session_d} không ở trạng thái 'open' (hiện tại: {night.state}), không thể bump_partial"
        )
    if data_build_id is not None:
        await conn.execute(
            """
            UPDATE pool.night_run SET build_id = COALESCE(build_id, $2)
             WHERE session_d = $1
               AND run_no = (SELECT max(run_no) FROM pool.night_run WHERE session_d = $1 AND kind = 'partial')
            """,
            session_d,
            data_build_id,
        )
    await conn.execute("UPDATE pool.night SET updated_at = now() WHERE session_d = $1", session_d)
    return int(
        await conn.fetchval(
            "SELECT count(*) FROM pool.night_run WHERE session_d = $1 AND kind = 'partial'", session_d
        )
    )


async def next_run_no(
    conn,
    session_d: dt.date,
    partial_runs: int | None = 0,
) -> int:
    val = await conn.fetchval(
        "SELECT coalesce(max(run_no), 0) + 1 FROM pool.night_run WHERE session_d = $1",
        session_d,
    )
    return int(val)


async def write_batch_plan(
    conn,
    session_d: dt.date,
    run_no: int,
    batches: list[BatchPlan],
    build_id: str | None = None,
) -> None:
    if build_id is not None:
        await conn.execute(
            "UPDATE pool.night_run SET build_id = COALESCE(build_id, $3) WHERE session_d = $1 AND run_no = $2",
            session_d,
            int(run_no),
            str(build_id),
        )

    for b in batches:
        alpha_ids = [int(x) for x in b.alpha_ids]
        node_ids = [str(x) for x in b.node_ids]
        tail_rows_json = json.dumps(b.tail_rows or {})
        await conn.execute(
            """
            INSERT INTO pool.night_batch (
                session_d, run_no, batch_no, est_ram_gb, tail_rows, state
            ) VALUES ($1, $2, $3, $4, $5::text::jsonb, 'planned')
            ON CONFLICT (session_d, run_no, batch_no) DO UPDATE
                SET est_ram_gb = EXCLUDED.est_ram_gb,
                    tail_rows = EXCLUDED.tail_rows,
                    state = EXCLUDED.state
            """,
            session_d,
            int(run_no),
            int(b.batch_no),
            float(b.est_ram_gb),
            tail_rows_json,
        )
        for table in ("night_batch_alpha", "night_batch_node"):
            await conn.execute(
                f"DELETE FROM pool.{table} WHERE session_d = $1 AND run_no = $2 AND batch_no = $3",
                session_d,
                int(run_no),
                int(b.batch_no),
            )
        await conn.execute(
            """
            INSERT INTO pool.night_batch_alpha (session_d, run_no, batch_no, alpha_id)
            SELECT $1, $2, $3, unnest($4::bigint[])
            """,
            session_d,
            int(run_no),
            int(b.batch_no),
            alpha_ids,
        )
        await conn.execute(
            """
            INSERT INTO pool.night_batch_node (session_d, run_no, batch_no, node_id)
            SELECT DISTINCT $1::date, $2::int, $3::int, unnest($4::text[])
            """,
            session_d,
            int(run_no),
            int(b.batch_no),
            node_ids,
        )


async def read_batch_plan(
    conn,
    session_d: dt.date,
    run_no: int,
) -> list[BatchPlan]:
    rows = await conn.fetch(
        """
        SELECT b.batch_no, b.est_ram_gb, b.tail_rows,
               coalesce((SELECT array_agg(ba.alpha_id ORDER BY ba.alpha_id) FROM pool.night_batch_alpha ba
                          WHERE ba.session_d = b.session_d AND ba.run_no = b.run_no AND ba.batch_no = b.batch_no),
                        '{}'::bigint[]) AS alpha_ids,
               coalesce((SELECT array_agg(bn.node_id ORDER BY bn.node_id) FROM pool.night_batch_node bn
                          WHERE bn.session_d = b.session_d AND bn.run_no = b.run_no AND bn.batch_no = b.batch_no),
                        '{}'::text[]) AS node_ids
          FROM pool.night_batch b
         WHERE b.session_d = $1 AND b.run_no = $2
         ORDER BY b.batch_no ASC
        """,
        session_d,
        int(run_no),
    )
    result: list[BatchPlan] = []
    for r in rows:
        raw_tr = r.get("tail_rows") if hasattr(r, "get") else r["tail_rows"]
        if isinstance(raw_tr, str):
            try:
                raw_tr = json.loads(raw_tr)
            except Exception:
                raw_tr = {}
        elif raw_tr is None:
            raw_tr = {}
        tr = {str(k): int(v) for k, v in raw_tr.items()}
        result.append(
            BatchPlan(
                batch_no=int(r["batch_no"]),
                alpha_ids=[int(x) for x in r["alpha_ids"]],
                node_ids=[str(x) for x in r["node_ids"]],
                est_ram_gb=float(r["est_ram_gb"]),
                tail_rows=tr,
            )
        )
    return result


async def record_skipped_alphas(
    conn,
    session_d: dt.date,
    skipped: dict[int, float] | dict[str, float],
) -> None:
    if not skipped:
        return
    ids = [int(k) for k in skipped]
    vals = [float(v) for v in skipped.values()]
    await conn.execute(
        """
        UPDATE pool.night_alpha na
           SET skipped_est_ram_gb = u.gb
          FROM unnest($2::bigint[], $3::float8[]) AS u(alpha_id, gb)
         WHERE na.session_d = $1 AND na.alpha_id = u.alpha_id
        """,
        session_d,
        ids,
        vals,
    )
    await conn.execute("UPDATE pool.night SET updated_at = now() WHERE session_d = $1", session_d)


async def mark_batch(
    conn,
    session_d: dt.date,
    run_no: int,
    batch_no: int,
    state: str,
    drafts_written: int | None = None,
    finished_at: dt.datetime | None = None,
    error: str | None = None,
) -> None:
    if state not in BATCH_VALID_STATES:
        raise ValueError(f"Trạng thái lô không hợp lệ: {state}. Cho phép: {sorted(BATCH_VALID_STATES)}")

    await conn.execute(
        """
        UPDATE pool.night_batch
           SET state = $4,
               drafts_written = COALESCE($5, drafts_written),
               finished_at = COALESCE($6, finished_at, now()),
               error = COALESCE($7, error)
         WHERE session_d = $1
           AND run_no = $2
           AND batch_no = $3
        """,
        session_d,
        int(run_no),
        int(batch_no),
        state,
        drafts_written,
        finished_at,
        error,
    )


async def write_node_states(conn, session_d: dt.date, states: Iterable[NodeState]) -> None:
    merged = merge_states(states)
    if not merged:
        return
    rows = list(merged.values())
    await conn.execute(
        """
        INSERT INTO pool.night_node
               (session_d, node_id, state, waiting_on, error, run_no, batch_no, updated_at)
        SELECT $1, u.node_id, u.state, u.waiting_on::jsonb, u.error, u.run_no, u.batch_no, now()
          FROM unnest($2::text[], $3::text[], $4::text[], $5::text[], $6::int[], $7::int[])
               AS u(node_id, state, waiting_on, error, run_no, batch_no)
        ON CONFLICT (session_d, node_id) DO UPDATE
           SET state = EXCLUDED.state,
               waiting_on = EXCLUDED.waiting_on,
               error = EXCLUDED.error,
               run_no = EXCLUDED.run_no,
               batch_no = EXCLUDED.batch_no,
               updated_at = EXCLUDED.updated_at
         WHERE EXCLUDED.run_no > night_node.run_no
            OR (EXCLUDED.run_no = night_node.run_no
                AND (
                    EXCLUDED.batch_no = night_node.batch_no
                    OR CASE EXCLUDED.state WHEN 'computed' THEN 0 WHEN 'waiting' THEN 1 WHEN 'not_run' THEN 2 ELSE 3 END
                     > CASE night_node.state WHEN 'computed' THEN 0 WHEN 'waiting' THEN 1 WHEN 'not_run' THEN 2 ELSE 3 END
                ))
        """,
        session_d,
        [r.node_id for r in rows],
        [r.state for r in rows],
        [json.dumps(r.waiting_on, ensure_ascii=False) for r in rows],
        [r.error for r in rows],
        [int(r.run_no) for r in rows],
        [r.batch_no for r in rows],
    )


async def safe_write_node_states(conn, session_d: dt.date, states: Iterable[NodeState]) -> None:
    try:
        async with conn.transaction():
            await write_node_states(conn, session_d, states)
    except Exception as exc:
        logger.warning("night_db.write_node_states_failed", session_d=str(session_d), error=str(exc))


async def purge_node_states(conn, keep_nights: int = 30) -> int:
    status = await conn.execute(
        """
        DELETE FROM pool.night_node
         WHERE session_d NOT IN (
               SELECT session_d FROM pool.night ORDER BY session_d DESC LIMIT $1
         )
        """,
        int(keep_nights),
    )
    return int(status.split()[-1])
