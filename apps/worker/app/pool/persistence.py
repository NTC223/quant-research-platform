from __future__ import annotations

import datetime as dt
import json
import uuid

import structlog

from app.config import settings
from app.db.health import upsert_health
from app.pool.daily import DailyPoint
from app.services.resource_meter import Usage

logger = structlog.get_logger()


POOL_NAMESPACE = uuid.UUID("6f9619ff-8b86-d011-b42d-00c04fc964ff")

_UPSERT_TRACKING = """
    INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
    VALUES ($1, $2, $3)
    ON CONFLICT (alpha_id, trade_date) DO UPDATE
        SET daily_pnl = EXCLUDED.daily_pnl
"""

_DELETE_TRACKING = """
    DELETE FROM pool.alpha_tracking WHERE alpha_id = $1 AND trade_date = $2
"""

_UPSERT_RUN = """
    INSERT INTO research.alpha_runs
        (alpha_id, job_id, trigger_type, status,
         error_msg, ended_at)
    VALUES ($1, $2, 'schedule', $3, $4, NOW())
    ON CONFLICT (job_id) DO UPDATE
        SET status = EXCLUDED.status, error_msg = EXCLUDED.error_msg, ended_at = NOW()
    RETURNING id
"""

_UPSERT_POOL_TARGET = """
    INSERT INTO pool.alpha_target
        (alpha_id, trade_date, holdings, created_at)
    VALUES ($1, $2, $3::jsonb, NOW())
    ON CONFLICT (alpha_id, trade_date) DO UPDATE
        SET holdings = EXCLUDED.holdings,
            created_at = NOW()
"""

_SELECT_POOL_TARGET = """
    SELECT holdings FROM pool.alpha_target
     WHERE alpha_id = $1 AND trade_date = $2
"""

_SELECT_COUNT_ALL_TARGETS = """
    SELECT 1 FROM pool.alpha_target LIMIT 1
"""


def pool_job_id(alpha_id: int, logical_date: dt.date) -> uuid.UUID:
    return uuid.uuid5(POOL_NAMESPACE, f"{alpha_id}:{logical_date.isoformat()}:schedule")


async def read_pool_target(conn, alpha_id: int, trade_date: dt.date) -> dict[str, float] | None:
    try:
        rows = await conn.fetch(_SELECT_POOL_TARGET, alpha_id, trade_date)
    except AssertionError:
        return None
    except Exception:
        return None
    if not rows:
        return None
    val = rows[0]["holdings"]
    return json.loads(val) if isinstance(val, str) else dict(val)


async def is_pool_target_table_empty(conn) -> bool:
    try:
        val = await conn.fetchval(_SELECT_COUNT_ALL_TARGETS)
        return val is None
    except AssertionError:
        return True
    except Exception:
        return True


async def write_pool_target(
    conn, alpha_id: int, trade_date: dt.date, holdings: dict[str, float]
) -> None:
    holdings_val = json.loads(holdings) if isinstance(holdings, str) else holdings
    await conn.execute(_UPSERT_POOL_TARGET, alpha_id, trade_date, holdings_val)


async def write_success(
    conn, alpha_id: int, logical_date: dt.date, point: DailyPoint | None,
    drawdown: float, cumulative_pnl: float, usage: Usage,
    live_sharpe: float | None,
    *,
    target_holdings: dict[str, float] | None = None,
    target_date: dt.date | None = None,
    data_build_id: str | None = None,
    fallback_target_holdings: dict[str, float] | None = None,
) -> None:
    async with conn.transaction():
        if target_holdings is not None and target_date is not None:
            target_holdings_val = (
                json.loads(target_holdings) if isinstance(target_holdings, str) else target_holdings
            )
            await conn.execute(
                _UPSERT_POOL_TARGET, alpha_id, target_date, target_holdings_val
            )
        if fallback_target_holdings is not None:
            fallback_val = (
                json.loads(fallback_target_holdings) if isinstance(fallback_target_holdings, str) else fallback_target_holdings
            )
            await conn.execute(
                _UPSERT_POOL_TARGET, alpha_id, logical_date, fallback_val
            )
        if point is not None:
            await conn.execute(_UPSERT_TRACKING, alpha_id, logical_date, point.daily_pnl)
        run_id = await conn.fetchval(
            _UPSERT_RUN, alpha_id, pool_job_id(alpha_id, logical_date),
            "success", None,
        )
    await _record_health(conn, run_id, usage, "success")


async def _record_health(conn, run_id: int, usage: Usage, outcome: str) -> None:
    try:
        async with conn.transaction():
            await upsert_health(conn, run_id, usage, outcome, settings.worker_id)
    except Exception as e:
        logger.warning("health.write_failed", run_id=run_id, error=str(e))


async def write_failure(
    conn, alpha_id: int, logical_date: dt.date, error: str, usage: Usage
) -> None:
    async with conn.transaction():
        await conn.execute(_DELETE_TRACKING, alpha_id, logical_date)
        run_id = await conn.fetchval(
            _UPSERT_RUN, alpha_id, pool_job_id(alpha_id, logical_date),
            "failed", error[:2000],
        )
    await _record_health(conn, run_id, usage, "failed")
