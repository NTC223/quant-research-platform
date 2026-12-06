from __future__ import annotations

import datetime as dt
from typing import Any

import asyncpg

MAX_NIGHTS = 30


async def list_nights(conn: asyncpg.Connection) -> list[asyncpg.Record]:
    return await conn.fetch(
        "SELECT session_d, state FROM pool.night ORDER BY session_d DESC LIMIT $1",
        MAX_NIGHTS,
    )


async def get_night(conn: asyncpg.Connection, session_d: dt.date) -> asyncpg.Record | None:
    return await conn.fetchrow(
        """
        SELECT n.session_d, n.state, n.held, n.held_reason, n.updated_at,
               coalesce((SELECT array_agg(na.alpha_id ORDER BY na.alpha_id) FROM pool.night_alpha na
                          WHERE na.session_d = n.session_d), '{}'::bigint[]) AS alpha_ids,
               (SELECT count(*) FILTER (WHERE r.kind = 'partial') FROM pool.night_run r
                 WHERE r.session_d = n.session_d)::int AS partial_runs,
               coalesce((SELECT jsonb_object_agg(na.alpha_id::text, na.skipped_est_ram_gb) FROM pool.night_alpha na
                          WHERE na.session_d = n.session_d AND na.skipped_est_ram_gb IS NOT NULL), '{}'::jsonb)
                   AS skipped_alphas
          FROM pool.night n
         WHERE n.session_d = $1
        """,
        session_d,
    )


async def load_alpha_rows(conn: asyncpg.Connection, alpha_ids: list[int]) -> list[dict[str, Any]]:
    rows = await conn.fetch(
        """
        SELECT a.id, a.expression, a.compiled_artifact, a.name
          FROM research.alpha a
         WHERE a.id = ANY($1::bigint[])
         ORDER BY a.id ASC
        """,
        alpha_ids,
    )
    result = []
    for r in rows:
        expr = r["expression"] or ""
        if not expr:
            code = {}
        else:
            code = r["compiled_artifact"]
            if isinstance(code, str):
                import json
                code = json.loads(code)
        result.append({
            "id": r["id"],
            "name": r["name"],
            "code": code,
        })
    return result


async def node_states(conn: asyncpg.Connection, session_d: dt.date) -> dict[str, dict[str, Any]]:
    rows = await conn.fetch(
        """
        SELECT node_id, state, waiting_on, error, run_no, batch_no, updated_at
          FROM pool.night_node
         WHERE session_d = $1
        """,
        session_d,
    )
    return {r["node_id"]: dict(r) for r in rows}


async def batches(conn: asyncpg.Connection, session_d: dt.date) -> list[asyncpg.Record]:
    return await conn.fetch(
        """
        SELECT run_no, batch_no, state, error
          FROM pool.night_batch
         WHERE session_d = $1
         ORDER BY run_no ASC, batch_no ASC
        """,
        session_d,
    )
