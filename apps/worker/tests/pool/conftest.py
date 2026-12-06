from __future__ import annotations

import dataclasses
import pytest

from app.services.universe_registry import pool_spec as real_pool_spec


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "no_fix_batch_ram_overhead: skip fixture cố định batch_ram_overhead=15.0"
    )


@pytest.fixture(autouse=True)
def fix_batch_ram_overhead(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if (
        request.node.get_closest_marker("no_fix_batch_ram_overhead") is not None
        or request.node.name == "test_pool_spec_values"
    ):
        return

    monkeypatch.setenv("POOL_BATCH_RAM_OVERHEAD", "15.0")

    try:
        current_spec = real_pool_spec()
        mock_spec = dataclasses.replace(current_spec, batch_ram_overhead=15.0)
        monkeypatch.setattr("app.pool.batch_plan.pool_spec", lambda *args, **kwargs: mock_spec)
    except Exception:
        pass
