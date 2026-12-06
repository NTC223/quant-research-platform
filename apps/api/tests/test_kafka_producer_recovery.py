import asyncio
import time
import pytest

import app.events.kafka_producer as kp


class _MockAIOKafkaProducer:
    start_should_fail: bool = False
    fail_exception: Exception = ConnectionError("Kafka DNS resolution failed: kafka:9092")
    start_call_count: int = 0
    stop_call_count: int = 0
    published_messages: list[tuple[str, str | None, dict]] = []

    def __init__(self, *args, **kwargs):
        self._started = False

    async def start(self):
        _MockAIOKafkaProducer.start_call_count += 1
        if _MockAIOKafkaProducer.start_should_fail:
            raise _MockAIOKafkaProducer.fail_exception
        self._started = True

    async def stop(self):
        _MockAIOKafkaProducer.stop_call_count += 1
        self._started = False

    async def send_and_wait(self, topic, value=None, key=None):
        if not self._started:
            raise RuntimeError("Mock producer not started")
        _MockAIOKafkaProducer.published_messages.append((topic, key, value))


@pytest.fixture(autouse=True)
async def reset_kafka_producer_state(monkeypatch):
    await kp.close_kafka_producer()
    _MockAIOKafkaProducer.start_should_fail = False
    _MockAIOKafkaProducer.fail_exception = ConnectionError("Kafka DNS resolution failed: kafka:9092")
    _MockAIOKafkaProducer.start_call_count = 0
    _MockAIOKafkaProducer.stop_call_count = 0
    _MockAIOKafkaProducer.published_messages = []
    monkeypatch.setattr(kp, "AIOKafkaProducer", _MockAIOKafkaProducer)
    yield
    await kp.close_kafka_producer()
    _MockAIOKafkaProducer.published_messages = []


@pytest.mark.asyncio
async def test_get_kafka_producer_never_blocks_or_raises_even_when_kafka_dead(monkeypatch):
    _MockAIOKafkaProducer.start_should_fail = True

    producer = await kp.get_kafka_producer()
    assert producer is not None
    assert isinstance(producer, kp.KafkaProducer)
    assert not producer.is_ready()
    assert _MockAIOKafkaProducer.start_call_count == 0

    producer._last_failure_time = time.monotonic()
    producer._last_error = RuntimeError("Kafka broker unavailable")

    producer2 = await kp.get_kafka_producer()
    assert producer2 is producer
    assert not producer2.is_ready()
    assert _MockAIOKafkaProducer.start_call_count == 0


@pytest.mark.asyncio
async def test_publish_raises_immediately_when_not_ready_and_never_calls_start():
    producer = await kp.get_kafka_producer()
    assert not producer.is_ready()
    assert _MockAIOKafkaProducer.start_call_count == 0

    with pytest.raises(RuntimeError, match="Kafka producer not ready"):
        await producer.publish("test.topic", "k1", {"val": 1})

    assert _MockAIOKafkaProducer.start_call_count == 0
    assert not producer.is_ready()

    with pytest.raises(RuntimeError, match="Kafka producer not ready"):
        await producer.publish_submission_job("job-123", {"data": 1})
    assert _MockAIOKafkaProducer.start_call_count == 0

    with pytest.raises(RuntimeError, match="Kafka producer not ready"):
        await producer.publish_simulation_created("sim-123", {"data": 2})
    assert _MockAIOKafkaProducer.start_call_count == 0


@pytest.mark.asyncio
async def test_supervisor_recovers_failed_producer_and_allows_publish(monkeypatch):
    monkeypatch.setattr(kp, "RETRY_BACKOFF_SECONDS", 0.01)

    _MockAIOKafkaProducer.start_should_fail = True
    producer = await kp.get_kafka_producer()
    with pytest.raises(ConnectionError, match="Kafka DNS resolution failed"):
        await producer.start()

    assert not producer.is_ready()
    assert _MockAIOKafkaProducer.start_call_count == 1

    with pytest.raises(RuntimeError, match="Kafka producer not ready"):
        await producer.publish("test.topic", "k1", {"val": 1})
    assert _MockAIOKafkaProducer.start_call_count == 1

    _MockAIOKafkaProducer.start_should_fail = False
    task = kp.start_kafka_producer_supervisor()
    assert task is not None
    assert not task.done()

    for _ in range(50):
        if producer.is_ready():
            break
        await asyncio.sleep(0.01)

    assert producer.is_ready(), "Supervisor phải tự phục hồi producer!"
    assert _MockAIOKafkaProducer.start_call_count == 2

    await producer.publish_simulation_created(
        simulation_id="sim-recovery-1",
        data={"alpha_id": 42, "universe": "SP500"},
    )
    assert len(_MockAIOKafkaProducer.published_messages) == 1
    topic, key, val = _MockAIOKafkaProducer.published_messages[0]
    assert key == "sim-recovery-1"
    assert val["event_type"] == "simulation.created"


@pytest.mark.asyncio
async def test_supervisor_cancelled_cleanly_on_shutdown():
    task = kp.start_kafka_producer_supervisor()
    assert task is not None
    assert not task.done()
    assert task in kp._background_tasks

    await kp.close_kafka_producer()

    assert task.done()
    assert kp._supervisor_task is None
    assert len(kp._background_tasks) == 0


@pytest.mark.asyncio
async def test_start_cooldown_prevents_retry_storm_on_dead_kafka(monkeypatch):
    monkeypatch.setattr(kp, "RETRY_BACKOFF_SECONDS", 2.0)
    _MockAIOKafkaProducer.start_should_fail = True

    producer = kp.KafkaProducer()
    with pytest.raises(ConnectionError):
        await producer.start()
    assert _MockAIOKafkaProducer.start_call_count == 1

    with pytest.raises(RuntimeError, match="cooldown.*active"):
        await producer.start()
    assert _MockAIOKafkaProducer.start_call_count == 1

    with pytest.raises(RuntimeError, match="cooldown.*active"):
        await producer.start()
    assert _MockAIOKafkaProducer.start_call_count == 1

    now = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: now + 3.0)

    with pytest.raises(ConnectionError):
        await producer.start()
    assert _MockAIOKafkaProducer.start_call_count == 2


@pytest.mark.asyncio
async def test_revert_check_publish_calling_start_would_violate_non_blocking_guarantee():
    _MockAIOKafkaProducer.start_should_fail = False
    producer = kp.KafkaProducer()
    assert not producer.is_ready()

    with pytest.raises(RuntimeError, match="Kafka producer not ready"):
        await producer.publish("test.topic", "key", {"val": 1})

    assert _MockAIOKafkaProducer.start_call_count == 0


@pytest.mark.asyncio
async def test_is_ready_encapsulation():
    producer = kp.KafkaProducer()
    assert not producer.is_ready()

    await producer.start()
    assert producer.is_ready()

    await producer.stop()
    assert not producer.is_ready()
