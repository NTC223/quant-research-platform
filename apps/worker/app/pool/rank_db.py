from __future__ import annotations

import datetime as dt
from typing import Any

import structlog

from app.pool.ranking import AlphaMetric, RankRow
from app.services.universe_registry import UnknownUniverseError, get_universe, pool_spec

logger = structlog.get_logger()

_SELECT_LIVE = """
    SELECT a.id, a.settings, a.settings->>'universe' AS universe
      FROM research.alpha a
      JOIN pool.member m ON m.alpha_id = a.id
     WHERE m.admitted_on <= $1
       AND (m.left_on IS NULL OR m.left_on > $1)
"""

_UPSERT_RANK = """
    INSERT INTO pool.alpha_ranking
        (alpha_id, session_d, rank_score, rank_status, backfilled_days)
    VALUES ($1, $2, $3, $4, $5)
    ON CONFLICT (alpha_id, session_d) DO UPDATE
        SET rank_score = EXCLUDED.rank_score,
            rank_status = EXCLUDED.rank_status,
            backfilled_days = EXCLUDED.backfilled_days
"""


async def read_pool_metrics(
    conn, run_date: dt.date
) -> tuple[list[AlphaMetric], dict[int, int], dict[int, Any]]:
    from app.db.pnl import alpha_daily_metrics

    metrics: list[AlphaMetric] = []
    windows: dict[int, int] = {}
    weights: dict[int, Any] = {}

    for row in await conn.fetch(_SELECT_LIVE, run_date):
        vid = int(row["id"])
        try:
            spec = get_universe(row["universe"]) if row["universe"] else None
        except UnknownUniverseError:
            spec = None
        if spec is None:
            logger.warning("rank.skip_unknown_universe", alpha_id=vid)
            continue

        windows[vid] = pool_spec().lookback_m
        weights[vid] = {}
        metrics.append(await alpha_daily_metrics(conn, vid, run_date))
    return metrics, windows, weights


async def write_ranking(
    conn,
    run_date: dt.date,
    rows: list[RankRow],
    metrics: list[AlphaMetric],
    weights_or_weight_asof: Any = None,
    weight_asof: dict[int, float | None] | None = None,
) -> None:
    async with conn.transaction():
        for row in rows:
            meta = row.snapshot if isinstance(row.snapshot, dict) else {}
            await conn.execute(
                _UPSERT_RANK,
                row.alpha_id,
                run_date,
                row.rank_score,
                row.rank_status,
                int(meta.get("backfilled_days", 0) or 0),
            )


async def read_weights_asof(conn, alpha_ids: list[int], run_date: dt.date) -> dict[int, float | None]:
    out: dict[int, float | None] = {}
    for aid in alpha_ids:
        val = await conn.fetchval(
            """
            SELECT t.weight FROM pool.alpha_target t
              JOIN pool.night n ON n.trade_date = t.trade_date
             WHERE t.alpha_id = $1 AND n.session_d <= $2 AND t.weight IS NOT NULL
             ORDER BY t.trade_date DESC LIMIT 1
            """,
            aid,
            run_date,
        )
        out[aid] = None if val is None else float(val)
    return out


async def read_weight_history(
    conn, alpha_ids: list[int], run_date: dt.date
) -> dict[int, dict[dt.date, float]]:
    rows = await conn.fetch(
        """
        SELECT t.alpha_id, n.session_d AS day, t.weight
          FROM pool.alpha_target t
          JOIN pool.night n ON n.trade_date = t.trade_date
         WHERE t.alpha_id = ANY($1::bigint[])
           AND t.weight IS NOT NULL
           AND n.session_d <= $2
        """,
        alpha_ids,
        run_date,
    )
    history: dict[int, dict[dt.date, float]] = {aid: {} for aid in alpha_ids}
    for row in rows:
        history[int(row["alpha_id"])][row["day"]] = float(row["weight"])
    return history
