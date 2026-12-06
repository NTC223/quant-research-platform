from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import sys
from typing import Any

import numpy as np
import polars as pl
from scipy.stats import norm
import structlog

from alpha_engine.entity import ENTITY_KEY
from alpha_engine.iceberg_reader import load_fields, load_trading_days
from pyiceberg.catalog import load_catalog

from app.config import settings
from app.db.pnl import alpha_equity_map, load_pnl_series, load_return_matrix
from app.services.submission import pool_return_series
from app.db.pool import SEARCH_PATH, create_pool, get_conn, set_pool
from app.pool.combine import mega_weights
from app.pool.daily import compute_daily_point
from app.pool.mega import combine_positions, corr_on_common_days, orders, p_minus_i
from app.pool.mega_db import (
    delete_cusum_from,
    night_build_id,
    night_decision_time,
    previous_trade_date,
    read_held_target,
    read_last_cusum,
    read_mega_inputs,
    read_stop_params,
    read_weight_asof,
    write_cusum,
    write_mega_day,
    write_mega_tracking,
    write_stop,
    write_stop_params,
)
from app.pool.finalize import ready_through
from app.pool.readiness import ready_through_by_family
from app.pool.stops import (
    cusum_step,
    freeze_stop_params,
    residual,
)
from app.services.correlation import pairwise_corr
from app.services.os_window import os_window_bounds
from app.services.portfolio import EXECUTION_PRICE
from app.services.universe_registry import EQUITY_DIVISOR, pool_spec

logger = structlog.get_logger()


def _parse_jsonb(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:
            return None
    return value


def read_iceberg_returns(
    d_prev: dt.date,
    logical_date: dt.date,
    data_build_id: str,
) -> tuple[dict[str, float], dict[str, float] | None]:
    catalog = load_catalog("default")
    fields = ["returns"]
    if EXECUTION_PRICE == "vwap":
        fields.extend(["close", "vwap"])
    field_frame, _ = load_fields(
        catalog, fields, d_prev, logical_date, build_id=data_build_id
    )
    today_rows = field_frame.filter(pl.col("date") == logical_date)
    ret_rows = today_rows.select([ENTITY_KEY, "returns"]).drop_nulls()
    returns_today = dict(zip(ret_rows[ENTITY_KEY].to_list(), ret_rows["returns"].to_list()))

    exec_today = None
    if (
        EXECUTION_PRICE == "vwap"
        and "close" in today_rows.columns
        and "vwap" in today_rows.columns
    ):
        exec_rows = (
            today_rows.filter(
                (pl.col("vwap") > 0) & pl.col("vwap").is_finite() & pl.col("close").is_finite()
            )
            .select([ENTITY_KEY, (pl.col("close") / pl.col("vwap") - 1.0).alias("pnl_exec")])
            .drop_nulls()
        )
        exec_today = dict(zip(exec_rows[ENTITY_KEY].to_list(), exec_rows["pnl_exec"].to_list()))

    return returns_today, exec_today


async def run_mega_pnl(
    conn,
    logical_date: dt.date,
    data_build_id: str | Any | None = None,
    *,
    returns_today: dict[str, float] | None = None,
    exec_today: dict[str, float] | None = None,
    loader: Any = None,
) -> bool:
    if data_build_id is None:
        data_build_id = await night_build_id(conn, logical_date)

    build_obj = data_build_id
    if isinstance(data_build_id, str):
        try:
            from pyiceberg.catalog import load_catalog
            from pipelines.modeling.build_log import build_by_id
            catalog = load_catalog("default")
            build_obj = build_by_id(catalog, data_build_id)
        except Exception:
            build_obj = None

    if build_obj is not None:
        fam_rt = ready_through_by_family(build_obj)
        if fam_rt:
            rt = ready_through(fam_rt, logical_date)
            if rt is None or logical_date > rt:
                logger.info(
                    "mega_pnl.skip_not_ready_through",
                    logical_date=str(logical_date),
                    ready_through=str(rt),
                )
                return False

    d_held, target = await read_held_target(conn, logical_date)
    if d_held is None:
        logger.info("mega_pnl.skip_no_previous_target", logical_date=str(logical_date))
        return False

    prev_td = await previous_trade_date(conn, logical_date)

    if returns_today is None:
        if loader is not None:
            try:
                from app.pool.night import call_loader
                fields = ["returns"]
                if EXECUTION_PRICE == "vwap":
                    fields.extend(["close", "vwap"])
                field_frame, _ = call_loader(
                    loader, fields, prev_td or logical_date, logical_date, build=build_obj
                )
                if not field_frame.is_empty() and "date" in field_frame.columns:
                    today_rows = field_frame.filter(pl.col("date") == logical_date)
                    ret_rows = today_rows.select([ENTITY_KEY, "returns"]).drop_nulls()
                    returns_today = dict(zip(ret_rows[ENTITY_KEY].to_list(), ret_rows["returns"].to_list()))
                    if (
                        EXECUTION_PRICE == "vwap"
                        and "close" in today_rows.columns
                        and "vwap" in today_rows.columns
                    ):
                        exec_rows = (
                            today_rows.filter(
                                (pl.col("vwap") > 0) & pl.col("vwap").is_finite() & pl.col("close").is_finite()
                            )
                            .select([ENTITY_KEY, (pl.col("close") / pl.col("vwap") - 1.0).alias("pnl_exec")])
                            .drop_nulls()
                        )
                        exec_today = dict(zip(exec_rows[ENTITY_KEY].to_list(), exec_rows["pnl_exec"].to_list()))
            except Exception as e:
                logger.warning("mega_pnl.loader_failed", error=str(e))
                returns_today = {}
        elif isinstance(data_build_id, str):
            returns_today, exec_today = read_iceberg_returns(
                prev_td or logical_date, logical_date, data_build_id
            )
        else:
            returns_today = {}

    if not returns_today and target:
        logger.info("mega_pnl.skip_empty_returns", logical_date=str(logical_date))
        return False

    weights_yesterday: dict[str, float] = {}
    if prev_td is not None:
        _, weights_yesterday = await read_held_target(conn, prev_td)

    point = compute_daily_point(
        weights_today=target,
        weights_yesterday=weights_yesterday,
        returns_today=returns_today,
        exec_today=exec_today,
    )

    await write_mega_tracking(conn, logical_date, {"daily_pnl": point.daily_pnl})
    logger.info(
        "mega_pnl.recorded",
        logical_date=str(logical_date),
        daily_pnl=point.daily_pnl,
    )
    return True


async def run_pool_stop(
    conn,
    logical_date: dt.date,
    data_build_id: str,
) -> dict[str, Any]:
    rows = await conn.fetch(
        "SELECT m.alpha_id AS id, m.admitted_on "
        "FROM pool.member m "
        "WHERE (m.left_on IS NULL OR m.left_on > $1) "
        "ORDER BY m.alpha_id ASC",
        logical_date,
    )
    if not rows:
        logger.info("pool_stop.empty_pool", logical_date=str(logical_date))
        return {"stopped": []}

    live_vids = [int(r["id"]) for r in rows]
    admitted_map = {int(r["id"]): r["admitted_on"] for r in rows}

    spec = pool_spec()
    equity = EQUITY_DIVISOR * spec.book_size
    alpha_equity = await alpha_equity_map(conn, live_vids, default_equity=equity)
    asof = await night_decision_time(conn, logical_date)

    stop_params = await read_stop_params(conn, live_vids)
    for vid in live_vids:
        if vid not in stop_params:
            os_run_row = await conn.fetchrow(
                """
                SELECT r.id AS run_id, r.anchor_date
                FROM research.alpha_runs r
                WHERE r.alpha_id = $1 AND r.trigger_type = 'os_validation' AND r.status = 'success'
                  AND ($2::timestamptz IS NULL OR r.created_at <= $2)
                ORDER BY r.created_at DESC, r.id DESC
                LIMIT 1
                """,
                vid,
                asof,
            )
            if os_run_row and os_run_row["anchor_date"]:
                anc = os_run_row["anchor_date"]
                if isinstance(anc, str):
                    anc = dt.date.fromisoformat(anc)
                is_start, is_end = os_window_bounds(anc)
                pnl_df = await load_pnl_series(
                    conn,
                    vid,
                    (is_start, is_end),
                    run_ids=[int(os_run_row["run_id"])],
                )
                if not pnl_df.is_empty():
                    r_os = pnl_df["pnl"].to_numpy() / alpha_equity[vid]
                    pool_ids = [v for v in live_vids if v != vid]
                    r_p_os = None
                    if len(pool_ids) >= spec.marginal_gate_min_n:
                        r_p_os = await pool_return_series(
                            conn, pool_ids, pnl_df["date"].to_list(), (is_start, is_end), equity=equity, asof=asof,
                        )
                    p_frozen = freeze_stop_params(
                        r_os,
                        r_p_os,
                        z_alpha=float(norm.ppf(spec.significance)),
                        arl0=float(spec.arl0_days),
                        n_pool=len(pool_ids),
                        min_n=spec.marginal_gate_min_n,
                    )
                    if p_frozen is not None:
                        await write_stop_params(conn, vid, p_frozen, admitted_map.get(vid) or logical_date)
                        stop_params[vid] = p_frozen

    stopped: list[int] = []

    for vid in live_vids:
        params = stop_params.get(vid)
        if params is None:
            continue

        member_left = await conn.fetchval(
            "SELECT left_on FROM pool.member WHERE alpha_id = $1", vid
        )
        if member_left is not None and member_left <= logical_date:
            continue

        first_dt = await conn.fetchval(
            """
            SELECT min(trade_date)
            FROM pool.alpha_tracking
            WHERE alpha_id = $1 AND daily_pnl IS NOT NULL
            """,
            vid,
        )
        if first_dt is None:
            continue

        max_cusum_date = await conn.fetchval(
            "SELECT max(trade_date) FROM pool.alpha_cusum WHERE alpha_id = $1",
            vid,
        )

        recompute_from = None
        if max_cusum_date is not None:
            if params.use_residual and params.beta != 0.0:
                recompute_from = await conn.fetchval(
                    """
                    SELECT min(t.trade_date)
                      FROM pool.alpha_tracking t
                     WHERE t.alpha_id = $1
                       AND t.trade_date > $2
                       AND t.trade_date <= $3
                       AND t.daily_pnl IS NOT NULL
                       AND t.trade_date < $4
                       AND EXISTS (
                           SELECT 1 FROM pool.mega_alpha_tracking m
                            WHERE m.trade_date = t.trade_date AND m.daily_pnl IS NOT NULL
                       )
                       AND NOT EXISTS (
                           SELECT 1 FROM pool.alpha_cusum c
                            WHERE c.alpha_id = t.alpha_id AND c.trade_date = t.trade_date
                       )
                    """,
                    vid,
                    first_dt,
                    logical_date,
                    max_cusum_date,
                )
            else:
                recompute_from = await conn.fetchval(
                    """
                    SELECT min(t.trade_date)
                      FROM pool.alpha_tracking t
                     WHERE t.alpha_id = $1
                       AND t.trade_date > $2
                       AND t.trade_date <= $3
                       AND t.daily_pnl IS NOT NULL
                       AND t.trade_date < $4
                       AND NOT EXISTS (
                           SELECT 1 FROM pool.alpha_cusum c
                            WHERE c.alpha_id = t.alpha_id AND c.trade_date = t.trade_date
                       )
                    """,
                    vid,
                    first_dt,
                    logical_date,
                    max_cusum_date,
                )

        if recompute_from is not None:
            await delete_cusum_from(conn, vid, recompute_from)
            last_cusum_date = await conn.fetchval(
                "SELECT max(trade_date) FROM pool.alpha_cusum WHERE alpha_id = $1",
                vid,
            )
        else:
            last_cusum_date = max_cusum_date

        start_track_date = last_cusum_date if last_cusum_date is not None else first_dt
        track_rows = await conn.fetch(
            """
            SELECT trade_date AS d, daily_pnl
            FROM pool.alpha_tracking
            WHERE alpha_id = $1
              AND trade_date > $2
              AND daily_pnl IS NOT NULL
              AND trade_date <= $3
            ORDER BY trade_date ASC
            """,
            vid,
            start_track_date,
            logical_date,
        )
        if not track_rows:
            continue

        if last_cusum_date is not None:
            last_cusum_map = await read_last_cusum(
                conn,
                [vid],
                last_cusum_date + dt.timedelta(days=1),
            )
            s_prev = last_cusum_map.get(vid, 0.0)
        else:
            s_prev = 0.0

        for r_row in track_rows:
            d = r_row["d"]
            r_i = float(r_row["daily_pnl"]) / alpha_equity[vid]


            if params.use_residual and params.beta != 0.0:
                m_pnl = await conn.fetchval(
                    "SELECT daily_pnl FROM pool.mega_alpha_tracking WHERE trade_date = $1 AND daily_pnl IS NOT NULL",
                    d,
                )
                if m_pnl is None:
                    break
                r_p = float(m_pnl) / equity
                w_prev = await read_weight_asof(conn, vid, d) or 0.0
                r_p_minus = p_minus_i(np.array([r_p]), np.array([r_i]), w_prev)[0]
                u = residual(np.array([r_i]), np.array([r_p_minus]), params.beta)[0]
            else:
                u = r_i

            x = u / params.sigma0
            s_new = cusum_step(s_prev, x, params.delta)
            await write_cusum(conn, vid, d, s_new)
            if s_new >= params.h:
                await write_stop(
                    conn,
                    vid,
                    "cusum",
                    {
                        "s": s_new,
                        "h": params.h,
                        "delta": params.delta,
                        "date": str(d),
                    },
                    left_on=d,
                )
                if member_left is None:
                    stopped.append(vid)
                break
            s_prev = s_new

    surviving_rows = await conn.fetch(
        "SELECT alpha_id AS id FROM pool.member WHERE (left_on IS NULL OR left_on > $1) ORDER BY alpha_id ASC",
        logical_date,
    )
    surviving_vids = [int(r["id"]) for r in surviving_rows]

    if len(surviving_vids) >= 2:
        start_4y = logical_date - dt.timedelta(days=4 * 365)
        matrix_df = await load_return_matrix(
            conn, surviving_vids, start_4y, logical_date, equity=equity, asof=asof
        )
        if not matrix_df.is_empty():
            col_id = "alpha_id"
            all_dates = sorted(matrix_df["date"].unique().to_list())
            if len(all_dates) >= 2:
                date_idx = {d: idx for idx, d in enumerate(all_dates)}
                vid_idx = {v: idx for idx, v in enumerate(surviving_vids)}
                X = np.zeros((len(surviving_vids), len(all_dates)), dtype=float)
                present = np.zeros_like(X)
                for r_rec in matrix_df.iter_rows(named=True):
                    v = r_rec[col_id]
                    if v in vid_idx:
                        X[vid_idx[v], date_idx[r_rec["date"]]] = r_rec["r"]
                        present[vid_idx[v], date_idx[r_rec["date"]]] = 1.0

                C_prelim = corr_on_common_days(X, present, min_overlap=60)
                candidate_pairs = []
                for i in range(len(surviving_vids)):
                    for j in range(i + 1, len(surviving_vids)):
                        if C_prelim[i, j] >= 0.6:
                            candidate_pairs.append((surviving_vids[i], surviving_vids[j]))

                pnl_by_vid = {
                    v: matrix_df.filter(pl.col(col_id) == v).select(
                        ["date", pl.col("r").alias("pnl")]
                    )
                    for v in surviving_vids
                }

                live_set = set(surviving_vids)
                for v1, v2 in candidate_pairs:
                    if v1 not in live_set or v2 not in live_set:
                        continue
                    df1, df2 = pnl_by_vid[v1], pnl_by_vid[v2]
                    pcorr = pairwise_corr(
                        df1, df2, window=(start_4y, logical_date), min_overlap_days=60
                    )
                    if pcorr.rho is not None and pcorr.rho >= 0.70:
                        r1 = df1["pnl"].to_numpy()
                        r2 = df2["pnl"].to_numpy()
                        sh1 = (
                            float(np.mean(r1) / np.std(r1, ddof=1))
                            if len(r1) >= 2 and np.std(r1, ddof=1) > 0
                            else 0.0
                        )
                        sh2 = (
                            float(np.mean(r2) / np.std(r2, ddof=1))
                            if len(r2) >= 2 and np.std(r2, ddof=1) > 0
                            else 0.0
                        )

                        if sh1 > sh2:
                            winner_vid, loser_vid = v1, v2
                            winner_sh, loser_sh = sh1, sh2
                        elif sh2 > sh1:
                            winner_vid, loser_vid = v2, v1
                            winner_sh, loser_sh = sh2, sh1
                        else:
                            if v1 < v2:
                                winner_vid, loser_vid = v1, v2
                                winner_sh, loser_sh = sh1, sh2
                            else:
                                winner_vid, loser_vid = v2, v1
                                winner_sh, loser_sh = sh2, sh1

                        await write_stop(
                            conn,
                            loser_vid,
                            "duplicate",
                            {
                                "winner_alpha_id": winner_vid,
                                "corr": pcorr.rho,
                                "overlap_days": pcorr.overlap_days,
                                "sharpe_winner": winner_sh,
                                "sharpe_loser": loser_sh,
                            },
                            left_on=logical_date,
                        )
                        stopped.append(loser_vid)
                        live_set.discard(loser_vid)

    logger.info("pool_stop.done", logical_date=str(logical_date), stopped=stopped)
    return {"stopped": stopped}


async def run_mega_alpha(
    conn,
    trade_date: dt.date,
    data_build_id: str,
    *,
    trading_days: list[dt.date] | None = None,
) -> dict[str, Any]:
    session_d = await conn.fetchval("SELECT session_d FROM pool.night WHERE trade_date = $1", trade_date)
    if session_d is None:
        raise ValueError(f"Không có pool.night nào có trade_date = {trade_date}")
    asof = await night_decision_time(conn, session_d)
    saved_inputs = await read_mega_inputs(conn, trade_date)
    os_run_ids = saved_inputs if saved_inputs else None

    rows = await conn.fetch(
        """
        SELECT na.alpha_id AS id, t.holdings AS current_holdings
          FROM pool.night_alpha na
          JOIN pool.member m ON m.alpha_id = na.alpha_id
          JOIN LATERAL (
                SELECT at.holdings
                  FROM pool.alpha_target at
                 WHERE at.alpha_id = na.alpha_id
                   AND at.trade_date <= $2
                   AND (na.skipped_est_ram_gb IS NOT NULL OR at.trade_date = $2)
                 ORDER BY at.trade_date DESC
                 LIMIT 1
               ) t ON TRUE
         WHERE na.session_d = $1
           AND (m.left_on IS NULL OR m.left_on > $1)
         ORDER BY na.alpha_id ASC
        """,
        session_d,
        trade_date,
    )
    spec = pool_spec()
    m = spec.lookback_m
    equity = EQUITY_DIVISOR * spec.book_size

    if not rows:
        await write_mega_day(
            conn,
            trade_date,
            {"method": "empty", "filled_zero_days": 0},
            {},
            inputs={},
        )
        logger.info("mega_alpha.empty_pool", trade_date=str(trade_date))
        return {"method": "empty", "n_alphas": 0}

    live_vids = [int(r["id"]) for r in rows]
    holdings = {int(r["id"]): (_parse_jsonb(r["current_holdings"]) or {}) for r in rows}

    max_date = await conn.fetchval(
        """
        SELECT max(trade_date)
        FROM pool.alpha_tracking
        WHERE alpha_id = ANY($1) AND daily_pnl IS NOT NULL
          AND trade_date <= $2
        """,
        live_vids,
        session_d,
    )
    if max_date is None:
        max_date = session_d

    if trading_days is not None:
        valid_days = [d for d in trading_days if d <= max_date]
        window_days = valid_days[-(m + 1):] if len(valid_days) >= (m + 1) else valid_days
    else:
        try:
            catalog = load_catalog("default")
            all_days = load_trading_days(catalog, dt.date(1990, 1, 1), max_date)
            valid_days = [d for d in all_days if d <= max_date]
            window_days = valid_days[-(m + 1):] if len(valid_days) >= (m + 1) else valid_days
        except Exception:
            dates_in_db = await conn.fetch(
                """
                SELECT DISTINCT trade_date AS d
                FROM pool.alpha_tracking
                WHERE alpha_id = ANY($1) AND daily_pnl IS NOT NULL
                  AND trade_date <= $2
                ORDER BY d ASC
                """,
                live_vids,
                max_date,
            )
            if dates_in_db:
                valid_days = [r["d"] for r in dates_in_db]
                window_days = valid_days[-(m + 1):] if len(valid_days) >= (m + 1) else valid_days
            else:
                window_days = [max_date]

    start_date = window_days[0]
    end_date = window_days[-1]

    matrix_df = await load_return_matrix(
        conn, live_vids, start_date, end_date, equity=equity, asof=asof, os_run_ids=os_run_ids
    )

    mega_inputs: dict[int, int | None] = {}
    if not matrix_df.is_empty():
        for r_rec in matrix_df.select(["alpha_id", "os_run_id"]).unique().iter_rows(named=True):
            mega_inputs[int(r_rec["alpha_id"])] = (
                int(r_rec["os_run_id"]) if r_rec["os_run_id"] is not None else None
            )
    for vid in live_vids:
        if vid not in mega_inputs:
            mega_inputs[vid] = None

    col_id = "alpha_id"
    ret_map = {(r[col_id], r["date"]): r["r"] for r in matrix_df.iter_rows(named=True)}
    ret = np.zeros((len(live_vids), len(window_days)), dtype=float)
    filled_zero_days = 0

    for i, vid in enumerate(live_vids):
        for j, d in enumerate(window_days):
            if (vid, d) in ret_map:
                ret[i, j] = ret_map[(vid, d)]
            else:
                ret[i, j] = 0.0
                filled_zero_days += 1

    e = np.mean(ret, axis=1)

    w_vec, method = mega_weights(ret, e, m=m, small_n_factor=spec.small_n_factor)
    weights = {vid: float(w_vec[i]) for i, vid in enumerate(live_vids)}

    for vid, w in weights.items():
        await conn.execute(
            """
            INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, weight, created_at)
            VALUES ($1, $2, $4::jsonb, $3, now())
            ON CONFLICT (alpha_id, trade_date) DO UPDATE SET weight = EXCLUDED.weight
            """,
            vid,
            trade_date,
            w,
            holdings[vid],
        )

    clean_holdings = {
        vid: {s: float(v) for s, v in h.items()}
        for vid, h in holdings.items()
    }
    target = combine_positions(
        weights, clean_holdings, book=spec.book_size, bound=spec.diversification_bound
    )

    prev_td = await previous_trade_date(conn, trade_date)
    prev_target: dict[str, float] = {}
    if prev_td is not None:
        _, prev_target = await read_held_target(conn, prev_td)
    order_dict = orders(target, prev_target)

    await write_mega_day(
        conn,
        trade_date,
        {"method": method, "filled_zero_days": filled_zero_days},
        target,
        inputs=mega_inputs,
    )

    logger.info(
        "mega_alpha.done",
        trade_date=str(trade_date),
        method=method,
        n_alphas=len(live_vids),
        filled_zero_days=filled_zero_days,
    )
    return {
        "method": method,
        "n_alphas": len(live_vids),
        "target": target,
        "orders": order_dict,
    }


async def _run_phase(phase: str, logical_date: dt.date, data_build_id: str) -> int:
    pool = await create_pool(settings.database_url, SEARCH_PATH)
    set_pool(pool)
    try:
        async with get_conn() as conn:
            if phase == "pnl":
                missing_days = await conn.fetch(
                    """
                    SELECT DISTINCT t.trade_date AS d
                      FROM pool.alpha_tracking t
                     WHERE t.daily_pnl IS NOT NULL
                       AND t.trade_date <= $1
                       AND NOT EXISTS (
                           SELECT 1 FROM pool.mega_alpha_tracking m
                            WHERE m.trade_date = t.trade_date
                       )
                     ORDER BY d ASC
                    """,
                    logical_date,
                )
                if not missing_days:
                    has_today = await conn.fetchval(
                        "SELECT 1 FROM pool.mega_alpha_tracking WHERE trade_date = $1",
                        logical_date,
                    )
                    if not has_today:
                        await run_mega_pnl(conn, logical_date, data_build_id)
                else:
                    for r in missing_days:
                        d_day = r["d"]
                        build_for_day = data_build_id
                        if d_day < logical_date:
                            night_b = await night_build_id(conn, d_day)
                            if night_b is not None:
                                build_for_day = night_b
                        await run_mega_pnl(conn, d_day, build_for_day)
            elif phase == "stop":
                await run_pool_stop(conn, logical_date, data_build_id)
            elif phase == "mega":
                await run_mega_alpha(conn, logical_date, data_build_id)
            else:
                logger.error("mega_cli.unknown_phase", phase=phase)
                return 1
        return 0
    except Exception:
        logger.exception("mega_cli.failed", phase=phase, logical_date=str(logical_date))
        return 1
    finally:
        await pool.close()


def main_pnl(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Mega-alpha daily PnL calculation")
    parser.add_argument("--logical-date", required=True, type=dt.date.fromisoformat)
    parser.add_argument("--data-build-id", required=True)
    args = parser.parse_args(argv)
    sys.exit(asyncio.run(_run_phase("pnl", args.logical_date, args.data_build_id)))


def main_stop(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Pool stop evaluation (CUSUM, duplicate; ITuW display-only)"
    )
    parser.add_argument("--logical-date", required=True, type=dt.date.fromisoformat)
    parser.add_argument("--data-build-id", required=True)
    args = parser.parse_args(argv)
    sys.exit(asyncio.run(_run_phase("stop", args.logical_date, args.data_build_id)))


def main_mega(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Mega-alpha weights and target portfolio calculation")
    parser.add_argument("--trade-date", required=True, type=dt.date.fromisoformat)
    parser.add_argument("--data-build-id", required=True)
    args = parser.parse_args(argv)
    sys.exit(asyncio.run(_run_phase("mega", args.trade_date, args.data_build_id)))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Mega-alpha daily lifecycle runner")
    parser.add_argument("--phase", required=True, choices=["pnl", "stop", "mega"])
    parser.add_argument("--logical-date", type=dt.date.fromisoformat)
    parser.add_argument("--trade-date", type=dt.date.fromisoformat)
    parser.add_argument("--data-build-id", required=True)
    args = parser.parse_args(argv)
    day = args.trade_date if args.phase == "mega" else args.logical_date
    if day is None:
        parser.error("--trade-date bắt buộc cho phase mega, --logical-date cho pnl/stop")
    sys.exit(asyncio.run(_run_phase(args.phase, day, args.data_build_id)))


if __name__ == "__main__":
    main()
