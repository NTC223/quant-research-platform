"""rank_job của B3: xếp hạng pool live cho MỘT ngày (spec §6.1, Task 12).

CLI chứ không phải @task in-process: app.pool.* cài trong venv cô lập
/opt/pool-venv, môi trường Python của Airflow không import được.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import sys
from typing import Any

import structlog

from app.config import settings
from app.db.pool import SEARCH_PATH, create_pool, get_conn, set_pool
from app.pool.rank_db import (
    read_pool_metrics,
    read_weight_history,
    read_weights_asof,
    write_ranking,
)
from app.pool.ranking import AlphaMetric, assign_positions, compute_rank_scores

logger = structlog.get_logger()


def _session_days(run_date: dt.date, start_date: dt.date) -> list[dt.date] | None:
    try:
        from alpha_engine.iceberg_reader import load_trading_days
        from pyiceberg.catalog import load_catalog

        days = load_trading_days(load_catalog("default"), start_date, run_date)
        return [d for d in days if d <= run_date]
    except Exception:
        logger.warning("rank.session_days_unavailable", run_date=str(run_date))
        return None


async def _run_rank_conn(conn: Any, run_date: dt.date, *, trading_days: list[dt.date] | None = None) -> int:
    metrics_tuple = await read_pool_metrics(conn, run_date)
    metrics = metrics_tuple[0] if isinstance(metrics_tuple, tuple) else metrics_tuple
    if not metrics:
        logger.info("rank.empty_pool", run_date=str(run_date))
        return 0

    aids = [m.alpha_id for m in metrics]
    weight_asof = await read_weights_asof(conn, aids, run_date)
    weights_dict = {aid: float(w) if w is not None else 0.0 for aid, w in weight_asof.items()}

    from app.services.universe_registry import EQUITY_DIVISOR, pool_spec
    spec = pool_spec()
    equity = EQUITY_DIVISOR * spec.book_size
    lookback_m = spec.lookback_m

    from app.db.pnl import load_return_matrix
    from app.pool.mega_db import night_decision_time, read_mega_returns

    asof = await night_decision_time(conn, run_date)

    start_date = run_date - dt.timedelta(days=1825)
    df_returns = await load_return_matrix(conn, aids, start_date, run_date, equity=equity, asof=asof)
    df_mega = await read_mega_returns(conn, start_date, run_date)

    if not df_returns.is_empty():
        col_id = "alpha_id"
        counts = df_returns.group_by(col_id).len()
        points_by_aid = {int(r[0]): int(r[1]) for r in counts.iter_rows()}
    else:
        points_by_aid = {}

    updated_metrics = []
    for m in metrics:
        pts = points_by_aid.get(m.alpha_id, m.points)
        updated_metrics.append(
            AlphaMetric(
                alpha_id=m.alpha_id,
                has_row=m.has_row,
                points=pts,
                sharpe=m.sharpe,
                cumulative_pnl=m.cumulative_pnl,
                drawdown=m.drawdown,
                turnover=m.turnover,
            )
        )

    weight_history = await read_weight_history(conn, aids, run_date)
    scores = compute_rank_scores(
        df_returns,
        weights_dict,
        mega_returns=df_mega,
        lookback_m=lookback_m,
        weight_history=weight_history,
        session_days=trading_days if trading_days is not None else _session_days(run_date, start_date),
    )
    rows = assign_positions(updated_metrics, scores, lookback_m=lookback_m)
    await write_ranking(conn, run_date, rows, updated_metrics, weight_asof)

    counts: dict[str, int] = {}
    for r in rows:
        counts[r.rank_status] = counts.get(r.rank_status, 0) + 1
    logger.info("rank.done", run_date=str(run_date), **counts)
    return 0


async def run_rank(run_date: dt.date, conn: Any = None) -> int:
    if conn is not None:
        return await _run_rank_conn(conn, run_date)
    pool = await create_pool(settings.database_url, SEARCH_PATH)
    set_pool(pool)
    try:
        async with get_conn() as c:
            return await _run_rank_conn(c, run_date)
    except Exception:
        logger.exception("rank.failed", run_date=str(run_date))
        return 1
    finally:
        await pool.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--logical-date", required=True, type=dt.date.fromisoformat)
    args = parser.parse_args()
    sys.exit(asyncio.run(run_rank(args.logical_date)))


if __name__ == "__main__":
    main()
