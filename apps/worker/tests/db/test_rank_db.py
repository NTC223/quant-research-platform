import datetime as dt
import gc
import json
import numpy as np
import pytest
from _pytest.fixtures import FixtureDef

for _obj in gc.get_objects():
    if isinstance(_obj, FixtureDef) and getattr(_obj, "argname", None) == "conn" and getattr(_obj, "baseid", "") == "tests/db":
        _obj.node = None

from app.pool.mega import incremental_ir, p_minus_i
from app.pool.rank_cli import _run_rank_conn, run_rank
from app.pool.rank_db import read_weight_history, read_weights_asof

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


async def _create_user(conn, username: str = "u_rank") -> int:
    return await conn.fetchval(
        """
        INSERT INTO users (email, username)
        VALUES ($1, $2)
        RETURNING id
        """,
        f"{username}_{dt.datetime.now().timestamp()}@example.com",
        f"{username}_{dt.datetime.now().timestamp()}",
    )


async def _create_alpha(
    conn, user_id: int, name: str = "a_rank", admitted_on: dt.date | None = None
) -> int:
    aid = await conn.fetchval(
        """
        INSERT INTO research.alpha (user_id, name, expression, settings)
        VALUES ($1, $2, 'rank(close) + ' || $2, '{"universe": "STUB5"}')
        RETURNING id
        """,
        user_id,
        name,
    )
    adm = admitted_on if admitted_on is not None else RUN_DATE
    await conn.execute(
        """
        INSERT INTO pool.member (alpha_id, admitted_on)
        VALUES ($1, $2)
        ON CONFLICT (alpha_id) DO NOTHING
        """,
        aid,
        adm,
    )
    return aid


async def _create_version(conn, alpha_id: int, version: str = "v1") -> int:
    return alpha_id


async def _create_os_run_with_pnl(
    conn, alpha_id: int, dates: list[dt.date], pnls: list[float]
) -> int:
    await conn.execute(
        "UPDATE research.alpha SET settings = jsonb_build_object('universe', 'STUB5') WHERE id = $1",
        alpha_id,
    )
    run_id = await conn.fetchval(
        """
        INSERT INTO alpha_runs (
            alpha_id, trigger_type, status,
            anchor_date, created_at
        )
        VALUES ($1, 'os_validation', 'success', $2, NOW())
        RETURNING id
        """,
        alpha_id,
        dates[-1],
    )
    daily_returns_json = json.dumps({
        "dates": [d.isoformat() for d in dates],
        "values": pnls,
    })
    await conn.execute(
        """
        INSERT INTO research.run_result (
            run_id, sharpe, daily_returns
        )
        VALUES ($1, 1.5, $2::jsonb)
        """,
        run_id,
        daily_returns_json,
    )
    return run_id


async def _seed_tracking(
    conn, vid: int, run_date: dt.date, weight: float | None = 0.5, pnl: float | None = 1000.0
) -> None:
    await _ensure_night(conn, run_date, run_date)
    await conn.execute(
        """
        INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, weight, created_at)
        VALUES ($1, $2, '{}'::jsonb, $3, NOW())
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET weight = EXCLUDED.weight
        """,
        vid,
        run_date,
        weight,
    )
    if pnl is not None:
        await conn.execute(
            """
            INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl, created_at)
            VALUES ($1, $2, $3, NOW())
            ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
            """,
            vid,
            run_date,
            pnl,
        )


async def test_read_weights_asof(conn):
    user_id = await _create_user(conn)
    alpha_id = await _create_alpha(conn, user_id)
    vid = await _create_version(conn, alpha_id)

    await _seed_tracking(conn, vid, RUN_DATE, weight=0.25)
    weights = await read_weights_asof(conn, [vid], RUN_DATE)
    assert weights[vid] == pytest.approx(0.25)


async def test_rank_db_full_cycle(conn):
    user_id = await _create_user(conn)

    a1 = await _create_alpha(conn, user_id, "a1")
    v1 = await _create_version(conn, a1)
    a2 = await _create_alpha(conn, user_id, "a2")
    v2 = await _create_version(conn, a2)

    n_days = 250
    dates = [RUN_DATE - dt.timedelta(days=n_days - i) for i in range(n_days)]

    rng = np.random.default_rng(1)
    pnl1 = (0.02 + 0.01 * rng.standard_normal(n_days)) * 10_000_000.0
    await _create_os_run_with_pnl(conn, v1, dates, list(pnl1))

    pnl2 = (0.005 + 0.01 * rng.standard_normal(n_days)) * 10_000_000.0
    await _create_os_run_with_pnl(conn, v2, dates, list(pnl2))

    await _seed_tracking(conn, v1, RUN_DATE, weight=0.5, pnl=1000.0)
    await _seed_tracking(conn, v2, RUN_DATE, weight=0.5, pnl=500.0)

    status = await run_rank(RUN_DATE, conn=conn)
    assert status == 0

    rows = await conn.fetch(
        """
        SELECT alpha_id, rank_score, rank_status, backfilled_days
        FROM pool.alpha_ranking
        WHERE session_d = $1
        ORDER BY rank_score DESC NULLS LAST
        """,
        RUN_DATE,
    )
    ranked_vids = [r["alpha_id"] for r in rows if r["rank_status"] == "ranked"]
    assert v1 in ranked_vids
    assert v2 in ranked_vids

    row_v1 = next(r for r in rows if r["alpha_id"] == v1)
    row_v2 = next(r for r in rows if r["alpha_id"] == v2)

    assert row_v1["rank_score"] > row_v2["rank_score"]
    assert row_v1["rank_status"] == "ranked"
    assert row_v2["rank_status"] == "ranked"


async def test_rank_db_backfilled_days_recorded(conn):
    user_id = await _create_user(conn)
    a1 = await _create_alpha(conn, user_id, "a_bf")
    v1 = await _create_version(conn, a1)

    n_days = 250
    dates = [RUN_DATE - dt.timedelta(days=n_days - i) for i in range(n_days)]
    rng = np.random.default_rng(2)
    pnl = (0.01 + 0.01 * rng.standard_normal(n_days)) * 10_000_000.0
    await _create_os_run_with_pnl(conn, v1, dates, list(pnl))
    await _seed_tracking(conn, v1, RUN_DATE, weight=1.0)

    status = await run_rank(RUN_DATE, conn=conn)
    assert status == 0

    row = await conn.fetchrow(
        """
        SELECT backfilled_days
        FROM pool.alpha_ranking
        WHERE alpha_id = $1 AND session_d = $2
        """,
        v1,
        RUN_DATE,
    )
    assert row["backfilled_days"] >= 250


async def test_rank_db_undefined_on_constant(conn):
    user_id = await _create_user(conn)
    a1 = await _create_alpha(conn, user_id, "a_const")
    v1 = await _create_version(conn, a1)

    n_days = 250
    dates = [RUN_DATE - dt.timedelta(days=n_days - i) for i in range(n_days)]
    pnl = [1000.0] * n_days
    await _create_os_run_with_pnl(conn, v1, dates, pnl)
    await _seed_tracking(conn, v1, RUN_DATE, weight=1.0)

    status = await _run_rank_conn(conn, RUN_DATE, trading_days=dates)
    assert status == 0

    row = await conn.fetchrow(
        """
        SELECT rank_score, rank_status
        FROM pool.alpha_ranking
        WHERE alpha_id = $1 AND session_d = $2
        """,
        v1,
        RUN_DATE,
    )
    assert row["rank_status"] == "undefined"
    assert row["rank_score"] is None


async def test_read_weight_history_returns_each_day(conn):
    user_id = await _create_user(conn)
    alpha_id = await _create_alpha(conn, user_id)
    vid = await _create_version(conn, alpha_id)
    no_rows_alpha = await _create_alpha(conn, user_id, "a_no_rows")
    no_rows_vid = await _create_version(conn, no_rows_alpha)

    d1, d2 = RUN_DATE - dt.timedelta(days=2), RUN_DATE - dt.timedelta(days=1)
    await _seed_tracking(conn, vid, d1, weight=0.1)
    await _seed_tracking(conn, vid, d2, weight=None)
    await _seed_tracking(conn, vid, RUN_DATE, weight=0.4)
    await _seed_tracking(conn, vid, RUN_DATE + dt.timedelta(days=1), weight=0.9)

    history = await read_weight_history(conn, [vid, no_rows_vid], RUN_DATE)

    assert history == {vid: {d1: pytest.approx(0.1), RUN_DATE: pytest.approx(0.4)}, no_rows_vid: {}}


async def test_rank_score_uses_historical_weights_end_to_end(conn):
    user_id = await _create_user(conn)
    v1 = await _create_version(conn, await _create_alpha(conn, user_id, "a1"))
    v2 = await _create_version(conn, await _create_alpha(conn, user_id, "a2"))

    n_days = 250
    dates = [RUN_DATE - dt.timedelta(days=n_days - 1 - i) for i in range(n_days)]
    rng = np.random.default_rng(3)
    r1 = 0.001 + 0.01 * rng.standard_normal(n_days)
    r2 = 0.002 + 0.01 * rng.standard_normal(n_days)
    await _create_os_run_with_pnl(conn, v1, dates, list(r1 * 10_000_000.0))
    await _create_os_run_with_pnl(conn, v2, dates, list(r2 * 10_000_000.0))

    w1 = np.array([0.25] * 125 + [0.75] * 125)
    held = np.concatenate(([0.25], w1[:-1]))
    r_p = held * r1 + (1 - held) * r2
    await _seed_tracking(conn, v1, dates[0] - dt.timedelta(days=1), weight=0.25)
    await _seed_tracking(conn, v2, dates[0] - dt.timedelta(days=1), weight=0.75)
    for i, d in enumerate(dates):
        await _seed_tracking(conn, v1, d, weight=float(w1[i]), pnl=float(r1[i] * 10_000_000.0))
        await _seed_tracking(conn, v2, d, weight=float(1 - w1[i]), pnl=float(r2[i] * 10_000_000.0))
        await _ensure_night(conn, d, d)
        await conn.execute(
            """
            INSERT INTO pool.mega_alpha_tracking
                (trade_date, daily_pnl)
            VALUES ($1, $2)
            ON CONFLICT (trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
            """,
            d,
            float(r_p[i] * 10_000_000.0),
        )

    assert await _run_rank_conn(conn, RUN_DATE, trading_days=dates) == 0

    score = float(
        await conn.fetchval(
            "SELECT rank_score FROM pool.alpha_ranking WHERE alpha_id = $1 AND session_d = $2",
            v1,
            RUN_DATE,
        )
    )
    assert score == pytest.approx(incremental_ir(r1, r2), abs=1e-5)
    todays_weight_score = incremental_ir(r1, p_minus_i(r_p, r1, 0.75))
    assert abs(score - todays_weight_score) > 1e-3


async def test_metrics_match_old_columns(conn):
    from app.db.pnl import alpha_daily_metrics

    user_id = await _create_user(conn)
    alpha_id = await _create_alpha(conn, user_id, "a_metrics_match")
    vid = await _create_version(conn, alpha_id)

    start_d = dt.date(2026, 1, 1)
    dates = [start_d + dt.timedelta(days=i) for i in range(255)]
    pnls = [(i % 5 - 2) * 10_000.0 + 10_000.0 for i in range(255)]

    for d, pnl in zip(dates, pnls):
        await _seed_tracking(conn, vid, d, weight=1.0, pnl=pnl)

    upto = dates[-1]
    metrics = await alpha_daily_metrics(conn, vid, upto)

    assert metrics.alpha_id == vid
    assert metrics.has_row is True
    assert metrics.points == 255
    assert metrics.cumulative_pnl == pytest.approx(2_550_000.0)
    assert metrics.drawdown == pytest.approx(-0.001)
    assert metrics.sharpe == pytest.approx(11.157957, abs=1e-5)


async def test_rank_db_left_on_filter(conn):
    from app.pool.rank_db import read_pool_metrics

    user_id = await _create_user(conn)

    a_after = await _create_alpha(conn, user_id, "a_after")
    v_after = await _create_version(conn, a_after)
    await conn.execute(
        "UPDATE pool.member SET left_on = $1 WHERE alpha_id = $2",
        RUN_DATE + dt.timedelta(days=5),
        v_after,
    )

    a_on = await _create_alpha(conn, user_id, "a_on")
    v_on = await _create_version(conn, a_on)
    await conn.execute(
        "UPDATE pool.member SET left_on = $1 WHERE alpha_id = $2",
        RUN_DATE,
        v_on,
    )

    a_before = await _create_alpha(conn, user_id, "a_before")
    v_before = await _create_version(conn, a_before)
    await conn.execute(
        "UPDATE pool.member SET left_on = $1 WHERE alpha_id = $2",
        RUN_DATE - dt.timedelta(days=2),
        v_before,
    )

    a_live = await _create_alpha(conn, user_id, "a_live")
    v_live = await _create_version(conn, a_live)

    metrics, _, _ = await read_pool_metrics(conn, RUN_DATE)
    metric_aids = {m.alpha_id for m in metrics}
    assert v_after in metric_aids
    assert v_live in metric_aids
    assert v_on not in metric_aids
    assert v_before not in metric_aids

    n_days = 250
    dates = [RUN_DATE - dt.timedelta(days=n_days - 1 - i) for i in range(n_days)]
    rng = np.random.default_rng(42)

    for vid in (v_after, v_on, v_before, v_live):
        pnl = (0.01 + 0.01 * rng.standard_normal(n_days)) * 10_000_000.0
        await _create_os_run_with_pnl(conn, vid, dates, list(pnl))
        await _seed_tracking(conn, vid, RUN_DATE, weight=0.25, pnl=1000.0)

    status = await _run_rank_conn(conn, RUN_DATE, trading_days=dates)
    assert status == 0

    rows = await conn.fetch(
        "SELECT alpha_id, rank_score, rank_status FROM pool.alpha_ranking WHERE session_d = $1",
        RUN_DATE,
    )
    ranked_aids = {r["alpha_id"] for r in rows}
    assert v_after in ranked_aids
    assert v_live in ranked_aids
    assert v_on not in ranked_aids
    assert v_before not in ranked_aids


async def test_rank_db_admitted_on_filter(conn):
    from app.pool.rank_db import read_pool_metrics

    user_id = await _create_user(conn)

    a_future = await _create_alpha(
        conn, user_id, "a_future", admitted_on=RUN_DATE + dt.timedelta(days=2)
    )
    v_future = await _create_version(conn, a_future)

    a_today = await _create_alpha(
        conn, user_id, "a_today", admitted_on=RUN_DATE
    )
    v_today = await _create_version(conn, a_today)

    metrics, _, _ = await read_pool_metrics(conn, RUN_DATE)
    metric_aids = {m.alpha_id for m in metrics}
    assert v_future not in metric_aids
    assert v_today in metric_aids

    n_days = 250
    dates = [RUN_DATE - dt.timedelta(days=n_days - 1 - i) for i in range(n_days)]
    rng = np.random.default_rng(42)

    for vid in (v_future, v_today):
        pnl = (0.01 + 0.01 * rng.standard_normal(n_days)) * 10_000_000.0
        await _create_os_run_with_pnl(conn, vid, dates, list(pnl))
        await _seed_tracking(conn, vid, RUN_DATE, weight=0.5, pnl=1000.0)

    status = await _run_rank_conn(conn, RUN_DATE, trading_days=dates)
    assert status == 0

    rows = await conn.fetch(
        "SELECT alpha_id, rank_score, rank_status FROM pool.alpha_ranking WHERE session_d = $1",
        RUN_DATE,
    )
    ranked_aids = {r["alpha_id"] for r in rows}
    assert v_future not in ranked_aids
    assert v_today in ranked_aids
