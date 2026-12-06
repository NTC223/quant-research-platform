from pathlib import Path
import pytest

from app.services.universe_registry import get_universe


@pytest.mark.parametrize("name", ["TOP3000", "TOP1000", "STUB5"])
def test_rank_weights_removed_from_universe_spec(name: str) -> None:
    spec = get_universe(name)
    assert not hasattr(spec, "rank_w_sharpe")
    assert not hasattr(spec, "rank_w_return")
    assert not hasattr(spec, "rank_w_drawdown")
    assert not hasattr(spec, "rank_w_turnover")


def test_api_and_worker_registry_expose_the_same_fields() -> None:
    import dataclasses
    import importlib

    worker_spec = importlib.import_module("app.services.universe_registry").UniverseSpec
    root = Path(__file__).resolve().parents[4]
    api_path = root / "apps" / "api" / "app" / "services" / "universe_registry.py"
    src = api_path.read_text(encoding="utf-8")
    for f in dataclasses.fields(worker_spec):
        assert f"{f.name}:" in src, f"trường {f.name} thiếu ở {api_path}"
