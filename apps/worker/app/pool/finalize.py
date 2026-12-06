from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
import json
import time
from typing import Any, Callable

import polars as pl
import structlog

from alpha_engine.asof_evaluator import evaluate_dag_asof_partial
from alpha_engine.entity import ENTITY_KEY
from alpha_engine.nan_handling import nan_handling_scope
from common.publication_calendar import ET_ZONE
from pyiceberg.catalog import load_catalog

from app.pool.artifact_keys import normalize_artifact_outputs
from app.pool.daily import compute_daily_point
from app.pool.late_data import (
    fill_after_ready,
    filled_report,
    missing_critical,
)
from app.pool.night import (
    _compute_specs_and_max_delay,
    _resolve_alphas,
    call_loader,
    compute_draft_position,
    prepare_night_grid,
)
from app.pool.night_db import close_night, get_night, purge_node_states
from app.pool.persistence import write_pool_target
from app.pool.readiness import (
    ready_through_by_family,
    ready_through_by_field,
)
from app.pool.session import HAN, Night
from app.services.fields_needed import fields_needed as compute_fields_needed
from app.services.settings_validation import validate_settings
from app.services.universe_registry import UniverseSpec, get_universe, pool_spec
from pipelines.modeling.build_log import BuildRow

logger = structlog.get_logger()


@dataclass(frozen=True)
class FinalizeResult:
    held: bool
    late: bool
    build_id: str
    session_d: dt.date | None = None


async def _load_live_alphas(conn, alpha_ids: list[int] | None = None) -> dict[str, Any]:
    if alpha_ids is not None:
        rows = await conn.fetch(
            """
            SELECT a.id, a.expression AS raw_code, a.compiled_artifact AS code,
                   pat.holdings AS current_holdings, a.settings AS settings, a.settings->>'universe' AS universe
              FROM research.alpha a
              JOIN pool.member m ON m.alpha_id = a.id
              LEFT JOIN LATERAL (
                  SELECT holdings FROM pool.alpha_target
                  WHERE alpha_id = a.id
                  ORDER BY trade_date DESC LIMIT 1
              ) pat ON TRUE
             WHERE m.left_on IS NULL AND a.id = ANY($1::bigint[])
             ORDER BY a.id ASC
            """,
            [int(x) for x in alpha_ids],
        )
    else:
        rows = await conn.fetch(
            """
            SELECT a.id, a.expression AS raw_code, a.compiled_artifact AS code,
                   pat.holdings AS current_holdings, a.settings AS settings, a.settings->>'universe' AS universe
              FROM research.alpha a
              JOIN pool.member m ON m.alpha_id = a.id
              LEFT JOIN LATERAL (
                  SELECT holdings FROM pool.alpha_target
                  WHERE alpha_id = a.id
                  ORDER BY trade_date DESC LIMIT 1
              ) pat ON TRUE
             WHERE m.left_on IS NULL
             ORDER BY a.id ASC
            """
        )

    alphas: dict[str, Any] = {}
    for r in rows:
        aid = str(r["id"])
        code = r["code"]
        if isinstance(code, str):
            try:
                code = json.loads(code)
            except Exception:
                code = {}
        artifact = code.get("artifact") if isinstance(code, dict) else None
        if artifact is not None:
            artifact = normalize_artifact_outputs(artifact, aid)

        raw_s = r["settings"]
        if isinstance(raw_s, str):
            try:
                raw_s = json.loads(raw_s)
            except Exception:
                raw_s = {}
        settings = validate_settings(raw_s)

        uname = r["universe"] or "TOP500"
        try:
            u_spec = get_universe(uname)
        except Exception:
            u_spec = UniverseSpec(name=uname, mask_column=f"in_{uname.lower()}")

        alphas[aid] = {
            "id": int(aid),
            "artifact": artifact,
            "settings": settings,
            "u_spec": u_spec,
            "raw_code": r["raw_code"],
            "current_holdings": r["current_holdings"],
        }
    return alphas


async def write_tracking_ledger_only(
    conn,
    *,
    alpha_id: int,
    trade_date: dt.date,
    daily_pnl: float,
) -> None:
    await conn.execute(
        """
        INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
        VALUES ($1, $2, $3)
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET
            daily_pnl = EXCLUDED.daily_pnl
        """,
        alpha_id,
        trade_date,
        daily_pnl,
    )


async def _held_holdings(conn, alpha_id: int, trade_date: dt.date) -> dict[str, float] | None:
    val = await conn.fetchval(
        """
        SELECT holdings FROM pool.alpha_target
         WHERE alpha_id = $1 AND trade_date <= $2
         ORDER BY trade_date DESC
         LIMIT 1
        """,
        alpha_id,
        trade_date,
    )
    if val is None:
        return None
    return json.loads(val) if isinstance(val, str) else dict(val)


def ready_through(fam_rt: dict, session_d: dt.date) -> dt.date | None:
    price_rt = fam_rt.get("price")
    vwap_rt = fam_rt.get("vwap")
    if price_rt is None or vwap_rt is None:
        return None
    return min(session_d, price_rt, vwap_rt)


async def record_return_ledger(
    conn,
    catalog: Any,
    *,
    night: Night,
    build: BuildRow | Any,
    loader: Any,
    alphas: dict[str, Any] | None = None,
) -> int:
    fam_rt = ready_through_by_family(build)
    max_ready = ready_through(fam_rt, night.session_d)
    if max_ready is None:
        logger.info(
            "ledger.missing_price_or_vwap_rt",
            price_rt=str(fam_rt.get("price")),
            vwap_rt=str(fam_rt.get("vwap")),
        )
        return 0

    if alphas is None:
        night_row = await get_night(conn, night.session_d)
        alpha_ids = night_row.alpha_ids if night_row else None
        alphas = await _load_live_alphas(conn, alpha_ids)
    if not alphas:
        return 0

    total_written = 0

    missing_by_aid: dict[int, list[dt.date]] = {}
    all_missing_dates: set[dt.date] = set()

    for aid_str in alphas:
        aid = int(aid_str)
        missing_rows = await conn.fetch(
            """
            WITH held_sessions AS (
                SELECT t.trade_date AS d FROM pool.alpha_target t WHERE t.alpha_id = $1
                UNION
                SELECT n.trade_date AS d
                  FROM pool.night n
                  JOIN pool.night_alpha na ON na.session_d = n.session_d AND na.alpha_id = $1
                 WHERE n.trade_date >= (SELECT min(trade_date) FROM pool.alpha_target WHERE alpha_id = $1)
            )
            SELECT h.d
              FROM held_sessions h
             WHERE h.d <= $2
               AND NOT EXISTS (
                   SELECT 1 FROM pool.alpha_tracking tr
                    WHERE tr.alpha_id = $1
                      AND tr.trade_date = h.d
                      AND tr.daily_pnl IS NOT NULL
               )
             ORDER BY h.d ASC
            """,
            aid,
            max_ready,
        )
        dates = [r["d"] for r in missing_rows]
        if dates:
            missing_by_aid[aid] = dates
            all_missing_dates.update(dates)

    if not all_missing_dates:
        return 0

    fields_to_load = ["returns", "close", "vwap"]
    field_frame, _ = call_loader(
        loader,
        fields_to_load,
        min(all_missing_dates),
        max(all_missing_dates),
        build=build,
    )

    if "date" in field_frame.columns:
        date_dtype = field_frame.schema["date"]
        if date_dtype in (pl.String, pl.Utf8):
            field_frame = field_frame.with_columns(pl.col("date").str.to_date())
        elif isinstance(date_dtype, pl.Datetime) or date_dtype == pl.Datetime:
            field_frame = field_frame.with_columns(pl.col("date").dt.date())

    market_data_by_date: dict[dt.date, tuple[dict[Any, float], dict[Any, float] | None]] = {}
    if not field_frame.is_empty() and "date" in field_frame.columns:
        for d in all_missing_dates:
            day_rows = field_frame.filter(pl.col("date") == d)
            if day_rows.is_empty():
                continue
            ret_rows = day_rows.select([ENTITY_KEY, "returns"]).drop_nulls()
            returns_today = dict(zip(ret_rows[ENTITY_KEY].to_list(), ret_rows["returns"].to_list()))
            exec_today = None
            if "close" in day_rows.columns and "vwap" in day_rows.columns:
                valid_vwap = day_rows.filter(
                    (pl.col("vwap") > 0) & pl.col("vwap").is_finite() & pl.col("close").is_finite()
                ).select([ENTITY_KEY, (pl.col("close") / pl.col("vwap") - 1.0).alias("exec")])
                exec_today = dict(zip(valid_vwap[ENTITY_KEY].to_list(), valid_vwap["exec"].to_list()))
            market_data_by_date[d] = (returns_today, exec_today)

    for aid, dates in missing_by_aid.items():
        for d in dates:
            if d not in market_data_by_date:
                continue
            returns_today, exec_today = market_data_by_date[d]

            target_today = await _held_holdings(conn, aid, d)
            if target_today is None:
                continue
            prev_session = await conn.fetchval(
                "SELECT max(trade_date) FROM pool.night WHERE trade_date < $1", d)
            target_yesterday = await _held_holdings(conn, aid, prev_session) if prev_session is not None else None

            point = compute_daily_point(
                weights_today=target_today,
                weights_yesterday=target_yesterday,
                returns_today=returns_today,
                exec_today=exec_today,
            )

            await write_tracking_ledger_only(
                conn,
                alpha_id=aid,
                trade_date=d,
                daily_pnl=point.daily_pnl,
            )
            total_written += 1

    return total_written


async def finalize(
    conn,
    catalog: Any,
    *,
    night: Night,
    build: BuildRow | Any,
    drafts: dict[str, pl.DataFrame] | Any,
    now_et: dt.datetime,
    loader: Any,
    alphas: dict[str, Any] | None = None,
    cal: Any = None,
    cache: Any = None,
    **kwargs: Any,
) -> FinalizeResult:
    start_t = time.perf_counter()
    timings: dict[str, Any] = {}

    if now_et.tzinfo is not None and now_et.tzinfo.utcoffset(now_et) is not None:
        now_et = now_et.astimezone(ET_ZONE)

    late: bool = now_et.time() > HAN

    fam_rt = ready_through_by_family(build)
    crit_missing = missing_critical(fam_rt, night.session_d)

    if crit_missing:
        held = True
        held_reason = f"missing_critical: {','.join(sorted(crit_missing))}"
        logger.warning(
            "finalize.held",
            session_d=str(night.session_d),
            target=str(night.target),
            missing_critical=list(crit_missing),
        )

        build_id_val = getattr(build, "data_build_id", None)

        timings["finalize_duration_ms"] = int((time.perf_counter() - start_t) * 1000)
        await close_night(
            conn,
            night.session_d,
            held=True,
            held_reason=held_reason,
            data_build_id=build_id_val,
            timings=timings,
            finalized_late=late,
        )

        try:
            await record_return_ledger(conn, catalog, night=night, build=build, loader=loader, alphas=alphas)
        except Exception as exc:
            logger.warning("finalize.ledger_during_held_failed", error=str(exc))

        return FinalizeResult(
            held=True,
            late=late,
            build_id=str(build_id_val or ""),
            session_d=night.session_d,
        )

    night_row = await get_night(conn, night.session_d)
    night_alpha_ids = night_row.alpha_ids if night_row else None
    if alphas is None:
        alphas = await _load_live_alphas(conn, night_alpha_ids)

    resolved_drafts: dict[str, pl.DataFrame] = {}
    if isinstance(drafts, dict):
        resolved_drafts.update(drafts)

    filled_fields_dict: dict[str, Any] = {}

    skipped_aids: set[str] = set()
    if night_row and getattr(night_row, "skipped_alphas", None):
        raw_sk = night_row.skipped_alphas
        if isinstance(raw_sk, dict):
            skipped_aids = {str(k) for k in raw_sk.keys()}
        elif isinstance(raw_sk, (list, set)):
            skipped_aids = {str(k) for k in raw_sk}
    if skipped_aids:
        logger.info("finalize.skipped_oversize", alpha_ids=sorted([int(x) for x in skipped_aids]))

    target_aids = [str(x) for x in (night_alpha_ids or alphas.keys()) if str(x) in alphas]
    missing_aids = [aid for aid in target_aids if aid not in resolved_drafts and aid not in skipped_aids]

    if missing_aids:
        logger.info("finalize.filling_missing_alphas", missing_count=len(missing_aids), aids=missing_aids)
        resolved_all, u_specs_all, artifacts_all = _resolve_alphas(alphas)
        specs, max_delay = _compute_specs_and_max_delay(artifacts_all, resolved_all)

        for aid in missing_aids:
            art = artifacts_all[aid]
            settings = resolved_all[aid]
            u_spec = u_specs_all[aid]

            art_fields = art.get("dependencies", {}).get("fields", [])
            fields_needed = sorted(
                compute_fields_needed(
                    art_fields,
                    settings.neutralization,
                    execution_price="vwap",
                )
            )

            rt_by_field = ready_through_by_field(build, fields_needed)

            grid, membership_shifted = prepare_night_grid(
                night,
                build,
                loader,
                fields_needed,
                u_spec,
                pasteurize_on=(settings.pasteurize == "on"),
                delay=settings.delay,
                specs=specs,
                max_delay=max_delay,
                cal=cal,
                catalog=catalog,
            )

            filled_grid = fill_after_ready(grid, fields_needed, rt_by_field)

            report = filled_report(
                frame=grid,
                fields=fields_needed,
                ready_through_by_field=rt_by_field,
                alpha_fields={aid: fields_needed},
            )
            if report:
                filled_fields_dict.update(report)

            dag_dict = art["dag"]
            basis = art.get("basis", {})
            with nan_handling_scope(settings.nan_handling):
                collected, _ = evaluate_dag_asof_partial(dag_dict, filled_grid, basis, release=True)

            output_nid = art.get("dag", {}).get("outputs", {}).get(f"{aid}.final")
            if output_nid is None:
                output_nid = art.get("dag", {}).get("outputs", {}).get(aid, "")

            draft_df = compute_draft_position(
                collected,
                aid,
                output_nid,
                settings,
                u_spec,
                membership_shifted,
                night.target,
            )
            resolved_drafts[aid] = draft_df

        if isinstance(drafts, dict):
            drafts.update(resolved_drafts)

    for aid_str, draft_df in resolved_drafts.items():
        if aid_str in skipped_aids:
            continue
        aid = int(aid_str)
        valid_draft = draft_df.filter(pl.col("w").is_not_null() & ~pl.col("w").is_nan())
        holdings = dict(zip(valid_draft[ENTITY_KEY].to_list(), valid_draft["w"].to_list()))
        await write_pool_target(conn, aid, night.target, holdings)

    try:
        await record_return_ledger(conn, catalog, night=night, build=build, loader=loader, alphas=alphas)
    except Exception as exc:
        logger.exception("finalize.return_ledger_failed", error=str(exc))

    timings["finalize_duration_ms"] = int((time.perf_counter() - start_t) * 1000)
    build_id_val = getattr(build, "data_build_id", None)
    await close_night(
        conn,
        night.session_d,
        held=False,
        data_build_id=build_id_val,
        filled_fields=filled_fields_dict,
        timings=timings,
        finalized_late=late,
    )

    logger.info(
        "finalize.completed",
        session_d=str(night.session_d),
        target=str(night.target),
        build_id=str(build_id_val or ""),
        held=False,
        late=late,
    )

    try:
        if cache is not None:
            cache.drop_night()
        else:
            from app.pool.night_cache import NightCache
            NightCache.drop_night(night.session_d)
    except Exception as exc:
        logger.warning(
            "finalize.drop_cache_failed",
            session_d=str(night.session_d),
            error=str(exc),
        )

    try:
        await purge_node_states(conn)
    except Exception as exc:
        logger.warning(
            "finalize.purge_node_states_failed",
            session_d=str(night.session_d),
            error=str(exc),
        )

    return FinalizeResult(
        held=False,
        late=late,
        build_id=str(build_id_val or ""),
        session_d=night.session_d,
    )
