from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest
from structlog.testing import capture_logs

from app.db import health
from app.db.health import outcome_for, record_health_safely
from app.services.isolated import SimulationOutOfMemoryError, SimulationTimeoutError
from app.services.resource_meter import Usage


@pytest.mark.parametrize(
    "exc,expected",
    [
        (None, "success"),
        (SimulationOutOfMemoryError("x"), "oom"),
        (SimulationTimeoutError("x"), "timeout"),
        (asyncio.CancelledError(), "cancelled"),
        (ValueError("x"), "failed"),
        (TimeoutError("x"), "failed"),
    ],
)
def test_outcome_for(exc, expected):
    assert outcome_for(exc) == expected


@pytest.mark.asyncio
async def test_record_health_safely_swallows(monkeypatch):
    @asynccontextmanager
    async def boom():
        raise RuntimeError("db down")
        yield  # pragma: no cover

    monkeypatch.setattr(health, "get_conn", boom)
    with capture_logs() as logs:
        await record_health_safely(42, Usage.EMPTY, "success")
    events = [e for e in logs if e["event"] == "health.write_failed"]
    assert len(events) == 1
    assert events[0]["run_id"] == 42
    assert "db down" in events[0]["error"]
    assert events[0]["log_level"] == "warning"
