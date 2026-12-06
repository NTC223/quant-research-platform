from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class MemberRow:
    alpha_id: int
    admitted_on: dt.date
    frozen_at: dt.datetime
    left_on: dt.date | None = None
    left_reason: dict[str, Any] | None = None
    mu: float | None = None
    sigma: float | None = None
    tuw_alpha: float | None = None
    beta: float | None = None
    mu0: float | None = None
    sigma0: float | None = None
    delta: float | None = None
    h: float | None = None
    use_residual: bool | None = None


async def live_alpha_ids(conn, *, on: dt.date | None = None) -> list[int]:
    if on is not None:
        rows = await conn.fetch(
            """
            SELECT alpha_id
            FROM pool.member
            WHERE admitted_on <= $1 AND (left_on IS NULL OR left_on > $1)
            ORDER BY alpha_id ASC
            """,
            on,
        )
    else:
        rows = await conn.fetch(
            """
            SELECT alpha_id
            FROM pool.member
            WHERE left_on IS NULL
            ORDER BY alpha_id ASC
            """
        )
    return [int(r["alpha_id"]) for r in rows]


async def leave(conn, alpha_id: int, *, on: dt.date | None = None, reason: dict[str, Any]) -> bool:
    row = await conn.fetchval(
        """
        UPDATE pool.member
        SET left_on = COALESCE($2::date, (now() AT TIME ZONE 'America/New_York')::date), left_reason = $3
        WHERE alpha_id = $1 AND left_on IS NULL
        RETURNING alpha_id
        """,
        alpha_id,
        on,
        reason,
    )
    return row is not None


async def get_member(conn, alpha_id: int) -> MemberRow | None:
    r = await conn.fetchrow(
        """
        SELECT alpha_id, admitted_on, frozen_at, left_on, left_reason,
               mu, sigma, tuw_alpha, beta, mu0, sigma0, delta, h, use_residual
        FROM pool.member
        WHERE alpha_id = $1
        """,
        alpha_id,
    )
    if r is None:
        return None
    return MemberRow(
        alpha_id=r["alpha_id"],
        admitted_on=r["admitted_on"],
        frozen_at=r["frozen_at"],
        left_on=r["left_on"],
        left_reason=r["left_reason"],
        mu=r["mu"],
        sigma=r["sigma"],
        tuw_alpha=r["tuw_alpha"],
        beta=r["beta"],
        mu0=r["mu0"],
        sigma0=r["sigma0"],
        delta=r["delta"],
        h=r["h"],
        use_residual=r["use_residual"],
    )
