import pytest

import pipelines.landing.ingest as ingest_module
from pipelines.landing.http_client import ApiResponse, retry_decision

TOO_MANY_REQUESTS = {"Error Message": "Too Many Requests"}
DEFAULTS = {"max_retries": 3, "retry_backoff_factor": 2, "rate_limit_backoff_seconds": 60}


@pytest.mark.parametrize(
    "status, attempt, expected",
    [
        (429, 1, (True, 60.0)),
        (500, 1, (True, 2.0)),
        (503, 2, (True, 4.0)),
        (0, 3, (True, 8.0)),
        (402, 1, (False, 0.0)),
        (404, 1, (False, 0.0)),
        (200, 1, (False, 0.0)),
    ],
)
def test_retry_decision(status, attempt, expected) -> None:
    decision = retry_decision(ApiResponse(status=status, payload={}), attempt, 2, 60)
    assert (decision.retry, decision.wait_seconds) == expected


def _scripted_fetch(monkeypatch, statuses):
    calls = []

    def fake_fetch(url, timeout_seconds, **kwargs):
        status = statuses[min(len(calls), len(statuses) - 1)]
        calls.append(status)
        payload = TOO_MANY_REQUESTS if status == 429 else ({"ok": True} if status == 200 else {"e": 1})
        return ApiResponse(status=status, payload=payload)

    monkeypatch.setattr(ingest_module, "fetch_json", fake_fetch)
    return calls


def test_fetch_with_retry_recovers_after_transient_5xx(monkeypatch) -> None:
    calls = _scripted_fetch(monkeypatch, [500, 502, 200])
    sleeps = []
    monkeypatch.setattr(ingest_module, "_sleep", sleeps.append)

    response = ingest_module.fetch_with_retry("u", 30, DEFAULTS)

    assert response.status == 200
    assert calls == [500, 502, 200]
    assert sleeps == [2.0, 4.0]


def test_fetch_with_retry_gives_up_after_max_retries_on_429(monkeypatch) -> None:
    calls = _scripted_fetch(monkeypatch, [429])
    sleeps = []
    monkeypatch.setattr(ingest_module, "_sleep", sleeps.append)

    response = ingest_module.fetch_with_retry("u", 30, DEFAULTS)

    assert response.status == 429
    assert len(calls) == 4
    assert sleeps == [60.0, 60.0, 60.0]


def test_fetch_with_retry_calls_before_attempt_every_attempt(monkeypatch) -> None:
    _scripted_fetch(monkeypatch, [500, 200])
    ticks = []

    ingest_module.fetch_with_retry("u", 30, DEFAULTS, before_attempt=lambda: ticks.append(1))

    assert len(ticks) == 2


def test_fetch_with_retry_does_not_retry_402(monkeypatch) -> None:
    calls = _scripted_fetch(monkeypatch, [402])

    response = ingest_module.fetch_with_retry("u", 30, DEFAULTS)

    assert response.status == 402
    assert calls == [402]
