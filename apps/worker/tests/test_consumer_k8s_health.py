import asyncio
from unittest import mock

import pytest

from app.consumer_k8s import SimulationConsumer
from app.services.isolated import SimulationOutOfMemoryError, SimulationTimeoutError
from app.services.resource_meter import Usage

USAGE = Usage(4.0, 2.0, 1024.0)


def _sample_event(simulation_id: str = "999") -> dict:
    return {
        "simulation_id": simulation_id,
        "data": {"alpha_id": 1, "artifact": {}, "settings": {}},
    }


def _consumer(execute_outcome=None) -> SimulationConsumer:
    consumer = SimulationConsumer()
    consumer._redis = mock.AsyncMock()
    consumer._redis.acquire_lock = mock.AsyncMock(return_value=True)
    consumer._producer = mock.AsyncMock()
    consumer._backtest_service = mock.AsyncMock()

    async def _execute(*, simulation_id, artifact, settings, progress_callback=None, meter=None):
        meter.add(USAGE)
        if execute_outcome is not None:
            raise execute_outcome
        return {"sharpe": 1.0}

    consumer._backtest_service.execute = mock.AsyncMock(side_effect=_execute)
    return consumer


def _wire_conn(mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)
    return conn


def _completed_published(consumer) -> bool:
    return any(
        c.kwargs.get("value", {}).get("event_type") == "simulation.completed"
        for c in consumer._producer.send_and_wait.await_args_list
    )


@pytest.mark.asyncio
@mock.patch("app.consumer_k8s.record_health_safely", new_callable=mock.AsyncMock)
@mock.patch("app.consumer_k8s.get_conn")
@mock.patch("app.consumer_k8s.claim_run", new_callable=mock.AsyncMock, return_value=True)
async def test_success_writes_success_health(mock_claim, mock_get_conn, rec):
    _wire_conn(mock_get_conn)
    consumer = _consumer()

    await consumer._handle_simulation_created(_sample_event("101"))

    rec.assert_awaited_once_with(101, USAGE, "success")
    assert _completed_published(consumer)


@pytest.mark.asyncio
@mock.patch("app.consumer_k8s.record_health_safely", new_callable=mock.AsyncMock)
@mock.patch("app.consumer_k8s.fail_active_run", new_callable=mock.AsyncMock, return_value=True)
@mock.patch("app.consumer_k8s.get_conn")
@mock.patch("app.consumer_k8s.claim_run", new_callable=mock.AsyncMock, return_value=True)
async def test_oom_writes_oom(mock_claim, mock_get_conn, mock_fail, rec):
    _wire_conn(mock_get_conn)
    consumer = _consumer(SimulationOutOfMemoryError("killed"))

    await consumer._handle_simulation_created(_sample_event("102"))

    mock_fail.assert_awaited_once()
    rec.assert_awaited_once_with(102, USAGE, "oom")


@pytest.mark.asyncio
@mock.patch("app.consumer_k8s.record_health_safely", new_callable=mock.AsyncMock)
@mock.patch("app.consumer_k8s.fail_active_run", new_callable=mock.AsyncMock, return_value=True)
@mock.patch("app.consumer_k8s.get_conn")
@mock.patch("app.consumer_k8s.claim_run", new_callable=mock.AsyncMock, return_value=True)
async def test_timeout_writes_timeout(mock_claim, mock_get_conn, mock_fail, rec):
    _wire_conn(mock_get_conn)
    consumer = _consumer(SimulationTimeoutError("too slow"))

    await consumer._handle_simulation_created(_sample_event("103"))

    mock_fail.assert_awaited_once()
    rec.assert_awaited_once_with(103, USAGE, "timeout")


@pytest.mark.asyncio
@mock.patch("app.consumer_k8s.record_health_safely", new_callable=mock.AsyncMock)
@mock.patch("app.consumer_k8s.fail_active_run", new_callable=mock.AsyncMock, return_value=True)
@mock.patch("app.consumer_k8s.get_conn")
@mock.patch("app.consumer_k8s.claim_run", new_callable=mock.AsyncMock, return_value=True)
async def test_cancelled_job_writes_cancelled(mock_claim, mock_get_conn, mock_fail, rec):
    _wire_conn(mock_get_conn)
    consumer = _consumer(asyncio.CancelledError())

    with pytest.raises(asyncio.CancelledError):
        await consumer._handle_simulation_created(_sample_event("104"))

    mock_fail.assert_awaited_once()
    rec.assert_awaited_once_with(104, USAGE, "cancelled")
    consumer._redis.release_lock.assert_awaited_with("104")


@pytest.mark.asyncio
@mock.patch("app.db.health.get_conn", side_effect=RuntimeError("health db down"))
@mock.patch("app.consumer_k8s.fail_active_run", new_callable=mock.AsyncMock, return_value=True)
@mock.patch("app.consumer_k8s.get_conn")
@mock.patch("app.consumer_k8s.claim_run", new_callable=mock.AsyncMock, return_value=True)
async def test_health_write_error_does_not_fail_run(mock_claim, mock_get_conn, mock_fail, mock_health_conn):
    _wire_conn(mock_get_conn)
    consumer = _consumer()

    await consumer._handle_simulation_created(_sample_event("105"))

    assert mock_health_conn.called
    mock_fail.assert_not_awaited()
    assert _completed_published(consumer)
    consumer._redis.release_lock.assert_awaited_with("105")


@pytest.mark.asyncio
@mock.patch("app.consumer_k8s.record_health_safely", new_callable=mock.AsyncMock)
@mock.patch("app.consumer_k8s.get_conn")
@mock.patch("app.consumer_k8s.claim_run", new_callable=mock.AsyncMock, return_value=False)
async def test_redelivered_finished_run_writes_nothing(mock_claim, mock_get_conn, rec):
    _wire_conn(mock_get_conn)
    consumer = _consumer()

    await consumer._handle_simulation_created(_sample_event("106"))

    consumer._backtest_service.execute.assert_not_awaited()
    rec.assert_not_awaited()
