import datetime as dt
from pathlib import Path

import pytest

import app
import app.db
import app.services

_worker_app = Path(__file__).resolve().parents[2] / "apps" / "worker" / "app"
if str(_worker_app) not in app.__path__:
    app.__path__.append(str(_worker_app))
for _pkg, _sub in ((app.db, "db"), (app.services, "services")):
    _p = str(_worker_app / _sub)
    if _p not in _pkg.__path__:
        _pkg.__path__.append(_p)

pytestmark = pytest.mark.asyncio

RUN_DATE = dt.date(2026, 3, 20)


async def _ensure_night(conn, session_d: dt.date, trade_date: dt.date | None = None) -> dt.date:
    if trade_date is None:
        trade_date = session_d
    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state)
        VALUES ($1, $2, 'closed')
        ON CONFLICT (session_d) DO NOTHING
        """,
        session_d,
        trade_date,
    )
    return trade_date


async def _seed(conn, vid: int, days: int, *, last_sharpe: float | None = None) -> None:
    start = RUN_DATE - dt.timedelta(days=days - 1)
    for i in range(days):
        d = start + dt.timedelta(days=i)
        await _ensure_night(conn, d - dt.timedelta(days=1), d)
        await conn.execute(
            "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at) VALUES ($1, $2, '{}'::jsonb, now()) ON CONFLICT DO NOTHING",
            vid, d,
        )
        await conn.execute(
            "INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl, created_at)"
            " VALUES ($1, $2, $3, now()) ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl",
            vid, d, 1.0,
        )


async def test_read_pool_metrics_counts_points_inclusive_of_run_date(conn, seeded_live_alpha):
    pytest.importorskip("numpy", reason="numpy chỉ có trong môi trường worker")
    from app.pool.rank_db import read_pool_metrics

    await _seed(conn, seeded_live_alpha, 65)
    metrics, windows, weights = await read_pool_metrics(conn, RUN_DATE)

    m = next(x for x in metrics if x.alpha_id == seeded_live_alpha)
    assert m.points == 65 and m.has_row is True
    assert m.sharpe is None
    assert windows[seeded_live_alpha] == 250


async def test_missing_row_for_run_date_is_reported_as_no_row(conn, seeded_live_alpha):
    pytest.importorskip("numpy", reason="numpy chỉ có trong môi trường worker")
    from app.pool.rank_db import read_pool_metrics

    await _seed(conn, seeded_live_alpha, 65)
    await conn.execute(
        "DELETE FROM pool.alpha_tracking WHERE alpha_id=$1 AND trade_date=$2",
        seeded_live_alpha, RUN_DATE,
    )
    metrics, _, _ = await read_pool_metrics(conn, RUN_DATE)
    m = next(x for x in metrics if x.alpha_id == seeded_live_alpha)
    assert m.has_row is False


async def test_retired_alpha_is_not_in_the_pool(conn, seeded_live_alpha):
    pytest.importorskip("numpy", reason="numpy chỉ có trong môi trường worker")
    from app.pool.rank_db import read_pool_metrics

    await _seed(conn, seeded_live_alpha, 65)
    await conn.execute(
        "UPDATE pool.member SET left_on = (now() AT TIME ZONE 'America/New_York')::date, left_reason = '{\"stage\":\"pool\",\"rule\":\"test\"}'::jsonb WHERE alpha_id = $1", seeded_live_alpha
    )
    metrics, _, _ = await read_pool_metrics(conn, RUN_DATE)
    assert all(m.alpha_id != seeded_live_alpha for m in metrics)


async def test_write_ranking_is_idempotent(conn, seeded_live_alpha):
    from app.pool.ranking import AlphaMetric, RankRow
    from app.pool.rank_db import write_ranking

    await _ensure_night(conn, RUN_DATE, RUN_DATE + dt.timedelta(days=1))
    m = AlphaMetric(
        alpha_id=seeded_live_alpha, has_row=True, points=65, sharpe=1.5,
        cumulative_pnl=64.0, drawdown=-0.05, turnover=0.1,
    )
    row = RankRow(seeded_live_alpha, "ranked", 1, 0.42, {"backfilled_days": 10})

    for _ in range(2):
        await write_ranking(conn, RUN_DATE, [row], [m], weight_asof={seeded_live_alpha: 0.05})

    rows = await conn.fetch(
        "SELECT rank_score, rank_status, backfilled_days"
        " FROM pool.alpha_ranking WHERE alpha_id=$1 AND session_d=$2",
        seeded_live_alpha, RUN_DATE,
    )
    assert len(rows) == 1
    assert float(rows[0]["rank_score"]) == pytest.approx(0.42)
    assert rows[0]["rank_status"] == "ranked"
    assert rows[0]["backfilled_days"] == 10


async def test_snapshot_carries_backfilled_days_and_weight_asof(conn, seeded_live_alpha):
    from app.pool.ranking import AlphaMetric, RankRow
    from app.pool.rank_db import write_ranking

    await _ensure_night(conn, RUN_DATE, RUN_DATE + dt.timedelta(days=1))
    m = AlphaMetric(
        alpha_id=seeded_live_alpha, has_row=True, points=65, sharpe=1.5,
        cumulative_pnl=64.0, drawdown=-0.05, turnover=0.1,
    )
    row = RankRow(seeded_live_alpha, "ranked", 1, 0.42, {"backfilled_days": 15})
    await write_ranking(conn, RUN_DATE, [row], [m], weight_asof={seeded_live_alpha: 0.05})

    row_db = await conn.fetchrow(
        "SELECT rank_score, rank_status, backfilled_days FROM pool.alpha_ranking"
        " WHERE alpha_id=$1 AND session_d=$2", seeded_live_alpha, RUN_DATE,
    )
    assert float(row_db["rank_score"]) == pytest.approx(0.42)
    assert row_db["backfilled_days"] == 15
