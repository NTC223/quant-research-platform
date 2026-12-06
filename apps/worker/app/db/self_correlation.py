from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
import uuid

_COL_LIST = [
    "id", "run_id", "request_id", "checked_at", "max_corr", "min_corr",
    "against_alpha_id", "correlated_alphas", "passed", "error",
]
_COLUMNS = ", ".join(_COL_LIST)


@dataclass(slots=True)
class SelfCorrRow:
    id: int
    run_id: int
    request_id: uuid.UUID
    checked_at: datetime
    max_corr: float | None = None
    min_corr: float | None = None
    against_alpha_id: int | None = None
    correlated_alphas: list[dict[str, Any]] | None = None
    passed: bool | None = None
    error: str | None = None


def _row(rec) -> SelfCorrRow | None:
    if rec is None:
        return None
    data = dict(rec)
    req_id = data["request_id"]
    if isinstance(req_id, str):
        req_id = uuid.UUID(req_id)
    return SelfCorrRow(
        id=data["id"],
        run_id=data["run_id"],
        request_id=req_id,
        checked_at=data["checked_at"],
        max_corr=float(data["max_corr"]) if data["max_corr"] is not None else None,
        min_corr=float(data["min_corr"]) if data["min_corr"] is not None else None,
        against_alpha_id=data["against_alpha_id"],
        correlated_alphas=data["correlated_alphas"],
        passed=data["passed"],
        error=data["error"],
    )


async def record(
    conn,
    *,
    run_id: int,
    request_id: uuid.UUID | str,
    max_corr: float | None = None,
    min_corr: float | None = None,
    against_alpha_id: int | None = None,
    correlated_alphas: list | None = None,
    passed: bool | None = None,
    error: str | None = None,
) -> int:
    if isinstance(request_id, str):
        try:
            request_id = uuid.UUID(request_id)
        except ValueError:
            request_id = uuid.uuid5(uuid.NAMESPACE_DNS, request_id)

    row_id = await conn.fetchval(
        """
        INSERT INTO research.self_correlation_check (
            run_id, request_id, checked_at, max_corr, min_corr,
            against_alpha_id, correlated_alphas, passed, error
        )
        VALUES ($1, $2, NOW(), $3, $4, $5, $6, $7, $8)
        ON CONFLICT (request_id) DO UPDATE SET
            max_corr = EXCLUDED.max_corr,
            min_corr = EXCLUDED.min_corr,
            against_alpha_id = EXCLUDED.against_alpha_id,
            correlated_alphas = EXCLUDED.correlated_alphas,
            passed = EXCLUDED.passed,
            error = EXCLUDED.error,
            checked_at = NOW()
        RETURNING id
        """,
        run_id,
        request_id,
        max_corr,
        min_corr,
        against_alpha_id,
        correlated_alphas,
        passed,
        error,
    )
    return row_id


async def latest(conn, run_id: int) -> SelfCorrRow | None:
    rec = await conn.fetchrow(
        f"""
        SELECT {_COLUMNS}
        FROM research.self_correlation_check
        WHERE run_id = $1
        ORDER BY checked_at DESC, id DESC
        LIMIT 1
        """,
        run_id,
    )
    return _row(rec)
