from __future__ import annotations

import datetime as dt

import polars as pl
import pytest

from common.publication_calendar import ET_ZONE
from app.pool.finalize import finalize
from app.pool.mega_cli import run_mega_pnl
from app.pool.mega_db import write_mega_day
from app.pool.night_db import begin_finalize, open_night
from app.pool.persistence import write_pool_target
from app.pool.session import Night
from tests.db.test_finalize import UTC, DummyCatalog, _create_test_alpha, _make_build

D = [dt.date(2026, 10, 19), dt.date(2026, 10, 20), dt.date(2026, 10, 21), dt.date(2026, 10, 22), dt.date(2026, 10, 23)]
RET = {D[1]: 0.01, D[2]: 0.05, D[3]: 0.02}


def _loader(fields, start, end, **_kw):
    days = [d for d in RET if start <= d <= end]
    return pl.DataFrame({"date": days, "security_id": ["A"] * len(days), "returns": [RET[d] for d in days],
                         "close": [100.0] * len(days), "vwap": [100.0] * len(days)},
                        schema_overrides={"date": pl.Date}), None


def _build(bid: str, price_rt: dt.date, other_rt: dt.date):
    return _make_build(bid, dt.datetime(2026, 10, 25, 9, 0, tzinfo=UTC), ready_through={
        "curated.curated_fields_price_daily": price_rt, "curated.curated_fields_vwap_daily": other_rt,
        "curated.curated_fields_group_daily": other_rt, "curated.curated_dim_date": other_rt})


class _NoCache:
    def drop_night(self, *_a):
        return None


async def _night(conn, vid: int, session_d: dt.date, target: dt.date, build, held: bool) -> None:
    await open_night(conn, session_d, target, alpha_ids=[vid])
    await begin_finalize(conn, session_d)
    drafts = {} if held else {str(vid): pl.DataFrame({"date": [target], "security_id": ["A"], "w": [1000.0]})}
    alphas = {str(vid): {"id": vid, "artifact": {"dag": {"nodes": []}}, "settings": None, "u_spec": None}} if held else None
    res = await finalize(conn, catalog=DummyCatalog([build]), night=Night(session_d, target), build=build, drafts=drafts,
                         now_et=dt.datetime(2026, 10, 25, 9, 10, tzinfo=ET_ZONE), loader=_loader, alphas=alphas,
                         cache=_NoCache())
    assert res.held is held
    if not held:
        await write_mega_day(conn, target, {"method": "single", "filled_zero_days": 0}, {"A": 1000.0})
    await run_mega_pnl(conn, session_d, build.data_build_id,
                       returns_today={"A": RET.get(session_d, 0.0)}, exec_today={"A": 0.0})


@pytest.mark.asyncio
async def test_session_after_a_held_night_keeps_its_pnl(conn) -> None:
    vid = await _create_test_alpha(conn, 99801, user_id=99800)
    await conn.execute("INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $2, 'closed')", D[0], D[1])
    await write_pool_target(conn, vid, D[1], {"A": 1000.0})
    await write_mega_day(conn, D[1], {"method": "single", "filled_zero_days": 0}, {"A": 1000.0})
    await _night(conn, vid, D[1], D[2], _build("b_held", D[0], D[1]), held=True)
    await _night(conn, vid, D[2], D[3], _build("b_ok1", D[2], D[2]), held=False)
    await _night(conn, vid, D[3], D[4], _build("b_ok2", D[3], D[3]), held=False)

    tracking = {r["trade_date"]: float(r["daily_pnl"]) for r in await conn.fetch(
        "SELECT trade_date, daily_pnl FROM pool.alpha_tracking WHERE alpha_id = $1", vid)}
    mega = {r["trade_date"]: float(r["daily_pnl"]) for r in await conn.fetch(
        "SELECT trade_date, daily_pnl FROM pool.mega_alpha_tracking WHERE trade_date >= $1", D[0])}

    assert D[2] not in {r["trade_date"] for r in await conn.fetch(
        "SELECT trade_date FROM pool.alpha_target WHERE alpha_id = $1", vid)}
    assert tracking[D[2]] == pytest.approx(50.0)
    assert tracking[D[3]] == pytest.approx(20.0)
    for d in (D[2], D[3]):
        assert tracking[d] == pytest.approx(mega[d])
