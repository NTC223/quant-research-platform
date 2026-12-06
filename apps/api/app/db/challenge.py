from __future__ import annotations

from decimal import Decimal

import app.services.challenge_points as cp_service
from app.services.challenge_points import PointsConfigError


def load_points_config(*args, **kwargs):
    return cp_service.load_points_config(*args, **kwargs)


async def user_points_summary(conn, user_id: int) -> tuple[int, list[dict]]:
    total = await conn.fetchval(
        """
        select coalesce(sum(round(points_raw)::int), 0)
        from challenge_points
        where user_id = $1
        """,
        user_id,
    )
    rows = await conn.fetch(
        """
        select
            et_date,
            sum(round(points_raw)::int)::int as points
        from challenge_points
        where user_id = $1
        group by et_date
        order by et_date desc
        """,
        user_id,
    )
    return int(total), [dict(r) for r in rows]


async def submitted_alpha_counts(conn, user_ids: list[int]) -> dict[int, int]:
    if not user_ids:
        return {}
    rows = await conn.fetch(
        """
        select a.user_id, count(distinct s.alpha_id)::int as n
        from research.alpha_submission s
        join research.alpha a on a.id = s.alpha_id
        where a.user_id = any($1::bigint[])
        group by a.user_id
        """,
        user_ids,
    )
    return {int(r["user_id"]): int(r["n"]) for r in rows}


async def user_rank(conn, user_id: int) -> int | None:
    row = await conn.fetchrow(
        """
        with user_totals as (
            select user_id, sum(round(points_raw)::int)::int as total
            from challenge_points
            group by user_id
        ),
        ranked as (
            select user_id, rank() over (order by total desc) as rank from user_totals
        )
        select rank from ranked where user_id = $1
        """,
        user_id,
    )
    return int(row["rank"]) if row else None


async def user_ledger(conn, user_id: int, limit: int, offset: int) -> list[dict]:
    rows = await conn.fetch(
        """
        select
            null::bigint as alpha_id,
            null::text as alpha_name,
            cp.et_date,
            round(cp.points_raw)::int as points_awarded,
            cp.points_raw::float as points_raw,
            cp.formula_version,
            cp.created_at
        from challenge_points cp
        where cp.user_id = $1
        order by cp.et_date desc
        limit $2 offset $3
        """,
        user_id,
        limit,
        offset,
    )
    return [dict(r) for r in rows]


async def leaderboard(conn, limit: int, offset: int) -> tuple[list[dict], int]:
    rows = await conn.fetch(
        """
        with user_totals as (
            select
                cp.user_id,
                u.username,
                sum(round(cp.points_raw)::int)::int as total
            from challenge_points cp
            join users u on u.id = cp.user_id
            group by cp.user_id, u.username
        ),
        ranked as (
            select
                user_id,
                username,
                total,
                rank() over (order by total desc) as rank
            from user_totals
        )
        select rank, user_id, username, total
        from ranked
        order by rank, user_id
        limit $1 offset $2
        """,
        limit,
        offset,
    )
    total_users = await conn.fetchval(
        """
        select count(distinct user_id)
        from challenge_points
        """
    )
    cfg = load_points_config()
    alpha_counts = await submitted_alpha_counts(conn, [int(r["user_id"]) for r in rows])
    items = [
        {
            "rank": int(r["rank"]),
            "user_id": int(r["user_id"]),
            "username": r["username"],
            "total": int(r["total"]),
            "level": cp_service.level_for(int(r["total"]), cfg.levels),
            "alpha_count": alpha_counts.get(int(r["user_id"]), 0),
        }
        for r in rows
    ]
    return items, int(total_users or 0)


async def user_level(conn, user_id: int) -> str:
    total, _ = await user_points_summary(conn, user_id)
    cfg = load_points_config()
    return cp_service.level_for(total, cfg.levels)

