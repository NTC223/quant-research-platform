from __future__ import annotations

import datetime as dt
import json
import os
import uuid
import numpy as np
import polars as pl
import pytest
import pytest_asyncio

from app.db.pool import SEARCH_PATH, create_pool
from app.services.backtest import OSComputed
from app.services.os_window import OSWindow
from app.services.pipeline_recheck import (
    Candidate,
    RecheckResult,
    replay,
    run_recheck,
    main,
    print_recheck_results,
    NS,
)
from app.services.portfolio import PORTFOLIO_RULE_VERSION
from app.services.universe_registry import UniverseSpec, get_universe
from app.services.validation_checks import check

TEST_DB = os.environ.get("OLTP_TEST_DB", "truncate_parity_t2")
DSN = f"postgresql://alpha:alpha_password@localhost:5432/{TEST_DB}"


@pytest_asyncio.fixture
async def conn():
    pool = await create_pool(DSN, SEARCH_PATH)
    async with pool.acquire() as c:
        tx = c.transaction()
        await tx.start()
        try:
            await c.execute("UPDATE pool.member SET left_on = CURRENT_DATE WHERE left_on IS NULL")
            yield c
        finally:
            await tx.rollback()
    await pool.close()


def _make_dates(start: dt.date, count: int) -> list[dt.date]:
    dates = []
    curr = start
    while len(dates) < count:
        if curr.weekday() < 5:
            dates.append(curr)
        curr += dt.timedelta(days=1)
    return dates


def _make_pnl_df(dates: list[dt.date], values: list[float]) -> pl.DataFrame:
    return pl.DataFrame(
        {"date": dates, "pnl": [float(v) for v in values]},
        schema={"date": pl.Date, "pnl": pl.Float64},
    )


def _default_universe() -> UniverseSpec:
    return UniverseSpec(
        name="TOP3000",
        size=3000,
        mask_column="in_top3000",
        sub_universe="TOP500",
        min_instruments=100,
        min_days_ratio=0.8,
        sharpe_cutoff=1.25,
        fitness_cutoff=1.0,
        turnover_min=0.01,
        turnover_max=0.70,
        max_weight_cutoff=0.10,
        corr_threshold=0.70,
        corr_window_years=2,
        corr_sharpe_margin=1.10,
    )


def _passing_is_checks() -> list[dict]:
    return [
        {"name": "Sharpe", "status": "PASS", "value": 1.5, "cutoff": 1.25},
        {"name": "Fitness", "status": "PASS", "value": 1.2, "cutoff": 1.0},
        {"name": "Turnover (lower bound)", "status": "PASS", "value": 0.2, "cutoff": 0.01},
        {"name": "Turnover (upper bound)", "status": "PASS", "value": 0.2, "cutoff": 0.70},
        {"name": "Max weight", "status": "PASS", "value": 0.05, "cutoff": 0.10},
        {"name": "Sub-universe Sharpe", "status": "PASS", "value": 1.3, "cutoff": 0.8},
        {"name": "Self-correlation", "status": "PASS", "value": 0.1, "cutoff": 0.7},
    ]


def _passing_stage2_checks() -> list[dict]:
    return [
        check(2, "DSR", "pass", value=0.98, threshold=0.95),
        check(2, "OS_SHARPE_POSITIVE", "pass", value=0.85, threshold=0.50),
    ]


def test_replay_uses_input_order():
    dates = _make_dates(dt.date(2023, 1, 1), 100)
    universe = _default_universe()

    pnl1 = _make_pnl_df(dates, [float(i) for i in range(100)])
    pnl2 = _make_pnl_df(dates, [float(i) for i in range(100)])

    c1 = Candidate(
        alpha_id=1,
        submitted_at=dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
        is_checks=_passing_is_checks(),
        is_pnl=pnl1,
        is_sharpe=1.5,
        os_pnl=pnl1,
        os_sharpe=1.5,
        stage2_checks=_passing_stage2_checks(),
    )
    c2 = Candidate(
        alpha_id=2,
        submitted_at=dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
        is_checks=_passing_is_checks(),
        is_pnl=pnl2,
        is_sharpe=1.2,
        os_pnl=pnl2,
        os_sharpe=1.2,
        stage2_checks=_passing_stage2_checks(),
    )

    res_order1 = replay([c1, c2], universe, weights={}, min_n=5, significance=0.05)
    assert res_order1[0].passed is True
    assert res_order1[1].passed is False

    res_order2 = replay([c2, c1], universe, weights={}, min_n=5, significance=0.05)
    r2_c2 = next(r for r in res_order2 if r.alpha_id == 2)
    r2_c1 = next(r for r in res_order2 if r.alpha_id == 1)
    assert r2_c1.passed is True
    assert r2_c2.passed is False
    assert r2_c2.replaced_by == 1


def test_failed_is_stops_before_stage1():
    dates = _make_dates(dt.date(2023, 1, 1), 100)
    universe = _default_universe()
    pnl = _make_pnl_df(dates, [1.0] * 100)

    failing_is = [
        {"name": "Sharpe", "status": "PASS", "value": 1.5, "cutoff": 1.25},
        {"name": "Turnover", "status": "FAIL", "value": 0.005, "cutoff": 0.01},
    ]

    c = Candidate(
        alpha_id=10,
        submitted_at=dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
        is_checks=failing_is,
        is_pnl=pnl,
        is_sharpe=1.5,
        os_pnl=pnl,
        os_sharpe=1.5,
        stage2_checks=_passing_stage2_checks(),
    )

    res = replay([c], universe, weights={}, min_n=5, significance=0.05)
    assert len(res) == 1
    assert res[0].passed is False
    assert res[0].failed_stage == "is"
    assert not any(chk.get("name") == "POOL_CORRELATION_IS" for chk in res[0].checks)


def test_stage1_escape_replaces_nobody():
    dates = _make_dates(dt.date(2023, 1, 1), 100)
    universe = _default_universe()

    is_pnl1 = _make_pnl_df(dates, [float(i) for i in range(100)])
    is_pnl2 = _make_pnl_df(dates, [float(i) for i in range(100)])

    v1 = [1.0 if i % 2 == 0 else -1.0 for i in range(100)]
    v2 = [1.0 if i % 4 < 2 else -1.0 for i in range(100)]
    os_pnl1 = _make_pnl_df(dates, v1)
    os_pnl2 = _make_pnl_df(dates, v2)

    c1 = Candidate(
        alpha_id=21,
        submitted_at=dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
        is_checks=_passing_is_checks(),
        is_pnl=is_pnl1,
        is_sharpe=1.0,
        os_pnl=os_pnl1,
        os_sharpe=1.5,
        stage2_checks=_passing_stage2_checks(),
    )
    c2 = Candidate(
        alpha_id=22,
        submitted_at=dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
        is_checks=_passing_is_checks(),
        is_pnl=is_pnl2,
        is_sharpe=2.0,
        os_pnl=os_pnl2,
        os_sharpe=1.8,
        stage2_checks=_passing_stage2_checks(),
    )

    res = replay([c1, c2], universe, weights={}, min_n=5, significance=0.05)
    r1 = next(r for r in res if r.alpha_id == 21)
    r2 = next(r for r in res if r.alpha_id == 22)

    assert r1.passed is True
    assert r1.replaced_by is None
    assert r2.passed is True
    assert r2.replaced_by is None


def test_stage3_escape_replaces_loser():
    dates = _make_dates(dt.date(2023, 1, 1), 100)
    universe = _default_universe()

    v1 = [1.0 if i % 2 == 0 else -1.0 for i in range(100)]
    v2 = [1.0 if i % 4 < 2 else -1.0 for i in range(100)]
    is_pnl1 = _make_pnl_df(dates, v1)
    is_pnl2 = _make_pnl_df(dates, v2)

    os_pnl1 = _make_pnl_df(dates, [float(i) for i in range(100)])
    os_pnl2 = _make_pnl_df(dates, [float(i) for i in range(100)])

    c1 = Candidate(
        alpha_id=31,
        submitted_at=dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
        is_checks=_passing_is_checks(),
        is_pnl=is_pnl1,
        is_sharpe=1.5,
        os_pnl=os_pnl1,
        os_sharpe=1.0,
        stage2_checks=_passing_stage2_checks(),
    )
    c2 = Candidate(
        alpha_id=32,
        submitted_at=dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
        is_checks=_passing_is_checks(),
        is_pnl=is_pnl2,
        is_sharpe=1.5,
        os_pnl=os_pnl2,
        os_sharpe=2.0,
        stage2_checks=_passing_stage2_checks(),
    )

    res = replay([c1, c2], universe, weights={}, min_n=5, significance=0.05)
    r1 = next(r for r in res if r.alpha_id == 31)
    r2 = next(r for r in res if r.alpha_id == 32)

    assert r2.passed is True
    assert r1.passed is False
    assert r1.replaced_by == 32
    assert "rho" in r1.detail
    assert r1.detail["rho"] == pytest.approx(1.0, abs=1e-2)
    assert r1.detail["sharpe_loser"] == pytest.approx(1.0)
    assert r1.detail["sharpe_winner"] == pytest.approx(2.0)


def test_marginal_skipped_below_min_n():
    dates = _make_dates(dt.date(2023, 1, 1), 100)
    universe = _default_universe()

    v1 = [1.0 if i % 2 == 0 else -1.0 for i in range(100)]
    v2 = [1.0 if i % 4 < 2 else -1.0 for i in range(100)]
    pnl1 = _make_pnl_df(dates, v1)
    pnl2 = _make_pnl_df(dates, v2)

    c1 = Candidate(
        alpha_id=41,
        submitted_at=dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
        is_checks=_passing_is_checks(),
        is_pnl=pnl1,
        is_sharpe=1.5,
        os_pnl=pnl1,
        os_sharpe=1.5,
        stage2_checks=_passing_stage2_checks(),
    )
    c2 = Candidate(
        alpha_id=42,
        submitted_at=dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
        is_checks=_passing_is_checks(),
        is_pnl=pnl2,
        is_sharpe=1.5,
        os_pnl=pnl2,
        os_sharpe=1.5,
        stage2_checks=_passing_stage2_checks(),
    )

    res = replay([c1, c2], universe, weights={41: 1.0}, min_n=5, significance=0.05)
    r2 = next(r for r in res if r.alpha_id == 42)
    assert r2.passed is True
    assert not any(chk.get("name") == "MARGINAL_CONTRIBUTION" for chk in r2.checks)


def test_survivors_compare_only_with_survivors():
    dates = _make_dates(dt.date(2023, 1, 1), 100)
    universe = _default_universe()

    v1 = [1.0 if i % 2 == 0 else -1.0 for i in range(100)]
    v2 = [float(i) for i in range(100)]
    v3 = [float(i) for i in range(100)]

    pnl1 = _make_pnl_df(dates, v1)
    pnl2 = _make_pnl_df(dates, v2)
    pnl3 = _make_pnl_df(dates, v3)

    c1 = Candidate(
        alpha_id=51,
        submitted_at=dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
        is_checks=_passing_is_checks(),
        is_pnl=pnl1,
        is_sharpe=1.5,
        os_pnl=pnl1,
        os_sharpe=1.5,
        stage2_checks=_passing_stage2_checks(),
    )
    failing_is = [
        {"name": "Sharpe", "status": "FAIL", "value": 0.5, "cutoff": 1.25},
    ]
    c2 = Candidate(
        alpha_id=52,
        submitted_at=dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
        is_checks=failing_is,
        is_pnl=pnl2,
        is_sharpe=2.0,
        os_pnl=pnl2,
        os_sharpe=2.0,
        stage2_checks=_passing_stage2_checks(),
    )
    c3 = Candidate(
        alpha_id=53,
        submitted_at=dt.datetime(2024, 1, 3, tzinfo=dt.timezone.utc),
        is_checks=_passing_is_checks(),
        is_pnl=pnl3,
        is_sharpe=1.2,
        os_pnl=pnl3,
        os_sharpe=1.2,
        stage2_checks=_passing_stage2_checks(),
    )

    res = replay([c1, c2, c3], universe, weights={}, min_n=5, significance=0.05)
    r1 = next(r for r in res if r.alpha_id == 51)
    r2 = next(r for r in res if r.alpha_id == 52)
    r3 = next(r for r in res if r.alpha_id == 53)

    assert r1.passed is True
    assert r2.passed is False
    assert r3.passed is True


async def _seed_alpha_version(conn, vid: int, status: str = "live") -> int:
    await conn.execute(
        """
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES (1, 'recheck_user', 'recheck@example.com', 'keycloak_recheck')
        ON CONFLICT (id) DO NOTHING
        """
    )
    artifact = {
        "dsl_version": "1.0.0",
        "operator_registry_version": "1.0.0",
        "dependencies": {"fields": []},
    }
    await conn.execute(
        """
        INSERT INTO research.alpha (
            id, user_id, name, expression, compiled_artifact, settings
        ) VALUES ($1, 1, $2, 'close', $3::jsonb, '{}'::jsonb)
        ON CONFLICT (id) DO UPDATE SET
            compiled_artifact = EXCLUDED.compiled_artifact
        """,
        vid,
        f"recheck_alpha_{vid}",
        json.dumps({"artifact": artifact}),
    )
    if status == "live":
        await conn.execute(
            """
            INSERT INTO pool.member (alpha_id, admitted_on, frozen_at, left_on)
            VALUES ($1, CURRENT_DATE, now(), NULL)
            ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL
            """,
            vid,
        )
    return vid


async def _set_submitted(conn, vid: int, orig_run_id: int, submitted_at: dt.datetime | None = None) -> None:
    sub_at = submitted_at or dt.datetime(2024, 1, 1, 12, 0, tzinfo=dt.timezone.utc)
    job_id = uuid.uuid4()
    await conn.execute(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, verdict, decided_at, updated_at
        ) VALUES ($1, $2, $3, $4, 'pool', 'admitted', $2, now())
        ON CONFLICT (job_id) DO NOTHING
        """,
        vid,
        sub_at,
        job_id,
        orig_run_id,
    )


_SENTINEL = object()


async def _seed_is_run(
    conn,
    vid: int,
    *,
    is_start: dt.date,
    is_end: dt.date,
    daily_returns: dict,
    sharpe: float = 1.5,
    rule_resim: bool = False,
    is_gate: Any = _SENTINEL,
    settings_resolved: dict | None = None,
) -> int:
    sr = dict(settings_resolved) if settings_resolved is not None else {"universe": "TOP3000"}
    prv = None
    if rule_resim:
        if settings_resolved is not None:
            prv = sr.get("portfolio_rule_version")
        else:
            prv = str(PORTFOLIO_RULE_VERSION)
    trigger = "rule_resim" if rule_resim else "manual"

    anchor_date = dt.date(is_end.year + 3, is_end.month, min(is_end.day, 28))
    rid = await conn.fetchval(
        """
        INSERT INTO research.alpha_runs (
            alpha_id, anchor_date, trigger_type, status, portfolio_rule_version, data_build_id
        ) VALUES ($1, $2, $3, 'success', $4, 'BUILD_TEST')
        RETURNING id
        """,
        vid,
        anchor_date,
        trigger,
        prv,
    )
    if is_gate is _SENTINEL:
        gate = {"checks": _passing_is_checks()}
    else:
        gate = is_gate

    await conn.execute(
        """
        INSERT INTO research.run_result (
            run_id, sharpe, returns, daily_returns, is_gate
        ) VALUES ($1, $2, 0.15, $3, $4)
        ON CONFLICT (run_id) DO UPDATE SET
            daily_returns = EXCLUDED.daily_returns,
            is_gate = EXCLUDED.is_gate
        """,
        rid,
        sharpe,
        daily_returns,
        gate,
    )
    return rid


async def _seed_os_run_db(
    conn,
    vid: int,
    *,
    os_start: dt.date,
    os_end: dt.date,
    daily_returns: dict,
    sharpe: float = 1.5,
    job_id: str | None = None,
    portfolio_rule_version: str | None = None,
) -> int:
    jid = uuid.UUID(str(job_id)) if job_id else uuid.uuid4()
    anchor_date = dt.date(os_start.year + 2, os_end.month, min(os_end.day, 28))
    rid = await conn.fetchval(
        """
        INSERT INTO research.alpha_runs (
            alpha_id, job_id, anchor_date, trigger_type, status, portfolio_rule_version, data_build_id
        ) VALUES ($1, $2, $3, 'os_validation', 'success', $4, 'BUILD_TEST')
        RETURNING id
        """,
        vid,
        jid,
        anchor_date,
        portfolio_rule_version,
    )
    await conn.execute(
        """
        INSERT INTO research.run_result (
            run_id, sharpe, returns, daily_returns
        ) VALUES ($1, $2, 0.10, $3)
        ON CONFLICT (run_id) DO UPDATE SET daily_returns = EXCLUDED.daily_returns
        """,
        rid,
        sharpe,
        daily_returns,
    )
    return rid


class FakeBacktestService:
    def __init__(self, pnl_df: pl.DataFrame, sharpe: float = 1.5, usage=None):
        self.pnl_df = pnl_df
        self.sharpe = sharpe
        self.usage = usage
        self.calls = []

    async def compute_os(self, artifact, settings, build_id, os_window=None, progress_callback=None, meter=None):
        self.calls.append({"artifact": artifact, "settings": settings, "build_id": build_id, "os_window": os_window})
        if meter is not None and self.usage is not None:
            meter.add(self.usage)
        dates = self.pnl_df["date"].to_list()
        daily_ret = {"dates": [d.isoformat() for d in dates], "values": self.pnl_df["pnl"].to_list()}
        row = {
            "sharpe": self.sharpe,
            "returns": 0.12,
            "is_start_date": os_window.os_start_date if os_window else dates[0],
            "is_end_date": os_window.os_end_date if os_window else dates[-1],
            "daily_returns": daily_ret,
            "settings_resolved": {"portfolio_rule_version": PORTFOLIO_RULE_VERSION, "universe": "TOP3000"},
            "is_gate_pass": True,
        }
        return OSComputed(
            row=row,
            pnl_df=self.pnl_df,
            sharpe=self.sharpe,
            returns=0.12,
            os_window=os_window or OSWindow(dates[0], dates[-1]),
            trading_days=dates,
        )


@pytest.mark.asyncio
async def test_dry_run_writes_nothing(conn):
    vid = 101
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily_is = {"dates": [d.isoformat() for d in is_dates], "values": [1.0] * 100}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": [1.0] * 100}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)

    new_resim_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=True)
    old_os_run_id = await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os)

    runs_before = await conn.fetchval("SELECT count(*) FROM research.alpha_runs")
    bi_before = await conn.fetchval("SELECT count(*) FROM research.run_result")

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100))
    await run_recheck(conn, apply=False, backtest_service=fake_bks)

    runs_after = await conn.fetchval("SELECT count(*) FROM research.alpha_runs")
    bi_after = await conn.fetchval("SELECT count(*) FROM research.run_result")
    status_after = await conn.fetchval("SELECT state FROM research.alpha_state WHERE alpha_id = $1", vid)

    assert runs_after == runs_before
    assert bi_after == bi_before
    assert status_after == "live"


@pytest.mark.asyncio
async def test_apply_retires_with_detail(conn):
    vid = 102
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily_is = {"dates": [d.isoformat() for d in is_dates], "values": [1.0] * 100}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": [1.0] * 100}

    failing_gate = {
        "checks": [
            c if c["name"] != "Turnover (lower bound)" else {**c, "status": "FAIL", "value": 0.005, "threshold": 0.01, "cutoff": 0.01}
            for c in _passing_is_checks()
        ]
    }
    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=True, is_gate=failing_gate)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100))
    await run_recheck(conn, apply=True, backtest_service=fake_bks)

    row = await conn.fetchrow("SELECT ast.state AS status, m.left_reason AS retire_reason FROM research.alpha_state ast JOIN pool.member m ON m.alpha_id = ast.alpha_id WHERE ast.alpha_id = $1", vid)
    assert row["status"] == "decommissioned"
    reason = json.loads(row["retire_reason"]) if isinstance(row["retire_reason"], str) else row["retire_reason"]
    assert reason["stage"] == "pool"
    assert reason["failed_stage"] == "is"
    assert reason["rule"] == "is_gate_recheck"
    assert reason["check"] == "Turnover (lower bound)"
    assert reason["value"] == 0.005
    assert reason["threshold"] == 0.01


@pytest.mark.asyncio
async def test_apply_repoints_submitted_run_id(conn):
    vid = 103
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    pnl_vals = [1.0 + 0.1 * (i % 3) for i in range(100)]
    daily_is = {"dates": [d.isoformat() for d in is_dates], "values": pnl_vals}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": pnl_vals}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    new_resim_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=True)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, pnl_vals))
    await run_recheck(conn, apply=True, backtest_service=fake_bks)

    sub_run = await conn.fetchval("SELECT is_run_id FROM research.alpha_submission WHERE alpha_id = $1 ORDER BY id DESC LIMIT 1", vid)
    assert sub_run == new_resim_run_id


@pytest.mark.asyncio
async def test_apply_refreezes_keeps_admitted_on(conn):
    vid = 104
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    pnl_vals = [1.0 + 0.1 * (i % 3) for i in range(100)]
    daily_is = {"dates": [d.isoformat() for d in is_dates], "values": pnl_vals}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": pnl_vals}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=True)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os)

    past_date = dt.date(2025, 6, 1)
    await conn.execute(
        """
        INSERT INTO pool.member (
            alpha_id, mu, sigma, admitted_on, frozen_at
        ) VALUES ($1, 0.001, 0.002, $2, now())
        ON CONFLICT (alpha_id) DO UPDATE SET
            mu = EXCLUDED.mu,
            sigma = EXCLUDED.sigma,
            admitted_on = EXCLUDED.admitted_on
        """,
        vid,
        past_date,
    )

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [100.0 * (1.0 + 0.1 * (i % 3)) for i in range(100)]))
    await run_recheck(conn, apply=True, backtest_service=fake_bks)

    row = await conn.fetchrow(
        "SELECT mu, sigma, admitted_on FROM pool.member WHERE alpha_id = $1", vid
    )
    assert row["admitted_on"] == past_date
    assert float(row["mu"]) != 0.001


@pytest.mark.asyncio
async def test_apply_clears_cusum(conn):
    vid = 105
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    pnl_vals = [1.0 + 0.1 * (i % 3) for i in range(100)]
    daily_is = {"dates": [d.isoformat() for d in is_dates], "values": pnl_vals}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": pnl_vals}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=True)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os)

    d = dt.date(2026, 1, 1)
    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
        VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
        ON CONFLICT (session_d) DO NOTHING
        """,
        d,
    )
    await conn.execute(
        """
        INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
        VALUES ($1, $2, '{}', now())
        ON CONFLICT (alpha_id, trade_date) DO NOTHING
        """,
        vid,
        d,
    )
    await conn.execute(
        """
        INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
        VALUES ($1, $2, 100.0)
        ON CONFLICT (alpha_id, trade_date) DO NOTHING
        """,
        vid,
        d,
    )
    await conn.execute(
        "INSERT INTO pool.alpha_cusum (alpha_id, trade_date, s) VALUES ($1, $2, 0.5)",
        vid,
        d,
    )

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, pnl_vals))
    await run_recheck(conn, apply=True, backtest_service=fake_bks)

    count = await conn.fetchval("SELECT count(*) FROM pool.alpha_cusum WHERE alpha_id = $1", vid)
    assert count == 0


@pytest.mark.asyncio
async def test_abort_when_is_window_differs(conn):
    vid = 106
    await _seed_alpha_version(conn, vid, "live")
    is_dates1 = _make_dates(dt.date(2022, 1, 1), 100)
    is_dates2 = _make_dates(dt.date(2023, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily_is1 = {"dates": [d.isoformat() for d in is_dates1], "values": [1.0] * 100}
    daily_is2 = {"dates": [d.isoformat() for d in is_dates2], "values": [1.0] * 100}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": [1.0] * 100}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates1[0], is_end=is_dates1[-1], daily_returns=daily_is1, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(conn, vid, is_start=is_dates2[0], is_end=is_dates2[-1], daily_returns=daily_is2, rule_resim=True)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100))
    with pytest.raises(ValueError):
        await run_recheck(conn, apply=True, backtest_service=fake_bks)


@pytest.mark.asyncio
async def test_accept_when_resim_anchor_different_day_same_year(conn):
    vid = 199
    await _seed_alpha_version(conn, vid, "live")
    is_dates1 = _make_dates(dt.date(2022, 1, 1), 100)
    is_dates2 = _make_dates(dt.date(2022, 2, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily_is1 = {"dates": [d.isoformat() for d in is_dates1], "values": [1.0] * 100}
    daily_is2 = {"dates": [d.isoformat() for d in is_dates2], "values": [1.0] * 100}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": [1.0] * 100}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates1[0], is_end=is_dates1[-1], daily_returns=daily_is1, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(conn, vid, is_start=is_dates2[0], is_end=is_dates2[-1], daily_returns=daily_is2, rule_resim=True)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100))
    await run_recheck(conn, apply=False, backtest_service=fake_bks)


@pytest.mark.asyncio
async def test_abort_when_new_run_missing(conn):
    vid = 107
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily_is = {"dates": [d.isoformat() for d in is_dates], "values": [1.0] * 100}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": [1.0] * 100}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100))
    with pytest.raises((RuntimeError, ValueError)):
        await run_recheck(conn, apply=True, backtest_service=fake_bks)


@pytest.mark.asyncio
async def test_rerun_after_apply_is_noop(conn):
    vid = 108
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily_is = {"dates": [d.isoformat() for d in is_dates], "values": [1.0] * 100}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": [1.0] * 100}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=True)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os, portfolio_rule_version="2")

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100))
    res = await run_recheck(conn, apply=True, backtest_service=fake_bks)
    assert len(res) == 0
    assert len(fake_bks.calls) == 0


@pytest.mark.asyncio
async def test_old_os_run_untouched(conn):
    vid = 109
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    pnl_vals = [1.0 + 0.1 * (i % 3) for i in range(100)]
    daily_is = {"dates": [d.isoformat() for d in is_dates], "values": pnl_vals}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": pnl_vals}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=True)
    old_os_job_id = str(uuid.uuid4())
    old_os_run_id = await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os, job_id=old_os_job_id)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, pnl_vals))
    await run_recheck(conn, apply=True, backtest_service=fake_bks)

    old_run = await conn.fetchrow("SELECT job_id, status FROM research.alpha_runs WHERE id = $1", old_os_run_id)
    assert str(old_run["job_id"]) == str(old_os_job_id)
    assert old_run["status"] == "success"

    new_job_id = str(uuid.uuid5(NS, f"{vid}-{PORTFOLIO_RULE_VERSION}"))
    new_run = await conn.fetchrow(
        "SELECT id FROM research.alpha_runs WHERE alpha_id = $1 AND job_id = $2", vid, new_job_id
    )
    assert new_run is not None
    assert new_run["id"] != old_os_run_id


@pytest.mark.asyncio
async def test_abort_when_rule_resim_has_old_version(conn):
    vid = 110
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily = {"dates": [d.isoformat() for d in is_dates], "values": [1.0] * 100}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(
        conn,
        vid,
        is_start=is_dates[0],
        is_end=is_dates[-1],
        daily_returns=daily,
        rule_resim=True,
        settings_resolved={"universe": "TOP3000", "portfolio_rule_version": "1"},
    )
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100))
    with pytest.raises(RuntimeError) as exc_info:
        await run_recheck(conn, apply=True, backtest_service=fake_bks)
    assert str(vid) in str(exc_info.value)

    row = await conn.fetchrow("SELECT state AS status FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert row["status"] == "live"


@pytest.mark.asyncio
async def test_abort_when_rule_resim_missing_version_key(conn):
    vid = 111
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily = {"dates": [d.isoformat() for d in is_dates], "values": [1.0] * 100}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(
        conn,
        vid,
        is_start=is_dates[0],
        is_end=is_dates[-1],
        daily_returns=daily,
        rule_resim=True,
        settings_resolved={"universe": "TOP3000"},
    )
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100))
    with pytest.raises(RuntimeError) as exc_info:
        await run_recheck(conn, apply=True, backtest_service=fake_bks)
    assert str(vid) in str(exc_info.value)

    row = await conn.fetchrow("SELECT state AS status FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert row["status"] == "live"


def test_dry_run_stdout_format(capsys):
    dates = _make_dates(dt.date(2023, 1, 1), 100)
    universe = _default_universe()

    v1 = [1.0 if i % 2 == 0 else -1.0 for i in range(100)]
    v2 = [1.0 if i % 4 < 2 else -1.0 for i in range(100)]
    is_pnl1 = _make_pnl_df(dates, v1)
    is_pnl2 = _make_pnl_df(dates, v2)
    os_pnl1 = _make_pnl_df(dates, [float(i) for i in range(100)])
    os_pnl2 = _make_pnl_df(dates, [float(i) for i in range(100)])

    c1 = Candidate(
        alpha_id=201,
        submitted_at=dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
        is_checks=_passing_is_checks(),
        is_pnl=is_pnl1,
        is_sharpe=1.5,
        os_pnl=os_pnl1,
        os_sharpe=1.0,
        stage2_checks=_passing_stage2_checks(),
    )
    c2 = Candidate(
        alpha_id=202,
        submitted_at=dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
        is_checks=_passing_is_checks(),
        is_pnl=is_pnl2,
        is_sharpe=2.0,
        os_pnl=os_pnl2,
        os_sharpe=2.0,
        stage2_checks=_passing_stage2_checks(),
    )

    results = replay([c1, c2], universe, weights={}, min_n=5, significance=0.05)
    print_recheck_results(results, dry_run=True)

    captured = capsys.readouterr()
    out = captured.out

    assert "Alpha 201" in out
    assert "Alpha 202" in out

    assert "Luật: Sharpe" in out
    assert "Giá trị:" in out
    assert "Ngưỡng:" in out
    assert "Kết luận: PASS" in out

    assert "replaced_by=202" in out or "replaced_by: 202" in out


@pytest.mark.asyncio
async def test_dry_run_cli_stdout(conn, capsys):
    vid = 112
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily = {"dates": [d.isoformat() for d in is_dates], "values": [1.0] * 100}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily, rule_resim=True)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100))
    await main(["--dry-run"], conn=conn, backtest_service=fake_bks)

    captured = capsys.readouterr()
    out = captured.out

    assert f"Alpha {vid}" in out
    assert "Luật:" in out
    assert "Giá trị:" in out
    assert "Ngưỡng:" in out
    assert "Kết luận:" in out


@pytest.mark.asyncio
async def test_abort_when_is_gate_null(conn):
    vid = 113
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily = {"dates": [d.isoformat() for d in is_dates], "values": [1.0] * 100}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily, rule_resim=True, is_gate=None)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100))
    with pytest.raises(ValueError) as exc_info:
        await run_recheck(conn, apply=True, backtest_service=fake_bks)

    assert str(vid) in str(exc_info.value)
    assert "null" in str(exc_info.value).lower()

    row = await conn.fetchrow("SELECT state AS status FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert row["status"] == "live"


@pytest.mark.asyncio
async def test_abort_when_is_gate_empty(conn):
    vid = 114
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily = {"dates": [d.isoformat() for d in is_dates], "values": [1.0] * 100}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily, rule_resim=True, is_gate={})
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100))
    with pytest.raises(ValueError) as exc_info:
        await run_recheck(conn, apply=True, backtest_service=fake_bks)

    assert str(vid) in str(exc_info.value)
    assert "empty" in str(exc_info.value).lower()

    row = await conn.fetchrow("SELECT state AS status FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert row["status"] == "live"


@pytest.mark.asyncio
async def test_abort_when_is_gate_missing_checks(conn):
    vid = 115
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily = {"dates": [d.isoformat() for d in is_dates], "values": [1.0] * 100}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    incomplete_gate = {
        "checks": [
            {"name": "Sharpe", "status": "PASS", "value": 1.5, "cutoff": 1.25}
        ]
    }
    await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily, rule_resim=True, is_gate=incomplete_gate)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100))
    with pytest.raises(ValueError) as exc_info:
        await run_recheck(conn, apply=True, backtest_service=fake_bks)

    assert str(vid) in str(exc_info.value)
    assert "missing" in str(exc_info.value).lower()

    row = await conn.fetchrow("SELECT state AS status FROM research.alpha_state WHERE alpha_id = $1", vid)
    assert row["status"] == "live"


def _capture_health(monkeypatch):
    from app.services import pipeline_recheck as recheck_mod

    calls = []

    async def _rec(run_id, usage, outcome):
        calls.append((run_id, usage, outcome))

    monkeypatch.setattr(recheck_mod, "record_health_safely", _rec)
    return calls


@pytest.mark.asyncio
async def test_survivor_gets_os_health(conn, monkeypatch):
    from app.services.resource_meter import Usage

    calls = _capture_health(monkeypatch)
    vid = 131
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    pnl_vals = [1.0 + 0.1 * (i % 3) for i in range(100)]
    daily_is = {"dates": [d.isoformat() for d in is_dates], "values": pnl_vals}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": pnl_vals}

    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=True)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os)

    usage = Usage(2.0, 3.0, 40.0)
    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, pnl_vals), usage=usage)
    results = await run_recheck(conn, apply=True, backtest_service=fake_bks)
    assert [r.passed for r in results] == [True]

    new_job_id = str(uuid.uuid5(NS, f"{vid}-{PORTFOLIO_RULE_VERSION}"))
    new_os_run_id = await conn.fetchval("SELECT id FROM research.alpha_runs WHERE job_id = $1", new_job_id)
    assert new_os_run_id is not None
    assert calls == [(new_os_run_id, usage, "success")]


@pytest.mark.asyncio
async def test_rejected_candidate_writes_no_health(conn, monkeypatch):
    from app.services.resource_meter import Usage

    calls = _capture_health(monkeypatch)
    vid = 132
    await _seed_alpha_version(conn, vid, "live")
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    daily_is = {"dates": [d.isoformat() for d in is_dates], "values": [1.0] * 100}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": [1.0] * 100}

    failing_gate = {
        "checks": [
            c if c["name"] != "Turnover (lower bound)" else {**c, "status": "FAIL", "value": 0.005, "threshold": 0.01, "cutoff": 0.01}
            for c in _passing_is_checks()
        ]
    }
    orig_run_id = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=False)
    await _set_submitted(conn, vid, orig_run_id)
    await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=True, is_gate=failing_gate)
    await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, [1.0] * 100), usage=Usage(2.0, 3.0, 40.0))
    results = await run_recheck(conn, apply=True, backtest_service=fake_bks)
    assert [r.passed for r in results] == [False]

    assert calls == []


@pytest.mark.asyncio
async def test_apply_refreeze_passes_pool_return_when_pool_large_enough(conn, monkeypatch):
    import dataclasses
    from app.services import pipeline_recheck as recheck_mod
    from app.services.pipeline_recheck import apply_results, load_candidates

    vids = [141, 142]
    is_dates = _make_dates(dt.date(2022, 1, 1), 100)
    os_dates = _make_dates(dt.date(2023, 1, 1), 100)
    pnl_vals = [1.0 + 0.1 * (i % 3) for i in range(100)]
    daily_is = {"dates": [d.isoformat() for d in is_dates], "values": pnl_vals}
    daily_os = {"dates": [d.isoformat() for d in os_dates], "values": pnl_vals}
    for vid in vids:
        await _seed_alpha_version(conn, vid, "live")
        await conn.execute("UPDATE research.alpha SET expression = 'close + ' || id WHERE id = $1", vid)
        orig = await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=False)
        await _set_submitted(conn, vid, orig)
        await _seed_is_run(conn, vid, is_start=is_dates[0], is_end=is_dates[-1], daily_returns=daily_is, rule_resim=True)
        await _seed_os_run_db(conn, vid, os_start=os_dates[0], os_end=os_dates[-1], daily_returns=daily_os)

    fake_bks = FakeBacktestService(_make_pnl_df(os_dates, pnl_vals))
    candidates = await load_candidates(conn, backtest_service=fake_bks)
    assert sorted(c.alpha_id for c in candidates) == vids
    results = [RecheckResult(alpha_id=c.alpha_id, passed=True) for c in candidates]

    real_spec = recheck_mod.pool_spec()
    monkeypatch.setattr(recheck_mod, "pool_spec", lambda: dataclasses.replace(real_spec, marginal_gate_min_n=1))

    pool_calls = []

    async def fake_pool_return_series(conn_, pool_ids, dates, window, *, equity):
        pool_calls.append(list(pool_ids))
        return np.full(len(dates), 0.001)

    freeze_calls = []
    real_freeze = recheck_mod.freeze_stop_params

    def spy_freeze(r_os, r_p_os, **kw):
        freeze_calls.append((r_p_os, kw["n_pool"]))
        return real_freeze(r_os, r_p_os, **kw)

    monkeypatch.setattr(recheck_mod, "pool_return_series", fake_pool_return_series)
    monkeypatch.setattr(recheck_mod, "freeze_stop_params", spy_freeze)

    await apply_results(conn, candidates, results)

    by_order = [c.alpha_id for c in candidates]
    assert pool_calls == [[v for v in vids if v != aid] for aid in by_order]
    assert len(freeze_calls) == 2
    for r_p_os, n_pool in freeze_calls:
        assert r_p_os is not None and len(r_p_os) == 100
        assert n_pool == 1
