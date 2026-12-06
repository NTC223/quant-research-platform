from __future__ import annotations

import asyncio

import structlog

from app.config_k8s import settings
from app.db.pool import get_conn
from app.services.isolated import SimulationOutOfMemoryError, SimulationTimeoutError
from app.services.resource_meter import Usage

logger = structlog.get_logger()

_UPSERT_SQL = """
INSERT INTO research.alpha_health (
    run_id, cpu_usage_pct, ram_usage_mb, cpu_seconds, wall_seconds,
    worker_id, outcome, updated_at
) VALUES ($1, $2, $3, $4, $5, $6, $7, now())
ON CONFLICT (run_id) DO UPDATE SET
    cpu_usage_pct = EXCLUDED.cpu_usage_pct,
    ram_usage_mb  = EXCLUDED.ram_usage_mb,
    cpu_seconds   = EXCLUDED.cpu_seconds,
    wall_seconds  = EXCLUDED.wall_seconds,
    worker_id     = EXCLUDED.worker_id,
    outcome       = EXCLUDED.outcome,
    recorded_at   = now(),
    updated_at    = now()
"""


async def upsert_health(conn, run_id: int, usage: Usage, outcome: str, worker_id: str) -> None:
    await conn.execute(
        _UPSERT_SQL,
        run_id,
        usage.cpu_usage_pct,
        usage.peak_rss_mb,
        usage.cpu_seconds,
        usage.wall_seconds,
        worker_id,
        outcome,
    )


def outcome_for(exc: BaseException | None) -> str:
    if exc is None:
        return "success"
    if isinstance(exc, SimulationOutOfMemoryError):
        return "oom"
    if isinstance(exc, SimulationTimeoutError):
        return "timeout"
    if isinstance(exc, asyncio.CancelledError):
        return "cancelled"
    return "failed"


async def record_health_safely(run_id: int, usage: Usage, outcome: str) -> None:
    try:
        async with get_conn() as conn:
            await upsert_health(conn, run_id, usage, outcome, settings.worker_id)
    except Exception as e:
        logger.warning("health.write_failed", run_id=run_id, error=str(e))
