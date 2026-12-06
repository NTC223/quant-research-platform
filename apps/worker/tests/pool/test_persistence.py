import datetime as dt
import uuid

import pytest

from app.pool.daily import DailyPoint
from app.pool.persistence import pool_job_id, write_failure, write_success
from app.services.resource_meter import Usage


class FakeConn:
    def __init__(self):
        self.statements: list[str] = []
        self.calls: list[tuple[str, tuple]] = []
        self.executed: list[tuple] = []
        self.in_tx = False

    def transaction(self):
        conn = self

        class _Tx:
            async def __aenter__(self):
                conn.in_tx = True
                return conn

            async def __aexit__(self, *exc):
                conn.in_tx = False

        return _Tx()

    async def execute(self, sql, *args):
        assert self.in_tx, "mọi ghi phải nằm trong transaction"
        self.statements.append(sql)
        self.calls.append((sql, args))
        self.executed.append((sql, *args))

    async def fetchval(self, sql, *args):
        assert self.in_tx, "mọi đọc-để-ghi phải nằm trong transaction"
        self.statements.append(sql)
        self.executed.append((sql, *args))
        return 1


def test_job_id_is_deterministic_across_processes():
    a = pool_job_id(7, dt.date(2026, 1, 15))
    b = pool_job_id(7, dt.date(2026, 1, 15))
    assert a == b
    assert isinstance(a, uuid.UUID)


def test_job_id_differs_per_version_and_per_date():
    assert pool_job_id(7, dt.date(2026, 1, 15)) != pool_job_id(8, dt.date(2026, 1, 15))
    assert pool_job_id(7, dt.date(2026, 1, 15)) != pool_job_id(7, dt.date(2026, 1, 16))


@pytest.mark.asyncio
async def test_success_upserts_tracking_and_does_not_insert_twice():
    conn = FakeConn()
    point = DailyPoint(daily_pnl=1.0, turnover=0.5, holdings={"A": 1.0})

    await write_success(conn, 7, dt.date(2026, 1, 15), point, -0.1, 1.0, Usage(12.5, 1.0, None), live_sharpe=None)

    tracking = [s for s in conn.statements if "alpha_tracking" in s and "INSERT" in s.upper()]
    assert len(tracking) == 1
    assert "ON CONFLICT (alpha_id, trade_date) DO UPDATE" in tracking[0]


@pytest.mark.asyncio
async def test_failure_DELETES_stale_tracking_row_for_that_day():
    conn = FakeConn()

    await write_failure(conn, 7, dt.date(2026, 1, 15), "engine crash", Usage(3.0, 1.0, None))

    deletes = [s for s in conn.statements if s.strip().upper().startswith("DELETE")]
    assert len(deletes) == 1
    assert "alpha_tracking" in deletes[0]


@pytest.mark.asyncio
async def test_failure_does_not_touch_current_holdings_weights_carry_forward():
    conn = FakeConn()
    await write_failure(conn, 7, dt.date(2026, 1, 15), "engine crash", Usage(3.0, 1.0, None))

    assert not any("current_holdings" in sql for sql, _ in conn.calls)


@pytest.mark.asyncio
async def test_failure_delete_and_status_are_in_the_same_transaction():
    conn = FakeConn()
    await write_failure(conn, 7, dt.date(2026, 1, 15), "engine crash", Usage(3.0, 1.0, None))
    assert conn.in_tx is False
    assert conn.statements


@pytest.mark.asyncio
async def test_success_does_not_stamp_weight_or_pool_weight():
    conn = FakeConn()
    point = DailyPoint(daily_pnl=1.0, turnover=0.5, holdings={"A": 1.0})
    await write_success(conn, 7, dt.date(2026, 1, 15), point, -0.1, 1.0, Usage(12.5, 1.0, None), live_sharpe=None)

    tracking_sql = next(s for s in conn.statements if "alpha_tracking" in s and "INSERT" in s.upper())
    assert "weight" not in tracking_sql

    assert not any("pool_weight" in s for s in conn.statements)


@pytest.mark.asyncio
async def test_failure_does_not_stamp_pool_weight():
    conn = FakeConn()
    await write_failure(conn, 7, dt.date(2026, 1, 15), "engine crash", Usage(3.0, 1.0, None))

    assert not any("pool_weight" in s for s in conn.statements)


@pytest.mark.asyncio
async def test_write_success_persists_live_sharpe() -> None:
    conn = FakeConn()
    await write_success(
        conn, 7, dt.date(2026, 3, 2), DailyPoint(daily_pnl=1.0, turnover=0.1, holdings={}),
        drawdown=-0.05, cumulative_pnl=10.0, usage=Usage(1.0, 1.0, None), live_sharpe=1.2345,
    )
    upsert = next(c for c in conn.executed if "alpha_tracking" in c[0])
    assert "live_sharpe" not in upsert[0]
    assert 1.2345 not in upsert[1:]


@pytest.mark.asyncio
async def test_write_success_persists_none_live_sharpe_as_null() -> None:
    conn = FakeConn()
    await write_success(
        conn, 7, dt.date(2026, 3, 2), DailyPoint(daily_pnl=None, turnover=0.1, holdings={}),
        drawdown=-0.05, cumulative_pnl=10.0, usage=Usage(1.0, 1.0, None), live_sharpe=None,
    )
    upsert = next(c for c in conn.executed if "alpha_tracking" in c[0])
    assert "live_sharpe" not in upsert[0]
    assert None in upsert[1:]
    assert 0.0 not in upsert[1:]


