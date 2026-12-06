import asyncio
import json
import time

import pytest

pytest.importorskip("asyncpg", reason="cần asyncpg; chạy: PYTHONPATH=packages:apps/worker python -m pytest tests/unit/worker")
from aiokafka.structs import ConsumerRecord
from structlog.testing import capture_logs

from app.consumer_k8s import SimulationConsumer, settings


def _record(offset: int) -> ConsumerRecord:
    return ConsumerRecord(
        topic="simulation.jobs.created",
        partition=0,
        offset=offset,
        timestamp=0,
        timestamp_type=0,
        key=None,
        value=json.dumps({"event_type": "simulation.created", "simulation_id": f"sim-{offset}"}).encode(),
        checksum=None,
        serialized_key_size=0,
        serialized_value_size=0,
        headers=(),
    )


class _FakeKafka:
    def __init__(self, records, wait_forever: bool = True):
        self.records = records
        self.wait_forever = wait_forever
        self.yielded = 0

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for r in self.records:
            self.yielded += 1
            yield r
        if self.wait_forever:
            await asyncio.Event().wait()


def _make_consumer(records, job):
    consumer = SimulationConsumer.__new__(SimulationConsumer)
    consumer._consumer = _FakeKafka(records)
    consumer._running = True
    consumer.calls = []

    async def fake_process(message, event=None):
        consumer.calls.append(message.offset)
        await job(message)

    consumer._process_message = fake_process
    return consumer


@pytest.mark.asyncio
async def test_cancel_mid_job_waits_for_job():
    state = {"job_done": False}

    async def job(_msg):
        await asyncio.sleep(0.3)
        state["job_done"] = True

    consumer = _make_consumer([_record(1)], job)
    run_task = asyncio.create_task(consumer.run())
    await asyncio.sleep(0.05)
    run_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run_task
    assert state["job_done"] is True


@pytest.mark.asyncio
async def test_second_cancel_during_drain_still_waits():
    state = {"job_done": False}

    async def job(_msg):
        await asyncio.sleep(0.3)
        state["job_done"] = True

    consumer = _make_consumer([_record(1)], job)
    run_task = asyncio.create_task(consumer.run())
    await asyncio.sleep(0.05)
    run_task.cancel()
    await asyncio.sleep(0.05)
    run_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run_task
    assert state["job_done"] is True


@pytest.mark.asyncio
async def test_drain_timeout_cancels_job(monkeypatch):
    monkeypatch.setattr(settings, "worker_drain_seconds", 0.1, raising=False)
    state = {"job_cancelled": False}

    async def job(_msg):
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            state["job_cancelled"] = True
            raise

    consumer = _make_consumer([_record(1)], job)
    t0 = time.monotonic()
    with capture_logs() as logs:
        run_task = asyncio.create_task(consumer.run())
        await asyncio.sleep(0.05)
        run_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run_task
    assert time.monotonic() - t0 < 1.0
    assert state["job_cancelled"] is True
    events = [e["event"] for e in logs]
    assert "consumer.drain_started" in events
    assert "consumer.drain_timeout" in events
    timeout_log = next(e for e in logs if e["event"] == "consumer.drain_timeout")
    for key in ("topic", "partition", "offset", "waited_seconds"):
        assert key in timeout_log


@pytest.mark.asyncio
async def test_drain_done_logged_with_fields():
    async def job(_msg):
        await asyncio.sleep(0.2)

    consumer = _make_consumer([_record(7)], job)
    with capture_logs() as logs:
        run_task = asyncio.create_task(consumer.run())
        await asyncio.sleep(0.05)
        run_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run_task
    done = [e for e in logs if e["event"] == "consumer.drain_done"]
    assert len(done) == 1
    assert done[0]["offset"] == 7
    assert done[0]["simulation_id"] == "sim-7"
    assert done[0]["waited_seconds"] >= 0


@pytest.mark.asyncio
async def test_job_exception_during_drain_ends_promptly():
    async def job(_msg):
        await asyncio.sleep(0.1)
        raise RuntimeError("boom")

    consumer = _make_consumer([_record(1)], job)
    t0 = time.monotonic()
    run_task = asyncio.create_task(consumer.run())
    await asyncio.sleep(0.05)
    run_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run_task
    assert time.monotonic() - t0 < 1.0


@pytest.mark.asyncio
async def test_cancel_when_idle_stops_immediately():
    async def job(_msg):
        raise AssertionError("không có record nào")

    consumer = _make_consumer([], job)
    run_task = asyncio.create_task(consumer.run())
    await asyncio.sleep(0.05)
    t0 = time.monotonic()
    run_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run_task
    assert time.monotonic() - t0 < 0.2


@pytest.mark.asyncio
async def test_no_new_message_after_cancel():
    async def job(_msg):
        await asyncio.sleep(0.2)

    consumer = _make_consumer([_record(1), _record(2)], job)
    run_task = asyncio.create_task(consumer.run())
    await asyncio.sleep(0.05)
    run_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run_task
    assert consumer.calls == [1]
