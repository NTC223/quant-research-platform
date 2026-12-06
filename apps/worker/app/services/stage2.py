from __future__ import annotations

from dataclasses import dataclass, field
import datetime as dt
import json
import math
from typing import Any

import numpy as np

from app.db.health import outcome_for, record_health_safely
from app.db.pnl import load_pnl_series, pending_trial_runs
from app.db.writer import upsert_os_run
from app.services.annualization import TRADING_DAYS_PER_YEAR
from app.services.is_window import is_window_bounds
from app.services.submission import _is_build_id, _load_artifact
from app.services.pipeline_checks import score_stage2
from app.services.resource_meter import UsageMeter
from app.services.stage_deferred import StageDeferred
from app.services.universe_registry import UniverseSpec, pool_spec
from app.services.validation_checks import Check, check


def os_display_metrics(
    os_returns: np.ndarray, sharpe_is: float, sharpe_os: float
) -> dict[str, float | None]:
    arr = np.asarray(os_returns, dtype=float) if os_returns is not None else np.array([], dtype=float)
    t = len(arr)

    metrics: dict[str, float | None] = {}
    for window in (60, 125, 250, 500):
        key = f"sharpe_{window}"
        if t < window:
            metrics[key] = None
        else:
            tail = arr[-window:]
            std = float(np.std(tail, ddof=1))
            if math.isnan(std) or std <= 0.0:
                metrics[key] = 0.0
            else:
                mean = float(np.mean(tail))
                val = (mean / std) * math.sqrt(TRADING_DAYS_PER_YEAR)
                metrics[key] = float(val) if math.isfinite(val) else 0.0

    if sharpe_is == 0.0 or math.isnan(sharpe_is) or not math.isfinite(sharpe_is):
        metrics["os_is_ratio"] = None
    else:
        ratio = sharpe_os / sharpe_is
        metrics["os_is_ratio"] = float(ratio) if math.isfinite(ratio) else None

    metrics["pre_close_sharpe"] = None
    metrics["pre_close_ratio"] = None

    return metrics


@dataclass(frozen=True)
class Stage2Result:
    passed: bool
    os_run_id: int
    sharpe_os: float
    sharpe_is: float
    fail: Any = None
    checks: list[Check] = field(default_factory=list)
    os_display: dict[str, float | None] | None = None


async def run_stage2(
    conn,
    backtest_service,
    *,
    alpha_id: int,
    job_id: str,
    is_run_id: int,
    settings: dict,
    universe: UniverseSpec,
) -> Stage2Result:
    from app.pool.sharpe_stats import daily_moments

    row = await conn.fetchrow(
        "SELECT r.anchor_date, rr.sharpe "
        "FROM alpha_runs r "
        "LEFT JOIN research.run_result rr ON rr.run_id = r.id "
        "WHERE r.id = $1",
        is_run_id,
    )
    if row is None:
        raise ValueError(f"Run {is_run_id} missing backtest_info")
    anchor_date = row["anchor_date"]
    if anchor_date is None:
        raise ValueError(f"Run {is_run_id} has null anchor_date")
    if isinstance(anchor_date, str):
        anchor_date = dt.date.fromisoformat(anchor_date)
    is_start_date, is_end_date = is_window_bounds(anchor_date)
    sharpe_is = float(row["sharpe"]) if row["sharpe"] is not None else 0.0

    user_row = await conn.fetchrow(
        """
        SELECT a.user_id, sub.id AS sub_id, sub.submitted_at, sub.os_deferred_since
          FROM research.alpha a
          LEFT JOIN research.alpha_submission sub ON sub.id = (
              SELECT id FROM research.alpha_submission WHERE alpha_id = a.id ORDER BY id DESC LIMIT 1
          )
         WHERE a.id = $1
        """,
        alpha_id,
    )
    if user_row is None:
        raise ValueError(f"Alpha {alpha_id} missing user/alpha info")
    user_id = user_row["user_id"]
    sub_id = user_row["sub_id"]
    submitted_at = user_row["submitted_at"] or dt.datetime.now(dt.timezone.utc)
    os_deferred_since = user_row["os_deferred_since"]

    pending = await pending_trial_runs(conn, user_id, submitted_at)
    excluded_unfinished: list[int] | None = None

    if not pending:
        if sub_id is not None and os_deferred_since is not None:
            await conn.execute(
                "UPDATE research.alpha_submission SET os_deferred_since = NULL, updated_at = now() WHERE id = $1",
                sub_id,
            )
    else:
        now_dt = dt.datetime.now(dt.timezone.utc)
        if os_deferred_since is None:
            if sub_id is not None:
                await conn.execute(
                    "UPDATE research.alpha_submission SET os_deferred_since = now(), updated_at = now() WHERE id = $1",
                    sub_id,
                )
            raise StageDeferred("Stage 2 deferred: pending manual trial runs in progress", retry_after_s=60)
        else:
            diff = (now_dt - os_deferred_since).total_seconds()
            if diff <= 1800:
                raise StageDeferred("Stage 2 deferred: pending manual trial runs in progress", retry_after_s=60)
            else:
                if sub_id is not None:
                    await conn.execute(
                        "UPDATE research.alpha_submission SET os_deferred_since = NULL, updated_at = now() WHERE id = $1",
                        sub_id,
                    )
                excluded_unfinished = pending

    artifact = await _load_artifact(conn, alpha_id)
    build_id = await _is_build_id(conn, is_run_id)

    universe_name = universe.name if universe else settings.get("universe", "")
    os_run_id = await upsert_os_run(
        conn,
        alpha_id=alpha_id,
        job_id=job_id,
        universe=universe_name,
        settings=settings,
        start=dt.date(1990, 1, 1),
        end=dt.date.today(),
    )

    meter = UsageMeter()
    try:
        os_metrics = await backtest_service.execute_os(
            os_run_id, artifact, settings, build_id, meter=meter
        )
    except BaseException as e:
        await record_health_safely(os_run_id, meter.total, outcome_for(e))
        raise

    await conn.execute(
        "UPDATE alpha_runs SET status = 'success', updated_at = now() WHERE id = $1",
        os_run_id,
    )
    await record_health_safely(os_run_id, meter.total, "success")

    os_start_date = os_metrics["os_start_date"]
    os_end_date = os_metrics["os_end_date"]
    if isinstance(os_start_date, str):
        os_start_date = dt.date.fromisoformat(os_start_date)
    if isinstance(os_end_date, str):
        os_end_date = dt.date.fromisoformat(os_end_date)

    if os_start_date.year != is_end_date.year + 1:
        raise ValueError(
            f"Frozen window invariant violated: os_start_date year ({os_start_date.year}) "
            f"!= is_end_date year + 1 ({is_end_date.year + 1})"
        )

    is_df = await load_pnl_series(
        conn, alpha_id, (is_start_date, is_end_date), run_ids=[is_run_id]
    )
    os_df = await load_pnl_series(
        conn, alpha_id, (os_start_date, os_end_date), run_ids=[os_run_id]
    )

    os_returns = (
        os_df["pnl"].to_numpy().astype(float)
        if not os_df.is_empty()
        else np.array([], dtype=float)
    )

    sharpe_os: float | None = None
    if isinstance(os_metrics, dict) and os_metrics.get("sharpe") is not None:
        try:
            sharpe_os = float(os_metrics["sharpe"])
        except (ValueError, TypeError):
            sharpe_os = None

    if sharpe_os is None and conn is not None:
        try:
            sharpe_val = await conn.fetchval(
                """
                SELECT rr.sharpe
                  FROM research.run_result rr
                  JOIN alpha_runs r ON r.id = rr.run_id
                 WHERE r.alpha_id = $1
                   AND r.trigger_type = 'os_validation'
                   AND r.status = 'success'
                   AND rr.sharpe IS NOT NULL
                 ORDER BY r.created_at DESC, r.id DESC
                 LIMIT 1
                """,
                alpha_id,
            )
            if sharpe_val is not None:
                sharpe_os = float(sharpe_val)
        except Exception:
            pass

    if sharpe_os is None:
        os_moments_pre = daily_moments(os_returns)
        if os_moments_pre is not None:
            sharpe_os = float(os_moments_pre.sr * math.sqrt(TRADING_DAYS_PER_YEAR))
        else:
            sharpe_os = 0.0

    if math.isnan(sharpe_os) or not math.isfinite(sharpe_os):
        sharpe_os = 0.0

    checks, sharpe_os = await score_stage2(
        conn,
        alpha_id=alpha_id,
        user_id=user_id,
        is_df=is_df,
        os_df=os_df,
        is_window=(is_start_date, is_end_date),
        os_window=(os_start_date, os_end_date),
        submitted_at=submitted_at,
        sharpe_os=sharpe_os,
        pool_spec=pool_spec(),
        is_run_id=is_run_id,
        excluded_unfinished=excluded_unfinished,
    )

    passed = all(c["status"] == "pass" for c in checks)

    if not passed:
        failed_check = next(c for c in checks if c["status"] == "fail")
        retire_reason: dict[str, Any] = {
            "stage": "os_testing",
            "check": failed_check["name"],
            "value": failed_check["value"],
            "threshold": failed_check["threshold"],
            **failed_check.get("detail", {}),
        }

        await conn.execute(
            """
            UPDATE research.alpha_submission
            SET reason = COALESCE(reason, '{}'::jsonb) || jsonb_build_object('retire_reason', $2::jsonb),
                updated_at = now()
            WHERE id = (
                SELECT id FROM research.alpha_submission
                WHERE alpha_id = $1
                ORDER BY id DESC LIMIT 1
            )
            """,
            alpha_id,
            json.dumps(retire_reason),
        )

    os_display = os_display_metrics(os_returns, sharpe_is=sharpe_is, sharpe_os=sharpe_os)

    return Stage2Result(
        passed=passed,
        os_run_id=os_run_id,
        sharpe_os=sharpe_os,
        sharpe_is=sharpe_is,
        fail=None,
        checks=checks,
        os_display=os_display,
    )
