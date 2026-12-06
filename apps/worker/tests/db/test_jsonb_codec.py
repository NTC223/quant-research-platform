from __future__ import annotations

import datetime as dt
import json
import os
import pytest

from app.db.pool import create_pool
from app.pool.daily import DailyPoint
from app.pool.mega_db import write_mega_day, write_stop
from app.pool.night_db import begin_finalize, close_night, open_night
from app.pool.persistence import write_pool_target, write_success
from app.services.resource_meter import Usage


TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test_n9")
DSN = f"postgresql://alpha:alpha_password@localhost:5432/{TEST_DB}"


async def _ensure_test_alpha(conn, alpha_id: int) -> int:
    await conn.execute(
        """
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES (99500, 'codec_test_user', 'codec@example.com', 'kc_codec')
        ON CONFLICT (id) DO NOTHING
        """
    )
    await conn.execute(
        """
        INSERT INTO research.alpha (id, user_id, name, expression, settings)
        VALUES ($1, 99500, $2, $3, '{}')
        ON CONFLICT (id) DO NOTHING
        """,
        alpha_id,
        f"codec_test_alpha_{alpha_id}",
        f"rank(close) + {alpha_id}",
    )
    await conn.execute(
        """
        INSERT INTO pool.member (alpha_id, admitted_on)
        VALUES ($1, CURRENT_DATE)
        ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL, left_reason = NULL
        """,
        alpha_id,
    )
    return alpha_id


@pytest.mark.asyncio
async def test_pool_alpha_target_holdings_typeof_object(conn):
    vid = await _ensure_test_alpha(conn, 99501)
    session_d = dt.date(2026, 10, 20)
    holdings = {"AAPL": 0.45, "MSFT": -0.55}

    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
        VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
        ON CONFLICT (session_d) DO NOTHING
        """,
        session_d,
    )

    await write_pool_target(conn, vid, session_d, holdings)
    typeof = await conn.fetchval(
        "SELECT jsonb_typeof(holdings) FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        vid,
        session_d,
    )
    assert typeof == "object"

    session_d2 = dt.date(2026, 10, 21)
    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
        VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
        ON CONFLICT (session_d) DO NOTHING
        """,
        session_d2,
    )
    await write_pool_target(conn, vid, session_d2, json.dumps(holdings))
    typeof2 = await conn.fetchval(
        "SELECT jsonb_typeof(holdings) FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        vid,
        session_d2,
    )
    assert typeof2 == "object"


@pytest.mark.asyncio
async def test_write_success_jsonb_typeof_object(conn):
    vid = await _ensure_test_alpha(conn, 99502)
    logical_d = dt.date(2026, 10, 20)
    target_d = dt.date(2026, 10, 21)

    for d in (logical_d, target_d):
        await conn.execute(
            """
            INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
            VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
            ON CONFLICT (session_d) DO NOTHING
            """,
            d,
        )

    point = DailyPoint(
        daily_pnl=500.0,
        turnover=0.1,
        holdings={"AAPL": 0.5, "GOOG": -0.5},
    )
    target_holdings = {"AAPL": 0.6, "GOOG": -0.4}
    fallback_holdings = {"AAPL": 0.55, "GOOG": -0.45}

    await write_success(
        conn,
        vid,
        logical_d,
        point,
        drawdown=-0.02,
        cumulative_pnl=1500.0,
        usage=Usage(3.5, 1.0, None),
        live_sharpe=1.8,
        target_holdings=target_holdings,
        target_date=target_d,
        data_build_id="build_ws_1",
        fallback_target_holdings=fallback_holdings,
    )

    typeof_target = await conn.fetchval(
        "SELECT jsonb_typeof(holdings) FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        vid,
        target_d,
    )
    assert typeof_target == "object"

    typeof_fallback = await conn.fetchval(
        "SELECT jsonb_typeof(holdings) FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        vid,
        logical_d,
    )
    assert typeof_fallback == "object"


@pytest.mark.asyncio
async def test_pool_night_jsonb_typeof_object(conn):
    vid = await _ensure_test_alpha(conn, 99503)
    session_d = dt.date(2026, 10, 20)
    target = dt.date(2026, 10, 21)

    await open_night(conn, session_d, target, alpha_ids=[vid])
    await begin_finalize(conn, session_d)

    await close_night(
        conn,
        session_d,
        held=False,
        data_build_id="build_night_1",
        filled_fields={"alpha_99503": ["close", "volume"]},
        timings={"phase_a_ms": 150, "phase_b_ms": 250},
        finalized_late=False,
    )

    row = await conn.fetchrow(
        """
        SELECT jsonb_typeof(filled_fields) AS ff,
               jsonb_typeof(timings) AS tm
          FROM pool.night
         WHERE session_d = $1
        """,
        session_d,
    )
    assert row["ff"] == "object"
    assert row["tm"] == "object"

    session_d2 = dt.date(2026, 10, 21)
    target2 = dt.date(2026, 10, 22)
    await open_night(conn, session_d2, target2, alpha_ids=[vid])
    await begin_finalize(conn, session_d2)

    await close_night(
        conn,
        session_d2,
        held=True,
        held_reason="test_legacy_str",
        data_build_id="build_night_2",
        filled_fields=json.dumps({"alpha_99503": ["vwap"]}),
        timings=json.dumps({"total_ms": 500}),
    )

    row2 = await conn.fetchrow(
        """
        SELECT jsonb_typeof(filled_fields) AS ff,
               jsonb_typeof(timings) AS tm
          FROM pool.night
         WHERE session_d = $1
        """,
        session_d2,
    )
    assert row2["ff"] == "object"
    assert row2["tm"] == "object"


@pytest.mark.asyncio
async def test_mega_alpha_run_and_stop_jsonb_typeof_object(conn):
    vid = await _ensure_test_alpha(conn, 99504)

    await write_stop(conn, vid, "cusum", {"s_stat": 8.5, "threshold": 5.0})
    typeof_retire = await conn.fetchval(
        "SELECT jsonb_typeof(left_reason) FROM pool.member WHERE alpha_id = $1",
        vid,
    )
    assert typeof_retire == "object"

    vid2 = await _ensure_test_alpha(conn, 99505)
    await write_stop(conn, vid2, "drawdown", {"drawdown": -0.15})
    typeof_retire2 = await conn.fetchval(
        "SELECT jsonb_typeof(left_reason) FROM pool.member WHERE alpha_id = $1",
        vid2,
    )
    assert typeof_retire2 == "object"
