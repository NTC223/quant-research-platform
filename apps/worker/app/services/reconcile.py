from __future__ import annotations

import datetime as dt
from typing import Any

import structlog

logger = structlog.get_logger()

RECONCILE_STALE_AFTER = dt.timedelta(hours=1)


async def find_stuck_versions(
    conn,
    *,
    older_than: dt.timedelta = RECONCILE_STALE_AFTER,
) -> list[dict[str, Any]]:
    rows = await conn.fetch(
        """
        SELECT alpha_id, job_id
        FROM research.alpha_submission
        WHERE verdict IS NULL
          AND updated_at < now() - $1::interval
          AND (last_error IS NULL OR last_error NOT LIKE 'build_missing:%')
        ORDER BY alpha_id
        """,
        older_than,
    )
    return [
        {
            "alpha_id": row["alpha_id"],
            "job_id": str(row["job_id"]) if row["job_id"] is not None else None,
        }
        for row in rows
    ]


async def publish_submission_event(
    producer: Any,
    *,
    topic: str,
    alpha_id: int,
    job_id: str,
) -> None:
    event = {
        "event_type": "submission.created",
        "job_id": str(job_id),
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        "data": {
            "alpha_id": alpha_id,
            "job_id": str(job_id),
        },
    }
    if hasattr(producer, "send_and_wait"):
        await producer.send_and_wait(
            topic,
            key=str(job_id),
            value=event,
        )
    elif hasattr(producer, "publish"):
        await producer.publish(
            topic=topic,
            key=str(job_id),
            value=event,
        )
    else:
        await producer.send(
            topic,
            key=str(job_id),
            value=event,
        )


async def republish_stuck(
    conn,
    producer,
    redis,
    *,
    topic: str,
    older_than: dt.timedelta = RECONCILE_STALE_AFTER,
) -> int:
    stuck_versions = await find_stuck_versions(conn, older_than=older_than)
    if not stuck_versions:
        return 0

    republished_count = 0
    for item in stuck_versions:
        alpha_id = item["alpha_id"]
        job_id = item["job_id"]

        if not job_id:
            logger.warning("reconcile.missing_job_id", alpha_id=alpha_id)
            continue

        lock_id = f"submission-{alpha_id}"
        if redis is not None and await redis.is_locked(lock_id):
            logger.info("reconcile.skipping_locked_alpha", alpha_id=alpha_id, lock_id=lock_id)
            continue

        try:
            await publish_submission_event(
                producer,
                topic=topic,
                alpha_id=alpha_id,
                job_id=str(job_id),
            )
            republished_count += 1
            logger.info(
                "reconcile.republished_stuck_alpha",
                alpha_id=alpha_id,
                job_id=job_id,
                topic=topic,
            )
        except Exception as exc:
            logger.error(
                "reconcile.publish_failed",
                alpha_id=alpha_id,
                job_id=job_id,
                error=str(exc),
            )

    return republished_count


STALE_RUN_ERROR_MESSAGE = "Run mất dấu worker (worker chết hoặc bị dừng giữa job). Hãy simulate lại."


async def fail_stale_runs(
    conn,
    redis: Any = None,
    *,
    older_than: dt.timedelta,
) -> list[int]:
    rows = await conn.fetch(
        """
        UPDATE alpha_runs
        SET status = 'failed',
            error_msg = $2,
            ended_at = now(),
            updated_at = now()
        WHERE status = 'running'
          AND trigger_type = 'manual'
          AND started_at < now() - $1::interval
        RETURNING id
        """,
        older_than,
        STALE_RUN_ERROR_MESSAGE,
    )
    failed_ids = [row["id"] for row in rows]
    for rid in failed_ids:
        if redis is not None:
            try:
                await redis.set_job_status(str(rid), "failed")
            except Exception as e:
                logger.warning(
                    "reconcile.fail_stale_runs_redis_failed",
                    run_id=rid,
                    error=str(e),
                )
    return failed_ids

