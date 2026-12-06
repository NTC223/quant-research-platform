from unittest import mock

import pytest

from app.consumer_k8s import SimulationConsumer


def _sample_event(simulation_id: str = "999") -> dict:
    return {
        "simulation_id": simulation_id,
        "data": {"alpha_id": 1, "artifact": {}, "settings": {}},
    }


def _consumer() -> SimulationConsumer:
    consumer = SimulationConsumer()
    consumer._redis = mock.AsyncMock()
    consumer._redis.acquire_lock = mock.AsyncMock(return_value=True)
    consumer._producer = mock.AsyncMock()
    consumer._backtest_service = mock.AsyncMock()
    return consumer


@pytest.mark.asyncio
@mock.patch("app.consumer_k8s.get_conn")
@mock.patch("app.consumer_k8s.fail_active_run", new_callable=mock.AsyncMock)
@mock.patch("app.consumer_k8s.claim_run", new_callable=mock.AsyncMock, return_value=False)
async def test_redelivered_message_of_finished_run_is_skipped(mock_claim, mock_fail_run, mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    consumer = _consumer()
    await consumer._handle_simulation_created(_sample_event("86"))

    assert mock_claim.await_args[0][1] == 86
    consumer._backtest_service.execute.assert_not_awaited()
    mock_fail_run.assert_not_awaited()
    consumer._redis.set_job_status.assert_not_awaited()
    consumer._redis.set_job_progress.assert_not_awaited()
    consumer._producer.send_and_wait.assert_not_awaited()
    consumer._redis.release_lock.assert_awaited_with("86")


@pytest.mark.asyncio
@mock.patch("app.consumer_k8s.get_conn")
@mock.patch("app.consumer_k8s.claim_run", new_callable=mock.AsyncMock, return_value=True)
async def test_claim_written_before_redis_running(mock_claim, mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    order = []
    mock_claim.side_effect = lambda *_: order.append("postgres") or True

    consumer = _consumer()

    async def _set_status(_sim, status):
        order.append(f"redis:{status}")

    consumer._redis.set_job_status = mock.AsyncMock(side_effect=_set_status)
    consumer._backtest_service.execute = mock.AsyncMock(return_value={"sharpe": 1.0})

    await consumer._handle_simulation_created(_sample_event("87"))

    assert order[:2] == ["postgres", "redis:running"]
