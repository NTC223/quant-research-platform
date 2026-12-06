from __future__ import annotations

import collections.abc
import datetime as dt
import json
from typing import Any

import polars as pl
import structlog

from app.pool.stops import StopParams

logger = structlog.get_logger()


async def write_mega_day(
    conn,
    trade_date: dt.date,
    run_row: dict[str, Any],
    target: dict[str, float],
    inputs: dict[int, int | None] | None = None,
) -> None:
    prev_td = await previous_trade_date(conn, trade_date)
    prev_target: dict[str, float] = {}
    if prev_td is not None:
        _, prev_target = await read_held_target(conn, prev_td)

    async with conn.transaction():
        await conn.execute(
            """
            INSERT INTO pool.mega_alpha_run (trade_date, method, filled_zero_days)
            VALUES ($1, $2, $3)
            ON CONFLICT (trade_date) DO UPDATE SET
                method = EXCLUDED.method,
                filled_zero_days = EXCLUDED.filled_zero_days,
                created_at = now()
            """,
            trade_date,
            str(run_row["method"]),
            int(run_row["filled_zero_days"]),
        )

        await conn.execute(
            "DELETE FROM pool.mega_alpha_target WHERE trade_date = $1",
            trade_date,
        )

        all_sec = sorted(set(target.keys()) | set(prev_target.keys()))
        if all_sec:
            target_rows = [(trade_date, sec, float(target.get(sec, 0.0))) for sec in all_sec]
            await conn.executemany(
                """
                INSERT INTO pool.mega_alpha_target (trade_date, security_id, target_dollar)
                VALUES ($1, $2, $3)
                """,
                target_rows,
            )

        if inputs is not None:
            await write_mega_inputs(conn, trade_date, inputs)


async def write_mega_inputs(
    conn, trade_date: dt.date, inputs: dict[int, int | None]
) -> None:
    async with conn.transaction():
        await conn.execute(
            "DELETE FROM pool.mega_alpha_input WHERE trade_date = $1",
            trade_date,
        )
        if inputs:
            rows = [
                (trade_date, int(aid), int(rid) if rid is not None else None)
                for aid, rid in inputs.items()
            ]
            await conn.executemany(
                """
                INSERT INTO pool.mega_alpha_input (trade_date, alpha_id, os_run_id)
                VALUES ($1, $2, $3)
                """,
                rows,
            )


async def read_mega_inputs(conn, trade_date: dt.date) -> dict[int, int | None]:
    rows = await conn.fetch(
        "SELECT alpha_id, os_run_id FROM pool.mega_alpha_input WHERE trade_date = $1",
        trade_date,
    )
    return {
        int(r["alpha_id"]): (int(r["os_run_id"]) if r["os_run_id"] is not None else None)
        for r in rows
    }


async def night_decision_time(conn, session_d: dt.date) -> dt.datetime | None:
    return await conn.fetchval(
        """
        SELECT created_at
          FROM pool.night_run
         WHERE session_d = $1 AND kind = 'finalize'
         ORDER BY run_no DESC, created_at DESC
         LIMIT 1
        """,
        session_d,
    )


async def night_build_id(conn, session_d: dt.date) -> str | None:
    return await conn.fetchval(
        """
        SELECT build_id
          FROM pool.night_run
         WHERE session_d = $1 AND kind = 'finalize'
         ORDER BY run_no DESC, created_at DESC
         LIMIT 1
        """,
        session_d,
    )


async def read_target(conn, trade_date: dt.date) -> dict[str, float]:
    rows = await conn.fetch(
        """
        SELECT security_id, target_dollar
        FROM pool.mega_alpha_target
        WHERE trade_date = $1
        """,
        trade_date,
    )
    return {r["security_id"]: float(r["target_dollar"]) for r in rows}


async def previous_trade_date(conn, trade_date: dt.date) -> dt.date | None:
    return await conn.fetchval(
        "SELECT max(trade_date) FROM pool.night WHERE trade_date < $1 AND state = 'closed'",
        trade_date,
    )


async def read_held_target(conn, trade_date: dt.date) -> tuple[dt.date | None, dict[str, float]]:
    held_td = await conn.fetchval(
        """
        SELECT max(trade_date) FROM pool.night
         WHERE trade_date <= $1 AND NOT held AND state = 'closed'
        """,
        trade_date,
    )
    if held_td is None:
        return (None, {})
    return (held_td, await read_target(conn, held_td))


async def read_weight_asof(conn, alpha_id: int, trade_date: dt.date) -> float | None:
    row = await conn.fetchval(
        "SELECT weight FROM pool.alpha_target"
        " WHERE alpha_id = $1 AND trade_date <= $2 AND weight IS NOT NULL"
        " ORDER BY trade_date DESC LIMIT 1",
        alpha_id,
        trade_date,
    )
    return None if row is None else float(row)


async def write_mega_tracking(conn, trade_date: dt.date, row: dict[str, Any]) -> None:
    await conn.execute(
        """
        INSERT INTO pool.mega_alpha_tracking (trade_date, daily_pnl)
        VALUES ($1, $2)
        ON CONFLICT (trade_date) DO UPDATE SET
            daily_pnl = EXCLUDED.daily_pnl
        """,
        trade_date,
        row.get("daily_pnl"),
    )


async def read_mega_returns(
    conn, start: dt.date, end: dt.date
) -> pl.DataFrame:
    from app.services.universe_registry import EQUITY_DIVISOR, pool_spec

    equity = EQUITY_DIVISOR * pool_spec().book_size
    rows = await conn.fetch(
        """
        SELECT trade_date, daily_pnl
        FROM pool.mega_alpha_tracking
        WHERE trade_date >= $1 AND trade_date <= $2 AND daily_pnl IS NOT NULL
        ORDER BY trade_date ASC
        """,
        start,
        end,
    )
    if not rows:
        return pl.DataFrame(
            {"date": [], "r": []},
            schema={"date": pl.Date, "r": pl.Float64},
        )
    dates = [r["trade_date"] for r in rows]
    returns = [float(r["daily_pnl"]) / equity for r in rows]
    return pl.DataFrame(
        {"date": dates, "r": returns},
        schema={"date": pl.Date, "r": pl.Float64},
    )


async def write_stop_params(
    conn, alpha_id: int, p: StopParams, admitted_on: dt.date
) -> None:
    async with conn.transaction():
        existing = await conn.fetchrow(
            """
            SELECT mu, sigma, tuw_alpha, beta, mu0, sigma0, delta, h, use_residual, frozen_at
              FROM pool.member
             WHERE alpha_id = $1 AND mu IS NOT NULL
            """,
            alpha_id,
        )
        if existing is not None:
            await conn.execute(
                """
                INSERT INTO pool.stop_param_history (
                    alpha_id, mu, sigma, tuw_alpha, beta, mu0, sigma0, delta, h, use_residual, frozen_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                """,
                alpha_id,
                existing["mu"],
                existing["sigma"],
                existing["tuw_alpha"],
                existing["beta"],
                existing["mu0"],
                existing["sigma0"],
                existing["delta"],
                existing["h"],
                existing["use_residual"],
                existing["frozen_at"],
            )

        await conn.execute(
            """
            INSERT INTO pool.member (
                alpha_id, mu, sigma, tuw_alpha, beta, mu0, sigma0, delta, h, use_residual, admitted_on, frozen_at
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, clock_timestamp())
            ON CONFLICT (alpha_id) DO UPDATE SET
                mu = EXCLUDED.mu,
                sigma = EXCLUDED.sigma,
                tuw_alpha = EXCLUDED.tuw_alpha,
                beta = EXCLUDED.beta,
                mu0 = EXCLUDED.mu0,
                sigma0 = EXCLUDED.sigma0,
                delta = EXCLUDED.delta,
                h = EXCLUDED.h,
                use_residual = EXCLUDED.use_residual,
                frozen_at = EXCLUDED.frozen_at
            """,
            alpha_id,
            float(p.mu) if p.mu is not None else None,
            float(p.sigma) if p.sigma is not None else None,
            float(p.tuw_alpha) if p.tuw_alpha is not None else None,
            float(p.beta) if p.beta is not None else None,
            float(p.mu0) if p.mu0 is not None else None,
            float(p.sigma0) if p.sigma0 is not None else None,
            float(p.delta) if p.delta is not None else None,
            float(p.h) if p.h is not None else None,
            bool(p.use_residual) if p.use_residual is not None else None,
            admitted_on,
        )


async def read_stop_params(
    conn, ids: list[int] | set[int] | collections.abc.Iterable[int]
) -> dict[int, StopParams]:
    id_list = list(ids)
    if not id_list:
        return {}
    rows = await conn.fetch(
        """
        SELECT alpha_id, mu, sigma, tuw_alpha, beta, mu0, sigma0, delta, h, use_residual
        FROM pool.member
        WHERE alpha_id = ANY($1) AND mu IS NOT NULL -- mu IS NOT NULL: bỏ qua stub member (admit_stage3 ghi mu NULL) để mega_cli backfill
        """,
        id_list,
    )
    out: dict[int, StopParams] = {}
    for r in rows:
        out[r["alpha_id"]] = StopParams(
            mu=float(r["mu"]) if r["mu"] is not None else 0.0,
            sigma=float(r["sigma"]) if r["sigma"] is not None else 0.0,
            tuw_alpha=float(r["tuw_alpha"]) if r["tuw_alpha"] is not None else 0.0,
            beta=float(r["beta"]) if r["beta"] is not None else 0.0,
            mu0=float(r["mu0"]) if r["mu0"] is not None else 0.0,
            sigma0=float(r["sigma0"]) if r["sigma0"] is not None else 0.0,
            delta=float(r["delta"]) if r["delta"] is not None else 0.0,
            h=float(r["h"]) if r["h"] is not None else 0.0,
            use_residual=bool(r["use_residual"]) if r["use_residual"] is not None else False,
        )
    return out


async def write_cusum(
    conn, alpha_id: int, trade_date: dt.date, s: float
) -> None:
    await conn.execute(
        """
        INSERT INTO pool.alpha_cusum (alpha_id, trade_date, s)
        VALUES ($1, $2, $3)
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET
            s = EXCLUDED.s
        """,
        alpha_id,
        trade_date,
        float(s),
    )


async def delete_cusum_from(conn, alpha_id: int, from_date: dt.date) -> None:
    await conn.execute(
        "DELETE FROM pool.alpha_cusum WHERE alpha_id = $1 AND trade_date >= $2",
        alpha_id,
        from_date,
    )


async def read_last_cusum(
    conn, ids: list[int] | set[int] | collections.abc.Iterable[int], before: dt.date
) -> dict[int, float]:
    id_list = list(ids)
    if not id_list:
        return {}
    rows = await conn.fetch(
        """
        SELECT DISTINCT ON (alpha_id) alpha_id, s
        FROM pool.alpha_cusum
        WHERE alpha_id = ANY($1) AND trade_date < $2
        ORDER BY alpha_id, trade_date DESC
        """,
        id_list,
        before,
    )
    return {r["alpha_id"]: float(r["s"]) for r in rows}


async def write_stop(
    conn, alpha_id: int, rule: str, detail: dict[str, Any], left_on: dt.date | None = None
) -> None:
    reason = {**detail, "stage": "pool", "rule": rule}
    await conn.execute(
        """
        UPDATE pool.member
        SET left_on = COALESCE($3::date, (now() AT TIME ZONE 'America/New_York')::date),
            left_reason = $2
        WHERE alpha_id = $1 AND left_on IS NULL
        """,
        alpha_id,
        reason,
        left_on,
    )
