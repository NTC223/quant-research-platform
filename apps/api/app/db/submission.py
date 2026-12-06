from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
from typing import Any
import uuid

SUBMIT_LOCK_NS: int = 8_100_002


@dataclass
class SubmissionRow:
    id: int
    alpha_id: int
    submitted_at: datetime
    job_id: uuid.UUID
    is_run_id: int
    os_run_id: int | None
    stage: str
    verdict: str | None
    reason: dict | None
    decided_at: datetime | None
    last_error: str | None
    updated_at: datetime


async def open_submission(
    conn,
    *,
    alpha_id: int,
    is_run_id: int,
    job_id: uuid.UUID,
) -> int:
    sub_id = await conn.fetchval(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, verdict, reason, decided_at, last_error, updated_at
        ) VALUES ($1, now(), $2, $3, 'is', NULL, NULL, NULL, NULL, now())
        RETURNING id
        """,
        alpha_id,
        job_id,
        is_run_id,
    )
    return int(sub_id)


async def advance(
    conn,
    submission_id: int,
    *,
    stage: str,
    os_run_id: int | None = None,
) -> None:
    if os_run_id is not None:
        await conn.execute(
            """
            UPDATE research.alpha_submission
            SET stage = $2, os_run_id = $3, updated_at = now()
            WHERE id = $1
            """,
            submission_id,
            stage,
            os_run_id,
        )
    else:
        await conn.execute(
            """
            UPDATE research.alpha_submission
            SET stage = $2, updated_at = now()
            WHERE id = $1
            """,
            submission_id,
            stage,
        )


async def decide(
    conn,
    submission_id: int,
    *,
    verdict: str,
    reason: dict | None = None,
) -> None:
    await conn.execute(
        """
        UPDATE research.alpha_submission
        SET verdict = $2, reason = $3, decided_at = now(), updated_at = now()
        WHERE id = $1
        """,
        submission_id,
        verdict,
        reason,
    )


async def latest(conn, alpha_id: int) -> SubmissionRow | None:
    rec = await conn.fetchrow(
        """
        SELECT id, alpha_id, submitted_at, job_id, is_run_id, os_run_id,
               stage, verdict, reason, decided_at, last_error, updated_at
        FROM research.alpha_submission
        WHERE alpha_id = $1
        ORDER BY id DESC
        LIMIT 1
        """,
        alpha_id,
    )
    if rec is None:
        return None
    reason = rec["reason"]
    if isinstance(reason, str):
        try:
            reason = json.loads(reason)
        except Exception:
            pass
    return SubmissionRow(
        id=rec["id"],
        alpha_id=rec["alpha_id"],
        submitted_at=rec["submitted_at"],
        job_id=rec["job_id"],
        is_run_id=rec["is_run_id"],
        os_run_id=rec["os_run_id"],
        stage=rec["stage"],
        verdict=rec["verdict"],
        reason=reason,
        decided_at=rec["decided_at"],
        last_error=rec["last_error"],
        updated_at=rec["updated_at"],
    )


async def record_last_error(
    conn,
    *,
    submission_id: int | None = None,
    alpha_id: int | None = None,
    error: str,
) -> None:
    if submission_id is not None:
        await conn.execute(
            """
            UPDATE research.alpha_submission
            SET last_error = $2, updated_at = now()
            WHERE id = $1
            """,
            submission_id,
            error,
        )
    elif alpha_id is not None:
        await conn.execute(
            """
            UPDATE research.alpha_submission
            SET last_error = $2, updated_at = now()
            WHERE id = (
                SELECT id FROM research.alpha_submission
                WHERE alpha_id = $1
                ORDER BY id DESC
                LIMIT 1
            )
            """,
            alpha_id,
            error,
        )


async def submit_guard(
    conn,
    alpha_id: int,
    *,
    user_id: int,
    job_id: uuid.UUID,
) -> tuple[int, int] | None:
    await conn.execute("SELECT pg_advisory_xact_lock($1::int, $2::int)", SUBMIT_LOCK_NS, user_id)
    rec = await conn.fetchrow(
        """
        WITH st AS (
            SELECT state FROM research.alpha_state WHERE alpha_id = $1
        ),
        pinned AS (
            SELECT r.id AS run_id, rr.is_gate
            FROM research.alpha_runs r
            JOIN research.alpha a ON a.id = r.alpha_id
            LEFT JOIN research.run_result rr ON rr.run_id = r.id
            WHERE r.alpha_id = $1
              AND a.user_id = $2
              AND r.trigger_type IN ('manual', 'rule_resim')
              AND r.status = 'success'
            ORDER BY r.created_at DESC, r.id DESC
            LIMIT 1
        ),
        sc AS (
            SELECT sc1.run_id, sc1.passed, sc1.checked_at, sc1.error
            FROM research.self_correlation_check sc1
            JOIN pinned p ON p.run_id = sc1.run_id
            ORDER BY sc1.checked_at DESC, sc1.id DESC
            LIMIT 1
        ),
        other_pool AS (
            SELECT MAX(sub2.submitted_at) AS max_submitted_at
            FROM research.alpha_submission sub2
            JOIN research.alpha a2 ON a2.id = sub2.alpha_id
            WHERE a2.user_id = $2
              AND sub2.alpha_id != $1
        )
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, verdict, reason, decided_at, last_error, updated_at
        )
        SELECT
            $1, now(), $3, p.run_id, 'is', NULL, NULL, NULL, NULL, now()
        FROM pinned p
        CROSS JOIN st
        LEFT JOIN sc ON sc.run_id = p.run_id
        LEFT JOIN other_pool op ON TRUE
        WHERE st.state NOT IN ('submitted', 'os_testing', 'live')
          AND p.is_gate IS NOT NULL
          AND (
            CASE
              WHEN jsonb_typeof(p.is_gate) = 'string' AND (p.is_gate #>> '{}') ~ '^\\s*\\[' THEN
                NOT EXISTS (SELECT 1 FROM jsonb_array_elements((p.is_gate #>> '{}')::jsonb) elem WHERE elem->>'status' = 'FAIL')
              WHEN jsonb_typeof(p.is_gate) = 'array' THEN
                NOT EXISTS (SELECT 1 FROM jsonb_array_elements(p.is_gate) elem WHERE elem->>'status' = 'FAIL')
              WHEN jsonb_typeof(p.is_gate) = 'object' THEN
                NOT EXISTS (SELECT 1 FROM jsonb_each(p.is_gate) elem WHERE elem.value->>'status' = 'FAIL')
              ELSE false
            END
          )
          AND sc.passed IS TRUE
          AND sc.error IS NULL
          AND sc.checked_at > COALESCE(op.max_submitted_at, '-infinity'::timestamptz)
        RETURNING alpha_id, is_run_id AS run_id
        """,
        alpha_id,
        user_id,
        job_id,
    )
    return (rec["alpha_id"], rec["run_id"]) if rec else None


async def submit_rejection_reason(conn, alpha_id: int, user_id: int) -> str:
    rec = await conn.fetchrow(
        """
        WITH st AS (
            SELECT state FROM research.alpha_state WHERE alpha_id = $1
        ),
        pinned AS (
            SELECT r.id AS run_id, rr.is_gate
            FROM research.alpha_runs r
            JOIN research.alpha a ON a.id = r.alpha_id
            LEFT JOIN research.run_result rr ON rr.run_id = r.id
            WHERE r.alpha_id = $1
              AND a.user_id = $2
              AND r.trigger_type IN ('manual', 'rule_resim')
              AND r.status = 'success'
            ORDER BY r.created_at DESC, r.id DESC
            LIMIT 1
        ),
        sc AS (
            SELECT sc1.run_id, sc1.passed, sc1.checked_at, sc1.error
            FROM research.self_correlation_check sc1
            JOIN pinned p ON p.run_id = sc1.run_id
            ORDER BY sc1.checked_at DESC, sc1.id DESC
            LIMIT 1
        ),
        other_pool AS (
            SELECT MAX(sub2.submitted_at) AS max_submitted_at
            FROM research.alpha_submission sub2
            JOIN research.alpha a2 ON a2.id = sub2.alpha_id
            WHERE a2.user_id = $2
              AND sub2.alpha_id != $1
        )
        SELECT
            st.state,
            p.run_id,
            (
                CASE
                    WHEN p.is_gate IS NULL THEN false
                    WHEN jsonb_typeof(p.is_gate) = 'string' AND (p.is_gate #>> '{}') ~ '^\\s*\\[' THEN
                        NOT EXISTS (SELECT 1 FROM jsonb_array_elements((p.is_gate #>> '{}')::jsonb) elem WHERE elem->>'status' = 'FAIL')
                    WHEN jsonb_typeof(p.is_gate) = 'array' THEN
                        NOT EXISTS (SELECT 1 FROM jsonb_array_elements(p.is_gate) elem WHERE elem->>'status' = 'FAIL')
                    WHEN jsonb_typeof(p.is_gate) = 'object' THEN
                        NOT EXISTS (SELECT 1 FROM jsonb_each(p.is_gate) elem WHERE elem.value->>'status' = 'FAIL')
                    ELSE false
                END
            ) AS is_gate_pass,
            sc.passed AS self_correlation_passed,
            sc.checked_at AS self_correlation_checked_at,
            sc.error AS self_correlation_error,
            op.max_submitted_at
        FROM st
        LEFT JOIN pinned p ON TRUE
        LEFT JOIN sc ON sc.run_id = p.run_id
        LEFT JOIN other_pool op ON TRUE
        """,
        alpha_id,
        user_id,
    )
    if rec is None:
        return "alpha_not_found"

    state = rec["state"]
    if state == "live":
        return "already_live"
    if state in ("submitted", "os_testing"):
        return "already_submitted"

    if rec["run_id"] is None:
        return "not_simulated"

    if not rec["is_gate_pass"]:
        return "is_gate_failed"

    if rec["self_correlation_passed"] is None:
        return "self_correlation_missing"

    if rec["self_correlation_passed"] is not True or rec["self_correlation_error"] is not None:
        return "self_correlation_failed"

    checked_at = rec["self_correlation_checked_at"]
    max_sub = rec["max_submitted_at"]
    if max_sub is not None and (checked_at is None or checked_at <= max_sub):
        return "self_correlation_stale"

    return "concurrent_submit"
