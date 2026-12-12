from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
import datetime as dt
import json
import os
from pathlib import Path
from typing import Any

import polars as pl
import pyarrow.fs as pafs
import pytest

from alpha_dsl import compile_alpha, load_catalog_dir
from alpha_engine.entity import ENTITY_KEY

from common.publication_calendar import ET_ZONE, SessionCalendar

from app.db.target import latest_holdings
from app.services.settings_validation import ResolvedSettings
from app.pool.batch_plan import BatchPlan
from app.pool.finalize import (
    FinalizeResult,
    finalize,
    record_return_ledger,
    write_tracking_ledger_only,
)
from app.pool.night_cache import NightCache
from app.pool.night_cli import run_gather, run_plan
from app.pool.night_db import (
    begin_finalize,
    close_night,
    get_night,
    mark_batch,
    open_night,
    record_skipped_alphas,
    write_batch_plan,
)
from app.pool.persistence import read_pool_target, write_pool_target
from app.pool.session import GIO_CHOT, Night, get_calendar
from pipelines.modeling.build_log import (
    BuildRow,
    latest_build_before,
    record_build,
)
from tests.pool.test_night_phases import reference_positions

UTC = dt.timezone.utc


def _make_build(
    build_id: str,
    fin_utc: dt.datetime,
    ready_through: dict[str, dt.date],
    snapshot_ids: dict[str, int] | None = None,
) -> BuildRow:
    snaps = snapshot_ids or {
        "curated.curated_fields_price_daily": 1,
        "curated.curated_fields_vwap_daily": 1,
        "curated.curated_fields_group_daily": 1,
        "curated.curated_universe_membership": 1,
        "curated.curated_dim_date": 1,
    }
    rt = dict(ready_through)
    if "curated.curated_universe_membership" not in rt and "curated.curated_fields_price_daily" in rt:
        rt["curated.curated_universe_membership"] = rt["curated.curated_fields_price_daily"]
    return BuildRow(
        data_build_id=build_id,
        finished_at=fin_utc,
        snapshot_ids=snaps,
        ready_through=rt,
        endpoint_watermark={},
    )


async def _create_test_alpha(
    conn,
    alpha_id: int,
    *,
    user_id: int = 99200,
    current_holdings: dict[str, float] | None = None,
    holdings_date: dt.date = dt.date(2020, 1, 1),
) -> int:
    await conn.execute(
        f"""
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES ($1, 'fin_user_{user_id}', 'fin_{user_id}@example.com', 'kc_fin_{user_id}')
        ON CONFLICT (id) DO NOTHING
        """,
        user_id,
    )
    full_settings = asdict(ResolvedSettings())
    await conn.execute(
        f"""
        INSERT INTO research.alpha (id, user_id, name, expression, settings)
        VALUES ($1, $2, 'fin_alpha_{alpha_id}', 'rank(close) + {alpha_id}', $3)
        ON CONFLICT (id) DO UPDATE SET settings = EXCLUDED.settings
        """,
        alpha_id,
        user_id,
        full_settings,
    )
    await conn.execute(
        """
        INSERT INTO pool.member (alpha_id, admitted_on)
        VALUES ($1, CURRENT_DATE)
        ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL, left_reason = NULL
        """,
        alpha_id,
    )
    if current_holdings:
        await conn.execute(
            "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
            holdings_date,
        )
        await conn.execute(
            """
            INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
            VALUES ($1, $2, $3::jsonb, now())
            ON CONFLICT (alpha_id, trade_date) DO UPDATE SET holdings = EXCLUDED.holdings
            """,
            alpha_id,
            holdings_date,
            json.dumps(current_holdings),
        )
    return alpha_id


class DummyCatalog:
    def __init__(self, builds: list[BuildRow] | None = None):
        self._builds = list(builds or [])

    def load_table(self, name: str):
        class _Table:
            def __init__(self, builds):
                self._builds = builds
            def current_snapshot(self):
                return True if self._builds else None
            def scan(self, *args, **kwargs):
                class _Scan:
                    def __init__(self, builds):
                        self._builds = builds
                    def to_arrow(self):
                        records = [
                            {
                                "data_build_id": b.data_build_id,
                                "finished_at": b.finished_at,
                                "snapshot_ids": b.snapshot_ids,
                                "ready_through": b.ready_through,
                                "endpoint_watermark": {},
                            }
                            for b in self._builds
                        ]
                        return pl.DataFrame(records).to_arrow() if records else pl.DataFrame().to_arrow()
                return _Scan(self._builds)
        return _Table(self._builds)


@pytest.mark.asyncio
async def test_held_when_price_missing(conn):
    vid = await _create_test_alpha(conn, 99201, current_holdings={"SEC_INIT": 1.0})
    session_d = dt.date(2026, 10, 20)
    target = dt.date(2026, 10, 21)
    night = Night(session_d=session_d, target=target)

    build = _make_build(
        "b_price_missing",
        dt.datetime(2026, 10, 21, 9, 0, tzinfo=UTC),
        ready_through={
            "curated.curated_fields_price_daily": dt.date(2026, 10, 19),
            "curated.curated_fields_vwap_daily": session_d,
            "curated.curated_fields_group_daily": session_d,
        },
    )

    await open_night(conn, session_d, target, alpha_ids=[vid])
    await begin_finalize(conn, session_d)

    now_et = dt.datetime(2026, 10, 21, 9, 10, tzinfo=ET_ZONE)
    res = await finalize(
        conn,
        catalog=DummyCatalog([build]),
        night=night,
        build=build,
        drafts={},
        now_et=now_et,
        loader=lambda fields, s, e, **kwargs: pl.DataFrame(),
        alphas={
            str(vid): {
                "id": vid,
                "artifact": {"dag": {"nodes": []}},
                "settings": None,
                "u_spec": None,
            }
        },
    )

    assert res.held is True
    assert res.late is False

    night_row = await get_night(conn, session_d)
    assert night_row.state == "closed"
    assert night_row.held is True
    assert "missing_critical" in night_row.held_reason
    assert "price" in night_row.held_reason

    cur_h = await latest_holdings(conn, vid)
    assert cur_h == {"SEC_INIT": 1.0}


@pytest.mark.asyncio
async def test_late_build_ignored(conn):
    today_et = dt.date(2026, 10, 21)
    cutoff_utc = dt.datetime.combine(today_et, GIO_CHOT, tzinfo=ET_ZONE).astimezone(UTC)

    b1_ontime = _make_build(
        "b_ontime",
        cutoff_utc - dt.timedelta(minutes=5),
        ready_through={"curated.curated_fields_price_daily": today_et},
    )
    b2_late = _make_build(
        "b_late",
        cutoff_utc + dt.timedelta(minutes=5),
        ready_through={"curated.curated_fields_price_daily": today_et},
    )

    cat = DummyCatalog([b1_ontime, b2_late])
    selected = latest_build_before(cat, cutoff_utc)
    assert selected is not None
    assert selected.data_build_id == "b_ontime"


@pytest.mark.asyncio
async def test_return_ledger_backfills_when_vwap_arrives(conn):
    vid = await _create_test_alpha(conn, 99203, current_holdings={"SYM_A": 0.5, "SYM_B": -0.5})
    d_prev = dt.date(2026, 10, 19)
    d_curr = dt.date(2026, 10, 20)
    target = dt.date(2026, 10, 21)
    night = Night(session_d=d_curr, target=target)

    target_d_prev = {"SYM_A": 0.5, "SYM_B": -0.5}
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        d_prev,
    )
    await write_pool_target(conn, vid, d_prev, target_d_prev)

    prior_tracking = await conn.fetchval(
        "SELECT 1 FROM pool.alpha_tracking WHERE alpha_id = $1 AND trade_date = $2",
        vid,
        d_prev,
    )
    assert prior_tracking is None

    build = _make_build(
        "b_with_vwap",
        dt.datetime(2026, 10, 21, 9, 0, tzinfo=UTC),
        ready_through={
            "curated.curated_fields_price_daily": d_curr,
            "curated.curated_fields_vwap_daily": d_curr,
            "curated.curated_fields_group_daily": d_curr,
            "curated.curated_dim_date": d_curr,
        },
    )

    def fake_loader(fields, start, end, **kwargs):
        return pl.DataFrame({
            "date": [d_prev, d_prev],
            "security_id": ["SYM_A", "SYM_B"],
            "returns": [0.04, -0.02],
            "close": [104.0, 98.0],
            "vwap": [100.0, 100.0],
        }), None

    await open_night(conn, d_curr, target, alpha_ids=[vid])
    await begin_finalize(conn, d_curr)

    drafts = {
        str(vid): pl.DataFrame({
            "date": [target, target],
            "security_id": ["SYM_A", "SYM_B"],
            "w": [0.6, -0.6],
        })
    }

    res = await finalize(
        conn,
        catalog=DummyCatalog([build]),
        night=night,
        build=build,
        drafts=drafts,
        now_et=dt.datetime(2026, 10, 21, 9, 10, tzinfo=ET_ZONE),
        loader=fake_loader,
    )

    assert res.held is False

    row = await conn.fetchrow(
        """
        SELECT trade_date AS d, daily_pnl
          FROM pool.alpha_tracking
         WHERE alpha_id = $1 AND trade_date = $2
        """,
        vid,
        d_prev,
    )
    assert row is not None
    assert row["d"] == d_prev
    assert row["daily_pnl"] is not None


@pytest.mark.asyncio
async def test_ledger_never_blocks_positions(conn):
    vid = await _create_test_alpha(conn, 99204, current_holdings={"OLD": 1.0})
    session_d = dt.date(2026, 10, 20)
    target = dt.date(2026, 10, 21)
    night = Night(session_d=session_d, target=target)

    build = _make_build(
        "b_good",
        dt.datetime(2026, 10, 21, 9, 0, tzinfo=UTC),
        ready_through={
            "curated.curated_fields_price_daily": session_d,
            "curated.curated_fields_vwap_daily": session_d,
            "curated.curated_fields_group_daily": session_d,
            "curated.curated_dim_date": session_d,
        },
    )

    d_prev_session = dt.date(2026, 10, 19)
    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $2, 'closed') ON CONFLICT DO NOTHING",
        d_prev_session, session_d,
    )
    await write_pool_target(conn, vid, session_d, {"OLD": 1.0})

    def faulty_loader(fields, start, end, **kwargs):
        raise RuntimeError("Lỗi mạng mô phỏng khi tải dữ liệu thị trường cho ledger")

    await open_night(conn, session_d, target, alpha_ids=[vid])
    await begin_finalize(conn, session_d)

    new_draft = pl.DataFrame({
        "date": [target],
        "security_id": ["NEW_SYM"],
        "w": [1.0],
    })

    res = await finalize(
        conn,
        catalog=DummyCatalog([build]),
        night=night,
        build=build,
        drafts={str(vid): new_draft},
        now_et=dt.datetime(2026, 10, 21, 9, 10, tzinfo=ET_ZONE),
        loader=faulty_loader,
    )

    assert res.held is False

    target_pos = await read_pool_target(conn, vid, target)
    assert target_pos == {"NEW_SYM": 1.0}

    cur_h = await latest_holdings(conn, vid)
    assert cur_h == {"NEW_SYM": 1.0}

    typeof_target = await conn.fetchval(
        "SELECT jsonb_typeof(holdings) FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        vid,
        target,
    )
    assert typeof_target == "object"


@pytest.mark.asyncio
async def test_late_flag_after_0930(conn):
    vid = await _create_test_alpha(conn, 99205)
    session_d = dt.date(2026, 10, 20)
    target = dt.date(2026, 10, 21)
    night = Night(session_d=session_d, target=target)

    build = _make_build(
        "b_late_flag",
        dt.datetime(2026, 10, 21, 9, 0, tzinfo=UTC),
        ready_through={
            "curated.curated_fields_price_daily": session_d,
            "curated.curated_fields_vwap_daily": session_d,
            "curated.curated_fields_group_daily": session_d,
            "curated.curated_dim_date": session_d,
        },
    )

    await open_night(conn, session_d, target, alpha_ids=[vid])
    await begin_finalize(conn, session_d)

    now_et_late = dt.datetime(2026, 10, 21, 9, 31, tzinfo=ET_ZONE)
    draft = pl.DataFrame({"date": [target], "security_id": ["S1"], "w": [1.0]})

    res = await finalize(
        conn,
        catalog=DummyCatalog([build]),
        night=night,
        build=build,
        drafts={str(vid): draft},
        now_et=now_et_late,
        loader=lambda *a, **k: (pl.DataFrame(), None),
    )

    assert res.late is True

    night_row = await get_night(conn, session_d)
    assert night_row.finalized_late is True


@pytest.mark.asyncio
async def test_gather_fails_if_batch_missing(conn):
    session_d = dt.date(2026, 10, 22)
    run_no = 1
    target = dt.date(2026, 10, 23)

    await _create_test_alpha(conn, 99206)
    await _create_test_alpha(conn, 99207)
    await open_night(conn, session_d, target, alpha_ids=[99206, 99207])
    from app.pool.night_db import start_run
    await start_run(conn, session_d, kind="finalize", build_id="b_test")
    batches = [
        BatchPlan(batch_no=1, alpha_ids=[99206], node_ids=["n1"], est_ram_gb=0.5),
        BatchPlan(batch_no=2, alpha_ids=[99207], node_ids=["n2"], est_ram_gb=0.5),
    ]
    await write_batch_plan(conn, session_d, run_no, batches, build_id="b_test")

    await mark_batch(conn, session_d, run_no, 1, "done", drafts_written=1)

    with pytest.raises(SystemExit) as exc:
        await run_gather(conn, catalog=DummyCatalog(), mode="finalize", session_d=session_d, run_no=run_no)
    assert exc.value.code == 1


@pytest.mark.asyncio
async def test_stale_partial_draft_never_read_by_finalize(conn, tmp_path):
    vid = await _create_test_alpha(conn, 99207)
    session_d = dt.date(2026, 10, 23)
    target = dt.date(2026, 10, 24)

    fs = pafs.LocalFileSystem()
    prefix = str(tmp_path / "lakehouse" / "pool-night-cache" / session_d.isoformat())
    cache = NightCache(fs=fs, prefix=prefix, night_d=session_d)

    stale_draft = pl.DataFrame({
        "date": [target],
        "security_id": ["STALE_SYM"],
        "w": [0.99],
    })
    cache.put(f"draft/1/{vid}", stale_draft)

    fresh_draft = pl.DataFrame({
        "date": [target],
        "security_id": ["FRESH_SYM"],
        "w": [0.55],
    })
    cache.put(f"draft/2/{vid}", fresh_draft)

    build = _make_build(
        "b_run2",
        dt.datetime(2026, 10, 24, 9, 0, tzinfo=UTC),
        ready_through={
            "curated.curated_fields_price_daily": session_d,
            "curated.curated_fields_vwap_daily": session_d,
            "curated.curated_fields_group_daily": session_d,
            "curated.curated_dim_date": session_d,
        },
    )

    await open_night(conn, session_d, target, alpha_ids=[vid])
    await begin_finalize(conn, session_d)
    from app.pool.night_db import start_run
    await start_run(conn, session_d, kind="partial", build_id="b_run1")
    await start_run(conn, session_d, kind="finalize", build_id="b_run2")

    batch2 = [BatchPlan(batch_no=1, alpha_ids=[vid], node_ids=["n1"], est_ram_gb=0.5)]
    await write_batch_plan(conn, session_d, 2, batch2, build_id="b_run2")
    await mark_batch(conn, session_d, 2, 1, "done", drafts_written=1)

    res = await run_gather(
        conn,
        catalog=DummyCatalog([build]),
        mode="finalize",
        session_d=session_d,
        run_no=2,
        loader=lambda *a, **k: (pl.DataFrame(), None),
        cache=cache,
    )

    assert res["held"] is False

    pos = await read_pool_target(conn, vid, target)
    assert pos == {"FRESH_SYM": 0.55}


@pytest.mark.asyncio
async def test_ledger_backfill_leaves_current_holdings(conn):
    vid = await _create_test_alpha(
        conn, 99208, current_holdings={"LOCKED_SYM": 0.88}, holdings_date=dt.date(2026, 10, 20)
    )
    d_past = dt.date(2026, 10, 15)

    await conn.execute(
        "INSERT INTO pool.night (session_d, trade_date, state) VALUES ($1, $1, 'closed') ON CONFLICT DO NOTHING",
        d_past,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings) VALUES ($1, $2, '{}'::jsonb) ON CONFLICT DO NOTHING",
        vid, d_past,
    )

    await write_tracking_ledger_only(
        conn,
        alpha_id=vid,
        trade_date=d_past,
        daily_pnl=123.45,
    )

    row = await conn.fetchrow(
        """
        SELECT trade_date AS d, daily_pnl
          FROM pool.alpha_tracking
         WHERE alpha_id = $1 AND trade_date = $2
        """,
        vid,
        d_past,
    )
    assert row is not None
    assert row["d"] == d_past
    assert float(row["daily_pnl"]) == pytest.approx(123.45)

    cur_h = await latest_holdings(conn, vid)
    assert cur_h == {"LOCKED_SYM": 0.88}


@pytest.mark.asyncio
async def test_finalize_without_build_before_cutoff_does_not_use_late_build(conn):
    vid = await _create_test_alpha(conn, 99209, current_holdings={"INIT_SYM": 1.0})
    today_et = dt.date(2026, 10, 21)
    cal = get_calendar()
    cutoff_utc = dt.datetime.combine(today_et, GIO_CHOT, tzinfo=ET_ZONE).astimezone(UTC)

    b_late = _make_build(
        "b_late_after_cutoff",
        cutoff_utc + dt.timedelta(minutes=10),
        ready_through={"curated.curated_fields_price_daily": today_et},
    )
    cat = DummyCatalog([b_late])

    now_et = dt.datetime(2026, 10, 21, 9, 15, tzinfo=ET_ZONE)
    res = await run_plan(conn, cat, cal, mode="finalize", today_et=today_et, now_et=now_et)

    assert res["skip"] is True
    assert res.get("held") is True
    assert res.get("build_id") is None

    session_d = cal.prev_session(today_et)
    night = await get_night(conn, session_d)
    assert night is not None
    assert night.state == "closed"
    assert night.held is True
    assert night.held_reason == "no_build_before_cutoff"
    assert night.data_build_id != "b_late_after_cutoff"

    runs = await conn.fetch(
        "SELECT * FROM pool.night_run WHERE session_d = $1 AND build_id = $2",
        session_d,
        "b_late_after_cutoff",
    )
    assert len(runs) == 0

    cur_h = await latest_holdings(conn, vid)
    assert cur_h == {"INIT_SYM": 1.0}


@pytest.mark.asyncio
async def test_finalize_replay_build_id_uses_named_build_even_after_cutoff(conn):
    today_et = dt.date(2026, 10, 21)
    cal = get_calendar()
    cutoff_utc = dt.datetime.combine(today_et, GIO_CHOT, tzinfo=ET_ZONE).astimezone(UTC)
    b_late = _make_build(
        "b_replay_late",
        cutoff_utc + dt.timedelta(days=25),
        ready_through={"curated.curated_fields_price_daily": today_et},
    )
    cat = DummyCatalog([b_late])

    res = await run_plan(
        conn, cat, cal, mode="finalize", today_et=today_et,
        loader=lambda *a, **k: (pl.DataFrame(), None),
        replay_build_id="b_replay_late",
    )

    assert res.get("held") is not True
    assert res["build_id"] == "b_replay_late"
    assert res["replay"] is True
    session_d = cal.prev_session(today_et)
    runs = await conn.fetch(
        "SELECT * FROM pool.night_run WHERE session_d = $1 AND kind = 'finalize' AND build_id = $2",
        session_d,
        "b_replay_late",
    )
    assert len(runs) == 1


@pytest.mark.asyncio
async def test_finalize_plan_on_closed_night_skips_and_changes_nothing(conn):
    today_et = dt.date(2026, 10, 22)
    cal = get_calendar()
    session_d = cal.prev_session(today_et)
    target = today_et

    await _create_test_alpha(conn, 101)
    await open_night(conn, session_d, target, alpha_ids=[101])
    await close_night(conn, session_d, data_build_id="b_initial_closed")

    night_before = await get_night(conn, session_d)
    assert night_before.state == "closed"
    assert night_before.data_build_id == "b_initial_closed"

    cutoff_utc = dt.datetime.combine(today_et, GIO_CHOT, tzinfo=ET_ZONE).astimezone(UTC)
    b_ontime = _make_build(
        "b_different_ontime",
        cutoff_utc - dt.timedelta(minutes=5),
        ready_through={"curated.curated_fields_price_daily": today_et},
    )
    cat = DummyCatalog([b_ontime])

    res = await run_plan(conn, cat, cal, mode="finalize", today_et=today_et)

    assert res["skip"] is True

    night_after = await get_night(conn, session_d)
    assert night_after.state == "closed"
    assert night_after.data_build_id == "b_initial_closed"

    batches = await conn.fetch("SELECT * FROM pool.night_batch WHERE session_d = $1", session_d)
    assert len(batches) == 0


@pytest.mark.asyncio
async def test_run_plan_all_branches_contain_all_five_required_keys(conn):
    cal = get_calendar()
    required_keys = {"skip", "session_d", "run_no", "batches", "build_id"}
    await _create_test_alpha(conn, 101)

    holiday_date = dt.date(2026, 10, 25)
    cat = DummyCatalog([])
    res_holiday = await run_plan(conn, cat, cal, mode="finalize", today_et=holiday_date)
    assert required_keys <= set(res_holiday.keys())
    assert res_holiday["skip"] is True
    assert res_holiday["batches"] == []

    session_d = dt.date(2026, 10, 21)
    target = dt.date(2026, 10, 22)
    await open_night(conn, session_d, target, alpha_ids=[101])
    await close_night(conn, session_d, data_build_id="b_closed_test")
    res_closed = await run_plan(conn, cat, cal, mode="finalize", today_et=target)
    assert required_keys <= set(res_closed.keys())
    assert res_closed["skip"] is True
    assert res_closed["batches"] == []

    sess_d2 = dt.date(2026, 10, 22)
    targ_d2 = dt.date(2026, 10, 23)
    await open_night(conn, sess_d2, targ_d2, alpha_ids=[101])
    res_held = await run_plan(conn, DummyCatalog([]), cal, mode="finalize", today_et=targ_d2)
    assert required_keys <= set(res_held.keys())
    assert res_held["skip"] is True
    assert res_held["batches"] == []
    assert res_held["held"] is True

    sess_d3 = dt.date(2026, 10, 23)
    targ_d3 = dt.date(2026, 10, 26)
    await open_night(conn, sess_d3, targ_d3, alpha_ids=[101])
    await close_night(conn, sess_d3, data_build_id="b_closed_p")
    now_et_p = dt.datetime(2026, 10, 23, 20, 0, tzinfo=ET_ZONE)
    res_partial_skip = await run_plan(conn, cat, cal, mode="partial", now_et=now_et_p)
    assert required_keys <= set(res_partial_skip.keys())
    assert res_partial_skip["skip"] is True
    assert res_partial_skip["batches"] == []


@pytest.mark.asyncio
async def test_finalize_missing_draft_regression_ts_mean_20_equals_reference(conn):
    root = Path(__file__).resolve().parents[4]
    catalog_dir = load_catalog_dir(root / "configs" / "fields")

    vid = await _create_test_alpha(conn, 99209)
    session_d = dt.date(2026, 10, 20)
    target = dt.date(2026, 10, 21)
    night = Night(session_d=session_d, target=target)

    artifact = compile_alpha("ts_mean(close, 20)", str(vid), field_catalog=catalog_dir).to_dict()
    settings = {"neutralization": "none", "decay": 1, "delay": 1, "pasteurize": "off", "universe": "TOP3000"}
    alphas = {
        str(vid): {
            "artifact": artifact,
            "settings": settings,
        }
    }
    await conn.execute(
        "UPDATE research.alpha SET compiled_artifact = $2::jsonb WHERE id = $1",
        vid,
        json.dumps({"artifact": artifact}),
    )

    cal = get_calendar()
    sessions = [d for d in cal._sessions_list if d <= session_d]
    days = sessions[-30:]
    symbols = ["AAPL", "MSFT", "GOOG"]

    rows = []
    for d_idx, d in enumerate(days):
        for s_idx, s in enumerate(symbols):
            rows.append({
                "date": d,
                ENTITY_KEY: s,
                "close": 100.0 + s_idx * 10.0 + d_idx * 1.5,
                "returns": 0.01,
                "basis_price": 1.0,
                "basis_split": 1.0,
                "in_top3000": True,
            })
    frame = pl.DataFrame(rows)

    build = _make_build(
        "b_regression_ts_mean",
        dt.datetime(2026, 10, 21, 9, 0, tzinfo=UTC),
        ready_through={
            "curated.curated_fields_price_daily": session_d,
            "curated.curated_universe_membership": session_d,
            "curated.curated_fields_group_daily": session_d,
            "curated.curated_fields_vwap_daily": session_d,
            "curated.curated_fields_fundamental_daily": session_d,
            "curated.curated_macro_daily": session_d,
            "curated.curated_dim_date": session_d,
        },
    )

    refs = reference_positions(night=night, build=build, alphas=alphas, loader=frame)
    ref_df = refs[str(vid)].sort(["date", ENTITY_KEY])
    assert ref_df.height == len(symbols)
    assert ref_df["w"].is_not_null().all()
    assert (ref_df["w"] != 0).any()

    await open_night(conn, session_d, target, alpha_ids=[vid])
    await begin_finalize(conn, session_d)

    drafts: dict[str, pl.DataFrame] = {}
    res = await finalize(
        conn,
        catalog=DummyCatalog([build]),
        night=night,
        build=build,
        drafts=drafts,
        now_et=dt.datetime(2026, 10, 21, 9, 10, tzinfo=ET_ZONE),
        loader=frame,
        alphas=alphas,
        cal=cal,
    )
    assert res.held is False

    assert str(vid) in drafts
    df_draft = drafts[str(vid)].sort(["date", ENTITY_KEY])
    assert df_draft.equals(ref_df, null_equal=True)

    target_row = await read_pool_target(conn, vid, target)
    assert target_row is not None
    assert not any(w is None for w in target_row.values())
    df_saved = pl.DataFrame(
        [{"date": target, ENTITY_KEY: s, "w": float(w)} for s, w in target_row.items()],
        schema=ref_df.schema,
    ).sort(["date", ENTITY_KEY])
    assert df_saved.equals(ref_df, null_equal=True)

    cur_h = await latest_holdings(conn, vid)
    assert cur_h == target_row


@pytest.mark.asyncio
async def test_finalize_drops_night_cache_on_success(conn, tmp_path):
    vid = await _create_test_alpha(conn, 99210)
    session_d = dt.date(2026, 10, 27)
    target = dt.date(2026, 10, 28)

    fs = pafs.LocalFileSystem()
    prefix = str(tmp_path / "lakehouse" / "pool-night-cache" / session_d.isoformat())
    cache = NightCache(fs=fs, prefix=prefix, night_d=session_d)

    test_node_data = pl.Series("node_val", [1.0, 2.0, 3.0])
    cache.put("test_node_key", test_node_data)
    draft_df = pl.DataFrame({"date": [target], ENTITY_KEY: ["AAPL"], "w": [1.0]})
    cache.put(f"draft/1/{vid}", draft_df)

    assert cache.exists("test_node_key") is True
    assert cache.exists(f"draft/1/{vid}") is True

    build = _make_build(
        "b_drop_test",
        dt.datetime(2026, 10, 28, 9, 0, tzinfo=UTC),
        ready_through={
            "curated.curated_fields_price_daily": session_d,
            "curated.curated_fields_vwap_daily": session_d,
            "curated.curated_fields_group_daily": session_d,
            "curated.curated_dim_date": session_d,
        },
    )

    night = Night(session_d=session_d, target=target)
    await open_night(conn, session_d, target, alpha_ids=[vid])
    await begin_finalize(conn, session_d)

    res = await finalize(
        conn,
        catalog=DummyCatalog([build]),
        night=night,
        build=build,
        drafts={str(vid): draft_df},
        now_et=dt.datetime(2026, 10, 28, 9, 10, tzinfo=ET_ZONE),
        loader=lambda *a, **k: (pl.DataFrame(), None),
        cache=cache,
    )

    assert res.held is False
    assert cache.exists("test_node_key") is False
    assert cache.exists(f"draft/1/{vid}") is False
    assert cache.get("test_node_key") is None


@pytest.mark.asyncio
async def test_finalize_drop_cache_error_does_not_fail_finalize(conn, tmp_path):
    from unittest.mock import MagicMock

    vid = await _create_test_alpha(conn, 99211)
    session_d = dt.date(2026, 10, 29)
    target = dt.date(2026, 10, 30)

    failing_cache = MagicMock()
    failing_cache.drop_night.side_effect = RuntimeError("MinIO connection timeout on drop")

    build = _make_build(
        "b_drop_err_test",
        dt.datetime(2026, 10, 30, 9, 0, tzinfo=UTC),
        ready_through={
            "curated.curated_fields_price_daily": session_d,
            "curated.curated_fields_vwap_daily": session_d,
            "curated.curated_fields_group_daily": session_d,
            "curated.curated_dim_date": session_d,
        },
    )

    night = Night(session_d=session_d, target=target)
    await open_night(conn, session_d, target, alpha_ids=[vid])
    await begin_finalize(conn, session_d)

    draft_df = pl.DataFrame({"date": [target], ENTITY_KEY: ["AAPL"], "w": [1.0]})

    res = await finalize(
        conn,
        catalog=DummyCatalog([build]),
        night=night,
        build=build,
        drafts={str(vid): draft_df},
        now_et=dt.datetime(2026, 10, 30, 9, 10, tzinfo=ET_ZONE),
        loader=lambda *a, **k: (pl.DataFrame(), None),
        cache=failing_cache,
    )

    assert res.held is False
    failing_cache.drop_night.assert_called_once()


@pytest.mark.asyncio
async def test_gather_finalize_empty_pool_succeeds(conn):
    session_d = dt.date(2026, 11, 2)
    target = dt.date(2026, 11, 3)
    run_no = 1

    build = _make_build(
        "b_empty_pool_finalize",
        dt.datetime(2026, 11, 3, 9, 0, tzinfo=UTC),
        ready_through={
            "curated.curated_fields_price_daily": session_d,
            "curated.curated_fields_vwap_daily": session_d,
            "curated.curated_fields_group_daily": session_d,
            "curated.curated_dim_date": session_d,
        },
    )

    await begin_finalize(conn, session_d, target=target, alpha_ids=[])
    from app.pool.night_db import start_run
    await start_run(conn, session_d, kind="finalize", build_id=build.data_build_id)

    res = await run_gather(
        conn,
        catalog=DummyCatalog([build]),
        mode="finalize",
        session_d=session_d,
        run_no=run_no,
        now_et=dt.datetime(2026, 11, 3, 9, 10, tzinfo=ET_ZONE),
        loader=lambda *a, **k: (pl.DataFrame(), None),
    )

    assert res["held"] is False
    assert res["late"] is False
    assert res["session_d"] == session_d.isoformat()
    assert res["build_id"] == build.data_build_id

    night_row = await get_night(conn, session_d)
    assert night_row is not None
    assert night_row.state == "closed"
    assert night_row.held is False


@pytest.mark.asyncio
async def test_gather_partial_empty_pool_succeeds(conn):
    session_d = dt.date(2026, 11, 4)
    target = dt.date(2026, 11, 5)
    run_no = 1

    build = _make_build(
        "b_empty_pool_partial",
        dt.datetime(2026, 11, 4, 21, 0, tzinfo=UTC),
        ready_through={
            "curated.curated_fields_price_daily": session_d,
            "curated.curated_fields_vwap_daily": session_d,
            "curated.curated_fields_group_daily": session_d,
            "curated.curated_dim_date": session_d,
        },
    )

    await open_night(conn, session_d, target=target, alpha_ids=[])
    from app.pool.night_db import start_run
    await start_run(conn, session_d, kind="partial", build_id=build.data_build_id)

    res = await run_gather(
        conn,
        catalog=DummyCatalog([build]),
        mode="partial",
        session_d=session_d,
        run_no=run_no,
    )

    assert res["status"] == "done"
    assert res["session_d"] == session_d.isoformat()
    assert res["run_no"] == 1

    night_row = await get_night(conn, session_d)
    assert night_row is not None
    assert night_row.state == "open"
    assert night_row.partial_runs == 1


@pytest.mark.asyncio
async def test_gather_fails_if_alphas_present_but_no_batches(conn):
    session_d = dt.date(2026, 11, 6)
    target = dt.date(2026, 11, 7)
    run_no = 1

    await _create_test_alpha(conn, 99299)
    await open_night(conn, session_d, target=target, alpha_ids=[99299])

    with pytest.raises(SystemExit) as exc:
        await run_gather(
            conn,
            catalog=DummyCatalog([]),
            mode="finalize",
            session_d=session_d,
            run_no=run_no,
        )
    assert exc.value.code == 1


@pytest.mark.asyncio
async def test_finalize_keeps_holdings_of_skipped_alpha(conn):
    vid_a = await _create_test_alpha(conn, 99290, current_holdings={"X": 0.5})
    vid_b = await _create_test_alpha(conn, 99291, current_holdings={"OLD_B": 0.2})
    session_d = dt.date(2026, 11, 8)
    target = dt.date(2026, 11, 9)
    night = Night(session_d=session_d, target=target)

    build = _make_build(
        "b_skipped_test",
        dt.datetime(2026, 11, 9, 9, 0, tzinfo=UTC),
        ready_through={
            "curated.curated_fields_price_daily": session_d,
            "curated.curated_fields_vwap_daily": session_d,
            "curated.curated_fields_group_daily": session_d,
            "curated.curated_dim_date": session_d,
        },
    )

    await open_night(conn, session_d, target, alpha_ids=[vid_a, vid_b])
    await begin_finalize(conn, session_d)
    await record_skipped_alphas(conn, session_d, {vid_a: 5.5})

    drafts = {
        str(vid_b): pl.DataFrame({
            "date": [target],
            "security_id": ["NEW_B"],
            "w": [0.75],
        })
    }

    res = await finalize(
        conn,
        catalog=DummyCatalog([build]),
        night=night,
        build=build,
        drafts=drafts,
        now_et=dt.datetime(2026, 11, 9, 9, 10, tzinfo=ET_ZONE),
        loader=lambda *a, **k: (pl.DataFrame(), None),
    )

    assert res.held is False

    cur_a = await latest_holdings(conn, vid_a)
    assert cur_a == {"X": 0.5}

    target_a = await read_pool_target(conn, vid_a, target)
    assert target_a is None

    cur_b = await latest_holdings(conn, vid_b)
    assert cur_b == {"NEW_B": 0.75}

    target_b = await read_pool_target(conn, vid_b, target)
    assert target_b == {"NEW_B": 0.75}


async def _finalize_happy_path(conn, tmp_path, alpha_no: int, session_d: dt.date, target: dt.date) -> dict:
    vid = await _create_test_alpha(conn, alpha_no)
    prefix = str(tmp_path / "lakehouse" / "pool-night-cache" / session_d.isoformat())
    cache = NightCache(fs=pafs.LocalFileSystem(), prefix=prefix, night_d=session_d)
    cache.put(f"draft/2/{vid}", pl.DataFrame({"date": [target], "security_id": ["SYM"], "w": [0.5]}))
    build = _make_build(
        "b_purge",
        dt.datetime(2026, 10, 24, 9, 0, tzinfo=UTC),
        ready_through={
            "curated.curated_fields_price_daily": session_d,
            "curated.curated_fields_vwap_daily": session_d,
            "curated.curated_fields_group_daily": session_d,
            "curated.curated_dim_date": session_d,
        },
    )
    await open_night(conn, session_d, target, alpha_ids=[vid])
    await begin_finalize(conn, session_d)
    from app.pool.night_db import start_run
    await start_run(conn, session_d, kind="partial", build_id="b_run1")
    await start_run(conn, session_d, kind="finalize", build_id="b_purge")
    await write_batch_plan(conn, session_d, 2, [BatchPlan(batch_no=1, alpha_ids=[vid], node_ids=["n1"], est_ram_gb=0.5)], build_id="b_purge")
    await mark_batch(conn, session_d, 2, 1, "done", drafts_written=1)
    return await run_gather(
        conn, catalog=DummyCatalog([build]), mode="finalize", session_d=session_d, run_no=2,
        loader=lambda *a, **k: (pl.DataFrame(), None), cache=cache,
    )


@pytest.mark.asyncio
async def test_finalize_purges_node_states(conn, tmp_path, monkeypatch):
    import app.pool.finalize as finalize_mod

    calls = []

    async def purge(c, keep_nights=30):
        calls.append(keep_nights)
        return 0

    monkeypatch.setattr(finalize_mod, "purge_node_states", purge)

    res = await _finalize_happy_path(conn, tmp_path, 99230, dt.date(2026, 10, 23), dt.date(2026, 10, 24))

    assert res["held"] is False
    assert calls == [30]


@pytest.mark.asyncio
async def test_finalize_survives_purge_failure(conn, tmp_path, monkeypatch):
    import app.pool.finalize as finalize_mod

    async def purge(c, keep_nights=30):
        raise RuntimeError("không xoá được")

    monkeypatch.setattr(finalize_mod, "purge_node_states", purge)

    res = await _finalize_happy_path(conn, tmp_path, 99231, dt.date(2026, 10, 23), dt.date(2026, 10, 24))

    assert res["held"] is False

