from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
import os
from unittest.mock import patch

import pytest
import pytest_asyncio

from app.db.pool import SEARCH_PATH, create_pool
from app.pool.finalize import ready_through
from app.pool.mega_cli import _run_phase, run_mega_pnl
from app.pool.mega_db import previous_trade_date, read_held_target, write_mega_day
from app.pool.session import missed_sessions

TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test")
DSN = f"postgresql://alpha:alpha_password@localhost:5432/{TEST_DB}"


@pytest_asyncio.fixture
async def conn():
    pool = await create_pool(DSN, SEARCH_PATH)
    async with pool.acquire() as c:
        tx = c.transaction()
        await tx.start()
        try:
            yield c
        finally:
            await tx.rollback()
    await pool.close()


@dataclass
class MockBuild:
    ready_through: dict[str, dt.date]


class MockCalendar:
    def __init__(self, sessions: list[dt.date]):
        self._sessions_list = sorted(sessions)

    def is_session(self, d: dt.date) -> bool:
        return d in self._sessions_list

    def next_business_day(self, cal_name: str, d: dt.date) -> dt.date:
        idx = self._sessions_list.index(d)
        return self._sessions_list[idx + 1]

    def prev_session(self, d: dt.date) -> dt.date:
        idx = self._sessions_list.index(d)
        return self._sessions_list[idx - 1]


@pytest.mark.asyncio
async def test_open_night_not_treated_as_empty_basket(conn):
    d1 = dt.date(2026, 11, 5)
    d2 = dt.date(2026, 11, 6)

    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $1, 'closed', false)",
        d1,
    )
    await write_mega_day(conn, d1, {"method": "kakushadze", "filled_zero_days": 0}, {"AAPL": 1000.0})

    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $1, 'open', false)",
        d2,
    )

    held_td, target = await read_held_target(conn, d2)
    assert held_td == d1
    assert target == {"AAPL": 1000.0}

    assert await previous_trade_date(conn, d2) == d1


@pytest.mark.asyncio
async def test_held_night_between_closed_nights(conn):
    d1 = dt.date(2026, 11, 4)
    d2 = dt.date(2026, 11, 5)
    d3 = dt.date(2026, 11, 6)

    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $1, 'closed', false)",
        d1,
    )
    await write_mega_day(conn, d1, {"method": "kakushadze", "filled_zero_days": 0}, {"AAPL": 1000.0})

    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $1, 'closed', true)",
        d2,
    )

    held_td, target = await read_held_target(conn, d2)
    assert held_td == d1
    assert target == {"AAPL": 1000.0}

    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $1, 'closed', false)",
        d3,
    )
    await write_mega_day(conn, d3, {"method": "kakushadze", "filled_zero_days": 0}, {"MSFT": 2000.0})

    held_td3, target3 = await read_held_target(conn, d3)
    assert held_td3 == d3
    assert target3 == {"AAPL": 0.0, "MSFT": 2000.0}


@pytest.mark.asyncio
async def test_mega_pnl_waits_for_price_and_vwap(conn):
    d = dt.date(2026, 11, 4)

    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $1, 'closed', false)",
        d,
    )
    await write_mega_day(conn, d, {"method": "kakushadze", "filled_zero_days": 0}, {"AAPL": 1000.0})

    build_missing_price = MockBuild(
        ready_through={
            "curated.curated_prices_daily": dt.date(2026, 11, 3),
            "curated.curated_vwap_daily": dt.date(2026, 11, 4),
        }
    )

    recorded = await run_mega_pnl(conn, d, build_missing_price)
    assert recorded is False

    row = await conn.fetchrow("SELECT daily_pnl FROM pool.mega_alpha_tracking WHERE trade_date = $1", d)
    assert row is None


@pytest.mark.asyncio
async def test_backfill_uses_night_build(conn):
    d_old = dt.date(2026, 11, 4)
    d_today = dt.date(2026, 11, 5)

    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $1, 'closed', false)",
        d_old,
    )
    await conn.execute(
        """
        INSERT INTO pool.night_run (session_d, run_no, kind, build_id, created_at)
        VALUES ($1, 1, 'finalize', 'build_old', now())
        """,
        d_old,
    )
    await write_mega_day(conn, d_old, {"method": "kakushadze", "filled_zero_days": 0}, {"AAPL": 1000.0})

    called_builds: list[str] = []

    def mock_read_returns(prev_d, log_d, build_id):
        called_builds.append(build_id)
        return {"AAPL": 0.01}, None

    await conn.execute(
        """
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES (99900, 'u_bf', 'u_bf@example.com', 'kc_bf')
        ON CONFLICT (id) DO NOTHING
        """
    )
    await conn.execute(
        """
        INSERT INTO research.alpha (id, user_id, name, expression, settings)
        VALUES (99901, 99900, 'a_bf', 'rank(close)', '{}')
        ON CONFLICT (id) DO NOTHING
        """
    )
    await conn.execute(
        """
        INSERT INTO pool.member (alpha_id, admitted_on)
        VALUES (99901, $1)
        ON CONFLICT (alpha_id) DO NOTHING
        """,
        d_old,
    )
    await conn.execute(
        """
        INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, weight)
        VALUES (99901, $1, '{}'::jsonb, 0.5)
        ON CONFLICT DO NOTHING
        """,
        d_old,
    )
    await conn.execute(
        """
        INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
        VALUES (99901, $1, 100.0)
        ON CONFLICT DO NOTHING
        """,
        d_old,
    )

    with patch("app.pool.mega_cli.read_iceberg_returns", side_effect=mock_read_returns):
        with patch("app.pool.mega_cli.get_conn") as mock_get_conn:
            from contextlib import asynccontextmanager

            @asynccontextmanager
            async def _fake_conn():
                yield conn

            mock_get_conn.side_effect = _fake_conn

            await _run_phase("pnl", d_today, "build_today")

    assert "build_old" in called_builds
    assert "build_today" not in called_builds


@pytest.mark.asyncio
async def test_missed_sessions_listed_in_order(conn):
    d_last = dt.date(2026, 11, 5)
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $1, 'closed', false)",
        d_last,
    )

    cal = MockCalendar(
        [
            dt.date(2026, 11, 4),
            dt.date(2026, 11, 5),
            dt.date(2026, 11, 6),
            dt.date(2026, 11, 9),
            dt.date(2026, 11, 10),
            dt.date(2026, 11, 11),
        ]
    )

    res = await missed_sessions(conn, dt.date(2026, 11, 10), cal)
    assert res == [dt.date(2026, 11, 6), dt.date(2026, 11, 9)]


@pytest.mark.asyncio
async def test_gather_finalize_processes_missed_sessions_and_records_tracking(conn):
    from common.publication_calendar import ET_ZONE
    from app.pool.night_cli import run_gather
    from app.pool.night_db import begin_finalize, start_run
    from app.pool.stops import StopParams
    from app.pool.mega_db import write_stop_params, write_mega_day
    from tests.db.test_finalize import DummyCatalog, _make_build
    import polars as pl

    d_prev = dt.date(2026, 11, 3)
    d0 = dt.date(2026, 11, 4)
    d1 = dt.date(2026, 11, 5)
    d2 = dt.date(2026, 11, 6)
    d3 = dt.date(2026, 11, 9)

    aid = 99950
    await conn.execute(
        "INSERT INTO users (id, username, email, keycloak_id) VALUES (99950, 'u_ms', 'ms@e.com', 'kc_ms') ON CONFLICT DO NOTHING"
    )
    from alpha_dsl import compile_alpha
    from app.pool.night_cache import NightCache
    import json
    artifact = compile_alpha("close", str(aid)).to_dict()
    await conn.execute(
        """
        INSERT INTO research.alpha (id, user_id, name, expression, compiled_artifact, settings)
        VALUES ($1, 99950, 'a_ms', 'close', $2::jsonb, '{"universe": "TOP500"}')
        ON CONFLICT (id) DO UPDATE SET compiled_artifact = EXCLUDED.compiled_artifact
        """,
        aid,
        json.dumps({"artifact": artifact}),
    )
    await conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on) VALUES ($1, $2) ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL",
        aid, d_prev,
    )
    p_safe = StopParams(mu=0.01, sigma=0.01, tuw_alpha=100.0, beta=0.0, mu0=0.01, sigma0=0.01, delta=0.5, h=10.0, use_residual=False)
    await write_stop_params(conn, aid, p_safe, d_prev)

    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $2, 'closed', false)",
        d_prev, d0,
    )
    await conn.execute(
        "INSERT INTO pool.night_alpha (session_d, alpha_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
        d_prev, aid,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, weight) VALUES ($1, $2, '{\"AAPL\": 1000.0}'::jsonb, 1.0) ON CONFLICT DO NOTHING",
        aid, d0,
    )
    await write_mega_day(conn, d0, {"method": "single", "filled_zero_days": 0}, {"AAPL": 1000.0})

    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state, held) VALUES ($1, $2, 'closed', false)",
        d0, d1,
    )
    await conn.execute(
        "INSERT INTO pool.night_alpha (session_d, alpha_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
        d0, aid,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, weight) VALUES ($1, $2, '{\"AAPL\": 1000.0}'::jsonb, 1.0) ON CONFLICT DO NOTHING",
        aid, d1,
    )
    await write_mega_day(conn, d1, {"method": "single", "filled_zero_days": 0}, {"AAPL": 1000.0})

    cal = MockCalendar([d_prev, d0, d1, d2, d3])

    await begin_finalize(conn, d2, target=d3, alpha_ids=[aid])
    build = _make_build(
        "b_ms_test",
        dt.datetime(2026, 11, 9, 9, 0, tzinfo=dt.timezone.utc),
        ready_through={
            "curated.curated_fields_price_daily": d3,
            "curated.curated_fields_vwap_daily": d3,
            "curated.curated_fields_group_daily": d3,
            "curated.curated_dim_date": d3,
        },
    )
    await start_run(conn, d2, kind="finalize", build_id=build.data_build_id)
    from app.pool.batch_plan import BatchPlan
    from app.pool.night_db import mark_batch, write_batch_plan
    batches = [BatchPlan(batch_no=1, alpha_ids=[aid], node_ids=["n1"], est_ram_gb=0.5)]
    await write_batch_plan(conn, d2, 1, batches, build_id=build.data_build_id)
    await mark_batch(conn, d2, 1, 1, "done", drafts_written=1)
    import pyarrow.fs as pafs
    cache = NightCache(fs=pafs.LocalFileSystem(), prefix="/tmp/test_pool_cache", night_d=d2)
    cache.put(f"draft/1/{aid}", pl.DataFrame({"security_id": ["AAPL"], "w": [1.0]}))

    def mock_loader(fields, start, end, **kwargs):
        dates = [d for d in [d0, d1, d2] if start <= d <= end]
        df = pl.DataFrame({
            "date": dates,
            "security_id": ["AAPL"] * len(dates),
            "returns": [0.02] * len(dates),
            "close": [100.0] * len(dates),
            "vwap": [100.0] * len(dates),
        }, schema_overrides={"date": pl.Date})
        return df, None

    res = await run_gather(
        conn,
        catalog=DummyCatalog([build]),
        mode="finalize",
        session_d=d2,
        run_no=1,
        now_et=dt.datetime(2026, 11, 9, 9, 10, tzinfo=ET_ZONE),
        loader=mock_loader,
        cal=cal,
        cache=cache,
    )

    night_d1 = await conn.fetchrow("SELECT state, held, held_reason FROM pool.night WHERE session_d = $1", d1)
    assert night_d1 is not None
    assert night_d1["state"] == "closed"
    assert night_d1["held"] is True
    assert night_d1["held_reason"] == "missed_session"

    trk_d1 = await conn.fetchval("SELECT daily_pnl FROM pool.alpha_tracking WHERE alpha_id = $1 AND trade_date = $2", aid, d1)
    assert trk_d1 is not None
    assert float(trk_d1) == pytest.approx(20.0)

    m_trk_d1 = await conn.fetchval("SELECT daily_pnl FROM pool.mega_alpha_tracking WHERE trade_date = $1", d1)
    assert m_trk_d1 is not None
    assert float(m_trk_d1) == pytest.approx(20.0)

    trk_d2 = await conn.fetchval("SELECT daily_pnl FROM pool.alpha_tracking WHERE alpha_id = $1 AND trade_date = $2", aid, d2)
    assert trk_d2 is not None
