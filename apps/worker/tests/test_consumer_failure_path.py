import asyncio
from unittest import mock
import pytest

from app.consumer import SimulationConsumer
from app.services.redis_state import RedisState


def _sample_event(simulation_id: str = "999") -> dict:
    return {
        "simulation_id": simulation_id,
        "data": {
            "alpha_id": 1,
            "artifact": {},
            "settings": {},
        },
    }


@pytest.mark.asyncio
async def test_release_lock_tolerates_closed_client():
    state = RedisState()
    state._client = None
    await state.release_lock("test-lock-id")


@pytest.mark.asyncio
@mock.patch("app.consumer.get_conn")
@mock.patch("app.consumer.fail_active_run", new_callable=mock.AsyncMock, return_value=True)
@mock.patch("app.consumer.claim_run", new_callable=mock.AsyncMock, return_value=True)
async def test_failure_writes_postgres_even_if_redis_closed(mock_claim, mock_fail_run, mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    consumer = SimulationConsumer()
    redis_mock = mock.AsyncMock()
    redis_mock.acquire_lock = mock.AsyncMock(return_value=True)
    redis_mock.set_job_status = mock.AsyncMock(side_effect=RuntimeError("Redis connection closed"))
    redis_mock.release_lock = mock.AsyncMock(side_effect=RuntimeError("Redis client is None"))
    consumer._redis = redis_mock

    consumer._producer = mock.AsyncMock()
    consumer._backtest_service = mock.AsyncMock()
    consumer._backtest_service.execute = mock.AsyncMock(side_effect=ValueError("Execution crashed"))

    await consumer._handle_simulation_created(_sample_event("101"))

    assert mock_fail_run.await_count == 1
    _conn, run_id, error_msg = mock_fail_run.await_args[0]
    assert run_id == 101
    assert "Redis connection closed" in error_msg


@pytest.mark.asyncio
@mock.patch("app.consumer.get_conn")
@mock.patch("app.consumer.fail_active_run", new_callable=mock.AsyncMock, return_value=True)
@mock.patch("app.consumer.claim_run", new_callable=mock.AsyncMock, return_value=True)
async def test_cancel_during_job_marks_failed_and_reraises(mock_claim, mock_fail_run, mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    consumer = SimulationConsumer()
    consumer._redis = mock.AsyncMock()
    consumer._redis.acquire_lock = mock.AsyncMock(return_value=True)
    consumer._redis.set_job_status = mock.AsyncMock()
    consumer._redis.set_job_progress = mock.AsyncMock()
    consumer._redis.release_lock = mock.AsyncMock()

    consumer._producer = mock.AsyncMock()
    consumer._producer.send_and_wait = mock.AsyncMock()

    started_event = asyncio.Event()

    async def _hanging_execute(**kwargs):
        started_event.set()
        await asyncio.sleep(100.0)

    consumer._backtest_service = mock.AsyncMock()
    consumer._backtest_service.execute = _hanging_execute

    task = asyncio.create_task(consumer._handle_simulation_created(_sample_event("202")))
    await started_event.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert mock_fail_run.await_count == 1
    _conn, run_id, error_msg = mock_fail_run.await_args[0]
    assert run_id == 202
    assert "worker dừng" in error_msg.lower()


@pytest.mark.asyncio
@mock.patch("app.consumer.get_conn")
@mock.patch("app.consumer.fail_active_run", new_callable=mock.AsyncMock, return_value=True)
@mock.patch("app.consumer.claim_run", new_callable=mock.AsyncMock, return_value=True)
async def test_normal_failure_keeps_error_message(mock_claim, mock_fail_run, mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    consumer = SimulationConsumer()
    consumer._redis = mock.AsyncMock()
    consumer._redis.acquire_lock = mock.AsyncMock(return_value=True)
    consumer._redis.set_job_status = mock.AsyncMock()
    consumer._redis.set_job_progress = mock.AsyncMock()
    consumer._redis.release_lock = mock.AsyncMock()

    consumer._producer = mock.AsyncMock()
    consumer._producer.send_and_wait = mock.AsyncMock()

    consumer._backtest_service = mock.AsyncMock()
    consumer._backtest_service.execute = mock.AsyncMock(
        side_effect=ValueError("specific syntax error in alpha expression")
    )

    await consumer._handle_simulation_created(_sample_event("303"))

    assert mock_fail_run.await_count == 1
    _conn, run_id, error_msg = mock_fail_run.await_args[0]
    assert run_id == 303
    assert error_msg == "specific syntax error in alpha expression"


@pytest.mark.asyncio
@mock.patch("app.consumer.get_conn")
@mock.patch("app.consumer.claim_run", new_callable=mock.AsyncMock)
@mock.patch("app.consumer.run_submission")
async def test_cancel_during_submission_releases_lock(mock_run_sub, mock_claim, mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    consumer = SimulationConsumer()
    consumer._redis = mock.AsyncMock()
    consumer._redis.acquire_lock = mock.AsyncMock(return_value=True)
    consumer._redis.release_lock = mock.AsyncMock()

    started_event = asyncio.Event()

    async def _hanging_submission(connection, backtest_service, payload):
        started_event.set()
        await asyncio.sleep(100.0)

    mock_run_sub.side_effect = _hanging_submission

    event = {
        "event_type": "submission.created",
        "data": {
            "alpha_id": 55,
            "job_id": 888,
        },
    }

    task = asyncio.create_task(consumer._handle_submission(event))
    await started_event.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    consumer._redis.release_lock.assert_awaited_with("submission-55")
    assert mock_claim.await_count == 0


@pytest.mark.asyncio
@mock.patch("app.consumer.get_conn")
@mock.patch("app.consumer.fail_active_run", new_callable=mock.AsyncMock, return_value=False)
@mock.patch("app.consumer.claim_run", new_callable=mock.AsyncMock, return_value=True)
async def test_failure_after_success_does_not_report_failed(mock_claim, mock_fail_run, mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    consumer = SimulationConsumer()
    consumer._redis = mock.AsyncMock()
    consumer._redis.acquire_lock = mock.AsyncMock(return_value=True)
    consumer._redis.set_job_status = mock.AsyncMock()
    consumer._redis.set_job_progress = mock.AsyncMock()
    consumer._redis.release_lock = mock.AsyncMock()

    consumer._backtest_service = mock.AsyncMock()
    consumer._backtest_service.execute = mock.AsyncMock(return_value={"sharpe": 1.2})

    async def _producer_send(topic, key, value):
        if value.get("event_type") == "simulation.completed":
            raise RuntimeError("Kafka timeout during completion publish")

    consumer._producer = mock.AsyncMock()
    consumer._producer.send_and_wait = mock.AsyncMock(side_effect=_producer_send)

    await consumer._handle_simulation_created(_sample_event("101"))

    assert mock_fail_run.await_count == 1
    assert mock_fail_run.await_args[0][1] == 101

    status_calls = [c[0][1] for c in consumer._redis.set_job_status.await_args_list]
    assert "failed" not in status_calls
    assert "completed" in status_calls

    published_types = [
        c[1]["value"]["event_type"] for c in consumer._producer.send_and_wait.await_args_list
        if "value" in c[1] and "event_type" in c[1]["value"]
    ]
    assert "simulation.failed" not in published_types

    consumer._redis.release_lock.assert_awaited_with("101")


@pytest.mark.asyncio
@mock.patch("app.consumer.get_conn")
@mock.patch("app.consumer.fail_active_run", new_callable=mock.AsyncMock, return_value=False)
@mock.patch("app.consumer.claim_run", new_callable=mock.AsyncMock, return_value=True)
async def test_cancel_after_success_does_not_overwrite(mock_claim, mock_fail_run, mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    consumer = SimulationConsumer()
    consumer._redis = mock.AsyncMock()
    consumer._redis.acquire_lock = mock.AsyncMock(return_value=True)
    consumer._redis.set_job_status = mock.AsyncMock()
    consumer._redis.set_job_progress = mock.AsyncMock()
    consumer._redis.release_lock = mock.AsyncMock()

    consumer._backtest_service = mock.AsyncMock()
    consumer._backtest_service.execute = mock.AsyncMock(return_value={"sharpe": 1.2})

    async def _producer_send(topic, key, value):
        if value.get("event_type") == "simulation.completed":
            raise asyncio.CancelledError()

    consumer._producer = mock.AsyncMock()
    consumer._producer.send_and_wait = mock.AsyncMock(side_effect=_producer_send)

    task = asyncio.create_task(consumer._handle_simulation_created(_sample_event("202")))
    with pytest.raises(asyncio.CancelledError):
        await task

    assert mock_fail_run.await_count == 1
    assert mock_fail_run.await_args[0][1] == 202

    status_calls = [c[0][1] for c in consumer._redis.set_job_status.await_args_list]
    assert "failed" not in status_calls

    published_types = [
        c[1]["value"]["event_type"] for c in consumer._producer.send_and_wait.await_args_list
        if "value" in c[1] and "event_type" in c[1]["value"]
    ]
    assert "simulation.failed" not in published_types

    consumer._redis.release_lock.assert_awaited_with("202")


@pytest.mark.asyncio
@mock.patch("app.consumer.get_conn")
async def test_postgres_written_before_redis(mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    call_order = []

    async def _mock_fail_active_run(connection, run_id, msg):
        call_order.append("postgres")
        return True

    consumer = SimulationConsumer()
    consumer._redis = mock.AsyncMock()
    consumer._redis.acquire_lock = mock.AsyncMock(return_value=True)

    async def _mock_set_status(simulation_id, status):
        if status == "failed":
            call_order.append("redis")

    consumer._redis.set_job_status = mock.AsyncMock(side_effect=_mock_set_status)
    consumer._redis.set_job_progress = mock.AsyncMock()
    consumer._redis.release_lock = mock.AsyncMock()

    consumer._producer = mock.AsyncMock()
    consumer._producer.send_and_wait = mock.AsyncMock()

    consumer._backtest_service = mock.AsyncMock()
    consumer._backtest_service.execute = mock.AsyncMock(side_effect=ValueError("Execution failure"))

    with mock.patch("app.consumer.fail_active_run", side_effect=_mock_fail_active_run), \
         mock.patch("app.consumer.claim_run", new_callable=mock.AsyncMock, return_value=True):
        await consumer._handle_simulation_created(_sample_event("303"))

    assert call_order == ["postgres", "redis"]


@pytest.mark.asyncio
@mock.patch("app.consumer.get_conn")
@mock.patch("app.consumer.fail_active_run", new_callable=mock.AsyncMock)
@mock.patch("app.consumer.claim_run", new_callable=mock.AsyncMock, return_value=False)
async def test_redelivered_message_of_finished_run_is_skipped(mock_claim, mock_fail_run, mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    consumer = SimulationConsumer()
    consumer._redis = mock.AsyncMock()
    consumer._redis.acquire_lock = mock.AsyncMock(return_value=True)
    consumer._producer = mock.AsyncMock()
    consumer._backtest_service = mock.AsyncMock()

    await consumer._handle_simulation_created(_sample_event("86"))

    assert mock_claim.await_args[0][1] == 86
    consumer._backtest_service.execute.assert_not_awaited()
    mock_fail_run.assert_not_awaited()
    consumer._redis.set_job_status.assert_not_awaited()
    consumer._redis.set_job_progress.assert_not_awaited()
    consumer._producer.send_and_wait.assert_not_awaited()
    consumer._redis.release_lock.assert_awaited_with("86")


@pytest.mark.asyncio
@mock.patch("app.consumer.get_conn")
@mock.patch("app.consumer.claim_run", new_callable=mock.AsyncMock, return_value=True)
async def test_claim_written_before_redis_running(mock_claim, mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    order = []
    mock_claim.side_effect = lambda *_: order.append("postgres") or True

    consumer = SimulationConsumer()
    consumer._redis = mock.AsyncMock()
    consumer._redis.acquire_lock = mock.AsyncMock(return_value=True)

    async def _set_status(_sim, status):
        order.append(f"redis:{status}")

    consumer._redis.set_job_status = mock.AsyncMock(side_effect=_set_status)
    consumer._producer = mock.AsyncMock()
    consumer._backtest_service = mock.AsyncMock()
    consumer._backtest_service.execute = mock.AsyncMock(return_value={"sharpe": 1.0})

    await consumer._handle_simulation_created(_sample_event("87"))

    assert order[:2] == ["postgres", "redis:running"]
