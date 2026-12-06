import asyncio
from collections import namedtuple
from unittest import mock
import pytest

from app.consumer import SimulationConsumer
from app.main import Worker

ConsumerRecord = namedtuple("ConsumerRecord", ["value", "topic", "partition", "offset"])


class HangingKafkaConsumer:
    def __init__(self, messages=None):
        self._messages = list(messages or [])
        self._stop_event = asyncio.Event()

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._messages:
            return self._messages.pop(0)
        await self._stop_event.wait()
        raise StopAsyncIteration

    async def stop(self):
        self._stop_event.set()


@pytest.mark.asyncio
async def test_stop_cancels_consumer_before_closing_dependencies():
    order = []

    worker = Worker()

    async def _mock_consumer_run():
        order.append("consumer_task.running")
        try:
            await asyncio.sleep(100.0)
        except asyncio.CancelledError:
            order.append("consumer_task.cancelled")
            raise

    task = asyncio.create_task(_mock_consumer_run())
    await asyncio.sleep(0.01)

    worker._consumer_task = task
    worker.running = True

    mock_consumer = mock.AsyncMock()

    async def _mock_consumer_stop():
        order.append("consumer.stop")

    mock_consumer.stop = mock.AsyncMock(side_effect=_mock_consumer_stop)
    worker.consumer = mock_consumer

    mock_pool = mock.AsyncMock()

    async def _mock_pool_close():
        order.append("pool.close")

    mock_pool.close = mock.AsyncMock(side_effect=_mock_pool_close)

    with mock.patch("app.main.get_pool", return_value=mock_pool):
        await worker.stop()

    assert order == [
        "consumer_task.running",
        "consumer_task.cancelled",
        "consumer.stop",
        "pool.close",
    ]


@pytest.mark.asyncio
async def test_stop_while_idle_writes_no_status_and_exits_cleanly():
    worker = Worker()
    consumer = SimulationConsumer()

    fake_consumer = HangingKafkaConsumer()
    consumer._consumer = fake_consumer

    fake_redis = mock.AsyncMock()
    consumer._redis = fake_redis

    consumer._producer = mock.AsyncMock()
    consumer._backtest_service = mock.AsyncMock()

    worker.consumer = consumer
    worker.running = True
    worker._consumer_task = asyncio.create_task(consumer.run())

    await asyncio.sleep(0.01)

    fake_pool = mock.AsyncMock()

    with mock.patch("app.main.get_pool", return_value=fake_pool), \
         mock.patch("app.consumer.fail_active_run", new_callable=mock.AsyncMock) as mock_fail_run, \
         mock.patch("app.consumer.claim_run", new_callable=mock.AsyncMock) as mock_claim:
        await worker.stop()

    assert mock_fail_run.await_count == 0
    assert mock_claim.await_count == 0
    assert worker.running is False
    assert worker._consumer_task.done() is True


@pytest.mark.asyncio
async def test_stop_mid_job_records_failed_then_redis_disconnect_then_pool_close():
    worker = Worker()
    consumer = SimulationConsumer()

    job_msg = ConsumerRecord(
        value={
            "event_type": "simulation.created",
            "simulation_id": "482",
            "data": {
                "alpha_id": 1,
                "artifact": {},
                "settings": {},
            },
        },
        topic="simulation.jobs.created",
        partition=0,
        offset=1,
    )

    fake_consumer = HangingKafkaConsumer(messages=[job_msg])
    consumer._consumer = fake_consumer

    order = []

    fake_redis = mock.AsyncMock()
    fake_redis.acquire_lock = mock.AsyncMock(return_value=True)
    fake_redis.release_lock = mock.AsyncMock()

    async def _redis_disconnect():
        order.append("redis.disconnect")

    fake_redis.disconnect = mock.AsyncMock(side_effect=_redis_disconnect)
    consumer._redis = fake_redis

    consumer._producer = mock.AsyncMock()

    job_executing = asyncio.Event()

    async def _hanging_execute(**kwargs):
        job_executing.set()
        await asyncio.sleep(100.0)

    backtest_mock = mock.AsyncMock()
    backtest_mock.execute = _hanging_execute
    consumer._backtest_service = backtest_mock

    worker.consumer = consumer
    worker.running = True

    fake_pool = mock.AsyncMock()

    async def _pool_close():
        order.append("pool.close")

    fake_pool.close = mock.AsyncMock(side_effect=_pool_close)

    async def _mock_fail_active_run(conn, run_id, error_msg):
        order.append("job.failed")
        return True

    mock_conn = mock.AsyncMock()

    class _MockCtx:
        async def __aenter__(self):
            return mock_conn

        async def __aexit__(self, *args):
            return False

    with mock.patch("app.main.get_pool", return_value=fake_pool), \
         mock.patch("app.consumer.get_conn", return_value=_MockCtx()), \
         mock.patch("app.consumer.fail_active_run", side_effect=_mock_fail_active_run), \
         mock.patch("app.consumer.claim_run", new_callable=mock.AsyncMock):

        worker._consumer_task = asyncio.create_task(consumer.run())

        await job_executing.wait()

        await worker.stop()

    assert order == ["job.failed", "redis.disconnect", "pool.close"]
