from __future__ import annotations

import datetime as dt
from itertools import accumulate
import json
import math
import statistics

TRADING_DAYS_PER_YEAR = 250
BOOK_SIZE_DEFAULT = 20_000_000.0

_RANKED = """
    WITH ranked AS (
        SELECT ar.*,
               CASE WHEN ar.rank_score IS NOT NULL THEN
                   row_number() OVER (PARTITION BY ar.session_d ORDER BY ar.rank_score DESC NULLS LAST, ar.alpha_id ASC)
               END AS rank_position
          FROM pool.alpha_ranking ar
         WHERE {where}
    )
"""

_LEADERBOARD = _RANKED.format(where="ar.session_d = $1") + """
    SELECT r.alpha_id, a.name AS alpha_name, u.username AS author,
           r.session_d, (r.session_d::timestamp AT TIME ZONE 'UTC') AS datetime,
           r.rank_position, r.rank_score, r.rank_status, r.backfilled_days
      FROM ranked r
      JOIN research.alpha a ON a.id = r.alpha_id
      LEFT JOIN auth.users u ON u.id = a.user_id
     WHERE ($2::bigint IS NULL OR a.user_id = $2)
       AND ($3::text IS NULL OR r.rank_status = $3)
     ORDER BY r.rank_score DESC NULLS LAST, r.alpha_id ASC
     LIMIT $4 OFFSET $5
"""

_LATEST_DAY = "SELECT max(session_d) FROM pool.alpha_ranking"

_HISTORY = _RANKED.format(
    where="($2::date IS NULL OR ar.session_d >= $2) AND ($3::date IS NULL OR ar.session_d <= $3)"
) + """
    SELECT (r.session_d::timestamp AT TIME ZONE 'UTC') AS datetime,
           r.rank_position, r.rank_score, r.rank_status
      FROM ranked r
     WHERE r.alpha_id = $1
     ORDER BY r.session_d ASC
     LIMIT $4 OFFSET $5
"""

_LEADERBOARD_COUNT = """
    SELECT count(*)
      FROM pool.alpha_ranking ar
      JOIN research.alpha a ON a.id = ar.alpha_id
     WHERE ar.session_d = $1
       AND ($2::bigint IS NULL OR a.user_id = $2)
       AND ($3::text IS NULL OR ar.rank_status = $3)
"""

_HISTORY_COUNT = """
    SELECT count(*)
      FROM pool.alpha_ranking ar
     WHERE ar.alpha_id = $1
       AND ($2::date IS NULL OR ar.session_d >= $2)
       AND ($3::date IS NULL OR ar.session_d <= $3)
"""

_SERIES = """
    SELECT trade_date, daily_pnl FROM pool.alpha_tracking
     WHERE alpha_id = $1 AND trade_date <= $2 AND daily_pnl IS NOT NULL
     ORDER BY trade_date ASC
"""

_TARGETS = """
    SELECT trade_date, holdings FROM pool.alpha_target
     WHERE alpha_id = $1 AND trade_date <= $2
     ORDER BY trade_date DESC LIMIT 2
"""

_WEIGHT_ASOF = """
    SELECT t.weight FROM pool.alpha_target t
      JOIN pool.night n ON n.trade_date = t.trade_date
     WHERE t.alpha_id = $1 AND n.session_d <= $2 AND t.weight IS NOT NULL
     ORDER BY t.trade_date DESC LIMIT 1
"""


def _trailing_sharpe(daily_pnl: list[float], window: int) -> float | None:
    if len(daily_pnl) < window:
        return None
    sample = daily_pnl[-window:]
    if len(sample) < 2:
        return None
    sd = statistics.stdev(sample)
    if sd == 0.0:
        return None
    return (statistics.fmean(sample) / sd) * math.sqrt(TRADING_DAYS_PER_YEAR)


def _drawdown(daily_pnl: list[float], book_size: float = BOOK_SIZE_DEFAULT) -> float:
    if not daily_pnl:
        return 0.0
    equity = list(accumulate(daily_pnl, initial=book_size))
    running_max = equity[1]
    worst = 0.0
    for value in equity[1:]:
        running_max = max(running_max, value)
        worst = min(worst, value - running_max)
    return worst / (0.5 * book_size)


def _holdings(v) -> dict[str, float]:
    if v is None:
        return {}
    v = json.loads(v) if isinstance(v, str) else v
    return {str(k): float(x) for k, x in v.items() if x is not None}


async def metrics_snapshot(conn, alpha_id: int, session_d: dt.date, rank_score, backfilled_days) -> dict:
    from app.services.universe_registry import pool_spec

    spec = pool_spec()
    rows = await conn.fetch(_SERIES, alpha_id, session_d)
    series = [float(r["daily_pnl"]) for r in rows]
    w = await conn.fetchval(_WEIGHT_ASOF, alpha_id, session_d)
    snapshot: dict = {
        "ir": None if rank_score is None else float(rank_score),
        "backfilled_days": int(backfilled_days or 0),
        "points": len(series),
        "weight_asof": None if w is None else float(w),
    }
    if rows and rows[-1]["trade_date"] == session_d:
        targets = await conn.fetch(_TARGETS, alpha_id, session_d)
        turnover = 0.0
        if targets and targets[0]["trade_date"] == session_d:
            today = _holdings(targets[0]["holdings"])
            prev = _holdings(targets[1]["holdings"]) if len(targets) > 1 else {}
            turnover = sum(abs(today.get(k, 0.0) - prev.get(k, 0.0)) for k in set(today) | set(prev)) / spec.book_size
        sharpe = _trailing_sharpe(series, spec.lookback_m)
        cumulative = sum(series)
        drawdown = _drawdown(series)
        if sharpe is not None or cumulative != 0.0 or drawdown != 0.0 or turnover != 0.0:
            snapshot["raw"] = {
                "sharpe": sharpe,
                "returns": cumulative,
                "drawdown": abs(drawdown),
                "turnover": turnover,
            }
    return snapshot


async def latest_ranking_day(conn) -> dt.date | None:
    return await conn.fetchval(_LATEST_DAY)


async def list_leaderboard(
    conn, *, day: dt.date, limit: int, offset: int,
    user_id: int | None = None, rank_status: str | None = None,
) -> list[dict]:
    rows = await conn.fetch(
        _LEADERBOARD, day, user_id, rank_status, limit, offset
    )
    out = []
    for r in rows:
        d = dict(r)
        d["metrics_snapshot"] = await metrics_snapshot(
            conn, d["alpha_id"], d.pop("session_d"), d["rank_score"], d.pop("backfilled_days")
        )
        out.append(d)
    return out


async def count_leaderboard(
    conn, *, day: dt.date,
    user_id: int | None = None, rank_status: str | None = None,
) -> int:
    return await conn.fetchval(_LEADERBOARD_COUNT, day, user_id, rank_status)


async def rank_history(
    conn, alpha_id: int, *, date_from: dt.date | None, date_to: dt.date | None,
    limit: int, offset: int,
) -> list[dict]:
    rows = await conn.fetch(_HISTORY, alpha_id, date_from, date_to, limit, offset)
    return [dict(r) for r in rows]


async def count_rank_history(
    conn, alpha_id: int, *,
    date_from: dt.date | None, date_to: dt.date | None,
) -> int:
    return await conn.fetchval(_HISTORY_COUNT, alpha_id, date_from, date_to)
