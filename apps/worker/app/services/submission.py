from __future__ import annotations

import asyncio
from dataclasses import dataclass
import datetime as dt
import json
from typing import Any, Awaitable, Callable
import uuid

import polars as pl
import structlog

from app.db.pnl import alpha_equity_map, load_pnl_series
from app.db.writer import set_run_status, upsert_os_run
from app.services.is_window import is_window_bounds
from app.services.os_window import os_window_bounds
from app.services.correlation import CorrDecision, decide_correlation
from app.services.errors import PinnedBuildMissingError
from app.services.pipeline_checks import score_corr, score_marginal
from app.services.universe_registry import EQUITY_DIVISOR, get_universe, pool_spec
from app.services.validation_checks import Check, check

logger = structlog.get_logger()

ADMIT_LOCK_KEY = 8_100_001


@dataclass(frozen=True)
class Stage3Outcome:
    admitted: bool
    against: int | None
    replaced: list[int]
    marginal_psr: float | None = None
    marginal_check: Check | None = None
    reason: str | None = None


async def _write_stop(conn, alpha_id: int, rule: str = "", detail: dict[str, Any] | None = None) -> None:
    detail = detail or {}
    try:
        from app.pool.mega_db import write_stop
        await write_stop(conn, alpha_id, rule, detail)
    except (ImportError, ModuleNotFoundError):
        reason = {**detail, "stage": "pool", "rule": rule}
        await conn.execute(
            """
            UPDATE pool.member
            SET left_on = (now() AT TIME ZONE 'America/New_York')::date,
                left_reason = $2
            WHERE alpha_id = $1 AND left_on IS NULL
            """,
            alpha_id,
            reason,
        )


_pending_delayed_tasks: set[asyncio.Task] = set()


async def _delayed_publish_job(
    producer: Any,
    *,
    topic: str,
    alpha_id: int,
    job_id: str,
    delay_s: float,
) -> None:
    try:
        if delay_s > 0:
            await asyncio.sleep(delay_s)
        if producer is not None:
            from app.services.reconcile import publish_submission_event
            await publish_submission_event(
                producer,
                topic=topic,
                alpha_id=alpha_id,
                job_id=str(job_id),
            )
        else:
            from aiokafka import AIOKafkaProducer
            from app.config import settings as app_settings
            kafka_producer = AIOKafkaProducer(
                bootstrap_servers=app_settings.kafka_bootstrap_servers,
                value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
                key_serializer=lambda k: k.encode("utf-8") if isinstance(k, str) else k,
                request_timeout_ms=2000,
            )
            await asyncio.wait_for(kafka_producer.start(), timeout=2.0)
            try:
                from app.services.reconcile import publish_submission_event
                await publish_submission_event(kafka_producer, topic=topic, alpha_id=alpha_id, job_id=str(job_id))
            finally:
                await kafka_producer.stop()
    except asyncio.CancelledError:
        pass
    except Exception as kafka_err:
        logger.warning("submission.stage_deferred_kafka_publish_failed", error=str(kafka_err))


def schedule_delayed_republish(
    producer: Any,
    *,
    topic: str,
    alpha_id: int,
    job_id: str,
    delay_s: float,
) -> asyncio.Task:
    task = asyncio.create_task(
        _delayed_publish_job(
            producer=producer,
            topic=topic,
            alpha_id=alpha_id,
            job_id=str(job_id),
            delay_s=delay_s,
        )
    )
    _pending_delayed_tasks.add(task)
    task.add_done_callback(_pending_delayed_tasks.discard)
    return task


def cancel_delayed_republishes() -> None:
    for t in list(_pending_delayed_tasks):
        t.cancel()
    _pending_delayed_tasks.clear()


async def pool_return_series(
    conn,
    pool_ids: list[int],
    dates: list[dt.date],
    window: tuple[dt.date, dt.date],
    *,
    equity: float,
    asof: dt.datetime | None = None,
):
    import numpy as np
    from app.db.pnl import load_return_matrix

    if asof is None:
        asof = dt.datetime.now(dt.timezone.utc)

    latest_dt = await conn.fetchval(
        "SELECT max(trade_date) FROM pool.alpha_target WHERE weight IS NOT NULL"
    )
    if latest_dt is None:
        return None
    w_rows = await conn.fetch(
        "SELECT alpha_id, weight FROM pool.alpha_target WHERE trade_date = $1 AND weight IS NOT NULL",
        latest_dt,
    )
    raw_weights = {int(r["alpha_id"]): float(r["weight"]) for r in w_rows}
    sub_w = {vid: raw_weights.get(vid, 0.0) for vid in pool_ids}
    total_abs_w = sum(abs(w) for w in sub_w.values())
    if total_abs_w <= 0:
        return None
    w_norm = {vid: w / total_abs_w for vid, w in sub_w.items()}

    ret_matrix = await load_return_matrix(conn, pool_ids, window[0], window[1], equity=equity, asof=asof)
    ret_map: dict[tuple[dt.date, int], float] = {}
    for m_row in ret_matrix.iter_rows(named=True):
        ret_map[(m_row["date"], int(m_row["alpha_id"]))] = float(m_row["r"])

    r_p = np.zeros(len(dates), dtype=float)
    for i, d in enumerate(dates):
        r_p[i] = sum(w * ret_map.get((d, vid), 0.0) for vid, w in w_norm.items() if w != 0.0)
    return r_p


async def admit_stage3(
    conn,
    *,
    alpha_id: int,
    snapshot_ids: list[int],
    recheck: Callable[[list[int]], Awaitable[CorrDecision | tuple[bool, int | None]]],
    candidate_sharpe_os: float | None = None,
    candidate_os_pnl: pl.DataFrame | None = None,
    os_window: tuple[dt.date, dt.date] | None = None,
    marginal_min_n: int | None = None,
    book_size: float | None = None,
) -> Stage3Outcome:
    target_id = alpha_id
    async with conn.transaction():
        await conn.execute("select pg_advisory_xact_lock($1)", ADMIT_LOCK_KEY)

        rows = await conn.fetch("SELECT alpha_id FROM pool.member WHERE left_on IS NULL")
        known = set(snapshot_ids)
        delta = [r["alpha_id"] for r in rows
                 if r["alpha_id"] not in known and r["alpha_id"] != target_id]

        corr_res = await recheck(delta)
        if isinstance(corr_res, tuple):
            passed, against = corr_res
            correlated = []
            corr = None
        else:
            passed = corr_res.passed
            against = corr_res.against
            correlated = corr_res.correlated
            corr = corr_res

        if not passed:
            return Stage3Outcome(admitted=False, against=against, replaced=[])

        live_ids = [r["alpha_id"] for r in rows if r["alpha_id"] != target_id]
        p_minus_c = [vid for vid in live_ids if vid not in correlated]
        n_pool = len(p_minus_c)

        if marginal_min_n is not None:
            min_n = marginal_min_n
        else:
            try:
                from app.services.universe_registry import pool_spec
                min_n = pool_spec().marginal_gate_min_n
            except Exception:
                min_n = 10

        if book_size is not None:
            raw_book = book_size
        else:
            try:
                raw_book = pool_spec().book_size
            except Exception:
                raw_book = 20_000_000.0
        equity = EQUITY_DIVISOR * raw_book

        marginal_check: Check | None = None
        marginal_psr_val: float | None = None
        marginal_gate_ran = False
        r_p = None
        r_cand = None

        if candidate_os_pnl is None or os_window is None:
            os_run_row = await conn.fetchrow(
                "SELECT r.id, r.anchor_date "
                "FROM alpha_runs r "
                "WHERE r.alpha_id = $1 AND r.trigger_type = 'os_validation' AND r.status = 'success' "
                "ORDER BY r.created_at DESC, r.id DESC LIMIT 1",
                target_id,
            )
            if os_run_row and os_run_row["anchor_date"]:
                if os_window is None:
                    os_window = os_window_bounds(os_run_row["anchor_date"])
                if candidate_os_pnl is None:
                    candidate_os_pnl = await load_pnl_series(conn, target_id, os_window, run_ids=[os_run_row["id"]])

        cand_equity = equity
        if candidate_os_pnl is not None and not candidate_os_pnl.is_empty() and "pnl" in candidate_os_pnl.columns:
            cand_equity = (await alpha_equity_map(conn, [target_id], default_equity=equity))[target_id]

        if n_pool >= min_n and candidate_os_pnl is not None and not candidate_os_pnl.is_empty() and os_window is not None:
            import numpy as np

            cand_dates = candidate_os_pnl["date"].to_list()
            r_p_arr = await pool_return_series(conn, p_minus_c, cand_dates, os_window, equity=equity)
            if r_p_arr is not None:
                if "pnl" in candidate_os_pnl.columns:
                    r_cand = np.asarray(candidate_os_pnl["pnl"].to_list(), dtype=float) / cand_equity
                else:
                    r_cand = np.asarray(candidate_os_pnl["r"].to_list(), dtype=float)

                r_p = r_p_arr
                marginal_check = score_marginal(
                    r_cand=r_cand,
                    r_p=r_p,
                    n_pool=n_pool,
                    min_n=min_n,
                    significance=pool_spec().significance,
                )
                if marginal_check is not None:
                    marginal_gate_ran = True
                    marginal_psr_val = float(marginal_check["value"])
                    if marginal_check["status"] != "pass":
                        return Stage3Outcome(
                            admitted=False,
                            against=None,
                            replaced=[],
                            marginal_psr=marginal_psr_val,
                            marginal_check=marginal_check,
                            reason="MARGINAL_CONTRIBUTION",
                        )

        try:
            from zoneinfo import ZoneInfo
            admitted_on = dt.datetime.now(ZoneInfo("America/New_York")).date()
        except Exception:
            admitted_on = dt.date.today()

        await conn.execute(
            """
            INSERT INTO pool.member (alpha_id, admitted_on, frozen_at)
            VALUES ($1, $2, now())
            ON CONFLICT (alpha_id) DO UPDATE
                SET left_on = NULL,
                    left_reason = NULL,
                    admitted_on = COALESCE(pool.member.admitted_on, EXCLUDED.admitted_on)
            """,
            target_id,
            admitted_on,
        )
        await conn.execute(
            """
            UPDATE research.alpha_submission
            SET stage = 'pool',
                verdict = 'admitted',
                decided_at = COALESCE(decided_at, now()),
                last_error = NULL,
                updated_at = now()
            WHERE id = (
                SELECT id FROM research.alpha_submission
                WHERE alpha_id = $1
                ORDER BY id DESC LIMIT 1
            )
            """,
            target_id,
        )

        replaced: list[int] = []
        if correlated:
            winner_sharpe = candidate_sharpe_os if candidate_sharpe_os is not None else await _sharpe_of(conn, target_id)
            for loser_id in correlated:
                sharpe_loser = getattr(corr, "sharpes", {}).get(loser_id)
                if sharpe_loser is None:
                    sharpe_loser = await _sharpe_of(conn, loser_id)
                rho = getattr(corr, "rhos", {}).get(loser_id)
                if rho is None:
                    rho = corr.max_corr if corr else None
                reason = {
                    "replaced_by": target_id,
                    "rho": rho,
                    "sharpe_loser": sharpe_loser,
                    "sharpe_winner": winner_sharpe,
                }
                await _write_stop(conn, loser_id, "duplicate_replaced", reason)
                replaced.append(loser_id)

        try:
            import numpy as np
            from scipy.stats import norm
            from app.pool.stops import freeze_stop_params
            from app.pool.mega_db import write_stop_params
            from app.services.universe_registry import pool_spec

            ps = pool_spec()
            z_alpha = float(norm.ppf(ps.significance))
            arl0 = float(ps.arl0_days)

            if r_cand is None and candidate_os_pnl is not None and not candidate_os_pnl.is_empty():
                if "pnl" in candidate_os_pnl.columns:
                    cand_vals = candidate_os_pnl["pnl"].to_list()
                    r_cand = np.asarray(cand_vals, dtype=float) / cand_equity
                else:
                    cand_vals = candidate_os_pnl["r"].to_list()
                    r_cand = np.asarray(cand_vals, dtype=float)

            if r_cand is not None and len(r_cand) >= 2:
                stop_p = freeze_stop_params(
                    r_cand,
                    r_p if marginal_gate_ran else None,
                    z_alpha=z_alpha,
                    arl0=arl0,
                    n_pool=n_pool,
                    min_n=min_n,
                )
                if stop_p is not None:
                    await write_stop_params(conn, target_id, stop_p, admitted_on)
        except (ImportError, ModuleNotFoundError):
            pass

        return Stage3Outcome(
            admitted=True,
            against=None,
            replaced=replaced,
            marginal_psr=marginal_psr_val,
            marginal_check=marginal_check,
        )


def _jsonb_value(value: dict) -> dict:
    return json.loads(json.dumps(value, default=str))


async def admit_with_delta_recheck(
    conn,
    *,
    alpha_id: int,
    snapshot_ids: list[int],
    recheck: Callable[[list[int]], Awaitable[tuple[bool, int | None]]],
) -> tuple[bool, int | None]:
    outcome = await admit_stage3(conn, alpha_id=alpha_id, snapshot_ids=snapshot_ids, recheck=recheck)
    return outcome.admitted, outcome.against


async def _gate_still_passes(conn, is_run_id: int) -> bool:
    row = await conn.fetchrow(
        "select is_gate from research.run_result where run_id = $1", is_run_id)
    if not row or row["is_gate"] is None:
        return False
    gate = row["is_gate"]
    if isinstance(gate, str):
        try:
            gate = json.loads(gate)
        except Exception:
            return False
    if isinstance(gate, list):
        if not gate:
            return False
        return not any(c.get("status") == "FAIL" for c in gate if isinstance(c, dict))
    if isinstance(gate, dict):
        checks = gate.get("checks", list(gate.values()))
        if not checks:
            return False
        return not any(c.get("status") == "FAIL" for c in checks if isinstance(c, dict))
    return False


async def _load_artifact(conn, alpha_id: int) -> dict:
    target_id = alpha_id
    raw = await conn.fetchval(
        "select compiled_artifact from research.alpha where id = $1", target_id)
    if raw is None:
        raise ValueError(f"alpha {target_id} không có compiled_artifact")
    wrapped = json.loads(raw) if isinstance(raw, str) else raw
    if not wrapped:
        raise ValueError(f"alpha {target_id} không có compiled_artifact")
    artifact = wrapped.get("artifact")
    if artifact is None:
        raise ValueError(f"alpha {target_id}.compiled_artifact không có khoá 'artifact'")
    return artifact


async def _is_build_id(conn, is_run_id: int) -> str:
    build_id = await conn.fetchval(
        "select data_build_id from research.alpha_runs where id = $1", is_run_id)
    if not build_id:
        raise ValueError(f"run {is_run_id} không có data_build_id để ghim")
    return build_id


run_stage1 = None
run_stage2 = None


async def _sharpe_of(conn, alpha_id: int) -> float:
    target_id = alpha_id
    val = await conn.fetchval(
        "select rr.sharpe from research.run_result rr "
        "join alpha_runs r on r.id = rr.run_id "
        "where r.alpha_id = $1 and r.trigger_type = 'os_validation' "
        "and r.status = 'success' order by r.created_at desc, r.id desc limit 1",
        target_id)
    return float(val) if val is not None else 0.0


async def _pinned_runs_for_pool_alpha(conn, alpha_id: int) -> list[int]:
    target_id = alpha_id
    rows = await conn.fetch(
        "select distinct on (trigger_type) id from alpha_runs "
        "where alpha_id = $1 and status = 'success' "
        "and trigger_type in ('manual', 'os_validation') "
        "order by trigger_type, created_at desc, id desc",
        target_id,
    )
    return [r["id"] for r in rows]


async def _compute_stage1_check_readonly(
    conn: Any,
    *,
    alpha_id: int,
    is_run_id: int,
) -> tuple[list[dict], dict | None]:
    target_id = alpha_id
    try:
        bi_row = await conn.fetchrow(
            "SELECT rr.sharpe, ar.anchor_date, a.settings "
            "FROM research.run_result rr "
            "JOIN alpha_runs ar ON ar.id = rr.run_id "
            "JOIN research.alpha a ON a.id = ar.alpha_id "
            "WHERE rr.run_id = $1",
            is_run_id,
        )
        if (
            not bi_row
            or bi_row["sharpe"] is None
            or bi_row["anchor_date"] is None
        ):
            logger.warning(
                "submission.stage1_readonly.incomplete_backtest_info",
                alpha_id=target_id,
                is_run_id=is_run_id,
            )
            return [], None

        raw_settings = bi_row["settings"]
        settings = {}
        if isinstance(raw_settings, str):
            settings = json.loads(raw_settings)
        elif isinstance(raw_settings, dict):
            settings = raw_settings

        universe_name = settings.get("universe")
        if not universe_name:
            logger.warning(
                "submission.stage1_readonly.missing_universe",
                alpha_id=target_id,
                is_run_id=is_run_id,
            )
            return [], None

        universe = get_universe(universe_name)

        candidate_sharpe = float(bi_row["sharpe"])
        window = is_window_bounds(bi_row["anchor_date"])

        candidate_pnl = await load_pnl_series(conn, target_id, window, [is_run_id])
        if candidate_pnl.is_empty():
            logger.warning(
                "submission.stage1_readonly.empty_pnl",
                alpha_id=target_id,
                is_run_id=is_run_id,
            )
            return [], None

        t_rows = await conn.fetch(
            "SELECT ast.alpha_id AS alpha_id, sub.is_run_id AS submitted_run_id, rr.sharpe "
            "FROM research.alpha_state ast "
            "JOIN research.alpha_submission sub ON sub.id = ast.last_submission_id "
            "JOIN research.run_result rr ON rr.run_id = sub.is_run_id "
            "WHERE ast.state IN ('os_testing', 'live') "
            "  AND ast.alpha_id <> $1 "
            "  AND (sub.last_error IS NULL OR sub.last_error NOT LIKE 'build_missing:%') "
            "  AND sub.is_run_id IS NOT NULL "
            "  AND rr.sharpe IS NOT NULL",
            target_id,
        )

        pool: list[tuple[int, pl.DataFrame, float]] = []
        for r in t_rows:
            other_vid = r["alpha_id"]
            other_run_id = r["submitted_run_id"]
            other_sharpe = float(r["sharpe"])
            other_pnl = await load_pnl_series(conn, other_vid, window, [other_run_id])
            pool.append((other_vid, other_pnl, other_sharpe))

        thresholds = {
            "corr_threshold": universe.corr_threshold,
            "corr_sharpe_margin": universe.corr_sharpe_margin,
            "min_overlap_days": 60,
        }

        decision = decide_correlation(candidate_pnl, candidate_sharpe, pool, window, thresholds)

        c = check(
            stage=1,
            name="POOL_CORRELATION_IS",
            status="pass" if decision.passed else "fail",
            value=decision.max_corr,
            threshold=universe.corr_threshold,
            detail={
                "against": decision.against,
                "thresholds_used": thresholds,
            },
        )
        s1_correlation = {
            "max": decision.max_corr,
            "against": decision.against,
            "correlated": [decision.against] if decision.against is not None else [],
            "skipped": False,
        }
        return [c], s1_correlation
    except Exception as exc:
        logger.warning(
            "submission.stage1_readonly.failed",
            alpha_id=target_id,
            is_run_id=is_run_id,
            error=str(exc),
        )
        return [], None


async def run_submission(conn, backtest_service, job: dict) -> dict:
    alpha_id = job.get("alpha_id")
    if alpha_id is None:
        raise ValueError("Job missing alpha_id")

    sub_id: int | None = None
    sub_row = None
    job_id_param = job.get("job_id")
    if job_id_param:
        try:
            job_uuid = uuid.UUID(str(job_id_param))
            sub_row = await conn.fetchrow(
                """
                SELECT s.id, s.alpha_id, s.job_id, s.is_run_id, s.os_run_id, s.stage, s.verdict, s.reason, ast.state
                FROM research.alpha_submission s
                JOIN research.alpha_state ast ON ast.alpha_id = s.alpha_id
                WHERE s.job_id = $1 AND s.alpha_id = $2
                """,
                job_uuid,
                alpha_id,
            )
        except (ValueError, TypeError):
            pass

    if not sub_row:
        sub_row = await conn.fetchrow(
            """
            SELECT s.id, s.alpha_id, s.job_id, s.is_run_id, s.os_run_id, s.stage, s.verdict, s.reason, ast.state
            FROM research.alpha_submission s
            JOIN research.alpha_state ast ON ast.alpha_id = s.alpha_id
            WHERE s.alpha_id = $1
            ORDER BY s.id DESC
            LIMIT 1
            """,
            alpha_id,
        )

    if sub_row is None:
        alpha_exists = await conn.fetchval("SELECT 1 FROM research.alpha WHERE id = $1", alpha_id)
        if not alpha_exists:
            raise ValueError(f"Alpha {alpha_id} not found")
        state = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", alpha_id)
        if state in ("live", "rejected", "decommissioned"):
            return {"decision": state, "reason": None, "alpha_run_id": None}
        raise ValueError(f"Alpha {alpha_id} has no submission")

    sub_id = sub_row["id"]
    status = sub_row["state"]
    job_id = str(sub_row["job_id"])
    is_run_id = sub_row["is_run_id"]

    if status in ("live", "rejected", "decommissioned"):
        return {"decision": status, "reason": None, "alpha_run_id": sub_row["os_run_id"] or is_run_id}

    os_run_id: int | None = None
    try:
        if is_run_id is None and status in ("submitted", "os_testing"):
            raise ValueError(f"Alpha {alpha_id} has no submitted_run_id")

        run_row = await conn.fetchrow(
            "SELECT a.settings "
            "FROM alpha_runs ar "
            "JOIN research.alpha a ON a.id = ar.alpha_id "
            "WHERE ar.id = $1",
            is_run_id,
        )
        if run_row is None:
            raise ValueError(f"Run {is_run_id} not found in DB for alpha {alpha_id}")

        raw_settings = run_row["settings"]
        if not raw_settings:
            raise ValueError(f"Run {is_run_id} has no settings resolved in DB")

        if isinstance(raw_settings, str):
            settings = json.loads(raw_settings)
        elif isinstance(raw_settings, dict):
            settings = dict(raw_settings)
        else:
            raise ValueError(f"Run {is_run_id} has invalid settings format in DB: {type(raw_settings)}")

        if not settings:
            raise ValueError(f"Run {is_run_id} has no settings resolved in DB")

        universe_name = settings.get("universe")
        if not universe_name:
            raise ValueError(f"Run {is_run_id} has no universe in settings")

        settings["universe"] = universe_name
        universe = get_universe(universe_name)

        if is_run_id is not None and not await _gate_still_passes(conn, is_run_id):
            await conn.execute(
                "UPDATE research.alpha_submission SET last_error = 'gate_stale', updated_at = now() WHERE id = $1",
                sub_id,
            )
            return {"decision": "errored", "reason": "gate_stale", "alpha_run_id": None}

        s1_checks: list[Check] = []
        s1_correlation: dict[str, Any] | None = None

        if status == "submitted":
            fn_s1 = run_stage1
            if fn_s1 is None:
                from app.services.stage1 import run_stage1 as fn_s1
            res1 = await fn_s1(conn, alpha_id=alpha_id, universe=universe)
            s1_checks = res1.checks
            s1_correlation = {
                "max": res1.rho,
                "against": res1.against,
                "correlated": [res1.against] if res1.against is not None else [],
                "skipped": False,
            }
            if not res1.passed:
                reason = f"correlated_with:{res1.against}"
                val_res = {
                    "decision": "rejected",
                    "reason": reason,
                    "stage": 1,
                    "checks": s1_checks,
                    "correlation": s1_correlation,
                    "os": None,
                    "settings_used": settings,
                }
                await conn.execute(
                    """
                    UPDATE research.alpha_submission
                    SET verdict = 'rejected',
                        reason = $1,
                        decided_at = now(),
                        last_error = NULL,
                        updated_at = now()
                    WHERE id = $2
                    """,
                    _jsonb_value(val_res),
                    sub_id,
                )
                return {"decision": "rejected", "reason": reason, "alpha_run_id": is_run_id}

            status = "os_testing"
            await conn.execute(
                "UPDATE research.alpha_submission SET stage = 'os', last_error = NULL, updated_at = now() WHERE id = $1",
                sub_id,
            )
        else:
            sub_reason = sub_row["reason"] if sub_row else None
            if sub_reason:
                if isinstance(sub_reason, str):
                    sub_reason = json.loads(sub_reason)
                if isinstance(sub_reason, dict):
                    raw_checks = sub_reason.get("checks", [])
                    s1_checks = [c for c in raw_checks if isinstance(c, dict) and c.get("stage") == 1]
                    s1_correlation = sub_reason.get("correlation")

            if not s1_checks and is_run_id is not None:
                computed_checks, computed_corr = await _compute_stage1_check_readonly(
                    conn, alpha_id=alpha_id, is_run_id=is_run_id
                )
                if computed_checks:
                    s1_checks = computed_checks
                    s1_correlation = computed_corr

        fn_s2 = run_stage2
        if fn_s2 is None:
            from app.services.stage2 import run_stage2 as fn_s2
        from app.services.stage_deferred import StageDeferred, jittered_delay

        try:
            res2 = await fn_s2(
                conn,
                backtest_service,
                alpha_id=alpha_id,
                job_id=str(job_id),
                is_run_id=is_run_id,
                settings=settings,
                universe=universe,
            )
        except StageDeferred as exc:
            producer = job.get("producer")
            topic = job.get("topic")
            if not topic:
                try:
                    from app.config import settings as app_settings
                    topic = getattr(app_settings, "kafka_topic_submission_jobs", "submission.jobs")
                except Exception:
                    topic = "submission.jobs"

            delayed_task = schedule_delayed_republish(
                producer,
                topic=topic,
                alpha_id=alpha_id,
                job_id=str(job_id),
                delay_s=jittered_delay(exc.retry_after_s),
            )

            await conn.execute(
                "UPDATE research.alpha_submission SET updated_at = now() WHERE id = $1",
                sub_id,
            )
            return {
                "decision": "deferred",
                "reason": "stage2_deferred_pending_trial_runs",
                "retry_after_s": exc.retry_after_s,
                "alpha_run_id": None,
                "_task": delayed_task,
            }
        os_run_id = res2.os_run_id

        returns_val = await conn.fetchval(
            "SELECT returns FROM research.run_result WHERE run_id = $1", os_run_id
        )
        os_returns = float(returns_val) if returns_val is not None else 0.0
        os_info = {
            "sharpe": res2.sharpe_os,
            "returns": os_returns,
            "ref_backtest_info": os_run_id,
        }
        os_info.update(getattr(res2, "os_display", None) or {})
        checks_so_far = s1_checks + res2.checks

        if not res2.passed:
            if res2.fail is not None:
                reason = f"trigger_{res2.fail.trigger}"
            else:
                failed_check = next((c for c in res2.checks if c["status"] == "fail"), None)
                reason = failed_check["name"] if failed_check else "os_failed"

            val_res = {
                "decision": "rejected",
                "reason": reason,
                "stage": 2,
                "checks": checks_so_far,
                "correlation": s1_correlation,
                "os": os_info,
                "settings_used": settings,
            }
            await conn.execute(
                """
                UPDATE research.alpha_submission
                SET os_run_id = $1,
                    verdict = 'rejected',
                    reason = $2,
                    decided_at = now(),
                    last_error = NULL,
                    updated_at = now()
                WHERE id = $3
                """,
                os_run_id,
                _jsonb_value(val_res),
                sub_id,
            )
            return {"decision": "rejected", "reason": reason, "alpha_run_id": os_run_id}

        await conn.execute(
            """
            UPDATE research.alpha_submission
            SET os_run_id = $1,
                last_error = NULL,
                updated_at = now()
            WHERE id = $2
            """,
            os_run_id,
            sub_id,
        )

        os_bi = await conn.fetchrow(
            "SELECT anchor_date FROM alpha_runs WHERE id = $1", os_run_id
        )
        if not os_bi or not os_bi["anchor_date"]:
            raise ValueError(f"Run {os_run_id} missing anchor_date in alpha_runs")
        os_window = os_window_bounds(os_bi["anchor_date"])

        candidate_os_pnl = await load_pnl_series(conn, alpha_id, os_window, run_ids=[os_run_id])

        rows = await conn.fetch(
            "SELECT alpha_id FROM pool.member WHERE left_on IS NULL AND alpha_id <> $1", alpha_id
        )
        snapshot_ids = [r["alpha_id"] for r in rows]
        pool: list[tuple[int, pl.DataFrame, float]] = []
        for vid in snapshot_ids:
            os_run_row = await conn.fetchrow(
                "SELECT id FROM alpha_runs WHERE alpha_id = $1 AND trigger_type = 'os_validation' AND status = 'success' ORDER BY created_at DESC, id DESC LIMIT 1",
                vid,
            )
            if not os_run_row:
                logger.warning("stage3.pool_member_missing_os_run", alpha_id=vid)
                continue
            other_pnl = await load_pnl_series(conn, vid, os_window, run_ids=[os_run_row["id"]])
            other_sharpe = await _sharpe_of(conn, vid)
            pool.append((vid, other_pnl, other_sharpe))

        initial_chk, initial_corr = score_corr(
            name="POOL_CORRELATION_OS",
            stage=3,
            candidate_pnl=candidate_os_pnl,
            candidate_sharpe=res2.sharpe_os,
            pool=pool,
            window=os_window,
            universe=universe,
        )
        last_corr = [initial_corr]
        last_chk = [initial_chk]

        async def _recheck(delta_ids: list[int]) -> CorrDecision:
            if not delta_ids:
                return initial_corr
            extra = []
            for d_vid in delta_ids:
                d_os_run = await conn.fetchrow(
                    "SELECT id FROM alpha_runs WHERE alpha_id = $1 AND trigger_type = 'os_validation' AND status = 'success' ORDER BY created_at DESC, id DESC LIMIT 1",
                    d_vid,
                )
                if not d_os_run:
                    logger.warning("stage3.pool_member_missing_os_run", alpha_id=d_vid)
                    continue
                d_pnl = await load_pnl_series(conn, d_vid, os_window, run_ids=[d_os_run["id"]])
                d_sharpe = await _sharpe_of(conn, d_vid)
                extra.append((d_vid, d_pnl, d_sharpe))
            d_chk, d_res = score_corr(
                name="POOL_CORRELATION_OS",
                stage=3,
                candidate_pnl=candidate_os_pnl,
                candidate_sharpe=res2.sharpe_os,
                pool=pool + extra,
                window=os_window,
                universe=universe,
            )
            last_corr[0] = d_res
            last_chk[0] = d_chk
            return d_res

        outcome = await admit_stage3(
            conn,
            alpha_id=alpha_id,
            snapshot_ids=snapshot_ids,
            recheck=_recheck,
            candidate_sharpe_os=res2.sharpe_os,
            candidate_os_pnl=candidate_os_pnl,
            os_window=os_window,
            marginal_min_n=pool_spec().marginal_gate_min_n,
        )
        final_corr = last_corr[0]
        stage3_check = last_chk[0]
        all_checks = checks_so_far + [stage3_check]
        if outcome.marginal_check is not None:
            all_checks.append(outcome.marginal_check)

        if not outcome.admitted:
            if outcome.against is not None:
                reason = f"correlated_with:{outcome.against}"
            elif outcome.reason:
                reason = outcome.reason
            else:
                reason = "MARGINAL_CONTRIBUTION"

            val_res = {
                "decision": "rejected",
                "reason": reason,
                "stage": 3,
                "checks": all_checks,
                "correlation": {
                    "max": final_corr.max_corr,
                    "against": outcome.against,
                    "correlated": final_corr.correlated,
                    "skipped": bool(final_corr.skipped),
                },
                "os": os_info,
                "settings_used": settings,
            }
            if outcome.marginal_psr is not None:
                val_res["marginal_psr"] = outcome.marginal_psr

            await conn.execute(
                """
                UPDATE research.alpha_submission
                SET os_run_id = $1,
                    verdict = 'rejected',
                    reason = $2,
                    decided_at = now(),
                    last_error = NULL,
                    updated_at = now()
                WHERE id = $3
                """,
                os_run_id,
                _jsonb_value(val_res),
                sub_id,
            )
            return {"decision": "rejected", "reason": reason, "alpha_run_id": os_run_id}

        val_res = {
            "decision": "live",
            "reason": None,
            "stage": 3,
            "checks": all_checks,
            "correlation": {
                "max": final_corr.max_corr,
                "against": None,
                "correlated": final_corr.correlated,
                "skipped": bool(final_corr.skipped),
            },
            "os": os_info,
            "settings_used": settings,
        }
        if outcome.marginal_psr is not None:
            val_res["marginal_psr"] = outcome.marginal_psr

        await conn.execute(
            """
            INSERT INTO pool.member (alpha_id, admitted_on, frozen_at)
            VALUES ($1, (now() AT TIME ZONE 'America/New_York')::date, now())
            ON CONFLICT (alpha_id) DO UPDATE
                SET left_on = NULL,
                    left_reason = NULL,
                    admitted_on = COALESCE(pool.member.admitted_on, EXCLUDED.admitted_on)
            """,
            alpha_id,
        )
        await conn.execute(
            """
            UPDATE research.alpha_submission
            SET os_run_id = $1,
                stage = 'pool',
                verdict = 'admitted',
                reason = $2,
                decided_at = now(),
                last_error = NULL,
                updated_at = now()
            WHERE id = $3
            """,
            os_run_id,
            _jsonb_value(val_res),
            sub_id,
        )
        return {"decision": "live", "reason": None, "alpha_run_id": os_run_id}

    except Exception as exc:
        if isinstance(exc, PinnedBuildMissingError):
            last_err = f"build_missing: {exc.build_id}: {exc.original_message or str(exc)}"
        else:
            raw_err = str(exc)
            if raw_err.startswith("build_missing:"):
                raw_err = raw_err[len("build_missing:"):].lstrip()
            last_err = raw_err

        if sub_id is not None:
            await conn.execute(
                "UPDATE research.alpha_submission SET last_error = $2, updated_at = now() WHERE id = $1",
                sub_id,
                last_err,
            )
        return {"decision": "errored", "reason": last_err, "alpha_run_id": os_run_id}
