import datetime as dt
from unittest import mock
import pytest
import polars as pl

from app.consumer import SimulationConsumer


def _event(commit=True):
    return {
        "event_type": "self_correlation.requested",
        "run_id": 42, "alpha_id": 7, "commit": commit, "request_id": "req-1",
        "requested_by": 1,
        "candidate": {"sharpe": 1.4, "universe": "TOP1000", "anchor_date": "2024-06-01"},
    }


@pytest.mark.asyncio
@mock.patch("app.consumer.get_universe")
@mock.patch("app.consumer.load_self_correlation_pool")
@mock.patch("app.consumer.load_pnl_series")
@mock.patch("app.consumer.get_conn")
async def test_writes_all_8_columns_regardless_of_commit(
    mock_get_conn, mock_load_pnl, mock_load_pool, mock_get_universe,
):
    conn = mock.AsyncMock()
    conn.fetchrow = mock.AsyncMock(return_value={"self_correlation_checked_at": None})
    conn.execute = mock.AsyncMock()
    conn.transaction = mock.MagicMock()
    conn.transaction.return_value.__aenter__ = mock.AsyncMock()
    conn.transaction.return_value.__aexit__ = mock.AsyncMock(return_value=False)
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    mock_load_pnl.return_value = pl.DataFrame({
        "date": [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(300)],
        "pnl": [1.0] * 300,
    })
    mock_load_pool.return_value = []
    mock_get_universe.return_value = mock.Mock(
        corr_threshold=0.70, corr_window_years=4, corr_sharpe_margin=1.1,
    )

    consumer = SimulationConsumer()
    await consumer._handle_self_correlation(_event(commit=False))

    conn.fetchval.assert_awaited_once()
    sql, params = conn.fetchval.await_args[0][0], conn.fetchval.await_args[0][1:]
    assert "self_correlation_check" in sql
    assert "max_corr" in sql
    assert "request_id" in sql
    conn.execute.assert_not_awaited()


@pytest.mark.asyncio
@mock.patch("app.consumer.get_universe")
@mock.patch("app.consumer.load_self_correlation_pool")
@mock.patch("app.consumer.load_pnl_series")
@mock.patch("app.consumer.get_conn")
async def test_commit_true_also_writes_is_gate(
    mock_get_conn, mock_load_pnl, mock_load_pool, mock_get_universe,
):
    conn = mock.AsyncMock()
    conn.fetchrow = mock.AsyncMock(return_value={"is_gate": []})
    conn.execute = mock.AsyncMock()
    conn.transaction = mock.MagicMock()
    conn.transaction.return_value.__aenter__ = mock.AsyncMock()
    conn.transaction.return_value.__aexit__ = mock.AsyncMock(return_value=False)
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    mock_load_pnl.return_value = pl.DataFrame({
        "date": [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(300)],
        "pnl": [1.0] * 300,
    })
    mock_load_pool.return_value = []
    mock_get_universe.return_value = mock.Mock(
        corr_threshold=0.70, corr_window_years=4, corr_sharpe_margin=1.1,
    )

    consumer = SimulationConsumer()
    await consumer._handle_self_correlation(_event(commit=True))

    conn.fetchval.assert_awaited_once()
    sql_sc = conn.fetchval.await_args[0][0]
    assert "self_correlation_check" in sql_sc

    conn.execute.assert_awaited_once()
    sql = conn.execute.await_args[0][0]
    assert "is_gate = " in sql
    assert "is_gate_pass" not in sql


@pytest.mark.asyncio
@mock.patch("app.consumer.load_pnl_series")
@mock.patch("app.consumer.get_conn")
async def test_runtime_error_still_writes_request_id_and_error(mock_get_conn, mock_load_pnl):
    conn = mock.AsyncMock()
    conn.fetchrow = mock.AsyncMock(return_value={"is_gate": []})
    conn.execute = mock.AsyncMock()
    conn.transaction = mock.MagicMock()
    conn.transaction.return_value.__aenter__ = mock.AsyncMock()
    conn.transaction.return_value.__aexit__ = mock.AsyncMock(return_value=False)
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)
    mock_load_pnl.side_effect = RuntimeError("db down")

    consumer = SimulationConsumer()
    await consumer._handle_self_correlation(_event(commit=True))

    conn.fetchval.assert_awaited_once()
    sql_sc, params_sc = conn.fetchval.await_args[0][0], conn.fetchval.await_args[0][1:]
    assert "self_correlation_check" in sql_sc
    assert any(p and "db down" in str(p) for p in params_sc)

    conn.execute.assert_awaited_once()
    sql, params = conn.execute.await_args[0][0], conn.execute.await_args[0][1:]
    assert "update research.run_result set is_gate" in sql
    assert "FAIL" in str(params)


def test_process_message_routes_self_correlation_requested():
    import inspect
    src = inspect.getsource(SimulationConsumer._process_message)
    assert '"self_correlation.requested"' in src
    assert "_handle_self_correlation" in src


def test_self_correlation_topic_in_subscribed_topics():
    import inspect
    src = inspect.getsource(SimulationConsumer.start)
    assert "kafka_topic_self_correlation_jobs" in src


@pytest.mark.asyncio
@mock.patch("app.consumer.evaluate_self_correlation")
@mock.patch("app.consumer.get_universe")
@mock.patch("app.consumer.load_self_correlation_pool")
@mock.patch("app.consumer.load_pnl_series")
@mock.patch("app.consumer.get_conn")
async def test_consumer_uses_self_corr_window(
    mock_get_conn, mock_load_pnl, mock_load_pool, mock_get_universe, mock_eval,
):
    conn = mock.AsyncMock()
    conn.fetchrow = mock.AsyncMock(return_value={"self_correlation_checked_at": None})
    conn.transaction = mock.MagicMock()
    conn.transaction.return_value.__aenter__ = mock.AsyncMock()
    conn.transaction.return_value.__aexit__ = mock.AsyncMock(return_value=False)
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)
    mock_load_pnl.return_value = pl.DataFrame({
        "date": [dt.date(2018, 1, 1) + dt.timedelta(days=i) for i in range(1500)],
        "pnl": [float(i % 3) for i in range(1500)],
    })
    mock_load_pool.return_value = []
    mock_get_universe.return_value = mock.Mock(
        corr_threshold=0.70, corr_window_years=4, corr_sharpe_margin=1.1,
    )
    mock_eval.side_effect = RuntimeError("stop after capturing window")

    await SimulationConsumer()._handle_self_correlation(_event(commit=False))

    expected = (dt.date(2017, 12, 31), dt.date(2021, 12, 31))
    assert mock_load_pool.await_args.kwargs["window"] == expected
    assert mock_eval.call_args[0][3] == expected
