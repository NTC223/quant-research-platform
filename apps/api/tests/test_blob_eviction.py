import json
from datetime import datetime
import pytest

from app.workers.blob_eviction_job import evict_blobs
from app.db.run_result import RunResultRow as BacktestInfoRow
from app.crud.simulation import to_result_response_dict


class FakeConn:
    def __init__(self, rows):
        self._rows = rows
        self.executed: list[tuple[str, tuple]] = []

    async def fetch(self, sql, *args):
        self.executed.append((sql, args))
        return self._rows

    async def execute(self, sql, *args):
        self.executed.append((sql, args))
        return "UPDATE %d" % len(self._rows)


class FakeSink:
    def __init__(self):
        self.writes: list[tuple] = []

    def table_name(self, parent, year, month):
        return f"curated.fake_{parent}"

    def write(self, parent_table, rows, columns, year, month):
        self.writes.append((parent_table, rows, columns, year, month))
        return sum(len(str(r)) for r in rows)


class FakeFailingSink:
    def table_name(self, parent, year, month):
        return f"curated.fake_{parent}"

    def write(self, parent_table, rows, columns, year, month):
        raise RuntimeError("simulated Iceberg write failure")


def _row(id_, created_at):
    return {
        "run_id": id_, "id": id_, "equity_curve": [1.0], "daily_returns": [0.1], "positions": {},
        "created_at": created_at,
    }


@pytest.mark.asyncio
async def test_evict_only_touches_manual_runs():
    conn = FakeConn([_row(1, datetime(2026, 1, 15))])
    sink = FakeSink()

    await evict_blobs(conn, older_than_days=90, batch=100, dry_run=False, sink=sink)

    select_sql = conn.executed[0][0]
    assert "trigger_type = 'manual'" in select_sql
    assert "os_validation" not in select_sql
    assert "schedule" not in select_sql


@pytest.mark.asyncio
async def test_dry_run_never_writes():
    conn = FakeConn([_row(1, datetime(2026, 1, 15))])
    sink = FakeSink()

    result = await evict_blobs(conn, older_than_days=90, batch=100, dry_run=True, sink=sink)

    assert result.dry_run is True
    assert result.rows_evicted == 0
    assert all("UPDATE" not in sql.upper() for sql, _ in conn.executed)
    assert sink.writes == []


@pytest.mark.asyncio
async def test_evict_nulls_exactly_three_blob_columns_and_keeps_the_row():
    conn = FakeConn([_row(7, datetime(2026, 1, 15))])
    sink = FakeSink()

    await evict_blobs(conn, older_than_days=90, batch=100, dry_run=False, sink=sink)

    update_sql = next(sql for sql, _ in conn.executed if sql.strip().upper().startswith("UPDATE"))
    assert "positions = NULL" in update_sql
    assert "daily_returns" not in update_sql
    assert "equity_curve" not in update_sql
    assert "DELETE" not in update_sql.upper()
    assert "is_gate = NULL" not in update_sql
    assert "settings_resolved = NULL" not in update_sql


@pytest.mark.asyncio
async def test_evict_exports_to_iceberg_before_nulling():
    conn = FakeConn([_row(7, datetime(2026, 1, 15))])
    sink = FakeSink()

    await evict_blobs(conn, older_than_days=90, batch=100, dry_run=False, sink=sink)

    assert len(sink.writes) == 1
    parent_table, rows, columns, year, month = sink.writes[0]
    assert parent_table == "backtest_blobs"
    assert year == 2026 and month == 1
    assert "positions" in columns and "daily_returns" not in columns and "equity_curve" not in columns


@pytest.mark.asyncio
async def test_eviction_keeps_daily_returns(conn):
    sink = FakeSink()

    user_id = await conn.fetchval(
        "INSERT INTO users (email, username) VALUES ('evict_test@example.com', 'evict_user') RETURNING id"
    )
    alpha_id = await conn.fetchval(
        "INSERT INTO research.alpha (user_id, name, expression, settings) VALUES ($1, 'evict_alpha', 'close', '{}') RETURNING id",
        user_id,
    )
    run_all = await conn.fetchval(
        "INSERT INTO alpha_runs (alpha_id, trigger_type, status, created_at) "
        "VALUES ($1, 'manual', 'success', NOW() - INTERVAL '100 days') RETURNING id",
        alpha_id,
    )
    await conn.execute(
        "INSERT INTO research.run_result (run_id, daily_returns, positions) "
        "VALUES ($1, $2::jsonb, $3::jsonb)",
        run_all, json.dumps([0.01, 0.02]), json.dumps({"AAPL": 10}),
    )

    run_ret_only = await conn.fetchval(
        "INSERT INTO alpha_runs (alpha_id, trigger_type, status, created_at) "
        "VALUES ($1, 'manual', 'success', NOW() - INTERVAL '100 days') RETURNING id",
        alpha_id,
    )
    await conn.execute(
        "INSERT INTO research.run_result (run_id, daily_returns, positions) "
        "VALUES ($1, $2::jsonb, NULL)",
        run_ret_only, json.dumps([0.03, 0.04]),
    )

    res = await evict_blobs(conn, older_than_days=90, batch=100, dry_run=False, sink=sink)

    assert res.rows_scanned == 1
    assert res.rows_evicted == 1

    row_all = await conn.fetchrow(
        "SELECT daily_returns, positions FROM research.run_result WHERE run_id = $1",
        run_all,
    )
    assert row_all["positions"] is None
    assert (json.loads(row_all["daily_returns"]) if isinstance(row_all["daily_returns"], str) else row_all["daily_returns"]) == [0.01, 0.02]

    row_ret = await conn.fetchrow(
        "SELECT daily_returns, positions FROM research.run_result WHERE run_id = $1",
        run_ret_only,
    )
    assert row_ret["positions"] is None
    assert (json.loads(row_ret["daily_returns"]) if isinstance(row_ret["daily_returns"], str) else row_ret["daily_returns"]) == [0.03, 0.04]


@pytest.mark.asyncio
async def test_evict_does_not_null_when_export_fails():
    conn = FakeConn([_row(7, datetime(2026, 1, 15))])
    sink = FakeFailingSink()

    with pytest.raises(RuntimeError, match="simulated Iceberg write failure"):
        await evict_blobs(conn, older_than_days=90, batch=100, dry_run=False, sink=sink)

    assert all("UPDATE" not in sql.upper() for sql, _ in conn.executed)


@pytest.mark.asyncio
async def test_evict_groups_export_by_month_when_batch_spans_multiple_months():
    conn = FakeConn([_row(1, datetime(2026, 1, 15)), _row(2, datetime(2026, 2, 20))])
    sink = FakeSink()

    await evict_blobs(conn, older_than_days=90, batch=100, dry_run=False, sink=sink)

    assert len(sink.writes) == 2
    months = sorted((year, month) for _, _, _, year, month in sink.writes)
    assert months == [(2026, 1), (2026, 2)]


def test_result_response_survives_evicted_blobs():
    row = BacktestInfoRow(
        run_id=1, created_at=datetime.now(),
        values={
            "sharpe": 1.0, "returns": 0.1, "volatility": 0.1, "turnover": 0.1,
            "mdd": -0.1, "hitrate": 0.5, "margin": 0.1, "profit": 100.0,
            "daily_returns": None, "positions": None,
        }
    )

    out = to_result_response_dict(row)

    assert out["equity_curve"] is None
    assert out["daily_returns"] is None
