from __future__ import annotations

import datetime as dt
import inspect
import json
import time
import dataclasses
from contextlib import contextmanager
from dataclasses import dataclass

import polars as pl
import psutil
import structlog
from pyiceberg.catalog import load_catalog

from alpha_dsl import DSL_VERSION, OPERATOR_REGISTRY_VERSION
from alpha_engine.basis import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.entity import ENTITY_KEY
from alpha_engine.grid import build_grid
from alpha_engine.iceberg_reader import load_fields, load_trading_days, load_universe_membership
from alpha_engine.nan_handling import nan_handling_scope
from alpha_engine.polars_ops.cross_sectional import UNIVERSE_MASK_COLUMN

from app.pool.artifact_keys import normalize_artifact_outputs
from app.pool.daily import DailyPoint, compute_daily_point
from app.pool.drawdown import compute_drawdown
from app.pool.frame import materialize_pool_frame
from app.pool.partition import partition_pool
from app.pool.persistence import (
    is_pool_target_table_empty,
    read_pool_target,
    write_failure,
    write_success,
)
from app.pool.sharpe import trailing_sharpe
from app.services.resource_meter import Usage
from app.pool.window import AlphaWindowSpec, pool_window, resolve_window
from app.services.fields_needed import GROUP_COL_BY_NEUTRALIZATION, fields_needed as compute_fields_needed
from app.services.portfolio import EXECUTION_PRICE, build_weights
from app.services.settings_validation import validate_settings
from app.services.universe_mask import (
    PNL_EXEC_COL,
    PNL_RETURNS_COL,
    apply_data_delay,
    decay_signal,
    neutralize_before_decay,
    prepare_grid,
    restrict_to_universe,
)


from app.services.universe_registry import UnknownUniverseError, get_universe, pool_spec

logger = structlog.get_logger()

_SELECT_LIVE = """
    SELECT a.id, a.expression AS raw_code, a.compiled_artifact AS code,
           pat.holdings AS current_holdings, a.settings AS settings, a.settings->>'universe' AS universe
      FROM research.alpha a
      JOIN pool.member m ON m.alpha_id = a.id
      LEFT JOIN LATERAL (
          SELECT holdings
          FROM pool.alpha_target
          WHERE alpha_id = a.id
          ORDER BY trade_date DESC
          LIMIT 1
      ) pat ON TRUE
     WHERE m.left_on IS NULL
"""

_SELECT_PRIOR_PNL = """
    SELECT daily_pnl FROM pool.alpha_tracking
     WHERE alpha_id = $1 AND trade_date < $2 AND daily_pnl IS NOT NULL
     ORDER BY trade_date
"""


@dataclass
class PoolRunSummary:
    alphas_total: int
    alphas_ok: int
    alphas_failed: int
    dedup_ratio: float
    slow_path_runs: int


@contextmanager
def usage_delta():
    proc = psutil.Process()
    t0, w0 = sum(proc.cpu_times()[:2]), time.monotonic()
    holder = {}
    try:
        yield lambda: holder.get("usage", Usage(0.0, 0.0, None))
    finally:
        wall = max(time.monotonic() - w0, 1e-9)
        holder["usage"] = Usage(sum(proc.cpu_times()[:2]) - t0, wall, None)


def _parse_jsonb(value):
    if value is None:
        return None
    return json.loads(value) if isinstance(value, str) else value


async def _prior_daily_pnl(conn, alpha_id: int, logical_date: dt.date) -> list[float]:
    rows = await conn.fetch(_SELECT_PRIOR_PNL, alpha_id, logical_date)
    return [float(r["daily_pnl"]) for r in rows]


def _get_calendar():
    try:
        from app.pool.session import get_calendar
        return get_calendar()
    except (ImportError, AttributeError):
        from pathlib import Path
        from common.publication_calendar import SessionCalendar
        seed = Path(__file__).resolve().parents[4] / "analytics" / "dbt" / "seeds" / "seed_market_calendar.csv"
        return SessionCalendar.from_seed(seed)


async def _finish_one_alpha(
    conn, alpha_id: str, logical_date: dt.date, frame_out: pl.DataFrame,
    settings, returns_today: dict[str, float], u_spec,
    exec_today: dict[str, float] | None = None,
    *,
    target_day: dt.date | None = None,
    cal = None,
    build_id: str | None = None,
    is_first_night: bool | None = None,
) -> tuple[DailyPoint | None, float, float, float | None, dict[str, float], dict[str, float] | None]:
    if cal is None:
        cal = _get_calendar()
    if target_day is None:
        target_day = cal.next_business_day("NYSE", logical_date)
    if is_first_night is None:
        is_first_night = await is_pool_target_table_empty(conn)

    final_col = f"{alpha_id}.final"
    group_col = GROUP_COL_BY_NEUTRALIZATION.get(settings.neutralization)
    select_cols = ["date", ENTITY_KEY, pl.col(final_col).alias("signal")]
    if group_col and group_col in frame_out.columns:
        select_cols.append(group_col)
    signal_frame = frame_out.select(select_cols)
    weighted = build_weights(signal_frame, settings, group_col=group_col)

    target_row = (
        weighted.filter(pl.col("date") == target_day)
        .select([ENTITY_KEY, "w"])
        .drop_nulls()
    )
    target_weights = dict(zip(target_row[ENTITY_KEY].to_list(), target_row["w"].to_list()))

    today_row = (
        weighted.filter(pl.col("date") == logical_date)
        .select([ENTITY_KEY, "w"])
        .drop_nulls()
    )
    weights_calc_d = dict(zip(today_row[ENTITY_KEY].to_list(), today_row["w"].to_list()))

    target_D = await read_pool_target(conn, int(alpha_id), logical_date)
    try:
        prev_session_date = cal.prev_session(logical_date)
    except Exception:
        prev_session_date = None
    target_prev = await read_pool_target(conn, int(alpha_id), prev_session_date) if prev_session_date else None

    fallback_target_d = None
    if target_D is not None:
        weights_today = target_D
        weights_yesterday = target_prev
        point = compute_daily_point(weights_today, weights_yesterday, returns_today, exec_today=exec_today)
    elif is_first_night:
        weights_today = weights_calc_d
        weights_yesterday = None
        fallback_target_d = weights_today
        point = compute_daily_point(weights_today, weights_yesterday, returns_today, exec_today=exec_today)
    else:
        point = None

    if point is not None:
        point = dataclasses.replace(point, turnover=point.turnover / settings.book_size)

        prior_series = await _prior_daily_pnl(conn, int(alpha_id), logical_date)
        series = prior_series + [point.daily_pnl]
        drawdown = compute_drawdown(series)
        cumulative_pnl = sum(series)
        live_sharpe = trailing_sharpe(series, pool_spec().lookback_m)
    else:
        drawdown = 0.0
        cumulative_pnl = 0.0
        live_sharpe = None

    return point, drawdown, cumulative_pnl, live_sharpe, target_weights, fallback_target_d


async def run_pool(
    conn, logical_date: dt.date, build_id: str, *,
    _fail_on: set[str] | None = None, _fail_merged: bool = False,
) -> PoolRunSummary:
    rows = await conn.fetch(_SELECT_LIVE)
    if not rows:
        logger.info("pool.empty", logical_date=str(logical_date))
        return PoolRunSummary(0, 0, 0, 0.0, 0)

    alphas: dict[str, dict] = {}
    stale_count = 0
    for r in rows:
        aid = str(r["id"])
        code = _parse_jsonb(r["code"]) or {}
        artifact = code.get("artifact")
        if artifact is not None:
            artifact = normalize_artifact_outputs(artifact, aid)
        if artifact is None:
            with usage_delta() as cpu:
                pass
            await write_failure(
                conn, int(aid), logical_date,
                "research.alpha.compiled_artifact không có khoá 'artifact'", cpu(),
            )
            stale_count += 1
            continue
        if (artifact.get("dsl_version") != DSL_VERSION
                or artifact.get("operator_registry_version") != OPERATOR_REGISTRY_VERSION):
            with usage_delta() as cpu:
                pass
            await write_failure(
                conn, int(aid), logical_date,
                f"stale artifact: dsl_version={artifact.get('dsl_version')} "
                f"(want {DSL_VERSION}), operator_registry_version="
                f"{artifact.get('operator_registry_version')} (want {OPERATOR_REGISTRY_VERSION})",
                cpu(),
            )
            stale_count += 1
            continue
        settings_raw = _parse_jsonb(r["settings"])
        if settings_raw is None:
            with usage_delta() as cpu:
                pass
            await write_failure(
                conn, int(aid), logical_date,
                "alpha live không có run os_validation success nào để lấy settings_resolved",
                cpu(),
            )
            stale_count += 1
            continue
        universe_name = r["universe"]
        if not universe_name and isinstance(settings_raw, dict):
            universe_name = settings_raw.get("universe")
        try:
            u_spec = get_universe(universe_name) if universe_name else None
        except UnknownUniverseError:
            u_spec = None
        if u_spec is None:
            with usage_delta() as cpu:
                pass
            await write_failure(
                conn, int(aid), logical_date,
                f"alpha live không resolve được universe (universe={universe_name!r})",
                cpu(),
            )
            stale_count += 1
            continue
        alphas[aid] = {
            "artifact": artifact,
            "settings": settings_raw,
            "current_holdings": _parse_jsonb(r["current_holdings"]),
            "u_spec": u_spec,
        }

    if not alphas:
        return PoolRunSummary(len(rows), 0, stale_count, 0.0, 0)

    resolved = {aid: validate_settings(a["settings"]) for aid, a in alphas.items()}
    specs = [
        AlphaWindowSpec(
            alpha_id=int(aid), lookback_days=a["artifact"]["dependencies"]["lookback_days"],
            decay=max(1, resolved[aid].decay),
        )
        for aid, a in alphas.items()
    ]
    window = max(
        (
            a["artifact"]["dependencies"].get("lookback_days", 0)
            + resolved[aid].decay
            + resolved[aid].delay
            + 1
            for aid, a in alphas.items()
        ),
        default=1,
    )


    catalog = load_catalog("default")
    cal = _get_calendar()
    trading_days = load_trading_days(catalog, dt.date(1990, 1, 1), logical_date)
    start, end = resolve_window(trading_days, logical_date, window)
    target_day = cal.next_business_day("NYSE", logical_date)
    trading_days_in_window = [d for d in trading_days if start <= d <= end] + [target_day]
    is_first_night = await is_pool_target_table_empty(conn)

    ok = failed = slow_path_runs = 0
    dedup_ratio = 0.0

    keys = {
        aid: {
            "pasteurize": resolved[aid].pasteurize,
            "universe": alphas[aid]["u_spec"].name,
            "nan_handling": resolved[aid].nan_handling,
        }
        for aid in alphas
    }

    for _key, group_settings in partition_pool(keys).items():
        group = {aid: alphas[aid] for aid in group_settings}
        u_spec = next(iter(group.values()))["u_spec"]
        nan_handling = next(iter(resolved[aid].nan_handling for aid in group))

        try:
            needed_set = set()
            for aid in group:
                needed_set |= compute_fields_needed(
                    group[aid]["artifact"]["dependencies"]["fields"],
                    resolved[aid].neutralization,
                    execution_price=EXECUTION_PRICE,
                )
            fields_needed = sorted(needed_set)
            field_frame, _provenance = load_fields(catalog, fields_needed, start, end, build_id=build_id)
            membership = load_universe_membership(catalog, start, end, build_id=build_id, columns=(u_spec.mask_column,))
            symbols = sorted(field_frame[ENTITY_KEY].unique().to_list())
            grid = build_grid(trading_days_in_window, symbols, field_frame)

            pasteurize_on = next(iter(resolved[aid].pasteurize for aid in group)) == "on"
            grid = prepare_grid(grid, membership, fields_needed, pasteurize_on, mask_col=u_spec.mask_column)

            delay = next(iter(resolved[aid].delay for aid in group))
            grid = apply_data_delay(grid, [*fields_needed, BASIS_PRICE_COL, BASIS_SPLIT_COL, UNIVERSE_MASK_COLUMN], delay)
            membership_shifted = grid.select(["date", ENTITY_KEY, pl.col(UNIVERSE_MASK_COLUMN).alias(u_spec.mask_column)])


            returns_today_rows = (
                grid.filter(pl.col("date") == logical_date)
                .select([ENTITY_KEY, pl.col(PNL_RETURNS_COL).alias("returns")])
                .drop_nulls()
            )
            returns_today = dict(
                zip(returns_today_rows[ENTITY_KEY].to_list(), returns_today_rows["returns"].to_list())
            )
            exec_today = None
            if EXECUTION_PRICE == "vwap":
                if PNL_EXEC_COL not in grid.columns:
                    raise RuntimeError("EXECUTION_PRICE = vwap nhưng thiếu cột close / vwap")
                exec_today_rows = (
                    grid.filter(pl.col("date") == logical_date)
                    .select([ENTITY_KEY, pl.col(PNL_EXEC_COL)])
                    .drop_nulls()
                )
                exec_today = dict(
                    zip(exec_today_rows[ENTITY_KEY].to_list(), exec_today_rows[PNL_EXEC_COL].to_list())
                )

        except Exception as exc:
            logger.warning("pool.group_load_failed", reason=str(exc), alphas=sorted(group))
            for aid in group:
                with usage_delta() as cpu:
                    pass
                await write_failure(conn, int(aid), logical_date, str(exc), cpu())
                failed += 1
            continue

        artifacts = {
            aid: {"dag": group[aid]["artifact"]["dag"], "basis": group[aid]["artifact"].get("basis")}
            for aid in group
        }

        try:
            if _fail_merged:
                raise RuntimeError("injected merged-collect failure")
            with nan_handling_scope(nan_handling):
                pool_frame = materialize_pool_frame(artifacts, grid.lazy(), build_id)
            dedup_ratio = max(dedup_ratio, pool_frame.dedup_ratio)
            per_alpha_frame = {aid: pool_frame.frame for aid in group}
        except Exception as exc:
            slow_path_runs += 1
            logger.warning("pool.slow_path", reason=str(exc), alphas=sorted(group))
            per_alpha_frame = {}
            for aid in group:
                try:
                    with nan_handling_scope(nan_handling):
                        single = materialize_pool_frame({aid: artifacts[aid]}, grid.lazy(), build_id)
                    per_alpha_frame[aid] = single.frame
                except Exception as inner:
                    with usage_delta() as cpu:
                        pass
                    await write_failure(conn, int(aid), logical_date, str(inner), cpu())
                    failed += 1

        for aid, frame_out in per_alpha_frame.items():
            try:
                group_col = GROUP_COL_BY_NEUTRALIZATION.get(resolved[aid].neutralization)
                if resolved[aid].decay > 1:
                    frame_out = neutralize_before_decay(
                        frame_out, membership_shifted, [f"{aid}.final"],
                        mask_col=u_spec.mask_column,
                        neutralization=resolved[aid].neutralization,
                        group_col=group_col,
                    )
                frame_out = decay_signal(frame_out, [f"{aid}.final"], resolved[aid].decay)
                frame_out = restrict_to_universe(frame_out, membership_shifted, [f"{aid}.final"], mask_col=u_spec.mask_column)
                if _fail_on and aid in _fail_on:
                    raise RuntimeError(f"injected failure for {aid}")
                with usage_delta() as cpu:
                    sig_params = inspect.signature(_finish_one_alpha).parameters
                    accepts_kw = "is_first_night" in sig_params or any(
                        p.kind == inspect.Parameter.VAR_KEYWORD for p in sig_params.values()
                    )
                    if accepts_kw:
                        finish_coro = _finish_one_alpha(
                            conn, aid, logical_date, frame_out, resolved[aid],
                            returns_today, group[aid]["u_spec"],
                            exec_today,
                            target_day=target_day,
                            cal=cal,
                            is_first_night=is_first_night,
                        )
                    else:
                        finish_coro = _finish_one_alpha(
                            conn, aid, logical_date, frame_out, resolved[aid],
                            returns_today, group[aid]["u_spec"],
                            exec_today,
                        )
                    point, drawdown, cumulative, live_sharpe, target_weights, fallback_target_d = await finish_coro


                await write_success(
                    conn, int(aid), logical_date, point, drawdown, cumulative, cpu(), live_sharpe,
                    target_holdings=target_weights, target_date=target_day, data_build_id=build_id,
                    fallback_target_holdings=fallback_target_d,
                )

                ok += 1

            except Exception as exc:
                with usage_delta() as cpu:
                    pass
                await write_failure(conn, int(aid), logical_date, str(exc), cpu())
                failed += 1

    logger.info(
        "pool.done", logical_date=str(logical_date), alphas_ok=ok,
        alphas_failed=failed, dedup_ratio=round(dedup_ratio, 4), slow_path_runs=slow_path_runs,
    )
    return PoolRunSummary(len(alphas) + stale_count, ok, failed + stale_count, dedup_ratio, slow_path_runs)
