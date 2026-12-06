from __future__ import annotations

import datetime as dt
import json

import polars as pl

try:
    from app.services.is_window import is_window_bounds
    from app.services.os_window import os_window_bounds
except ImportError:
    def is_window_bounds(anchor_date: dt.date) -> tuple[dt.date, dt.date]:
        year = anchor_date.year
        return dt.date(year - 7, 1, 1), dt.date(year - 3, 12, 31)

    def os_window_bounds(anchor_date: dt.date) -> tuple[dt.date, dt.date]:
        year = anchor_date.year
        return dt.date(year - 2, 1, 1), anchor_date

_EMPTY = pl.DataFrame(schema={"date": pl.Date, "pnl": pl.Float64})


def _parse_daily_returns(payload) -> tuple[list[dt.date], list[float]]:
    if not payload:
        return [], []
    if isinstance(payload, str):
        payload = json.loads(payload)
    dates: list[dt.date] = []
    values: list[float] = []
    for d, v in zip(payload.get("dates", []), payload.get("values", [])):
        dates.append(dt.date.fromisoformat(d) if isinstance(d, str) else d)
        values.append(float(v))
    return dates, values


async def load_pnl_series(
    conn,
    alpha_id: int,
    window: tuple[dt.date, dt.date],
    run_ids: list[int],
) -> pl.DataFrame:
    rows = await conn.fetch(
        "select rr.daily_returns from research.run_result rr "
        "join alpha_runs r on r.id = rr.run_id "
        "where r.alpha_id = $1 and r.status = 'success' "
        "and r.id = any($2::bigint[]) "
        "and rr.daily_returns is not null "
        "order by r.created_at, r.id",
        alpha_id,
        run_ids,
    )
    dates: list[dt.date] = []
    values: list[float] = []
    for rec in rows:
        d, v = _parse_daily_returns(rec["daily_returns"])
        dates.extend(d)
        values.extend(v)
    if not dates:
        return _EMPTY.clone()
    start, end = window
    return (
        pl.DataFrame({"date": dates, "pnl": values})
        .filter((pl.col("date") >= start) & (pl.col("date") <= end))
        .unique(subset=["date"], keep="last")
        .sort("date")
    )


async def load_self_correlation_pool(
    conn, *, user_id: int, exclude_alpha_id: int, window: tuple[dt.date, dt.date],
) -> list[dict]:
    rows = await conn.fetch(
        "select a.id as alpha_id, a.name as alpha_name, a.settings->>'universe' as universe, "
        "rr.daily_returns, rr.sharpe, rr.returns, rr.turnover, rr.fitness, rr.margin "
        "from research.alpha a "
        "join research.alpha_state ast on ast.alpha_id = a.id "
        "join research.alpha_submission sub on sub.id = ast.last_submission_id "
        "join alpha_runs r on r.id = sub.is_run_id "
        "join research.run_result rr on rr.run_id = sub.is_run_id "
        "where sub.submitted_at is not null "
        "and rr.daily_returns is not null "
        "and a.user_id = $1 "
        "and a.id != $2",
        user_id, exclude_alpha_id,
    )
    start, end = window
    result: list[dict] = []
    for rec in rows:
        dates, values = _parse_daily_returns(rec["daily_returns"])
        pnl = (
            pl.DataFrame({"date": dates, "pnl": values})
            .filter((pl.col("date") >= start) & (pl.col("date") <= end))
            .unique(subset=["date"], keep="last")
            .sort("date")
        ) if dates else _EMPTY.clone()
        result.append({
            "alpha_id": rec["alpha_id"], "alpha_name": rec["alpha_name"],
            "universe": rec["universe"], "sharpe": float(rec["sharpe"]),
            "returns": float(rec["returns"]) if rec["returns"] is not None else None,
            "turnover": float(rec["turnover"]) if rec["turnover"] is not None else None,
            "fitness": float(rec["fitness"]) if rec["fitness"] is not None else None,
            "margin": float(rec["margin"]) if rec["margin"] is not None else None,
            "pnl": pnl,
        })
    return result


_EMPTY_RETURN_MATRIX = pl.DataFrame(
    schema={"date": pl.Date, "alpha_id": pl.Int64, "r": pl.Float64, "os_run_id": pl.Int64}
)
_EMPTY_TRIAL_RETURNS = pl.DataFrame(
    schema={"date": pl.Date, "run_id": pl.Int64, "pnl": pl.Float64}
)


async def alpha_daily_metrics(conn, alpha_id: int, upto: dt.date):
    from app.pool.drawdown import compute_drawdown
    from app.pool.ranking import AlphaMetric
    from app.pool.sharpe import trailing_sharpe
    from app.services.universe_registry import pool_spec

    rows = await conn.fetch(
        """
        SELECT trade_date, daily_pnl FROM pool.alpha_tracking
         WHERE alpha_id = $1 AND trade_date <= $2 AND daily_pnl IS NOT NULL
         ORDER BY trade_date ASC
        """,
        alpha_id,
        upto,
    )
    series = [float(r["daily_pnl"]) for r in rows]
    has_row = bool(rows) and rows[-1]["trade_date"] == upto
    if not has_row:
        return AlphaMetric(alpha_id, False, len(series), None, 0.0, 0.0, 0.0)

    spec = pool_spec()
    targets = await conn.fetch(
        """
        SELECT trade_date, holdings FROM pool.alpha_target
         WHERE alpha_id = $1 AND trade_date <= $2
         ORDER BY trade_date DESC LIMIT 2
        """,
        alpha_id,
        upto,
    )

    def _h(v) -> dict[str, float]:
        if v is None:
            return {}
        v = json.loads(v) if isinstance(v, str) else v
        return {str(k): float(x) for k, x in v.items() if x is not None}

    turnover = 0.0
    if targets and targets[0]["trade_date"] == upto:
        today = _h(targets[0]["holdings"])
        prev = _h(targets[1]["holdings"]) if len(targets) > 1 else {}
        traded = sum(abs(today.get(k, 0.0) - prev.get(k, 0.0)) for k in set(today) | set(prev))
        turnover = traded / spec.book_size
    return AlphaMetric(
        alpha_id=alpha_id,
        has_row=True,
        points=len(series),
        sharpe=trailing_sharpe(series, spec.lookback_m),
        cumulative_pnl=sum(series),
        drawdown=compute_drawdown(series),
        turnover=turnover,
    )


async def alpha_equity_map(
    conn,
    alpha_ids: list[int],
    *,
    default_equity: float,
) -> dict[int, float]:
    from app.services.universe_registry import EQUITY_DIVISOR

    ids = list(dict.fromkeys(int(a) for a in alpha_ids))
    out = {a: default_equity for a in ids}
    if not ids:
        return out
    rows = await conn.fetch(
        "SELECT id, settings->>'book_size' AS book_size FROM research.alpha WHERE id = ANY($1::bigint[])",
        ids,
    )
    for r in rows:
        if r["book_size"] is None:
            continue
        book = float(r["book_size"])
        if book > 0:
            out[int(r["id"])] = EQUITY_DIVISOR * book
    return out


async def load_return_matrix(
    conn,
    alpha_ids: list[int],
    start: dt.date,
    end: dt.date,
    *,
    equity: float,
    asof: dt.datetime | None = None,
    os_run_ids: dict[int, int] | None = None,
) -> pl.DataFrame:
    if equity <= 0:
        raise ValueError(f"equity must be positive, got {equity}")
    if not alpha_ids or start > end:
        return _EMPTY_RETURN_MATRIX.clone()

    alpha_ids = list(dict.fromkeys(alpha_ids))

    os_pnl_by_aid: dict[int, dict[dt.date, float]] = {}
    chosen_os_run_by_aid: dict[int, int] = {}

    pinned = {
        int(aid): int(rid)
        for aid, rid in (os_run_ids or {}).items()
        if rid is not None and aid in alpha_ids
    }
    pinned_none = {
        int(aid)
        for aid, rid in (os_run_ids or {}).items()
        if rid is None and aid in alpha_ids
    }
    unpinned = [aid for aid in alpha_ids if aid not in pinned and aid not in pinned_none]

    os_rows = []
    if pinned:
        pinned_run_ids = list(pinned.values())
        rows_p = await conn.fetch(
            """
            SELECT r.id AS run_id,
                   r.alpha_id,
                   r.anchor_date,
                   rr.daily_returns
              FROM alpha_runs r
              JOIN research.run_result rr ON rr.run_id = r.id
             WHERE r.id = ANY($1::bigint[])
               AND rr.daily_returns IS NOT NULL
            """,
            pinned_run_ids,
        )
        os_rows.extend(rows_p)

    if unpinned:
        if asof is not None:
            rows_u = await conn.fetch(
                """
                SELECT DISTINCT ON (r.alpha_id)
                       r.id AS run_id,
                       r.alpha_id,
                       r.anchor_date,
                       rr.daily_returns
                  FROM alpha_runs r
                  JOIN research.run_result rr ON rr.run_id = r.id
                 WHERE r.alpha_id = ANY($1::bigint[])
                   AND r.trigger_type = 'os_validation'
                   AND r.status = 'success'
                   AND r.created_at <= $2
                   AND rr.daily_returns IS NOT NULL
                 ORDER BY r.alpha_id, r.created_at DESC, r.id DESC
                """,
                unpinned,
                asof,
            )
        else:
            rows_u = await conn.fetch(
                """
                SELECT DISTINCT ON (r.alpha_id)
                       r.id AS run_id,
                       r.alpha_id,
                       r.anchor_date,
                       rr.daily_returns
                  FROM alpha_runs r
                  JOIN research.run_result rr ON rr.run_id = r.id
                 WHERE r.alpha_id = ANY($1::bigint[])
                   AND r.trigger_type = 'os_validation'
                   AND r.status = 'success'
                   AND rr.daily_returns IS NOT NULL
                 ORDER BY r.alpha_id, r.created_at DESC, r.id DESC
                """,
                unpinned,
            )
        os_rows.extend(rows_u)

    for rec in os_rows:
        aid = int(rec["alpha_id"])
        chosen_os_run_by_aid[aid] = int(rec["run_id"])
        anchor = rec["anchor_date"]
        if anchor:
            if isinstance(anchor, str):
                anchor = dt.date.fromisoformat(anchor)
            is_start, is_end = os_window_bounds(anchor)
        else:
            is_start, is_end = None, None
        dates, values = _parse_daily_returns(rec["daily_returns"])
        pnl_map: dict[dt.date, float] = {}
        for d, v in zip(dates, values):
            if is_start is not None and d < is_start:
                continue
            if is_end is not None and d > is_end:
                continue
            if d < start or d > end:
                continue
            pnl_map[d] = v
        os_pnl_by_aid[aid] = pnl_map

    live_rows = await conn.fetch(
        """
        SELECT t.alpha_id,
               t.trade_date AS date,
               t.daily_pnl
          FROM pool.alpha_tracking t
         WHERE t.alpha_id = ANY($1::bigint[])
           AND t.daily_pnl IS NOT NULL
           AND t.trade_date > (
               SELECT min(t2.trade_date)
                 FROM pool.alpha_tracking t2
                WHERE t2.alpha_id = t.alpha_id
                  AND t2.daily_pnl IS NOT NULL
           )
           AND t.trade_date >= $2
           AND t.trade_date <= $3
         ORDER BY t.alpha_id, t.trade_date ASC
        """,
        alpha_ids,
        start,
        end,
    )

    live_pnl_by_aid: dict[int, dict[dt.date, float]] = {}
    for rec in live_rows:
        aid = int(rec["alpha_id"])
        d = rec["date"]
        val = float(rec["daily_pnl"])
        if aid not in live_pnl_by_aid:
            live_pnl_by_aid[aid] = {}
        live_pnl_by_aid[aid][d] = val

    equity_by_aid = await alpha_equity_map(conn, alpha_ids, default_equity=equity)
    out_dates: list[dt.date] = []
    out_aids: list[int] = []
    out_r: list[float] = []
    out_os_runs: list[int | None] = []

    for aid in alpha_ids:
        merged_pnl: dict[dt.date, float] = {}
        if aid in os_pnl_by_aid:
            merged_pnl.update(os_pnl_by_aid[aid])
        if aid in live_pnl_by_aid:
            merged_pnl.update(live_pnl_by_aid[aid])

        chosen_run = chosen_os_run_by_aid.get(aid)
        for d in sorted(merged_pnl.keys()):
            out_dates.append(d)
            out_aids.append(aid)
            out_r.append(merged_pnl[d] / equity_by_aid[aid])
            out_os_runs.append(chosen_run)

    if not out_dates:
        return _EMPTY_RETURN_MATRIX.clone()

    return (
        pl.DataFrame(
            {
                "date": out_dates,
                "alpha_id": out_aids,
                "r": out_r,
                "os_run_id": out_os_runs,
            },
            schema={
                "date": pl.Date,
                "alpha_id": pl.Int64,
                "r": pl.Float64,
                "os_run_id": pl.Int64,
            },
        )
        .sort(["date", "alpha_id"])
    )


async def pending_trial_runs(
    conn,
    user_id: int,
    submitted_at: dt.datetime,
    anchor_year: int | None = None,
) -> list[int]:
    rows = await conn.fetch(
        """
        SELECT r.id
          FROM alpha_runs r
          JOIN research.alpha a ON a.id = r.alpha_id
         WHERE a.user_id = $1
           AND r.trigger_type = 'manual'
           AND r.created_at <= $2
           AND r.status NOT IN ('success', 'failed', 'cancelled')
         ORDER BY r.created_at, r.id
        """,
        user_id,
        submitted_at,
    )
    return [int(rec["id"]) for rec in rows]


async def load_trial_family(
    conn,
    user_id: int,
    submitted_at: dt.datetime,
    *,
    is_start_date: dt.date | None = None,
    is_end_date: dt.date | None = None,
    anchor_date: dt.date | None = None,
    own_is_run_id: int | None = None,
) -> list[tuple[int, float]]:
    if anchor_date is not None:
        target_year = anchor_date.year
    elif is_end_date is not None:
        target_year = is_end_date.year + 3
    elif is_start_date is not None:
        target_year = is_start_date.year + 7
    else:
        target_year = submitted_at.year

    rows = await conn.fetch(
        """
        SELECT r.id AS run_id, rr.sharpe
          FROM alpha_runs r
          JOIN research.alpha a ON a.id = r.alpha_id
          JOIN research.run_result rr ON rr.run_id = r.id
         WHERE (
               (a.user_id = $1
                AND r.trigger_type = 'manual'
                AND r.status = 'success'
                AND rr.sharpe IS NOT NULL
                AND r.created_at <= $2
                AND (r.anchor_date IS NOT NULL AND EXTRACT(YEAR FROM r.anchor_date)::int = $3)
                AND rr.daily_returns IS NOT NULL)
            OR ($4::bigint IS NOT NULL
                AND r.id = $4::bigint
                AND r.status = 'success'
                AND rr.sharpe IS NOT NULL
                AND rr.daily_returns IS NOT NULL)
         )
         ORDER BY r.created_at, r.id
        """,
        user_id,
        submitted_at,
        target_year,
        own_is_run_id,
    )
    return [(int(rec["run_id"]), float(rec["sharpe"])) for rec in rows]


async def load_trial_returns(
    conn,
    run_ids: list[int],
) -> pl.DataFrame:
    if not run_ids:
        return _EMPTY_TRIAL_RETURNS.clone()

    rows = await conn.fetch(
        """
        SELECT rr.run_id,
               r.anchor_date,
               rr.daily_returns
          FROM research.run_result rr
          JOIN alpha_runs r ON r.id = rr.run_id
         WHERE rr.run_id = ANY($1::bigint[])
           AND rr.daily_returns IS NOT NULL
         ORDER BY rr.run_id
        """,
        run_ids,
    )

    out_dates: list[dt.date] = []
    out_run_ids: list[int] = []
    out_pnls: list[float] = []

    for rec in rows:
        rid = int(rec["run_id"])
        anchor = rec["anchor_date"]
        if anchor:
            is_start, is_end = is_window_bounds(anchor)
        else:
            is_start, is_end = None, None
        dates, values = _parse_daily_returns(rec["daily_returns"])
        for d, v in zip(dates, values):
            if is_start is not None and d < is_start:
                continue
            if is_end is not None and d > is_end:
                continue
            out_dates.append(d)
            out_run_ids.append(rid)
            out_pnls.append(v)

    if not out_dates:
        return _EMPTY_TRIAL_RETURNS.clone()

    return (
        pl.DataFrame(
            {"date": out_dates, "run_id": out_run_ids, "pnl": out_pnls},
            schema={"date": pl.Date, "run_id": pl.Int64, "pnl": pl.Float64},
        )
        .unique(subset=["run_id", "date"], keep="last")
        .sort(["run_id", "date"])
    )

