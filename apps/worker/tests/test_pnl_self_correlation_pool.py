import datetime as dt
import json
from unittest import mock
import pytest
import polars as pl

from app.db.pnl import load_self_correlation_pool

WINDOW = (dt.date(2020, 1, 1), dt.date(2024, 1, 1))


def _row(alpha_id, alpha_name, universe, sharpe, returns, turnover, fitness, margin, dates, values):
    return {
        "alpha_id": alpha_id, "alpha_name": alpha_name, "universe": universe,
        "daily_returns": json.dumps({"dates": dates, "values": values}),
        "sharpe": sharpe, "returns": returns, "turnover": turnover,
        "fitness": fitness, "margin": margin,
    }


@pytest.mark.asyncio
async def test_returns_one_dict_per_pool_alpha_with_parsed_pnl():
    conn = mock.AsyncMock()
    conn.fetch.return_value = [
        _row(11, "anonymous", "TOP1000", 1.41, 0.1139, 0.1888, 1.10, 0.001206,
             ["2021-01-01", "2021-01-02"], [100.0, 200.0]),
    ]

    pool = await load_self_correlation_pool(
        conn, user_id=7, exclude_alpha_id=99, window=WINDOW,
    )

    assert len(pool) == 1
    row = pool[0]
    assert row["alpha_id"] == 11
    assert row["alpha_name"] == "anonymous"
    assert row["universe"] == "TOP1000"
    assert row["sharpe"] == 1.41
    assert isinstance(row["pnl"], pl.DataFrame)
    assert row["pnl"]["pnl"].to_list() == [100.0, 200.0]


@pytest.mark.asyncio
async def test_query_excludes_candidate_version_and_scopes_to_user():
    conn = mock.AsyncMock()
    conn.fetch.return_value = []

    await load_self_correlation_pool(conn, user_id=7, exclude_alpha_id=99, window=WINDOW)

    assert conn.fetch.call_count == 1
    sql, user_id_arg, exclude_arg = conn.fetch.call_args[0]
    assert "a.user_id = $1" in sql
    assert "a.id != $2" in sql
    assert "daily_returns is not null" in sql.lower() or "daily_returns IS NOT NULL" in sql
    assert user_id_arg == 7
    assert exclude_arg == 99


@pytest.mark.asyncio
async def test_pool_filters_on_submitted_at_and_pinned_run():
    conn = mock.AsyncMock()
    conn.fetch.return_value = []

    await load_self_correlation_pool(conn, user_id=7, exclude_alpha_id=99, window=WINDOW)

    sql = conn.fetch.call_args[0][0].lower()
    assert "sub.submitted_at is not null" in sql
    assert "sub.is_run_id" in sql
    assert "'validating'" not in sql
    assert "lateral" not in sql
    assert "order by" not in sql


@pytest.mark.asyncio
async def test_empty_pool_returns_empty_list():
    conn = mock.AsyncMock()
    conn.fetch.return_value = []
    pool = await load_self_correlation_pool(conn, user_id=7, exclude_alpha_id=99, window=WINDOW)
    assert pool == []


@pytest.mark.asyncio
async def test_pnl_window_clipping_and_deduplication():
    conn = mock.AsyncMock()
    conn.fetch.return_value = [
        _row(12, "clipped", "TOP1000", 2.0, None, None, None, None,
             ["2019-12-31", "2021-01-01", "2021-01-01", "2024-01-01", "2024-01-02"],
             [50.0, 100.0, 150.0, 200.0, 250.0]),
    ]
    pool = await load_self_correlation_pool(
        conn, user_id=7, exclude_alpha_id=99, window=WINDOW,
    )
    assert len(pool) == 1
    row = pool[0]
    assert row["returns"] is None
    assert row["turnover"] is None
    assert row["fitness"] is None
    assert row["margin"] is None
    assert row["pnl"]["pnl"].to_list() == [150.0, 200.0]
    assert row["pnl"]["date"].to_list() == [dt.date(2021, 1, 1), dt.date(2024, 1, 1)]


@pytest.mark.asyncio
async def test_empty_daily_returns_returns_empty_df():
    conn = mock.AsyncMock()
    conn.fetch.return_value = [
        _row(13, "empty_pnl", "TOP1000", 1.0, 0.1, 0.2, 0.3, 0.4, [], []),
    ]
    pool = await load_self_correlation_pool(
        conn, user_id=7, exclude_alpha_id=99, window=WINDOW,
    )
    assert len(pool) == 1
    assert pool[0]["pnl"].is_empty()
    assert pool[0]["pnl"].schema == {"date": pl.Date, "pnl": pl.Float64}

