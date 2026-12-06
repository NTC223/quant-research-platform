from __future__ import annotations

import datetime as dt
import json
from unittest.mock import MagicMock, patch

import pytest

from app.pool.mega_db import write_mega_day
from app.pool.stops import cusum_threshold
from app.services.universe_registry import pool_spec
from scripts.dev.pool_rerun_nights import (
    build_plan,
    compute_token,
    execute_rerun,
    format_plan,
    verify_night_build,
)


async def _seed_rerun_test_data(conn) -> dict[str, Any]:
    user_id = 99200
    aid1 = 99201
    aid2 = 99202

    await conn.execute(
        """
        INSERT INTO users (id, username, email, keycloak_id)
        VALUES ($1, 'u_rerun', 'u_rerun@example.com', 'kc_rerun')
        ON CONFLICT (id) DO NOTHING
        """,
        user_id,
    )

    await conn.execute(
        """
        INSERT INTO research.alpha (id, user_id, name, expression, settings)
        VALUES ($1, $3, 'rerun_a1', 'rank(close)', '{"universe": "TOP3000"}'),
               ($2, $3, 'rerun_a2', 'rank(volume)', '{"universe": "TOP3000"}')
        ON CONFLICT (id) DO NOTHING
        """,
        aid1,
        aid2,
        user_id,
    )

    old_h1 = 2.80
    old_h2 = 2.50
    delta1 = 0.075
    delta2 = 0.065
    await conn.execute(
        """
        INSERT INTO pool.member (
            alpha_id, mu, sigma, tuw_alpha, beta, mu0, sigma0, delta, h, use_residual, admitted_on
        )
        VALUES ($1, 0.0003, 0.004, 5.0, 0.0, 0.0003, 0.004, $3, $4, false, '2026-10-01'::date),
               ($2, 0.0002, 0.003, 5.0, 0.0, 0.0002, 0.003, $5, $6, false, '2026-10-01'::date)
        ON CONFLICT (alpha_id) DO UPDATE SET
            mu = EXCLUDED.mu, sigma = EXCLUDED.sigma, delta = EXCLUDED.delta,
            h = EXCLUDED.h, left_on = NULL, left_reason = NULL
        """,
        aid1,
        aid2,
        delta1,
        old_h1,
        delta2,
        old_h2,
    )

    d0_s = dt.date(2026, 10, 28)
    d0_t = dt.date(2026, 10, 29)
    d1_s = dt.date(2026, 10, 30)
    d1_t = dt.date(2026, 11, 2)
    d2_s = dt.date(2026, 11, 2)
    d2_t = dt.date(2026, 11, 3)
    d3_s = dt.date(2026, 11, 3)
    d3_t = dt.date(2026, 11, 4)

    d_prev_s = dt.date(2026, 10, 29)
    d_prev_t = dt.date(2026, 10, 30)

    await conn.execute(
        """
        INSERT INTO pool.night (session_d, trade_date, state, held)
        VALUES ($1, $2, 'closed', false),
               ($3, $4, 'closed', false),
               ($5, $6, 'closed', false),
               ($7, $8, 'closed', false),
               ($9, $10, 'open', false)
        ON CONFLICT (session_d) DO UPDATE SET state = EXCLUDED.state, held = EXCLUDED.held
        """,
        d0_s, d0_t,
        d_prev_s, d_prev_t,
        d1_s, d1_t,
        d2_s, d2_t,
        d3_s, d3_t,
    )

    await write_mega_day(
        conn,
        d0_t,
        {"method": "seed", "filled_zero_days": 0},
        {"AAPL": 10000.0, "MSFT": 20000.0},
    )

    b1_id = "test_build_1030"
    b2_id = "test_build_1102"
    asof_1 = dt.datetime(2026, 11, 2, 14, 0, tzinfo=dt.timezone.utc)
    asof_2 = dt.datetime(2026, 11, 3, 14, 0, tzinfo=dt.timezone.utc)

    await conn.execute(
        """
        INSERT INTO pool.night_run (session_d, run_no, kind, build_id, created_at)
        VALUES ($1, 1, 'finalize', $3, $4),
               ($2, 1, 'finalize', $5, $6)
        ON CONFLICT (session_d, run_no) DO UPDATE SET
            build_id = EXCLUDED.build_id, created_at = EXCLUDED.created_at
        """,
        d1_s, d2_s,
        b1_id, asof_1,
        b2_id, asof_2,
    )

    await conn.execute(
        """
        INSERT INTO pool.night_alpha (session_d, alpha_id)
        VALUES ($1, $3), ($1, $4),
               ($2, $3), ($2, $4)
        ON CONFLICT DO NOTHING
        """,
        d1_s, d2_s,
        aid1, aid2,
    )

    holdings_1_a1 = {"AAPL": 100000.0, "MSFT": -50000.0}
    holdings_1_a2 = {"AAPL": -30000.0, "MSFT": 80000.0}
    holdings_2_a1 = {"AAPL": 120000.0, "MSFT": -60000.0}
    holdings_2_a2 = {"AAPL": -40000.0, "MSFT": 90000.0}
    holdings_open = {"AAPL": 150000.0, "MSFT": -70000.0}

    await conn.execute(
        """
        INSERT INTO pool.alpha_target (alpha_id, trade_date, holdings, weight)
        VALUES ($1, $3, $5::jsonb, 0.5),
               ($2, $3, $6::jsonb, 0.5),
               ($1, $4, $7::jsonb, 0.6),
               ($2, $4, $8::jsonb, 0.4),
               ($1, $9, $10::jsonb, 0.7)
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET
            holdings = EXCLUDED.holdings, weight = EXCLUDED.weight
        """,
        aid1, aid2,
        d1_t, d2_t,
        json.dumps(holdings_1_a1), json.dumps(holdings_1_a2),
        json.dumps(holdings_2_a1), json.dumps(holdings_2_a2),
        d3_t, json.dumps(holdings_open),
    )

    await conn.execute(
        """
        INSERT INTO pool.alpha_tracking (alpha_id, trade_date, daily_pnl)
        VALUES ($1, $3, 100.0),
               ($2, $3, 200.0),
               ($1, $4, 150.0),
               ($2, $4, 250.0),
               ($1, $5, 300.0)
        ON CONFLICT (alpha_id, trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
        """,
        aid1, aid2,
        d1_s, d2_s, d3_s,
    )

    await conn.execute(
        """
        INSERT INTO pool.mega_alpha_run (trade_date, method, filled_zero_days)
        VALUES ($1, 'old_seed', 99), ($2, 'old_seed', 99)
        ON CONFLICT (trade_date) DO UPDATE SET method = EXCLUDED.method
        """,
        d1_t, d2_t,
    )
    await conn.execute(
        """
        INSERT INTO pool.mega_alpha_target (trade_date, security_id, target_dollar)
        VALUES ($1, 'OLD_SEC', 99999.0), ($2, 'OLD_SEC', 99999.0)
        """,
        d1_t, d2_t,
    )
    for td in [d1_t, d2_t]:
        await conn.execute(
            """
            INSERT INTO pool.mega_alpha_input (trade_date, alpha_id, os_run_id)
            VALUES ($1, $2, NULL)
            ON CONFLICT (trade_date, alpha_id) DO NOTHING
            """,
            td,
            aid1,
        )

    await conn.execute(
        """
        INSERT INTO pool.mega_alpha_tracking (trade_date, daily_pnl)
        VALUES ($1, 888.0), ($2, 999.0)
        ON CONFLICT (trade_date) DO UPDATE SET daily_pnl = EXCLUDED.daily_pnl
        """,
        d1_s,
        d2_s,
    )

    for sd, val in [(d1_s, 0.123), (d2_s, 0.456)]:
        await conn.execute(
            """
            INSERT INTO pool.alpha_cusum (alpha_id, trade_date, s)
            VALUES ($1, $2, $3)
            ON CONFLICT (alpha_id, trade_date) DO UPDATE SET s = EXCLUDED.s
            """,
            aid1,
            sd,
            val,
        )

    for sd, score in [(d1_s, 0.111), (d2_s, 0.222)]:
        await conn.execute(
            """
            INSERT INTO pool.alpha_ranking (alpha_id, session_d, rank_score, rank_status, backfilled_days)
            VALUES ($1, $2, $3, 'new', 0)
            ON CONFLICT (alpha_id, session_d) DO UPDATE SET rank_score = EXCLUDED.rank_score
            """,
            aid1,
            sd,
            score,
        )

    return {
        "user_id": user_id,
        "aid1": aid1,
        "aid2": aid2,
        "delta1": delta1,
        "delta2": delta2,
        "old_h1": old_h1,
        "old_h2": old_h2,
        "d1_s": d1_s,
        "d1_t": d1_t,
        "d2_s": d2_s,
        "d2_t": d2_t,
        "d3_s": d3_s,
        "d3_t": d3_t,
        "b1_id": b1_id,
        "b2_id": b2_id,
        "holdings_1_a1": holdings_1_a1,
        "holdings_1_a2": holdings_1_a2,
        "holdings_2_a1": holdings_2_a1,
        "holdings_2_a2": holdings_2_a2,
        "holdings_open": holdings_open,
    }


@pytest.mark.asyncio
async def test_plan_and_execute_pool_rerun_nights(conn):
    data = await _seed_rerun_test_data(conn)
    d1_s = data["d1_s"]
    d2_s = data["d2_s"]
    d1_t = data["d1_t"]
    d2_t = data["d2_t"]
    d3_s = data["d3_s"]
    d3_t = data["d3_t"]
    aid1 = data["aid1"]
    aid2 = data["aid2"]

    plan, token = await build_plan(conn, session_dates=[d1_s, d2_s])

    assert token == compute_token(plan)
    assert plan["session_dates"] == [d1_s.isoformat(), d2_s.isoformat()]
    assert plan["trade_dates"] == [d1_t.isoformat(), d2_t.isoformat()]

    counts = plan["deletion_counts"]
    assert counts["mega_alpha_run"] == 2
    assert counts["mega_alpha_target"] >= 2
    assert counts["mega_alpha_input"] >= 2
    assert counts["mega_alpha_tracking"] == 2
    assert counts["alpha_cusum"] == 2
    assert counts["alpha_ranking"] >= 2
    assert counts["alpha_target_weight_null"] >= 4

    arl0 = float(pool_spec().arl0_days)
    expected_new_h1 = cusum_threshold(data["delta1"], arl0)
    expected_new_h2 = cusum_threshold(data["delta2"], arl0)

    m1_update = next(m for m in plan["member_h_updates"] if m["alpha_id"] == aid1)
    m2_update = next(m for m in plan["member_h_updates"] if m["alpha_id"] == aid2)

    assert m1_update["old_h"] == pytest.approx(data["old_h1"])
    assert m1_update["new_h"] == pytest.approx(expected_new_h1)
    assert m2_update["old_h"] == pytest.approx(data["old_h2"])
    assert m2_update["new_h"] == pytest.approx(expected_new_h2)

    plan_text = format_plan(plan, token)
    assert token in plan_text
    assert "CONFIRM TOKEN:" in plan_text

    mock_returns = {"AAPL": 0.012, "MSFT": -0.008}
    with patch("app.pool.mega_cli.read_iceberg_returns", return_value=(mock_returns, None)):
        exec_res = await execute_rerun(conn, plan, token, confirm_token=token)

    assert exec_res["status"] == "success"
    assert len(exec_res["nights_executed"]) == 2

    mega_runs = await conn.fetch(
        "SELECT trade_date, method FROM pool.mega_alpha_run WHERE trade_date = ANY($1) ORDER BY trade_date",
        [d1_t, d2_t],
    )
    assert len(mega_runs) == 2
    assert all(r["method"] != "old_seed" for r in mega_runs)

    mega_targets = await conn.fetch(
        "SELECT DISTINCT security_id FROM pool.mega_alpha_target WHERE trade_date = ANY($1)",
        [d1_t, d2_t],
    )
    sec_ids = {r["security_id"] for r in mega_targets}
    assert "OLD_SEC" not in sec_ids
    assert ("AAPL" in sec_ids or "MSFT" in sec_ids)

    inputs = await conn.fetch(
        "SELECT trade_date, alpha_id FROM pool.mega_alpha_input WHERE trade_date = ANY($1)",
        [d1_t, d2_t],
    )
    assert len(inputs) >= 2

    tracking_rows = await conn.fetch(
        "SELECT trade_date, daily_pnl FROM pool.mega_alpha_tracking WHERE trade_date = ANY($1) ORDER BY trade_date",
        [d1_s, d2_s],
    )
    assert len(tracking_rows) == 2
    pnls = [float(r["daily_pnl"]) for r in tracking_rows]
    assert 888.0 not in pnls and 999.0 not in pnls

    ranks = await conn.fetch(
        "SELECT session_d, alpha_id, rank_score, rank_status FROM pool.alpha_ranking WHERE session_d = ANY($1)",
        [d1_s, d2_s],
    )
    assert len(ranks) >= 2
    assert all(r["rank_score"] not in (0.111, 0.222) for r in ranks)
    assert all(r["rank_status"] in ("new", "ranked") for r in ranks)

    t_d1_a1 = await conn.fetchrow(
        "SELECT holdings FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        aid1, d1_t,
    )
    t_d1_a2 = await conn.fetchrow(
        "SELECT holdings FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        aid2, d1_t,
    )
    t_d2_a1 = await conn.fetchrow(
        "SELECT holdings FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        aid1, d2_t,
    )
    t_d2_a2 = await conn.fetchrow(
        "SELECT holdings FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        aid2, d2_t,
    )

    assert json.loads(t_d1_a1["holdings"]) == data["holdings_1_a1"]
    assert json.loads(t_d1_a2["holdings"]) == data["holdings_1_a2"]
    assert json.loads(t_d2_a1["holdings"]) == data["holdings_2_a1"]
    assert json.loads(t_d2_a2["holdings"]) == data["holdings_2_a2"]

    track_1_a1 = await conn.fetchval(
        "SELECT daily_pnl FROM pool.alpha_tracking WHERE alpha_id = $1 AND trade_date = $2",
        aid1, d1_s,
    )
    track_1_a2 = await conn.fetchval(
        "SELECT daily_pnl FROM pool.alpha_tracking WHERE alpha_id = $1 AND trade_date = $2",
        aid2, d1_s,
    )
    assert float(track_1_a1) == 100.0
    assert float(track_1_a2) == 200.0

    night_open = await conn.fetchrow(
        "SELECT state, held FROM pool.night WHERE session_d = $1",
        d3_s,
    )
    assert night_open["state"] == "open"
    assert night_open["held"] is False

    target_open = await conn.fetchrow(
        "SELECT holdings, weight FROM pool.alpha_target WHERE alpha_id = $1 AND trade_date = $2",
        aid1, d3_t,
    )
    assert float(target_open["weight"]) == pytest.approx(0.7)
    assert json.loads(target_open["holdings"]) == data["holdings_open"]

    mega_run_open = await conn.fetchval(
        "SELECT count(*) FROM pool.mega_alpha_run WHERE trade_date = $1",
        d3_t,
    )
    assert mega_run_open == 0

    m1_after = await conn.fetchrow(
        "SELECT mu, sigma, delta, h FROM pool.member WHERE alpha_id = $1", aid1
    )
    m2_after = await conn.fetchrow(
        "SELECT mu, sigma, delta, h FROM pool.member WHERE alpha_id = $1", aid2
    )
    assert m1_after["h"] == pytest.approx(expected_new_h1)
    assert m2_after["h"] == pytest.approx(expected_new_h2)
    assert m1_after["mu"] == pytest.approx(0.0003)
    assert m1_after["delta"] == pytest.approx(data["delta1"])

    hist_1 = await conn.fetch(
        "SELECT h, delta FROM pool.stop_param_history WHERE alpha_id = $1 ORDER BY frozen_at DESC",
        aid1,
    )
    hist_2 = await conn.fetch(
        "SELECT h, delta FROM pool.stop_param_history WHERE alpha_id = $1 ORDER BY frozen_at DESC",
        aid2,
    )
    assert len(hist_1) >= 1
    assert hist_1[0]["h"] == pytest.approx(data["old_h1"])
    assert len(hist_2) >= 1
    assert hist_2[0]["h"] == pytest.approx(data["old_h2"])


@pytest.mark.asyncio
async def test_execute_token_mismatch_fails(conn):
    data = await _seed_rerun_test_data(conn)
    plan, token = await build_plan(conn, session_dates=[data["d1_s"], data["d2_s"]])

    with pytest.raises(ValueError, match="Token xác nhận không khớp"):
        await execute_rerun(conn, plan, token, confirm_token="wrong_token_12345")

    with pytest.raises(ValueError, match="yêu cầu --confirm-token"):
        await execute_rerun(conn, plan, token, confirm_token="")


def test_verify_night_build_helper():
    ok, msg = verify_night_build(None, "b_123")
    assert not ok
    assert "Không thể kết nối Iceberg catalog" in msg

    ok, msg = verify_night_build(MagicMock(), None)
    assert not ok
    assert "Đêm không có build_id" in msg

    mock_cat = MagicMock()
    with patch("pipelines.modeling.build_log.build_by_id") as mock_build_by_id:
        mock_row = MagicMock()
        mock_row.finished_at = dt.datetime(2026, 11, 2, 12, 0, tzinfo=dt.timezone.utc)
        mock_build_by_id.return_value = mock_row

        ok, msg = verify_night_build(mock_cat, "valid_build")
        assert ok
        assert "Hợp lệ" in msg
