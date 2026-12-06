import asyncio
import pytest

import app.events.kafka_producer as kp
from app.core.config import Settings


class _MockAIOKafkaProducer:
    captured_kwargs: list[dict] = []

    def __init__(self, *args, **kwargs):
        _MockAIOKafkaProducer.captured_kwargs.append(kwargs)
        self._started = False

    async def start(self):
        self._started = True

    async def stop(self):
        self._started = False


@pytest.fixture(autouse=True)
async def reset_kafka_producer_state(monkeypatch):
    await kp.close_kafka_producer()
    _MockAIOKafkaProducer.captured_kwargs = []
    monkeypatch.setattr(kp, "AIOKafkaProducer", _MockAIOKafkaProducer)
    yield
    await kp.close_kafka_producer()
    _MockAIOKafkaProducer.captured_kwargs = []


def test_no_sasl_kwargs_when_protocol_empty(monkeypatch):
    monkeypatch.setattr(kp.settings, "kafka_security_protocol", "")
    monkeypatch.setattr(kp.settings, "kafka_sasl_username", "")
    monkeypatch.setattr(kp.settings, "kafka_sasl_password", "")
    assert kp._kafka_sasl_kwargs() == {}


@pytest.mark.asyncio
async def test_sasl_kwargs_passed_to_producer(monkeypatch):
    monkeypatch.setattr(kp.settings, "kafka_security_protocol", "SASL_PLAINTEXT")
    monkeypatch.setattr(kp.settings, "kafka_sasl_mechanism", "SCRAM-SHA-512")
    monkeypatch.setattr(kp.settings, "kafka_sasl_username", "alpha-api-user")
    monkeypatch.setattr(kp.settings, "kafka_sasl_password", "test-pass-123")

    kwargs = kp._kafka_sasl_kwargs()
    assert kwargs == {
        "security_protocol": "SASL_PLAINTEXT",
        "sasl_mechanism": "SCRAM-SHA-512",
        "sasl_plain_username": "alpha-api-user",
        "sasl_plain_password": "test-pass-123",
    }

    producer = kp.KafkaProducer()
    await producer.start()
    assert len(_MockAIOKafkaProducer.captured_kwargs) == 1
    init_kwargs = _MockAIOKafkaProducer.captured_kwargs[0]
    assert init_kwargs.get("security_protocol") == "SASL_PLAINTEXT"
    assert init_kwargs.get("sasl_mechanism") == "SCRAM-SHA-512"
    assert init_kwargs.get("sasl_plain_username") == "alpha-api-user"
    assert init_kwargs.get("sasl_plain_password") == "test-pass-123"
    await producer.stop()


def test_protocol_without_credentials_fails_loud(monkeypatch):
    monkeypatch.setattr(kp.settings, "kafka_security_protocol", "SASL_PLAINTEXT")
    monkeypatch.setattr(kp.settings, "kafka_sasl_username", "")
    monkeypatch.setattr(kp.settings, "kafka_sasl_password", "")

    with pytest.raises(RuntimeError) as exc_info:
        kp._kafka_sasl_kwargs()

    err_msg = str(exc_info.value)
    assert "KAFKA_SECURITY_PROTOCOL" in err_msg or "API_KAFKA_SECURITY_PROTOCOL" in err_msg
    assert "API_KAFKA_SASL_USERNAME" in err_msg or "KAFKA_SASL_USERNAME" in err_msg
    assert "API_KAFKA_SASL_PASSWORD" in err_msg or "KAFKA_SASL_PASSWORD" in err_msg
