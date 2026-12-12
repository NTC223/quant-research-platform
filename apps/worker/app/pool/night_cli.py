from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import logging
import os
import sys
from typing import Any

from pyiceberg.catalog import load_catalog
import structlog

from alpha_engine.iceberg_reader import load_fields
from common.publication_calendar import ET_ZONE, SessionCalendar

from app.config import settings
from app.db.pool import SEARCH_PATH, create_pool, get_conn, set_pool
from app.pool.finalize import _load_live_alphas, finalize, record_return_ledger
from app.pool.mega_cli import run_mega_pnl, run_pool_stop
from app.pool.night import PhaseCDrafts, phase_a, run_batch
from app.pool.night_cache import NightCache
from app.pool.night_db import (
    begin_finalize,
    bump_partial,
    close_night,
    finalize_run_no,
    get_night,
    mark_batch,
    night_lock,
    open_night,
    read_batch_plan,
    record_skipped_alphas,
    safe_write_node_states,
    start_run,
    write_batch_plan,
)
from app.pool.node_state import node_states_of, truncate_error
from app.pool.session import (
    GIO_CHOT,
    HAN,
    Night,
    finalize_night,
    get_calendar,
    missed_sessions,
    night_for_build,
)
from app.services.errors import PinnedBuildMissingError
from pipelines.modeling.build_log import (
    build_by_id,
    latest_build,
    latest_build_before,
)

def configure_cli_logging() -> None:
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)

    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setFormatter(logging.Formatter("%(message)s"))
    root_logger.addHandler(stderr_handler)

    for name in list(logging.root.manager.loggerDict.keys()):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True

    logging.captureWarnings(True)

    structlog.reset_defaults()
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.UnicodeDecoder(),
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )


configure_cli_logging()
logger = structlog.get_logger()


async def _phase_a_recording(conn, *, night: Night, **kwargs: Any) -> Any:
    try:
        res_a = phase_a(night=night, **kwargs)
    except Exception as exc:
        await safe_write_node_states(conn, night.session_d, node_states_of(exc).values())
        raise
    await safe_write_node_states(conn, night.session_d, res_a.node_states.values())
    return res_a


async def run_plan(
    conn,
    catalog: Any,
    cal: SessionCalendar,
    *,
    mode: str,
    today_et: dt.date | None = None,
    now_et: dt.datetime | None = None,
    loader: Any = None,
    cache: NightCache | None = None,
    replay_build_id: str | None = None,
) -> dict[str, Any]:
    if loader is None:
        loader = load_fields

    if now_et is None:
        now_et = dt.datetime.now(ET_ZONE)

    if mode == "partial":
        night = night_for_build(now_et, cal)
        async with night_lock(conn, night.session_d):
            night_row = await open_night(conn, night.session_d, night.target)
            if night_row.state != "open":
                logger.info("plan.partial_skipped_not_open", state=night_row.state, session_d=str(night.session_d))
                res = {
                    "skip": True,
                    "session_d": night.session_d.isoformat(),
                    "run_no": None,
                    "batches": [],
                    "build_id": None,
                    "reason": f"night state is {night_row.state}",
                }
                return res

            build = latest_build(catalog)
            if build is None:
                raise ValueError("Không tìm thấy dòng build nào trong curated_build_log")

            run_no = await start_run(conn, night.session_d, kind="partial", build_id=build.data_build_id)

            alphas = await _load_live_alphas(conn, night_row.alpha_ids)
            if cache is None:
                cache = NightCache.from_env(night.session_d)

            res_a = await _phase_a_recording(
                conn,
                night=night,
                build=build,
                alphas=alphas,
                loader=loader,
                cache=cache,
                run_no=run_no,
            )

            if res_a.skipped_alphas:
                await record_skipped_alphas(conn, night.session_d, res_a.skipped_alphas)

            await write_batch_plan(conn, night.session_d, run_no, res_a.batches, build_id=build.data_build_id)

            out = {
                "skip": False,
                "session_d": night.session_d.isoformat(),
                "run_no": run_no,
                "batches": [b.batch_no for b in res_a.batches],
                "build_id": build.data_build_id,
            }
            return out

    elif mode == "finalize":
        if today_et is None:
            today_et = now_et.date()

        night = finalize_night(today_et, cal)
        if night is None:
            logger.info("plan.finalize_skip_not_session", today_et=str(today_et))
            res = {
                "skip": True,
                "session_d": today_et.isoformat(),
                "run_no": None,
                "batches": [],
                "build_id": None,
                "reason": f"{today_et} is not a NYSE session",
            }
            return res

        async with night_lock(conn, night.session_d):
            existing_night = await get_night(conn, night.session_d)
            if existing_night is not None and existing_night.state == "closed":
                logger.info(
                    "plan.finalize_skipped_closed",
                    state=existing_night.state,
                    session_d=str(night.session_d),
                )
                res = {
                    "skip": True,
                    "session_d": night.session_d.isoformat(),
                    "run_no": None,
                    "batches": [],
                    "build_id": existing_night.data_build_id,
                    "reason": f"night state is {existing_night.state}",
                }
                return res

            cutoff_et = dt.datetime.combine(today_et, GIO_CHOT, tzinfo=ET_ZONE)
            cutoff_utc = cutoff_et.astimezone(dt.timezone.utc)
            if replay_build_id:
                build = build_by_id(catalog, replay_build_id)
                logger.warning("plan.finalize_replay_build", build_id=replay_build_id, cutoff=cutoff_utc.isoformat())
            else:
                build = latest_build_before(catalog, cutoff_utc)
            if build is None:
                logger.warning("plan.finalize_no_build_before_cutoff", cutoff=cutoff_utc.isoformat())
                await begin_finalize(conn, night.session_d, target=night.target)
                finalized_late = now_et.time() > HAN
                await close_night(
                    conn,
                    night.session_d,
                    held=True,
                    held_reason="no_build_before_cutoff",
                    timings={"finalize_reason": "no_build_before_cutoff"},
                    finalized_late=finalized_late,
                )
                res = {
                    "skip": True,
                    "session_d": night.session_d.isoformat(),
                    "run_no": None,
                    "batches": [],
                    "build_id": None,
                    "held": True,
                    "late": finalized_late,
                    "reason": f"No build before cutoff {cutoff_utc.isoformat()}",
                }
                return res

            night_row = await begin_finalize(conn, night.session_d, target=night.target)
            if night_row.state == "closed":
                logger.info(
                    "plan.finalize_skipped_closed",
                    state=night_row.state,
                    session_d=str(night.session_d),
                )
                res = {
                    "skip": True,
                    "session_d": night.session_d.isoformat(),
                    "run_no": None,
                    "batches": [],
                    "build_id": night_row.data_build_id,
                    "reason": f"night state is {night_row.state}",
                }
                return res

            run_no = await start_run(conn, night.session_d, kind="finalize", build_id=build.data_build_id)

            alphas = await _load_live_alphas(conn, night_row.alpha_ids)
            if cache is None:
                cache = NightCache.from_env(night.session_d)

            res_a = await _phase_a_recording(
                conn,
                night=night,
                build=build,
                alphas=alphas,
                loader=loader,
                cache=cache,
                run_no=run_no,
            )

            if res_a.skipped_alphas:
                await record_skipped_alphas(conn, night.session_d, res_a.skipped_alphas)

            await write_batch_plan(conn, night.session_d, run_no, res_a.batches, build_id=build.data_build_id)

            out = {
                "skip": False,
                "session_d": night.session_d.isoformat(),
                "run_no": run_no,
                "batches": [b.batch_no for b in res_a.batches],
                "build_id": build.data_build_id,
                "replay": bool(replay_build_id),
            }
            return out

    else:
        raise ValueError(f"Unknown mode: {mode}")


def _pinned_build(catalog: Any, build_id: str) -> Any:
    if not build_id:
        return latest_build(catalog)
    try:
        return build_by_id(catalog, build_id)
    except Exception as e:
        raise PinnedBuildMissingError(build_id, f"Build ghim '{build_id}' không đọc được: {e}") from e


async def run_batch_cli(
    conn,
    catalog: Any,
    *,
    session_d: dt.date,
    run_no: int,
    batch_no: int,
    loader: Any = None,
    cache: NightCache | None = None,
) -> dict[str, Any]:
    if loader is None:
        loader = load_fields

    night = await get_night(conn, session_d)
    if night is None or night.state == "closed":
        logger.info("batch.skip_night_closed", session_d=str(session_d), state=getattr(night, "state", None))
        return {
            "status": "skipped",
            "session_d": session_d.isoformat(),
            "run_no": run_no,
            "batch_no": batch_no,
            "reason": "night_closed",
        }

    batches = await read_batch_plan(conn, session_d, run_no)
    target_batch = next((b for b in batches if b.batch_no == batch_no), None)
    if target_batch is None:
        raise ValueError(f"Không tìm thấy lô {batch_no} của phiên {session_d} run {run_no}")

    batch_row = await conn.fetchrow(
        """
        SELECT b.state, r.build_id
          FROM pool.night_batch b
          JOIN pool.night_run r ON r.session_d = b.session_d AND r.run_no = b.run_no
         WHERE b.session_d = $1 AND b.run_no = $2 AND b.batch_no = $3
        """,
        session_d,
        run_no,
        batch_no,
    )
    if batch_row is not None and batch_row["state"] == "abandoned":
        logger.info("batch.skip_abandoned", session_d=str(session_d), run_no=run_no, batch_no=batch_no)
        return {
            "status": "skipped",
            "session_d": session_d.isoformat(),
            "run_no": run_no,
            "batch_no": batch_no,
            "reason": "abandoned",
        }

    if night.state == "finalizing":
        fin_run_no = await finalize_run_no(conn, session_d)
        if fin_run_no is not None and int(run_no) != int(fin_run_no):
            logger.info(
                "batch.skip_superseded_partial",
                session_d=str(session_d),
                run_no=run_no,
                finalize_run_no=fin_run_no,
            )
            return {
                "status": "skipped",
                "session_d": session_d.isoformat(),
                "run_no": run_no,
                "batch_no": batch_no,
                "reason": "superseded_partial",
            }

    build_id = batch_row["build_id"] if batch_row else ""
    build = _pinned_build(catalog, build_id)

    alphas = await _load_live_alphas(conn, target_batch.alpha_ids)
    if cache is None:
        cache = NightCache.from_env(session_d)

    night_obj = Night(session_d=session_d, target=night.trade_date)
    try:
        res_b = run_batch(
            night=night_obj,
            build=build,
            alphas=alphas,
            batch=target_batch,
            loader=loader,
            cache=cache,
            run_no=run_no,
        )
    except Exception as exc:
        await safe_write_node_states(conn, session_d, node_states_of(exc).values())
        try:
            await mark_batch(conn, session_d, run_no, batch_no, "failed", error=truncate_error(exc))
        except Exception as mb_exc:
            logger.warning(
                "night_cli.mark_batch_failed",
                session_d=str(session_d),
                run_no=run_no,
                batch_no=batch_no,
                error=str(mb_exc),
            )
        raise

    await safe_write_node_states(conn, session_d, res_b.node_states.values())
    await mark_batch(
        conn,
        session_d,
        run_no,
        batch_no,
        "done",
        drafts_written=len(res_b.drafts),
    )
    return {
        "status": "done",
        "session_d": session_d.isoformat(),
        "run_no": run_no,
        "batch_no": batch_no,
    }


async def process_missed_sessions(
    conn,
    catalog: Any,
    today_session: dt.date,
    *,
    build: Any = None,
    loader: Any = None,
    cal: SessionCalendar | Any = None,
) -> list[dt.date]:
    if cal is None:
        cal = get_calendar()

    missed = await missed_sessions(conn, today_session, cal)
    if not missed:
        return []

    logger.info("missed_sessions.detected", missed=[str(d) for d in missed], today_session=str(today_session))

    build_id = getattr(build, "data_build_id", None) or (str(build) if isinstance(build, str) else "")

    for ms in sorted(missed):
        if hasattr(cal, "next_business_day"):
            target_ms = cal.next_business_day("NYSE", ms)
        elif hasattr(cal, "next_session"):
            target_ms = cal.next_session(ms)
        elif hasattr(cal, "_sessions_list") and ms in cal._sessions_list:
            idx = cal._sessions_list.index(ms)
            target_ms = cal._sessions_list[idx + 1] if idx + 1 < len(cal._sessions_list) else ms + dt.timedelta(days=1)
        else:
            target_ms = ms + dt.timedelta(days=1)

        night_ms = Night(session_d=ms, target=target_ms)
        existing_night = await get_night(conn, ms)
        if existing_night is None or existing_night.state != "closed":
            await begin_finalize(conn, ms, target=target_ms)
            if build_id:
                await start_run(conn, ms, kind="finalize", build_id=build_id)
            await close_night(
                conn,
                ms,
                held=True,
                held_reason="missed_session",
                data_build_id=build_id or None,
                timings={"finalize_reason": "missed_session"},
                finalized_late=False,
            )

        try:
            await record_return_ledger(conn, catalog, night=night_ms, build=build, loader=loader)
        except Exception as exc:
            logger.warning("missed_sessions.return_ledger_failed", session_d=str(ms), error=str(exc))

        try:
            await run_mega_pnl(conn, ms, build_id, loader=loader)
        except Exception as exc:
            logger.warning("missed_sessions.mega_pnl_failed", session_d=str(ms), error=str(exc))

        try:
            await run_pool_stop(conn, ms, build_id)
        except Exception as exc:
            logger.warning("missed_sessions.pool_stop_failed", session_d=str(ms), error=str(exc))

        logger.info("missed_sessions.processed", session_d=str(ms))

    return missed


async def run_gather(
    conn,
    catalog: Any,
    *,
    mode: str,
    session_d: dt.date,
    run_no: int,
    now_et: dt.datetime | None = None,
    loader: Any = None,
    cache: NightCache | None = None,
    cal: SessionCalendar | Any = None,
) -> dict[str, Any]:
    if loader is None:
        loader = load_fields
    if now_et is None:
        now_et = dt.datetime.now(ET_ZONE)

    night = await get_night(conn, session_d)
    if night is None:
        raise ValueError(f"Không tìm thấy bản ghi pool.night cho {session_d}")

    rows = await conn.fetch(
        """
        SELECT b.batch_no, b.state, r.build_id
          FROM pool.night_batch b
          JOIN pool.night_run r ON r.session_d = b.session_d AND r.run_no = b.run_no
         WHERE b.session_d = $1 AND b.run_no = $2
         ORDER BY b.batch_no ASC
        """,
        session_d,
        run_no,
    )
    if not rows:
        skipped = {str(a) for a in (night.skipped_alphas or {})}
        if not night.alpha_ids:
            logger.info("gather.empty_pool_no_batches", session_d=str(session_d), run_no=run_no)
        elif {str(a) for a in night.alpha_ids} <= skipped:
            logger.warning("gather.all_alphas_oversize", session_d=str(session_d), run_no=run_no, skipped=sorted(skipped))
        else:
            logger.error("gather.no_batches_found", session_d=str(session_d), run_no=run_no)
            sys.stderr.flush()
            sys.exit(1)

    incomplete = [r["batch_no"] for r in rows if r["state"] != "done"]
    if incomplete:
        logger.error(
            "gather.batches_incomplete",
            session_d=str(session_d),
            run_no=run_no,
            incomplete_batches=incomplete,
        )
        sys.stderr.flush()
        sys.exit(1)

    if rows:
        build_id = rows[0]["build_id"]
    else:
        build_id = night.data_build_id or ""
        if not build_id:
            try:
                b = latest_build(catalog)
                build_id = b.data_build_id if b else ""
            except Exception:
                build_id = ""

    build = _pinned_build(catalog, build_id) if catalog else None

    if mode == "partial":
        await bump_partial(conn, session_d, data_build_id=build_id)
        out = {"status": "done", "session_d": session_d.isoformat(), "run_no": run_no}
        return out

    elif mode == "finalize":
        if cache is None:
            cache = NightCache.from_env(session_d)

        await process_missed_sessions(
            conn,
            catalog,
            today_session=session_d,
            build=build,
            loader=loader,
            cal=cal,
        )

        batches = await read_batch_plan(conn, session_d, run_no)
        drafts = PhaseCDrafts()
        for b in batches:
            for aid in b.alpha_ids:
                draft_key = f"draft/{run_no}/{aid}"
                df = cache.get_frame(draft_key)
                if df is not None:
                    drafts[str(aid)] = df

        night_obj = Night(session_d=session_d, target=night.trade_date)
        res_fin = await finalize(
            conn,
            catalog,
            night=night_obj,
            build=build,
            drafts=drafts,
            now_et=now_et,
            loader=loader,
            cache=cache,
        )

        try:
            if cache is not None:
                cache.drop_night()
            else:
                NightCache.drop_night(session_d)
        except Exception as exc:
            logger.warning("night_cli.drop_night_failed", session_d=str(session_d), error=str(exc))

        out = {
            "held": res_fin.held,
            "late": res_fin.late,
            "session_d": session_d.isoformat(),
            "trade_date": night.trade_date.isoformat(),
            "build_id": res_fin.build_id,
        }
        return out

    else:
        raise ValueError(f"Unknown mode: {mode}")


async def _dispatch_cli(args: argparse.Namespace) -> int:
    db_url = os.getenv("DATABASE_URL")
    if not db_url and os.getenv("OLTP_TEST_DB"):
        db_url = f"postgresql://alpha@localhost:5432/{os.getenv('OLTP_TEST_DB')}"
    if not db_url:
        db_url = settings.database_url

    pool = await create_pool(db_url, SEARCH_PATH)
    set_pool(pool)
    try:
        catalog = load_catalog("default")
    except Exception:
        catalog = None
    cal = get_calendar()

    result: dict[str, Any] | None = None
    exit_code = 0
    try:
        async with get_conn() as conn:
            if args.subcommand == "plan":
                today_et = dt.date.fromisoformat(args.today_et) if getattr(args, "today_et", None) else None
                result = await run_plan(
                    conn, catalog, cal, mode=args.mode, today_et=today_et,
                    replay_build_id=getattr(args, "replay_build_id", None),
                )
                exit_code = 0
            elif args.subcommand == "batch":
                session_d = dt.date.fromisoformat(args.session_d)
                result = await run_batch_cli(conn, catalog, session_d=session_d, run_no=args.run_no, batch_no=args.batch_no)
                exit_code = 0
            elif args.subcommand == "gather":
                session_d = dt.date.fromisoformat(args.session_d)
                result = await run_gather(conn, catalog, mode=args.mode, session_d=session_d, run_no=args.run_no)
                exit_code = 0
            else:
                logger.error("night_cli.unknown_subcommand", subcommand=args.subcommand)
                return 1
    finally:
        await pool.close()

    sys.stderr.flush()
    if result is not None:
        print(json.dumps(result))
        sys.stdout.flush()

    return exit_code


def main(argv: list[str] | None = None) -> None:
    configure_cli_logging()
    parser = argparse.ArgumentParser(description="Pool night runner CLI (plan, batch, gather)")
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    p_plan = subparsers.add_parser("plan", help="Phase A: plan batches for partial or finalize")
    p_plan.add_argument("--mode", required=True, choices=["partial", "finalize"])
    p_plan.add_argument("--today-et", required=False, type=str, help="YYYY-MM-DD")
    p_plan.add_argument(
        "--replay-build-id", required=False, type=str,
        help="Finalize only: replay an old night on this build, ignoring the build cutoff",
    )

    p_batch = subparsers.add_parser("batch", help="Phase B: execute single batch")
    p_batch.add_argument("--session-d", required=True, type=str, help="YYYY-MM-DD")
    p_batch.add_argument("--run-no", required=True, type=int)
    p_batch.add_argument("--batch-no", required=True, type=int)

    p_gather = subparsers.add_parser("gather", help="Phase C: gather batches and finalize or bump")
    p_gather.add_argument("--mode", required=True, choices=["partial", "finalize"])
    p_gather.add_argument("--session-d", required=True, type=str, help="YYYY-MM-DD")
    p_gather.add_argument("--run-no", required=True, type=int)

    args = parser.parse_args(argv)
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop is not None and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            code = pool.submit(asyncio.run, _dispatch_cli(args)).result()
    else:
        code = asyncio.run(_dispatch_cli(args))
    sys.exit(code)


if __name__ == "__main__":
    main()
