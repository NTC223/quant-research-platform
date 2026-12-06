import pytest

from pipelines.landing.config import get_rate_limit_delay
from pipelines.landing.rate_limiter import RateLimiter


def test_get_rate_limit_delay_reads_configured_value() -> None:
    assert get_rate_limit_delay({"rate_limit": {"request_delay_seconds": 0.08}}) == 0.08


def test_get_rate_limit_delay_defaults_to_zero_when_unconfigured() -> None:
    assert get_rate_limit_delay({}) == 0.0
    assert get_rate_limit_delay({"rate_limit": {}}) == 0.0


def test_get_rate_limit_delay_survives_a_null_rate_limit_block() -> None:
    assert get_rate_limit_delay({"rate_limit": None}) == 0.0


def test_rate_limiter_sleeps_only_the_remaining_time(monkeypatch) -> None:
    now = [100.0]
    slept: list[float] = []
    limiter = RateLimiter(delay_seconds=1.0, clock=lambda: now[0], sleeper=slept.append)

    limiter.wait()
    now[0] = 100.4
    limiter.wait()

    assert slept == [pytest.approx(0.6)]


def test_rate_limiter_does_not_sleep_when_window_already_elapsed(monkeypatch) -> None:
    now = [100.0]
    slept: list[float] = []
    limiter = RateLimiter(delay_seconds=1.0, clock=lambda: now[0], sleeper=slept.append)

    limiter.wait()
    now[0] = 105.0
    limiter.wait()

    assert slept == []
