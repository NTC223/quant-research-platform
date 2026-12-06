import ast
import datetime as dt
import pathlib

import pytest

import app
import app.db
import app.services

_worker_app = pathlib.Path(__file__).resolve().parents[2] / "apps" / "worker" / "app"
if str(_worker_app) not in app.__path__:
    app.__path__.append(str(_worker_app))
for _pkg, _sub in ((app.db, "db"), (app.services, "services")):
    _p = str(_worker_app / _sub)
    if _p not in _pkg.__path__:
        _pkg.__path__.append(_p)

from app.pool.sharpe import trailing_sharpe

pytestmark = pytest.mark.asyncio

_REAL_POINTS = ((2, 1.0), (3, -0.5), (4, 2.0))
_PHANTOM_DAY = dt.date(2026, 3, 5)


async def _seed_series_with_a_phantom(conn, vid: int) -> None:
    await conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on) VALUES ($1, '2026-03-01') ON CONFLICT DO NOTHING",
        vid,
    )
    for day, pnl in _REAL_POINTS:
        d = dt.date(2026, 3, day)
        await conn.execute(
            "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
            d,
        )
        await conn.execute(
            "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, weight) VALUES ($1, $2, '{}'::jsonb, 0.05)",
            vid, d,
        )
        await conn.execute(
            "INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)"
            " VALUES ($1, $2, $3)", vid, d, pnl,
        )
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        _PHANTOM_DAY,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, weight) VALUES ($1, $2, '{}'::jsonb, 0.07)",
        vid, _PHANTOM_DAY,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)"
        " VALUES ($1, $2, NULL)", vid, _PHANTOM_DAY,
    )


def _sql_constant(path: str, name: str) -> str:
    tree = ast.parse(pathlib.Path(path).read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return node.value.value
    raise AssertionError(f"{name} không còn trong {path} -- test này đã lạc chỗ")


async def test_prior_daily_pnl_query_skips_weight_only_rows(conn, seeded_alpha):
    sql = _sql_constant("apps/worker/app/pool/runner.py", "_SELECT_PRIOR_PNL")
    vid = seeded_alpha
    await _seed_series_with_a_phantom(conn, vid)
    rows = await conn.fetch(sql, vid, dt.date(2026, 3, 6))
    assert [float(r["daily_pnl"]) for r in rows] == [p for _, p in _REAL_POINTS]
