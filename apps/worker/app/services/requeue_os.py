from __future__ import annotations

import argparse
import asyncio
import json
from typing import Any

import structlog
from aiokafka import AIOKafkaProducer

from app.config import get_settings
from app.db.pool import SEARCH_PATH, create_pool
from app.services.reconcile import publish_submission_event

logger = structlog.get_logger()


async def find_old_rule_decommissions(conn: Any) -> list[dict[str, Any]]:
    rows = await conn.fetch(
        """
        SELECT alpha_id, job_id, reason
        FROM research.alpha_submission
        WHERE stage = 'os'
          AND verdict = 'rejected'
          AND reason->'retire_reason'->>'stage' = 'os_testing'
          AND NOT (reason->'retire_reason' ? 'check')
          AND job_id IS NOT NULL
        ORDER BY alpha_id
        """
    )
    results: list[dict[str, Any]] = []
    for r in rows:
        reason = r["reason"]
        if isinstance(reason, str):
            reason = json.loads(reason)
        rr = reason.get("retire_reason") if isinstance(reason, dict) else None
        results.append({
            "alpha_id": r["alpha_id"],
            "job_id": str(r["job_id"]) if r["job_id"] is not None else None,
            "retire_reason": rr,
        })
    return results


async def requeue_versions(
    conn: Any,
    producer: Any,
    *,
    topic: str,
    alpha_ids: list[int] | None = None,
) -> int:
    target_ids = alpha_ids or []
    requeued_count = 0
    for vid in target_ids:
        sub_row = await conn.fetchrow(
            """
            SELECT id, job_id
            FROM research.alpha_submission
            WHERE alpha_id = $1
              AND stage = 'os'
              AND verdict = 'rejected'
              AND job_id IS NOT NULL
            ORDER BY id DESC
            LIMIT 1
            """,
            vid,
        )
        if sub_row is not None:
            sub_id = sub_row["id"]
            job_id = sub_row["job_id"]
            await conn.execute(
                """
                UPDATE research.alpha_submission
                SET verdict = NULL,
                    reason = NULL,
                    decided_at = NULL,
                    last_error = NULL,
                    updated_at = now()
                WHERE id = $1
                """,
                sub_id,
            )
            await publish_submission_event(
                producer,
                topic=topic,
                alpha_id=vid,
                job_id=str(job_id),
            )
            requeued_count += 1
            logger.info(
                "requeue_os.requeued_alpha",
                alpha_id=vid,
                job_id=str(job_id),
                topic=topic,
            )
        else:
            logger.warning(
                "requeue_os.skipped_alpha",
                alpha_id=vid,
                reason="not_rejected_or_missing_job_id",
            )
    return requeued_count


async def run_cli(args: list[str] | None = None, *, conn: Any = None) -> None:
    parser = argparse.ArgumentParser(
        description="Requeue OS alphas decommissioned by old rules"
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        default=False,
        help="Execute requeue (default is dry-run: only display alphas)",
    )
    parser.add_argument(
        "--alpha-ids",
        nargs="+",
        type=int,
        default=None,
        help="Specific alpha IDs to requeue (default: all matching)",
    )
    parsed = parser.parse_args(args)

    settings = get_settings()

    async def _handle(c: Any) -> None:
        decomms = await find_old_rule_decommissions(c)
        if not decomms:
            print("No decommissioned alphas matching old rules found.")
            return

        if parsed.alpha_ids is not None:
            allowed_vids = set(parsed.alpha_ids)
            decomms = [d for d in decomms if d["alpha_id"] in allowed_vids]

        print(f"Found {len(decomms)} decommissioned alpha(s) matching old rules:")
        for d in decomms:
            print(f"  Alpha ID: {d['alpha_id']}, Job ID: {d['job_id']}, Reason: {d['retire_reason']}")

        if not parsed.execute:
            print("\n[DRY RUN] No changes made. Run with --execute to perform requeue.")
            return

        producer = AIOKafkaProducer(
            bootstrap_servers=settings.kafka_bootstrap_servers,
            value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
            key_serializer=lambda k: k.encode("utf-8") if isinstance(k, str) else k,
        )
        await producer.start()
        try:
            vids = [d["alpha_id"] for d in decomms]
            count = await requeue_versions(
                c,
                producer,
                topic=settings.kafka_topic_submission_jobs,
                alpha_ids=vids,
            )
            print(f"\nSuccessfully requeued {count} alpha(s).")
        finally:
            await producer.stop()

    if conn is not None:
        await _handle(conn)
    else:
        pool = await create_pool(settings.database_url, SEARCH_PATH)
        try:
            async with pool.acquire() as c:
                await _handle(c)
        finally:
            await pool.close()


def main() -> None:
    asyncio.run(run_cli())


if __name__ == "__main__":
    main()
