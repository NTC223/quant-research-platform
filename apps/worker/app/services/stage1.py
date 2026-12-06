from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

import polars as pl

from app.db.pnl import load_pnl_series
from app.services.correlation import decide_correlation
from app.services.is_window import is_window_bounds
from app.services.pipeline_checks import score_corr
from app.services.validation_checks import Check, check

if TYPE_CHECKING:
    from app.services.universe_registry import UniverseSpec

STAGE1_LOCK_KEY: int = 8_100_002


@dataclass(frozen=True)
class Stage1Result:
    passed: bool
    against: int | None
    rho: float | None
    checks: list[Check]


async def run_stage1(
    conn,
    *,
    alpha_id: int,
    universe: UniverseSpec,
    _delay_before_commit: float = 0.0,
) -> Stage1Result:
    async with conn.transaction():
        await conn.execute("select pg_advisory_xact_lock($1)", STAGE1_LOCK_KEY)

        v_row = await conn.fetchrow(
            """
            select ast.alpha_id as id, ast.state as status, sub.id as submission_id, sub.is_run_id as submitted_run_id
            from research.alpha_state ast
            left join research.alpha_submission sub on sub.id = ast.last_submission_id
            where ast.alpha_id = $1
            """,
            alpha_id,
        )
        if not v_row:
            raise ValueError(f"Alpha {alpha_id} not found")

        status = v_row["status"]
        if status == "os_testing":
            return Stage1Result(passed=True, against=None, rho=None, checks=[])

        if status != "submitted":
            raise ValueError(
                f"Alpha {alpha_id} has invalid status {status!r} for stage 1 (expected 'submitted')"
            )

        candidate_run_id = v_row["submitted_run_id"]
        sub_id = v_row["submission_id"]
        if sub_id is None:
            sub_id = await conn.fetchval(
                "SELECT id FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1",
                alpha_id,
            )
            if sub_id is None and candidate_run_id is not None:
                sub_id = await conn.fetchval(
                    "INSERT INTO research.alpha_submission (alpha_id, submitted_at, job_id, is_run_id, stage, updated_at) "
                    "VALUES ($1, now(), gen_random_uuid(), $2, 'is', now()) RETURNING id",
                    alpha_id, candidate_run_id,
                )
        if candidate_run_id is None:
            raise ValueError(f"Alpha {alpha_id} has no submitted_run_id")

        bi_row = await conn.fetchrow(
            "select rr.sharpe, r.anchor_date "
            "from research.run_result rr "
            "join alpha_runs r on r.id = rr.run_id "
            "where rr.run_id = $1",
            candidate_run_id,
        )
        if (
            not bi_row
            or bi_row["sharpe"] is None
            or bi_row["anchor_date"] is None
        ):
            raise ValueError(
                f"Alpha {alpha_id} has incomplete backtest_info for run {candidate_run_id}"
            )

        candidate_sharpe = float(bi_row["sharpe"])
        window = is_window_bounds(bi_row["anchor_date"])

        candidate_pnl = await load_pnl_series(conn, alpha_id, window, [candidate_run_id])
        if candidate_pnl.is_empty():
            raise ValueError(f"Candidate alpha {alpha_id} has empty PnL series")

        t_rows = await conn.fetch(
            "select ast.alpha_id as alpha_id, sub.is_run_id as submitted_run_id, rr.sharpe "
            "from research.alpha_state ast "
            "join research.alpha_submission sub on sub.id = ast.last_submission_id "
            "join research.run_result rr on rr.run_id = sub.is_run_id "
            "where ast.state in ('os_testing', 'live') "
            "and ast.alpha_id <> $1 "
            "and (sub.last_error is null or sub.last_error not like 'build_missing:%') "
            "and sub.is_run_id is not null "
            "and rr.sharpe is not null",
            alpha_id,
        )

        pool: list[tuple[int, pl.DataFrame, float]] = []
        for r in t_rows:
            other_aid = r["alpha_id"]
            other_run_id = r["submitted_run_id"]
            other_sharpe = float(r["sharpe"])
            other_pnl = await load_pnl_series(conn, other_aid, window, [other_run_id])
            pool.append((other_aid, other_pnl, other_sharpe))

        c, decision = score_corr(
            name="POOL_CORRELATION_IS",
            stage=1,
            candidate_pnl=candidate_pnl,
            candidate_sharpe=candidate_sharpe,
            pool=pool,
            window=window,
            universe=universe,
        )

        if sub_id is not None:
            if decision.passed:
                await conn.execute(
                    "update research.alpha_submission set stage = 'os', updated_at = now() where id = $1",
                    sub_id,
                )
            else:
                await conn.execute(
                    "update research.alpha_submission set verdict = 'rejected', decided_at = now(), updated_at = now() where id = $1",
                    sub_id,
                )

        if _delay_before_commit > 0:
            await asyncio.sleep(_delay_before_commit)

        return Stage1Result(
            passed=decision.passed,
            against=decision.against,
            rho=decision.max_corr,
            checks=[c],
        )
