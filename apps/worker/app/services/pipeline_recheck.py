from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np
import polars as pl
from scipy.stats import norm

from app.config import get_settings
from app.db.health import record_health_safely
from app.db.pnl import alpha_equity_map, load_pnl_series
from app.db.writer import upsert_os_run
from app.pool.mega_db import write_stop, write_stop_params
from app.pool.stops import freeze_stop_params
from app.services.backtest import BacktestService, OSComputed, persist_os
from app.services.correlation import evaluate_self_correlation
from app.services.is_gate import build_self_correlation_check, evaluate_is_gate
from app.services.is_window import is_window_bounds
from app.services.metrics import Metrics
from app.services.os_window import OSWindow, os_window_bounds
from app.services.pipeline_checks import score_corr, score_marginal, score_stage2
from app.services.portfolio import PORTFOLIO_RULE_VERSION
from app.services.resource_meter import Usage, UsageMeter
from app.services.submission import ADMIT_LOCK_KEY, _load_artifact, pool_return_series
from app.services.universe_registry import EQUITY_DIVISOR, UniverseSpec, get_universe, pool_spec
from app.services.validation_checks import Check

NS = uuid.UUID("6f9619ff-8b86-d011-b42d-00c04fc964ff")


def get_is_gate_check_names() -> set[str]:
    import ast
    import inspect
    import app.services.is_gate as is_gate_mod

    try:
        source = inspect.getsource(is_gate_mod.evaluate_is_gate)
        tree = ast.parse(source)
        names = {
            v.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Dict)
            for k, v in zip(node.keys, node.values)
            if getattr(k, "value", None) == "name" and isinstance(getattr(v, "value", None), str)
        }
        if names:
            return names
    except Exception:
        pass

    dummy_m = Metrics(
        returns=0.0,
        volatility=0.0,
        sharpe=0.0,
        max_drawdown=0.0,
        turnover=0.0,
        fitness=0.0,
        margin=0.0,
        win_rate=0.0,
        long_count=0,
        short_count=0,
    )
    sample_checks, _ = evaluate_is_gate(dummy_m, pl.DataFrame(), 0.0)
    return {c["name"] for c in sample_checks}


@dataclass
class Candidate:
    alpha_id: int = 0
    submission_id: int | None = None
    submitted_at: dt.datetime = None  # type: ignore
    is_checks: list[Check] = field(default_factory=list)
    is_pnl: pl.DataFrame = field(default_factory=pl.DataFrame)
    is_sharpe: float = 0.0
    os_pnl: pl.DataFrame = field(default_factory=pl.DataFrame)
    os_sharpe: float = 0.0
    stage2_checks: list[Check] = field(default_factory=list)
    user_id: int = 0
    is_window: tuple[dt.date, dt.date] | None = None
    os_window: tuple[dt.date, dt.date] | None = None
    new_is_run_id: int | None = None
    computed_os: Any = None
    settings: dict | None = None
    os_usage: Usage = Usage.EMPTY


@dataclass
class RecheckResult:
    alpha_id: int = 0
    passed: bool = False
    failed_stage: str | None = None
    checks: list[Check] = field(default_factory=list)
    replaced_by: int | None = None
    detail: dict[str, Any] = field(default_factory=dict)


def replay(
    candidates: list[Candidate],
    universe: UniverseSpec,
    weights: dict[int, float],
    min_n: int,
    significance: float,
) -> list[RecheckResult]:
    survivors: list[Candidate] = []
    results: dict[int, RecheckResult] = {}

    for cand in candidates:
        all_checks: list[Check] = []

        same_user_survivors = [s for s in survivors if s.user_id == cand.user_id]
        self_pool = [(s.alpha_id, s.is_pnl, s.is_sharpe) for s in same_user_survivors]
        is_win = cand.is_window or (cand.is_pnl["date"].min(), cand.is_pnl["date"].max())
        thresholds = {
            "corr_threshold": universe.corr_threshold,
            "corr_sharpe_margin": universe.corr_sharpe_margin,
            "min_overlap_days": 60,
        }
        self_res = evaluate_self_correlation(
            cand.is_pnl, cand.is_sharpe, self_pool, is_win, thresholds
        )
        self_check = build_self_correlation_check(
            self_res, thresholds["corr_threshold"], thresholds["corr_sharpe_margin"]
        )

        merged_is: list[Check] = []
        found_self = False
        for chk in cand.is_checks:
            chk_name = chk.get("name", "")
            if chk_name.lower() in ("self-correlation", "self_correlation"):
                merged_is.append(self_check)
                found_self = True
            else:
                merged_is.append(chk)
        if not found_self:
            merged_is.append(self_check)

        is_passed = all(
            str(chk.get("status", "")).upper() == "PASS" for chk in merged_is
        )
        if not is_passed:
            results[cand.alpha_id] = RecheckResult(
                alpha_id=cand.alpha_id,
                passed=False,
                failed_stage="is",
                checks=merged_is,
            )
            continue

        all_checks.extend(merged_is)

        pool_is = [(s.alpha_id, s.is_pnl, s.is_sharpe) for s in survivors]
        c1, dec1 = score_corr(
            name="POOL_CORRELATION_IS",
            stage=1,
            candidate_pnl=cand.is_pnl,
            candidate_sharpe=cand.is_sharpe,
            pool=pool_is,
            window=is_win,
            universe=universe,
        )
        all_checks.append(c1)
        if not dec1.passed:
            results[cand.alpha_id] = RecheckResult(
                alpha_id=cand.alpha_id,
                passed=False,
                failed_stage="stage1",
                checks=all_checks,
            )
            continue

        all_checks.extend(cand.stage2_checks)
        s2_passed = all(
            str(chk.get("status", "")).upper() == "PASS"
            for chk in cand.stage2_checks
        )
        if not s2_passed:
            results[cand.alpha_id] = RecheckResult(
                alpha_id=cand.alpha_id,
                passed=False,
                failed_stage="stage2",
                checks=all_checks,
            )
            continue

        os_win = cand.os_window or (cand.os_pnl["date"].min(), cand.os_pnl["date"].max())
        pool_os = [(s.alpha_id, s.os_pnl, s.os_sharpe) for s in survivors]
        c3, dec3 = score_corr(
            name="POOL_CORRELATION_OS",
            stage=3,
            candidate_pnl=cand.os_pnl,
            candidate_sharpe=cand.os_sharpe,
            pool=pool_os,
            window=os_win,
            universe=universe,
        )
        all_checks.append(c3)
        if not dec3.passed:
            results[cand.alpha_id] = RecheckResult(
                alpha_id=cand.alpha_id,
                passed=False,
                failed_stage="stage3",
                checks=all_checks,
            )
            continue

        p_minus_c = [s for s in survivors if s.alpha_id not in dec3.correlated]
        n_pool = len(p_minus_c)
        if n_pool >= min_n:
            sub_w = {s.alpha_id: weights.get(s.alpha_id, 0.0) for s in p_minus_c}
            total_abs_w = sum(abs(w) for w in sub_w.values())
            if total_abs_w > 0:
                w_norm = {vid: w / total_abs_w for vid, w in sub_w.items()}
                cand_vals = cand.os_pnl["pnl" if "pnl" in cand.os_pnl.columns else "r"].to_list()
                r_cand = np.asarray(cand_vals, dtype=float)
                dates = cand.os_pnl["date"].to_list()
                survivor_maps = {
                    s.alpha_id: dict(
                        zip(s.os_pnl["date"], s.os_pnl["pnl" if "pnl" in s.os_pnl.columns else "r"])
                    )
                    for s in p_minus_c
                }
                r_p_arr = np.zeros(len(dates), dtype=float)
                for i, d in enumerate(dates):
                    r_p_arr[i] = sum(
                        w_norm[s.alpha_id] * survivor_maps[s.alpha_id].get(d, 0.0)
                        for s in p_minus_c
                    )

                marginal_check = score_marginal(
                    r_cand=r_cand,
                    r_p=r_p_arr,
                    n_pool=n_pool,
                    min_n=min_n,
                    significance=significance,
                )
                if marginal_check is not None:
                    all_checks.append(marginal_check)
                    if marginal_check.get("status") != "pass":
                        results[cand.alpha_id] = RecheckResult(
                            alpha_id=cand.alpha_id,
                            passed=False,
                            failed_stage="stage3",
                            checks=all_checks,
                        )
                        continue

        if dec3.correlated:
            for loser_id in dec3.correlated:
                loser = next((s for s in survivors if s.alpha_id == loser_id), None)
                if loser is not None:
                    survivors = [s for s in survivors if s.alpha_id != loser_id]
                    loser_detail = {
                        "replaced_by": cand.alpha_id,
                        "rho": dec3.max_corr,
                        "sharpe_loser": loser.os_sharpe,
                        "sharpe_winner": cand.os_sharpe,
                    }
                    if loser_id in results:
                        results[loser_id].passed = False
                        results[loser_id].failed_stage = "stage3"
                        results[loser_id].replaced_by = cand.alpha_id
                        results[loser_id].detail = loser_detail

        survivors.append(cand)
        results[cand.alpha_id] = RecheckResult(
            alpha_id=cand.alpha_id,
            passed=True,
            failed_stage=None,
            checks=all_checks,
            replaced_by=None,
        )

    return [results[c.alpha_id] for c in candidates]


async def load_candidates(conn, backtest_service=None) -> list[Candidate]:
    svc = backtest_service or BacktestService()

    rows = await conn.fetch(
        """
        SELECT m.alpha_id AS id, a.user_id, sub.id AS submission_id, sub.submitted_at, sub.is_run_id AS submitted_run_id, a.compiled_artifact AS parameters
        FROM pool.member m
        JOIN research.alpha a ON a.id = m.alpha_id
        LEFT JOIN LATERAL (
            SELECT id, submitted_at, is_run_id
            FROM research.alpha_submission
            WHERE alpha_id = m.alpha_id
            ORDER BY id DESC LIMIT 1
        ) sub ON TRUE
        WHERE m.left_on IS NULL
        ORDER BY sub.submitted_at ASC, m.alpha_id ASC
        """
    )

    candidates: list[Candidate] = []

    for r in rows:
        vid = int(r["id"])
        user_id = int(r["user_id"])
        sub_id = int(r["submission_id"]) if r["submission_id"] is not None else None
        submitted_at = r["submitted_at"]
        orig_submitted_run_id = r["submitted_run_id"]

        old_os_row = await conn.fetchrow(
            """
            SELECT r.id, r.anchor_date, r.portfolio_rule_version
            FROM research.alpha_runs r
            WHERE r.alpha_id = $1 AND r.trigger_type = 'os_validation' AND r.status = 'success'
            ORDER BY r.created_at DESC, r.id DESC LIMIT 1
            """,
            vid,
        )
        if old_os_row:
            prv = old_os_row["portfolio_rule_version"]
            if prv == PORTFOLIO_RULE_VERSION or str(prv) == str(PORTFOLIO_RULE_VERSION):
                continue

        if orig_submitted_run_id is None:
            raise ValueError(f"Alpha {vid} live missing submitted_run_id")

        orig_is_row = await conn.fetchrow(
            """
            SELECT r.anchor_date, rr.sharpe
            FROM research.alpha_runs r
            LEFT JOIN research.run_result rr ON rr.run_id = r.id
            WHERE r.id = $1
            """,
            orig_submitted_run_id,
        )
        if not orig_is_row or not orig_is_row["anchor_date"]:
            raise ValueError(f"Alpha {vid} original run {orig_submitted_run_id} incomplete backtest_info")

        orig_anchor = orig_is_row["anchor_date"]
        if isinstance(orig_anchor, str):
            orig_anchor = dt.date.fromisoformat(orig_anchor)
        orig_is_start, orig_is_end = is_window_bounds(orig_anchor)

        resim_row = await conn.fetchrow(
            """
            SELECT r.id, a.settings, r.anchor_date,
                   rr.sharpe, rr.is_gate, r.data_build_id
            FROM research.alpha_runs r
            JOIN research.alpha a ON a.id = r.alpha_id
            LEFT JOIN research.run_result rr ON rr.run_id = r.id
            WHERE r.alpha_id = $1
              AND r.trigger_type = 'rule_resim'
              AND r.status = 'success'
              AND r.portfolio_rule_version = $2
            ORDER BY r.created_at DESC, r.id DESC LIMIT 1
            """,
            vid,
            str(PORTFOLIO_RULE_VERSION),
        )
        if not resim_row:
            raise RuntimeError(f"Alpha version {vid} missing rule_resim run")

        resim_anchor = resim_row["anchor_date"]
        if isinstance(resim_anchor, str):
            resim_anchor = dt.date.fromisoformat(resim_anchor)
        new_is_start, new_is_end = is_window_bounds(resim_anchor)
        if resim_anchor.year != orig_anchor.year or (new_is_start, new_is_end) != (orig_is_start, orig_is_end):
            raise ValueError(
                f"Alpha {vid} IS window differs: new={(new_is_start, new_is_end)} != orig={(orig_is_start, orig_is_end)}"
            )

        new_is_run_id = int(resim_row["id"])
        is_window = (new_is_start, new_is_end)

        is_pnl = await load_pnl_series(conn, vid, is_window, [new_is_run_id])

        raw_gate = resim_row["is_gate"]
        if raw_gate is None:
            raise ValueError(f"Alpha version {vid} is_gate is null")
        if isinstance(raw_gate, str):
            raw_gate = json.loads(raw_gate)
        if isinstance(raw_gate, dict):
            is_checks = raw_gate.get("checks", [])
        elif isinstance(raw_gate, list):
            is_checks = raw_gate
        else:
            is_checks = []

        if not is_checks:
            raise ValueError(f"Alpha version {vid} is_gate is empty")

        expected_is_checks = get_is_gate_check_names()
        present_is_names = {c.get("name") for c in is_checks if isinstance(c, dict)}
        missing_is_checks = expected_is_checks - present_is_names
        if missing_is_checks:
            raise ValueError(
                f"Alpha version {vid} is_gate is missing required checks: {sorted(missing_is_checks)}"
            )

        if not old_os_row or not old_os_row["anchor_date"]:
            raise ValueError(f"Alpha {vid} missing old OS run dates")

        old_os_anchor = old_os_row["anchor_date"]
        if isinstance(old_os_anchor, str):
            old_os_anchor = dt.date.fromisoformat(old_os_anchor)
        os_start, os_end = os_window_bounds(old_os_anchor)
        os_window = (os_start, os_end)
        os_win_obj = OSWindow(
            anchor_date=old_os_anchor,
            os_start_date=os_start,
            os_end_date=os_end,
        )

        artifact = await _load_artifact(conn, vid)
        settings = resim_row["settings"]
        if isinstance(settings, str):
            settings = json.loads(settings)
        build_id = resim_row["data_build_id"]

        meter = UsageMeter()
        computed_os = await svc.compute_os(
            artifact=artifact,
            settings=settings or {},
            build_id=build_id,
            os_window=os_win_obj,
            meter=meter,
        )

        os_pnl = computed_os.pnl_df
        os_sharpe = float(computed_os.sharpe)

        stage2_checks, _ = await score_stage2(
            conn,
            alpha_id=vid,
            user_id=user_id,
            is_df=is_pnl,
            os_df=os_pnl,
            is_window=is_window,
            os_window=os_window,
            submitted_at=submitted_at,
            sharpe_os=os_sharpe,
            is_run_id=new_is_run_id,
        )

        candidates.append(
            Candidate(
                alpha_id=vid,
                submission_id=sub_id,
                submitted_at=submitted_at,
                is_checks=is_checks,
                is_pnl=is_pnl,
                is_sharpe=float(resim_row["sharpe"]),
                os_pnl=os_pnl,
                os_sharpe=os_sharpe,
                stage2_checks=stage2_checks,
                user_id=user_id,
                is_window=is_window,
                os_window=os_window,
                new_is_run_id=new_is_run_id,
                computed_os=computed_os,
                settings=settings,
                os_usage=meter.total,
            )
        )

    return candidates


async def apply_results(
    conn,
    candidates: list[Candidate],
    results: list[RecheckResult],
) -> None:
    ps = pool_spec()
    try:
        raw_book = ps.book_size
    except Exception:
        raw_book = 20_000_000.0
    equity = EQUITY_DIVISOR * raw_book
    z_alpha = float(norm.ppf(ps.significance))
    arl0 = float(ps.arl0_days)
    survivor_ids = [c.alpha_id for c, r in zip(candidates, results) if r.passed]
    cand_equity = await alpha_equity_map(conn, [c.alpha_id for c in candidates], default_equity=equity)
    health_rows: list[tuple[int, Usage]] = []

    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", ADMIT_LOCK_KEY)

        for cand, res in zip(candidates, results):
            if not res.passed:
                if res.replaced_by is not None:
                    detail = dict(res.detail)
                    detail.setdefault("replaced_by", res.replaced_by)
                    await write_stop(conn, cand.alpha_id, "duplicate_replaced", detail)
                elif res.failed_stage == "is":
                    fail_chk = next(
                        (c for c in res.checks if str(c.get("status", "")).upper() == "FAIL"),
                        None,
                    )
                    detail = {
                        "failed_stage": "is",
                        "check": fail_chk.get("name") if fail_chk else "is_gate",
                        "value": fail_chk.get("value") if fail_chk else None,
                        "threshold": fail_chk.get("threshold", fail_chk.get("cutoff")) if fail_chk else None,
                    }
                    await write_stop(conn, cand.alpha_id, "is_gate_recheck", detail)
                else:
                    fail_chk = next(
                        (c for c in res.checks if str(c.get("status", "")).upper() == "FAIL"),
                        None,
                    )
                    detail = {
                        "failed_stage": res.failed_stage,
                        "check": fail_chk.get("name") if fail_chk else res.failed_stage,
                        "value": fail_chk.get("value") if fail_chk else None,
                        "threshold": fail_chk.get("threshold", fail_chk.get("cutoff")) if fail_chk else None,
                    }
                    await write_stop(conn, cand.alpha_id, "pipeline_recheck", detail)
            else:
                new_job_id = str(uuid.uuid5(NS, f"{cand.alpha_id}-{PORTFOLIO_RULE_VERSION}"))
                universe_name = (
                    cand.settings.get("universe", "TOP3000") if cand.settings else "TOP3000"
                )
                os_start, os_end = cand.os_window
                new_os_run_id = await upsert_os_run(
                    conn,
                    alpha_id=cand.alpha_id,
                    job_id=new_job_id,
                    universe=universe_name,
                    settings=cand.settings or {},
                    start=os_start,
                    end=os_end,
                )
                await persist_os(conn, new_os_run_id, cand.computed_os)
                await conn.execute(
                    "UPDATE research.alpha_runs SET status = 'success', ended_at = now() WHERE id = $1",
                    new_os_run_id,
                )
                health_rows.append((new_os_run_id, cand.os_usage))

                if cand.submission_id:
                    await conn.execute(
                        "UPDATE research.alpha_submission SET is_run_id = $2, updated_at = now() WHERE id = $1",
                        cand.submission_id,
                        cand.new_is_run_id,
                    )

                admitted_on = await conn.fetchval(
                    "SELECT admitted_on FROM pool.member WHERE alpha_id = $1",
                    cand.alpha_id,
                )
                if admitted_on is None:
                    admitted_on = cand.submitted_at.date()

                if "pnl" in cand.os_pnl.columns:
                    r_os = cand.os_pnl["pnl"].to_numpy().astype(float) / cand_equity[cand.alpha_id]
                else:
                    r_os = cand.os_pnl["r"].to_numpy().astype(float)
                pool_ids = [vid for vid in survivor_ids if vid != cand.alpha_id]
                r_p_os = None
                if len(pool_ids) >= ps.marginal_gate_min_n and cand.os_window is not None:
                    r_p_os = await pool_return_series(
                        conn, pool_ids, cand.os_pnl["date"].to_list(), cand.os_window, equity=equity,
                    )
                p_frozen = freeze_stop_params(
                    r_os,
                    r_p_os,
                    z_alpha=z_alpha,
                    arl0=arl0,
                    n_pool=len(pool_ids),
                    min_n=ps.marginal_gate_min_n,
                )
                if p_frozen is not None:
                    await write_stop_params(conn, cand.alpha_id, p_frozen, admitted_on)

                await conn.execute(
                    "DELETE FROM pool.alpha_cusum WHERE alpha_id = $1",
                    cand.alpha_id,
                )

    for run_id, usage in health_rows:
        await record_health_safely(run_id, usage, "success")


async def run_recheck(
    conn,
    *,
    apply: bool = False,
    report_path: str | None = None,
    backtest_service=None,
    universe: UniverseSpec | None = None,
) -> list[RecheckResult]:
    u = universe or get_universe("TOP3000")
    ps = pool_spec()

    latest_dt = await conn.fetchval(
        """
        SELECT max(trade_date)
        FROM pool.alpha_target
        WHERE weight IS NOT NULL
        """
    )
    weights: dict[int, float] = {}
    if latest_dt is not None:
        w_rows = await conn.fetch(
            """
            SELECT alpha_id, weight
            FROM pool.alpha_target
            WHERE trade_date = $1 AND weight IS NOT NULL
            """,
            latest_dt,
        )
        weights = {int(r["alpha_id"]): float(r["weight"]) for r in w_rows}

    candidates = await load_candidates(conn, backtest_service=backtest_service)
    if not candidates:
        return []

    results = replay(
        candidates,
        universe=u,
        weights=weights,
        min_n=ps.marginal_gate_min_n,
        significance=ps.significance,
    )

    if report_path:
        report_data = []
        for cand, res in zip(candidates, results):
            report_data.append(
                {
                    "alpha_id": res.alpha_id,
                    "passed": res.passed,
                    "failed_stage": res.failed_stage,
                    "replaced_by": res.replaced_by,
                    "checks": res.checks,
                    "detail": res.detail,
                }
            )
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report_data, f, indent=2, default=str)

    if apply:
        await apply_results(conn, candidates, results)

    return results


def print_recheck_results(results: list[RecheckResult], dry_run: bool = True) -> None:
    print(f"Hoàn thành kiểm lại {len(results)} alpha:")
    for r in results:
        status = "PASS" if r.passed else f"FAIL ({r.failed_stage})"
        extra = f" replaced_by={r.replaced_by}" if r.replaced_by else ""
        print(f"Alpha {r.alpha_id}: {status}{extra}")
        for chk in r.checks:
            name = chk.get("name", "unknown")
            val = chk.get("value")
            threshold = chk.get("threshold") if chk.get("threshold") is not None else chk.get("cutoff")
            conclusion = str(chk.get("status", "")).upper()
            print(f"  - Luật: {name} | Giá trị: {val} | Ngưỡng: {threshold} | Kết luận: {conclusion}")
        if r.replaced_by is not None:
            print(f"  - replaced_by: {r.replaced_by} (chi tiết: {r.detail})")


async def main(
    argv: list[str] | None = None,
    conn=None,
    backtest_service=None,
) -> list[RecheckResult]:
    parser = argparse.ArgumentParser(description="CLI kiểm lại alpha live qua mọi luật")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="Chạy kiểm tra không ghi DB")
    group.add_argument("--apply", action="store_true", help="Ghi kết quả vào DB")
    parser.add_argument("--report", type=str, default=None, help="Đường dẫn file JSON report")
    args = parser.parse_args(argv)

    if conn is not None:
        results = await run_recheck(
            conn, apply=args.apply, report_path=args.report, backtest_service=backtest_service
        )
        print_recheck_results(results, dry_run=args.dry_run)
        return results

    from app.config import settings
    from app.db.pool import SEARCH_PATH, create_pool, set_pool

    pool = await create_pool(settings.database_url, SEARCH_PATH)
    set_pool(pool)
    try:
        async with pool.acquire() as c:
            results = await run_recheck(
                c, apply=args.apply, report_path=args.report, backtest_service=backtest_service
            )
            print_recheck_results(results, dry_run=args.dry_run)
            return results
    finally:
        await pool.close()
        set_pool(None)


if __name__ == "__main__":
    asyncio.run(main())
