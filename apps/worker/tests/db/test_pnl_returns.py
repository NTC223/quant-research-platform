import datetime as dt
import json
import polars as pl
import pytest

from app.db.pnl import (
    load_return_matrix,
    load_trial_family,
    load_trial_returns,
)


async def _create_user(conn, username: str = "u1") -> int:
    return await conn.fetchval(
        """
        INSERT INTO users (email, username)
        VALUES ($1, $2)
        RETURNING id
        """,
        f"{username}@example.com",
        username,
    )


async def _create_alpha(conn, user_id: int, name: str = "a1", deleted: bool = False) -> int:
    deleted_clause = "NOW()" if deleted else "NULL"
    aid = await conn.fetchval(
        f"""
        INSERT INTO research.alpha (user_id, name, expression, settings)
        VALUES ($1, $2, 'rank(close) + ' || $2, '{{}}')
        RETURNING id
        """,
        user_id,
        name,
    )
    left_on = "CURRENT_DATE" if deleted else "NULL"
    left_reason = "'{\"stage\":\"pool\",\"rule\":\"test\"}'::jsonb" if deleted else "NULL"
    await conn.execute(
        f"""
        INSERT INTO pool.member (alpha_id, admitted_on, left_on, left_reason)
        VALUES ($1, CURRENT_DATE, {left_on}, {left_reason})
        ON CONFLICT (alpha_id) DO UPDATE SET
            left_on = EXCLUDED.left_on,
            left_reason = EXCLUDED.left_reason
        """,
        aid,
    )
    return aid


async def _create_version(conn, alpha_id: int, version: str = "v1") -> int:
    return alpha_id


async def _create_run(
    conn,
    alpha_id: int,
    trigger_type: str = "manual",
    status: str = "success",
    created_at: dt.datetime | None = None,
    rule_resim: bool = False,
    anchor_date: dt.date | None = None,
) -> int:
    if rule_resim:
        trigger_type = "rule_resim"
    created_at_clause = "$5" if created_at else "NOW()"
    params = [alpha_id, trigger_type, status, anchor_date or dt.date(2023, 12, 31)]
    if created_at:
        params.append(created_at)
    return await conn.fetchval(
        f"""
        INSERT INTO alpha_runs (
            alpha_id, trigger_type, status, anchor_date, created_at
        )
        VALUES ($1, $2, $3, $4, {created_at_clause})
        RETURNING id
        """,
        *params,
    )


async def _create_backtest_info(
    conn,
    run_id: int,
    alpha_id: int,
    dates: list[str] | None,
    values: list[float] | None = None,
    sharpe: float | None = 1.5,
    is_start_date: dt.date | None = None,
    is_end_date: dt.date | None = None,
    anchor_date: dt.date | None = None,
) -> int:
    anc = anchor_date
    if anc is None and is_end_date is not None:
        anc = dt.date(is_end_date.year + 3, is_end_date.month, min(is_end_date.day, 28))
    if anc is not None:
        await conn.execute(
            """
            UPDATE alpha_runs
            SET anchor_date = $2
            WHERE id = $1
            """,
            run_id, anc,
        )
    daily_returns_json = (
        json.dumps({"dates": dates, "values": values or []})
        if dates is not None
        else None
    )
    return await conn.fetchval(
        """
        INSERT INTO research.run_result (
            run_id, sharpe, daily_returns
        )
        VALUES ($1, $2, $3::jsonb)
        ON CONFLICT (run_id) DO UPDATE SET
            sharpe = EXCLUDED.sharpe,
            daily_returns = EXCLUDED.daily_returns
        RETURNING run_id
        """,
        run_id,
        sharpe,
        daily_returns_json,
    )


async def _insert_tracking(
    conn,
    alpha_id: int,
    ts: dt.datetime | dt.date,
    daily_pnl: float | None,
) -> None:
    trade_date = ts.date() if isinstance(ts, dt.datetime) else ts
    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state, held, filled_fields, timings, finalized_late, updated_at)
        VALUES ($1, $1, 'closed', false, '{}', '{}', false, now())
        ON CONFLICT (session_d) DO NOTHING
        """,
        trade_date,
    )
    await conn.execute(
        """
        INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, created_at)
        VALUES ($1, $2, '{}', now())
        ON CONFLICT (alpha_id, trade_date) DO NOTHING
        """,
        alpha_id,
        trade_date,
    )
    await conn.execute(
        """
        INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
        VALUES ($1, $2, $3)
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
        """,
        alpha_id,
        trade_date,
        daily_pnl,
    )


@pytest.mark.asyncio
async def test_first_tracking_day_dropped(conn):
    user_id = await _create_user(conn, "u_tracking_drop")
    aid = await _create_alpha(conn, user_id, "a_drop")

    t1 = dt.datetime(2026, 3, 1, 0, 0, tzinfo=dt.timezone.utc)
    t2 = dt.datetime(2026, 3, 2, 0, 0, tzinfo=dt.timezone.utc)
    t3 = dt.datetime(2026, 3, 3, 0, 0, tzinfo=dt.timezone.utc)

    await _insert_tracking(conn, aid, t1, 0.0)
    await _insert_tracking(conn, aid, t2, 1000.0)
    await _insert_tracking(conn, aid, t3, 2000.0)

    equity = 10_000_000.0
    res = await load_return_matrix(
        conn, [aid], dt.date(2026, 3, 1), dt.date(2026, 3, 3), equity=equity
    )

    assert res.height == 2
    assert res["date"].to_list() == [dt.date(2026, 3, 2), dt.date(2026, 3, 3)]
    assert res["alpha_id"].to_list() == [aid, aid]
    assert res["r"].to_list() == pytest.approx([1000.0 / equity, 2000.0 / equity])


@pytest.mark.asyncio
async def test_first_day_outside_window_not_cut(conn):
    user_id = await _create_user(conn, "u_window_not_cut")
    aid = await _create_alpha(conn, user_id, "a_window")

    t1 = dt.datetime(2026, 3, 1, 0, 0, tzinfo=dt.timezone.utc)
    t2 = dt.datetime(2026, 3, 2, 0, 0, tzinfo=dt.timezone.utc)
    t3 = dt.datetime(2026, 3, 3, 0, 0, tzinfo=dt.timezone.utc)

    await _insert_tracking(conn, aid, t1, 0.0)
    await _insert_tracking(conn, aid, t2, 1000.0)
    await _insert_tracking(conn, aid, t3, 2000.0)

    equity = 10_000_000.0
    res = await load_return_matrix(
        conn, [aid], dt.date(2026, 3, 2), dt.date(2026, 3, 3), equity=equity
    )

    assert res.height == 2
    assert res["date"].to_list() == [dt.date(2026, 3, 2), dt.date(2026, 3, 3)]
    assert res["r"].to_list() == pytest.approx([1000.0 / equity, 2000.0 / equity])


@pytest.mark.asyncio
async def test_live_overrides_os_same_date(conn):
    user_id = await _create_user(conn, "u_override")
    aid = await _create_alpha(conn, user_id, "a_override")

    run_id = await _create_run(
        conn, aid, trigger_type="os_validation", status="success", anchor_date=dt.date(2026, 3, 2)
    )
    await _create_backtest_info(
        conn,
        run_id,
        aid,
        dates=["2026-03-01", "2026-03-02"],
        values=[400.0, 500.0],
        anchor_date=dt.date(2026, 3, 2),
    )

    t0 = dt.datetime(2026, 2, 28, 0, 0, tzinfo=dt.timezone.utc)
    t2 = dt.datetime(2026, 3, 2, 0, 0, tzinfo=dt.timezone.utc)
    t3 = dt.datetime(2026, 3, 3, 0, 0, tzinfo=dt.timezone.utc)
    await _insert_tracking(conn, aid, t0, 0.0)
    await _insert_tracking(conn, aid, t2, 1000.0)
    await _insert_tracking(conn, aid, t3, 1200.0)

    equity = 10_000_000.0
    res = await load_return_matrix(
        conn, [aid], dt.date(2026, 3, 1), dt.date(2026, 3, 3), equity=equity
    )

    assert res.height == 3
    assert res["date"].to_list() == [dt.date(2026, 3, 1), dt.date(2026, 3, 2), dt.date(2026, 3, 3)]
    assert res["r"].to_list() == pytest.approx([400.0 / equity, 1000.0 / equity, 1200.0 / equity])


@pytest.mark.asyncio
async def test_trial_family_counts_deleted_alpha(conn):
    user_id = await _create_user(conn, "u_trial_deleted")
    submitted_at = dt.datetime(2026, 3, 15, 12, 0, tzinfo=dt.timezone.utc)
    is_start = dt.date(2020, 1, 1)
    is_end = dt.date(2024, 12, 31)

    a1 = await _create_alpha(conn, user_id, "a1", deleted=False)
    v1 = await _create_version(conn, a1, "v1")
    r1 = await _create_run(conn, v1, trigger_type="manual", status="success", created_at=submitted_at - dt.timedelta(days=2))
    await _create_backtest_info(conn, r1, v1, ["2026-01-01"], [10.0], sharpe=1.2, is_start_date=is_start, is_end_date=is_end)

    a2 = await _create_alpha(conn, user_id, "a2", deleted=True)
    v2 = await _create_version(conn, a2, "v1")
    r2 = await _create_run(conn, v2, trigger_type="manual", status="success", created_at=submitted_at - dt.timedelta(days=1))
    await _create_backtest_info(conn, r2, v2, ["2026-01-01"], [-5.0], sharpe=-0.5, is_start_date=is_start, is_end_date=is_end)

    trials = await load_trial_family(
        conn, user_id, submitted_at, is_start_date=is_start, is_end_date=is_end
    )
    trial_run_ids = [t[0] for t in trials]
    trial_sharpes = [t[1] for t in trials]

    assert r1 in trial_run_ids
    assert r2 in trial_run_ids
    assert len(trials) == 2

    idx_r1 = trial_run_ids.index(r1)
    idx_r2 = trial_run_ids.index(r2)
    assert trial_sharpes[idx_r1] == pytest.approx(1.2)
    assert trial_sharpes[idx_r2] == pytest.approx(-0.5)


@pytest.mark.asyncio
async def test_trial_family_excludes_after_submit(conn):
    user_id = await _create_user(conn, "u_trial_filter")
    submitted_at = dt.datetime(2026, 3, 15, 12, 0, tzinfo=dt.timezone.utc)
    is_start = dt.date(2020, 1, 1)
    is_end = dt.date(2024, 12, 31)

    a1 = await _create_alpha(conn, user_id, "a1")
    v1 = await _create_version(conn, a1, "v1")

    r1 = await _create_run(conn, v1, trigger_type="manual", status="success", created_at=submitted_at - dt.timedelta(days=1))
    await _create_backtest_info(conn, r1, v1, ["2026-01-01"], [10.0], sharpe=1.5, is_start_date=is_start, is_end_date=is_end)

    r2 = await _create_run(conn, v1, trigger_type="manual", status="success", created_at=submitted_at)
    await _create_backtest_info(conn, r2, v1, ["2026-01-01"], [12.0], sharpe=1.8, is_start_date=is_start, is_end_date=is_end)

    r3 = await _create_run(conn, v1, trigger_type="manual", status="success", created_at=submitted_at + dt.timedelta(minutes=1))
    await _create_backtest_info(conn, r3, v1, ["2026-01-01"], [15.0], sharpe=2.0, is_start_date=is_start, is_end_date=is_end)

    r4 = await _create_run(conn, v1, trigger_type="manual", status="failed", created_at=submitted_at - dt.timedelta(days=2))
    await _create_backtest_info(conn, r4, v1, ["2026-01-01"], [0.0], sharpe=0.0, is_start_date=is_start, is_end_date=is_end)

    r5 = await _create_run(conn, v1, trigger_type="os_validation", status="success", created_at=submitted_at - dt.timedelta(days=2))
    await _create_backtest_info(conn, r5, v1, ["2026-01-01"], [10.0], sharpe=1.1, is_start_date=is_start, is_end_date=is_end)

    r6 = await _create_run(conn, v1, trigger_type="manual", status="success", created_at=submitted_at - dt.timedelta(days=2))
    await _create_backtest_info(conn, r6, v1, ["2026-01-01"], [10.0], sharpe=None, is_start_date=is_start, is_end_date=is_end)

    trials = await load_trial_family(
        conn, user_id, submitted_at, is_start_date=is_start, is_end_date=is_end
    )
    trial_run_ids = [t[0] for t in trials]

    assert r1 in trial_run_ids
    assert r2 in trial_run_ids
    assert r3 not in trial_run_ids
    assert r4 not in trial_run_ids
    assert r5 not in trial_run_ids
    assert r6 not in trial_run_ids
    assert len(trials) == 2


@pytest.mark.asyncio
async def test_trial_family_only_same_is_window(conn):
    user_id = await _create_user(conn, "u_trial_window")
    submitted_at = dt.datetime(2026, 3, 15, 12, 0, tzinfo=dt.timezone.utc)
    w_start = dt.date(2019, 1, 2)
    w_end = dt.date(2023, 12, 29)
    other_start = dt.date(2018, 1, 2)
    other_end = dt.date(2022, 12, 30)

    a1 = await _create_alpha(conn, user_id, "a_win1")
    v1 = await _create_version(conn, a1, "v1")

    r1 = await _create_run(conn, v1, trigger_type="manual", status="success", created_at=submitted_at - dt.timedelta(days=3))
    await _create_backtest_info(conn, r1, v1, ["2019-01-02"], [1.0], sharpe=1.1, is_start_date=w_start, is_end_date=w_end)

    r2 = await _create_run(conn, v1, trigger_type="manual", status="success", created_at=submitted_at - dt.timedelta(days=2))
    await _create_backtest_info(conn, r2, v1, ["2019-01-02"], [2.0], sharpe=1.2, is_start_date=w_start, is_end_date=w_end)

    r3 = await _create_run(conn, v1, trigger_type="manual", status="success", created_at=submitted_at - dt.timedelta(days=1))
    await _create_backtest_info(conn, r3, v1, ["2018-01-02"], [3.0], sharpe=1.3, is_start_date=other_start, is_end_date=other_end)

    r4 = await _create_run(conn, v1, trigger_type="manual", status="success", created_at=submitted_at - dt.timedelta(hours=1))
    await _create_backtest_info(conn, r4, v1, dates=None, sharpe=1.4, is_start_date=w_start, is_end_date=w_end)

    trials = await load_trial_family(
        conn, user_id, submitted_at, is_start_date=w_start, is_end_date=w_end
    )
    trial_run_ids = [t[0] for t in trials]
    assert trial_run_ids == [r1, r2]


@pytest.mark.asyncio
async def test_rule_resim_not_in_trial_family(conn):
    user_id = await _create_user(conn, "u_resim")
    aid = await _create_alpha(conn, user_id, "a_resim")
    submitted_at = dt.datetime(2026, 1, 1, 12, 0, tzinfo=dt.timezone.utc)
    is_start = dt.date(2020, 1, 1)
    is_end = dt.date(2025, 12, 31)

    r_plain = await _create_run(
        conn, aid, trigger_type="manual", status="success",
        created_at=submitted_at - dt.timedelta(days=2), rule_resim=False,
    )
    await _create_backtest_info(
        conn, r_plain, aid, ["2020-01-02"], [1.0], sharpe=1.5,
        is_start_date=is_start, is_end_date=is_end,
    )

    r_resim = await _create_run(
        conn, aid, trigger_type="manual", status="success",
        created_at=submitted_at - dt.timedelta(days=1), rule_resim=True,
    )
    await _create_backtest_info(
        conn, r_resim, aid, ["2020-01-02"], [2.0], sharpe=2.0,
        is_start_date=is_start, is_end_date=is_end,
    )

    trials = await load_trial_family(
        conn, user_id, submitted_at, is_start_date=is_start, is_end_date=is_end,
    )
    assert [run_id for run_id, _ in trials] == [r_plain]


@pytest.mark.asyncio
async def test_load_trial_returns(conn):
    user_id = await _create_user(conn, "u_trial_ret")
    a1 = await _create_alpha(conn, user_id, "a_trial_ret")
    v1 = await _create_version(conn, a1, "v1")

    r1 = await _create_run(
        conn, v1, trigger_type="manual", status="success", anchor_date=dt.date(2029, 12, 31)
    )
    await _create_backtest_info(
        conn,
        r1,
        v1,
        dates=["2021-12-31", "2026-01-02", "2026-01-03", "2027-01-01"],
        values=[100.0, 200.0, 300.0, 400.0],
        anchor_date=dt.date(2029, 12, 31),
    )

    r2 = await _create_run(
        conn, v1, trigger_type="manual", status="success", anchor_date=dt.date(2028, 12, 31)
    )
    await _create_backtest_info(
        conn,
        r2,
        v1,
        dates=["2020-12-31", "2025-01-03", "2025-01-05", "2026-01-01"],
        values=[-50.0, -60.0, -70.0, -80.0],
        anchor_date=dt.date(2028, 12, 31),
    )

    df = await load_trial_returns(conn, [r1, r2])

    assert set(df.columns) == {"date", "run_id", "pnl"}
    r1_df = df.filter(pl.col("run_id") == r1)
    assert r1_df["date"].to_list() == [dt.date(2026, 1, 2), dt.date(2026, 1, 3)]
    assert r1_df["pnl"].to_list() == pytest.approx([200.0, 300.0])

    r2_df = df.filter(pl.col("run_id") == r2)
    assert r2_df["date"].to_list() == [dt.date(2025, 1, 3), dt.date(2025, 1, 5)]
    assert r2_df["pnl"].to_list() == pytest.approx([-60.0, -70.0])


@pytest.mark.asyncio
async def test_tracking_midnight_utc_returns_date_d_not_d_minus_1(conn):
    user_id = await _create_user(conn, "u_midnight_utc")
    aid = await _create_alpha(conn, user_id, "a_midnight_utc")

    t0 = dt.datetime(2026, 3, 1, 0, 0, tzinfo=dt.timezone.utc)
    t1 = dt.datetime(2026, 3, 5, 0, 0, tzinfo=dt.timezone.utc)

    await _insert_tracking(conn, aid, t0, 0.0)
    await _insert_tracking(conn, aid, t1, 5000.0)

    equity = 10_000_000.0
    res = await load_return_matrix(
        conn, [aid], dt.date(2026, 3, 1), dt.date(2026, 3, 10), equity=equity
    )

    assert res.height == 1
    assert res["date"].to_list() == [dt.date(2026, 3, 5)]
    assert res["r"].to_list() == pytest.approx([5000.0 / equity])


@pytest.mark.asyncio
async def test_tracking_midday_utc_returns_et_date(conn):
    user_id = await _create_user(conn, "u_midday_utc")
    aid = await _create_alpha(conn, user_id, "a_midday_utc")

    t0 = dt.datetime(2026, 3, 1, 0, 0, tzinfo=dt.timezone.utc)
    t1 = dt.datetime(2026, 3, 5, 21, 0, tzinfo=dt.timezone.utc)

    await _insert_tracking(conn, aid, t0, 0.0)
    await _insert_tracking(conn, aid, t1, 7500.0)

    equity = 10_000_000.0
    res = await load_return_matrix(
        conn, [aid], dt.date(2026, 3, 1), dt.date(2026, 3, 10), equity=equity
    )

    assert res.height == 1
    assert res["date"].to_list() == [dt.date(2026, 3, 5)]
    assert res["r"].to_list() == pytest.approx([7500.0 / equity])


@pytest.mark.asyncio
async def test_load_return_matrix_equity_guard_raises(conn):
    with pytest.raises(ValueError, match="equity must be positive"):
        await load_return_matrix(conn, [1], dt.date(2026, 1, 1), dt.date(2026, 1, 10), equity=0.0)

    with pytest.raises(ValueError, match="equity must be positive"):
        await load_return_matrix(conn, [1], dt.date(2026, 1, 1), dt.date(2026, 1, 10), equity=-500.0)


@pytest.mark.asyncio
async def test_load_return_matrix_dedupes_alpha_ids_preserves_order(conn):
    user_id = await _create_user(conn, "u_dedupe_vids")
    aid1 = await _create_alpha(conn, user_id, "a_v1")
    aid2 = await _create_alpha(conn, user_id, "a_v2")

    for vid, val in [(aid1, 100.0), (aid2, 200.0)]:
        t0 = dt.datetime(2026, 3, 1, 0, 0, tzinfo=dt.timezone.utc)
        t1 = dt.datetime(2026, 3, 2, 0, 0, tzinfo=dt.timezone.utc)
        await _insert_tracking(conn, vid, t0, 0.0)
        await _insert_tracking(conn, vid, t1, val)

    equity = 1_000_000.0
    res = await load_return_matrix(
        conn,
        [aid2, aid1, aid2, aid1],
        dt.date(2026, 3, 1),
        dt.date(2026, 3, 5),
        equity=equity,
    )

    assert res.height == 2
    day_rows = res.filter(pl.col("date") == dt.date(2026, 3, 2))
    assert len(day_rows) == 2
    assert set(day_rows["alpha_id"].to_list()) == {aid1, aid2}


test_load_return_matrix_dedupes_version_ids_preserves_order = test_load_return_matrix_dedupes_alpha_ids_preserves_order


@pytest.mark.asyncio
async def test_return_divides_by_alpha_own_book(conn):
    from app.services.universe_registry import EQUITY_DIVISOR

    user_id = await _create_user(conn, "u_own_book")
    a20 = await _create_alpha(conn, user_id, "a_book_default")
    a40 = await _create_alpha(conn, user_id, "a_book_40m")
    await conn.execute(
        "UPDATE research.alpha SET settings = jsonb_build_object('book_size', 40000000.0) WHERE id = $1", a40
    )
    for aid in (a20, a40):
        await _insert_tracking(conn, aid, dt.datetime(2026, 3, 1, tzinfo=dt.timezone.utc), 0.0)
        await _insert_tracking(conn, aid, dt.datetime(2026, 3, 2, tzinfo=dt.timezone.utc), 2000.0)

    pool_equity = EQUITY_DIVISOR * 20_000_000.0
    res = await load_return_matrix(
        conn, [a20, a40], dt.date(2026, 3, 1), dt.date(2026, 3, 2), equity=pool_equity
    )
    r = {row["alpha_id"]: row["r"] for row in res.iter_rows(named=True)}
    assert r[a20] == pytest.approx(2000.0 / pool_equity)
    assert r[a40] == pytest.approx(2000.0 / (EQUITY_DIVISOR * 40_000_000.0))


@pytest.mark.asyncio
async def test_return_matrix_asof_ignores_newer_run(conn):
    user_id = await _create_user(conn, "u_asof_test")
    aid = await _create_alpha(conn, user_id, "a_asof")
    equity = 10_000.0

    t0 = dt.datetime(2026, 1, 1, 10, 0, tzinfo=dt.timezone.utc)
    t1 = dt.datetime(2026, 1, 5, 10, 0, tzinfo=dt.timezone.utc)
    asof = dt.datetime(2026, 1, 3, 0, 0, tzinfo=dt.timezone.utc)

    dates = ["2026-01-02", "2026-01-03"]
    anchor = dt.date(2026, 12, 31)
    run1 = await _create_run(conn, aid, trigger_type="os_validation", status="success", created_at=t0, anchor_date=anchor)
    await _create_backtest_info(conn, run1, aid, dates, [100.0, 200.0], anchor_date=anchor)

    run2 = await _create_run(conn, aid, trigger_type="os_validation", status="success", created_at=t1, anchor_date=anchor)
    await _create_backtest_info(conn, run2, aid, dates, [900.0, 900.0], anchor_date=anchor)

    res = await load_return_matrix(
        conn, [aid], dt.date(2026, 1, 1), dt.date(2026, 1, 10), equity=equity, asof=asof
    )
    assert res.height == 2
    assert "os_run_id" in res.columns
    assert res["os_run_id"].to_list() == [run1, run1]
    assert res["r"].to_list() == pytest.approx([100.0 / equity, 200.0 / equity])


@pytest.mark.asyncio
async def test_return_matrix_pinned_run_ids(conn):
    user_id = await _create_user(conn, "u_pinned_test")
    aid = await _create_alpha(conn, user_id, "a_pinned")
    equity = 10_000.0

    t0 = dt.datetime(2026, 1, 1, 10, 0, tzinfo=dt.timezone.utc)
    t1 = dt.datetime(2026, 1, 5, 10, 0, tzinfo=dt.timezone.utc)
    asof = dt.datetime(2026, 1, 10, 0, 0, tzinfo=dt.timezone.utc)

    dates = ["2026-01-02", "2026-01-03"]
    anchor = dt.date(2026, 12, 31)
    run1 = await _create_run(conn, aid, trigger_type="os_validation", status="success", created_at=t0, anchor_date=anchor)
    await _create_backtest_info(conn, run1, aid, dates, [100.0, 200.0], anchor_date=anchor)

    run2 = await _create_run(conn, aid, trigger_type="os_validation", status="success", created_at=t1, anchor_date=anchor)
    await _create_backtest_info(conn, run2, aid, dates, [900.0, 900.0], anchor_date=anchor)

    res = await load_return_matrix(
        conn, [aid], dt.date(2026, 1, 1), dt.date(2026, 1, 10), equity=equity, asof=asof, os_run_ids={aid: run1}
    )
    assert res.height == 2
    assert res["os_run_id"].to_list() == [run1, run1]
    assert res["r"].to_list() == pytest.approx([100.0 / equity, 200.0 / equity])


@pytest.mark.asyncio
async def test_return_matrix_tie_created_at_uses_id(conn):
    user_id = await _create_user(conn, "u_tie_test")
    aid = await _create_alpha(conn, user_id, "a_tie")
    equity = 10_000.0

    t0 = dt.datetime(2026, 1, 1, 10, 0, tzinfo=dt.timezone.utc)
    asof = dt.datetime(2026, 1, 2, 0, 0, tzinfo=dt.timezone.utc)

    dates = ["2026-01-02"]
    anchor = dt.date(2026, 12, 31)
    run1 = await _create_run(conn, aid, trigger_type="os_validation", status="success", created_at=t0, anchor_date=anchor)
    await _create_backtest_info(conn, run1, aid, dates, [100.0], anchor_date=anchor)

    run2 = await _create_run(conn, aid, trigger_type="os_validation", status="success", created_at=t0, anchor_date=anchor)
    await _create_backtest_info(conn, run2, aid, dates, [500.0], anchor_date=anchor)
    assert run2 > run1

    res = await load_return_matrix(
        conn, [aid], dt.date(2026, 1, 1), dt.date(2026, 1, 10), equity=equity, asof=asof
    )
    assert res.height == 1
    assert res["os_run_id"][0] == run2
    assert res["r"][0] == pytest.approx(500.0 / equity)

