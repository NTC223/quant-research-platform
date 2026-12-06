from unittest import mock
import pytest

from app.events.kafka_producer import KafkaProducer


@pytest.mark.asyncio
async def test_publish_self_correlation_requested_sends_correct_event():
    producer = KafkaProducer()
    producer._producer = mock.AsyncMock()

    await producer.publish_self_correlation_requested(
        run_id=42, alpha_id=7, commit=True, request_id="abc-123",
        requested_by=1, candidate={"sharpe": 1.4, "universe": "TOP1000", "anchor_date": "2024-01-01"},
    )

    producer._producer.send_and_wait.assert_awaited_once()
    call = producer._producer.send_and_wait.await_args
    topic = call.args[0] if call.args else call.kwargs["topic"]
    value = call.kwargs["value"]
    key = call.kwargs["key"]

    assert topic == "simulation.self_correlation.jobs"
    assert key == "42"
    assert value["event_type"] == "self_correlation.requested"
    assert value["run_id"] == 42
    assert value["alpha_id"] == 7
    assert value["commit"] is True
    assert value["request_id"] == "abc-123"
    assert value["requested_by"] == 1
    assert value["candidate"] == {"sharpe": 1.4, "universe": "TOP1000", "anchor_date": "2024-01-01"}
