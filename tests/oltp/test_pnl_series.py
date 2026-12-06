import datetime as dt
import json
import polars as pl
import pytest
from pathlib import Path
import app.db

_worker_db = Path(__file__).resolve().parents[2] / "apps" / "worker" / "app" / "db"
if str(_worker_db) not in app.db.__path__:
    app.db.__path__.append(str(_worker_db))

from app.db.pnl import load_pnl_series

WINDOW = (dt.date(2020, 1, 1), dt.date(2030, 1, 1))


async def _seed(conn, *, trigger_type: str, dates: list[str], values: list[float]) -> tuple[int, int]:
    uid = await conn.fetchval(
        "insert into users (username, email, keycloak_id) "
        "values ('pnl_u', 'pnl@x.io', 'x') returning id")
    aid = await conn.fetchval(
        "insert into research.alpha (user_id, name, expression, settings) values ($1, 'pnl_a', 'rank(close)', '{}') returning id", uid)
    vid = aid
    rid = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) "
        "values ($1, $2, 'success') returning id",
        vid, trigger_type)
    await conn.execute(
        "insert into research.run_result (run_id, daily_returns) values ($1, $2::jsonb)",
        rid, json.dumps({"dates": dates, "values": values}))
    return vid, rid


@pytest.mark.asyncio
async def test_merges_is_and_os_runs_into_one_series(conn):
    vid, rid_manual = await _seed(conn, trigger_type="manual",
                                  dates=["2021-01-04", "2021-01-05"], values=[1.0, 2.0])
    rid_os = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) "
        "values ($1, 'os_validation', 'success') returning id", vid)
    await conn.execute(
        "insert into research.run_result (run_id, daily_returns) values ($1, $2::jsonb)",
        rid_os, json.dumps({"dates": ["2021-01-06"], "values": [3.0]}))

    s = await load_pnl_series(conn, vid, WINDOW, run_ids=[rid_manual, rid_os])
    assert s["date"].to_list() == [dt.date(2021, 1, 4), dt.date(2021, 1, 5), dt.date(2021, 1, 6)]
    assert s["pnl"].to_list() == [1.0, 2.0, 3.0]


@pytest.mark.asyncio
async def test_window_clips_the_series(conn):
    vid, rid = await _seed(conn, trigger_type="manual",
                           dates=["2021-01-04", "2025-01-06"], values=[1.0, 9.0])
    s = await load_pnl_series(conn, vid, (dt.date(2021, 1, 1), dt.date(2021, 12, 31)), run_ids=[rid])
    assert s["pnl"].to_list() == [1.0]


@pytest.mark.asyncio
async def test_returns_empty_frame_with_right_schema_when_no_runs(conn):
    s = await load_pnl_series(conn, 10**9, WINDOW, run_ids=[10**9])
    assert s.height == 0
    assert s.columns == ["date", "pnl"]


@pytest.mark.asyncio
async def test_filters_by_run_ids_when_provided(conn):
    vid, rid_old = await _seed(conn, trigger_type="manual",
                               dates=["2021-01-04"], values=[1.0])
    rid_new = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) "
        "values ($1, 'manual', 'success') returning id", vid)
    await conn.execute(
        "insert into research.run_result (run_id, daily_returns) values ($1, $2::jsonb)",
        rid_new, json.dumps({"dates": ["2021-01-05"], "values": [2.0]}))

    s_filtered = await load_pnl_series(conn, vid, WINDOW, run_ids=[rid_old])
    assert s_filtered["date"].to_list() == [dt.date(2021, 1, 4)]
    assert s_filtered["pnl"].to_list() == [1.0]

    s_both = await load_pnl_series(conn, vid, WINDOW, run_ids=[rid_old, rid_new])
    assert s_both["date"].to_list() == [dt.date(2021, 1, 4), dt.date(2021, 1, 5)]
    assert s_both["pnl"].to_list() == [1.0, 2.0]

