import dataclasses
import importlib.util
from pathlib import Path
import pytest

import app
from app.services.universe_registry import EQUITY_DIVISOR, PoolSpec, pool_spec


@pytest.mark.no_fix_batch_ram_overhead
def test_pool_spec_values() -> None:
    spec = pool_spec()
    assert isinstance(spec, PoolSpec)
    assert dataclasses.is_dataclass(spec)

    assert spec.lookback_m == 250
    assert spec.small_n_factor == 2
    assert spec.significance == 0.05
    assert spec.arl0_days == 4910
    assert spec.diversification_bound == 0.10
    assert spec.marginal_gate_min_n == 10
    assert spec.book_size == 20000000.0
    assert spec.batch_ram_overhead == 2.5

    with pytest.raises(dataclasses.FrozenInstanceError):
        spec.lookback_m = 100  # type: ignore[misc]

    assert EQUITY_DIVISOR == 0.5
    assert EQUITY_DIVISOR * spec.book_size == 10_000_000.0


def test_pool_spec_same_in_api() -> None:
    _api_app = Path(__file__).resolve().parents[4] / "apps" / "api" / "app"
    if str(_api_app) not in app.__path__:
        app.__path__.append(str(_api_app))

    import sys

    api_reg_path = _api_app / "services" / "universe_registry.py"
    spec_loader = importlib.util.spec_from_file_location("api_universe_registry", api_reg_path)
    assert spec_loader is not None and spec_loader.loader is not None
    api_ur = importlib.util.module_from_spec(spec_loader)
    sys.modules["api_universe_registry"] = api_ur
    try:
        spec_loader.loader.exec_module(api_ur)
    finally:
        sys.modules.pop("api_universe_registry", None)

    worker_spec = pool_spec()
    api_spec = api_ur.pool_spec()

    worker_fields = [f.name for f in dataclasses.fields(PoolSpec)]
    api_fields = [f.name for f in dataclasses.fields(api_ur.PoolSpec)]
    assert worker_fields == api_fields

    for field_name in worker_fields:
        worker_val = getattr(worker_spec, field_name)
        api_val = getattr(api_spec, field_name)
        assert worker_val == api_val, f"Field {field_name} differs: worker={worker_val!r}, api={api_val!r}"

    assert EQUITY_DIVISOR == api_ur.EQUITY_DIVISOR


def test_os_alive_confidence_default_half() -> None:
    assert pool_spec().os_alive_confidence == 0.5

