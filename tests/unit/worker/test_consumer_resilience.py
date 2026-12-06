import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

pytest.importorskip("asyncpg", reason="cần asyncpg (.venv-api); chạy: PYTHONPATH=packages:apps/worker .venv-api/bin/python -m pytest tests/unit/worker")
from aiokafka import TopicPartition
from aiokafka.structs import ConsumerRecord

from app.consumer import SimulationConsumer
from app.main import Worker


class MockKafkaConsumer:
    def __init__(self, records):
        self.records = records
        self.committed = []

    def __aiter__(self):
        return self._generator()

    async def _generator(self):
        for r in self.records:
            yield r

    async def commit(self, offsets):
        self.committed.append(offsets)


@pytest.mark.asyncio
async def test_start_does_not_pass_value_deserializer_to_aiokafka():
    consumer = SimulationConsumer()
    with patch("app.consumer.RedisState") as mock_redis_cls, \
         patch("app.consumer.BacktestService") as mock_backtest_cls, \
         patch("app.consumer.AIOKafkaConsumer") as mock_kafka_consumer_cls, \
         patch("app.consumer.AIOKafkaProducer") as mock_kafka_producer_cls:
        
        mock_redis = mock_redis_cls.return_value
        mock_redis.connect = AsyncMock()
        mock_kc = mock_kafka_consumer_cls.return_value
        mock_kc.start = AsyncMock()
        mock_kp = mock_kafka_producer_cls.return_value
        mock_kp.start = AsyncMock()

        await consumer.start()

        mock_kafka_consumer_cls.assert_called_once()
        _, kwargs = mock_kafka_consumer_cls.call_args
        assert kwargs.get("value_deserializer") is None, (
            "value_deserializer must not be configured on AIOKafkaConsumer; "
            "it causes aiokafka to crash on bad bytes before record metadata is yielded."
        )


@pytest.mark.asyncio
async def test_bad_message_does_not_kill_loop_and_commits_offset():
    consumer = SimulationConsumer()
    
    topic = "simulation.jobs.created"
    bad_record = ConsumerRecord(
        topic=topic,
        partition=0,
        offset=78,
        timestamp=0,
        timestamp_type=0,
        key=None,
        value=b"test",
        checksum=None,
        serialized_key_size=0,
        serialized_value_size=4,
        headers=(),
    )
    good_record = ConsumerRecord(
        topic=topic,
        partition=0,
        offset=79,
        timestamp=0,
        timestamp_type=0,
        key=b"sim-1",
        value=json.dumps({"event_type": "simulation.created", "simulation_id": "sim-1"}).encode("utf-8"),
        checksum=None,
        serialized_key_size=5,
        serialized_value_size=50,
        headers=(),
    )

    mock_consumer = MockKafkaConsumer([bad_record, good_record])
    consumer._consumer = mock_consumer
    
    processed_events = []
    async def mock_process(msg, event=None):
        processed_events.append((msg.offset, event or msg.value))

    consumer._process_message = mock_process

    await consumer.run()

    assert len(processed_events) == 1
    assert processed_events[0][0] == 79
    assert processed_events[0][1]["simulation_id"] == "sim-1"

    tp = TopicPartition(topic, 0)
    expected_commit = {tp: 79}
    assert expected_commit in mock_consumer.committed, (
        f"Expected commit {expected_commit} for bad message offset, got {mock_consumer.committed}"
    )


@pytest.mark.asyncio
async def test_non_dict_json_payload_is_skipped_and_committed():
    consumer = SimulationConsumer()
    topic = "simulation.jobs.created"
    bad_string_json = ConsumerRecord(
        topic=topic,
        partition=0,
        offset=100,
        timestamp=0,
        timestamp_type=0,
        key=None,
        value=b'"just a json string"',
        checksum=None,
        serialized_key_size=0,
        serialized_value_size=20,
        headers=(),
    )
    good_record = ConsumerRecord(
        topic=topic,
        partition=0,
        offset=101,
        timestamp=0,
        timestamp_type=0,
        key=b"sim-2",
        value=json.dumps({"event_type": "simulation.created", "simulation_id": "sim-2"}).encode("utf-8"),
        checksum=None,
        serialized_key_size=5,
        serialized_value_size=50,
        headers=(),
    )

    mock_consumer = MockKafkaConsumer([bad_string_json, good_record])
    consumer._consumer = mock_consumer

    processed = []
    consumer._process_message = AsyncMock(side_effect=lambda msg, ev=None: processed.append(msg.offset))

    await consumer.run()

    assert processed == [101]
    tp = TopicPartition(topic, 0)
    assert {tp: 101} in mock_consumer.committed


@pytest.mark.asyncio
async def test_consumer_task_crash_is_observed_and_raises():
    worker = Worker()

    with patch("app.main.create_pool", new_callable=AsyncMock) as mock_pool_creator, \
         patch("app.main.set_pool") as mock_set_pool, \
         patch("app.main.SimulationConsumer") as mock_consumer_cls:

        mock_pool = MagicMock()
        mock_pool_creator.return_value = mock_pool

        mock_consumer = mock_consumer_cls.return_value
        mock_consumer.start = AsyncMock()

        async def crashing_run():
            await asyncio.sleep(0.01)
            raise RuntimeError("Fatal Kafka broker connection lost")

        mock_consumer.run = crashing_run

        with pytest.raises(RuntimeError, match="Fatal Kafka broker connection lost"):
            await asyncio.wait_for(worker.start(), timeout=2.0)

        assert not worker.running


@pytest.mark.asyncio
async def test_worker_graceful_shutdown():
    worker = Worker()

    with patch("app.main.create_pool", new_callable=AsyncMock), \
         patch("app.main.set_pool"), \
         patch("app.main.SimulationConsumer") as mock_consumer_cls, \
         patch("app.main.get_pool") as mock_get_pool:

        mock_pool = MagicMock()
        mock_pool.close = AsyncMock()
        mock_get_pool.return_value = mock_pool

        mock_consumer = mock_consumer_cls.return_value
        mock_consumer.start = AsyncMock()
        mock_consumer.stop = AsyncMock()

        async def endless_run():
            while True:
                await asyncio.sleep(0.05)

        mock_consumer.run = endless_run

        start_task = asyncio.create_task(worker.start())
        await asyncio.sleep(0.05)
        assert worker.running

        await worker.stop()
        await asyncio.wait_for(start_task, timeout=2.0)

        assert not worker.running
        mock_consumer.stop.assert_called_once()
