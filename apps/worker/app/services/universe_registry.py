from __future__ import annotations

import functools
import os
from dataclasses import dataclass
from pathlib import Path

import yaml

_DEFAULT_PATH = (
    Path(os.environ["UNIVERSES_CONFIG_DIR"]) / "registry.yaml"
    if os.environ.get("UNIVERSES_CONFIG_DIR")
    else (
        (Path(__file__).resolve().parents[3] / "configs" / "universes" / "registry.yaml")
        if (Path(__file__).resolve().parents[3] / "configs" / "universes" / "registry.yaml").exists()
        else (Path(__file__).resolve().parents[4] / "configs" / "universes" / "registry.yaml")
    )
)

EQUITY_DIVISOR: float = 0.5


class UnknownUniverseError(Exception):
    pass


@dataclass(frozen=True)
class PoolSpec:
    lookback_m: int
    small_n_factor: int
    significance: float
    arl0_days: int
    diversification_bound: float
    marginal_gate_min_n: int
    book_size: float
    batch_ram_gb: float = 4.0
    batch_ram_overhead: float = 15.0
    os_alive_confidence: float = 0.5


@dataclass(frozen=True)
class UniverseSpec:
    name: str
    size: int
    mask_column: str
    sub_universe: str | None
    min_instruments: int
    min_days_ratio: float
    sharpe_cutoff: float
    fitness_cutoff: float
    turnover_min: float
    turnover_max: float
    max_weight_cutoff: float
    corr_threshold: float
    corr_window_years: int
    corr_sharpe_margin: float


@functools.lru_cache(maxsize=1)
def load_registry(path: str | None = None) -> dict[str, UniverseSpec]:
    p = Path(path) if path else _DEFAULT_PATH
    raw = yaml.safe_load(p.read_text())["universes"]
    return {
        name: UniverseSpec(
            name=name,
            size=int(body["size"]),
            mask_column=str(body["mask_column"]),
            sub_universe=body["sub_universe"],
            min_instruments=int(body["min_instruments"]),
            min_days_ratio=float(body["min_days_ratio"]),
            sharpe_cutoff=float(body["sharpe_cutoff"]),
            fitness_cutoff=float(body["fitness_cutoff"]),
            turnover_min=float(body["turnover_min"]),
            turnover_max=float(body["turnover_max"]),
            max_weight_cutoff=float(body["max_weight_cutoff"]),
            corr_threshold=float(body["corr_threshold"]),
            corr_window_years=int(body["corr_window_years"]),
            corr_sharpe_margin=float(body["corr_sharpe_margin"]),
        )
        for name, body in raw.items()
    }


def get_universe(name: str) -> UniverseSpec:
    registry = load_registry()
    if name not in registry:
        raise UnknownUniverseError(
            f"universe {name!r} không có trong registry; có: {sorted(registry)}"
        )
    return registry[name]


def sub_universe_size(spec: UniverseSpec) -> int | None:
    if spec.sub_universe is None:
        return None
    return get_universe(spec.sub_universe).size


def sub_universe_mask_column(spec: UniverseSpec) -> str | None:
    if spec.sub_universe is None:
        return None
    return get_universe(spec.sub_universe).mask_column


@functools.lru_cache(maxsize=1)
def pool_spec(path: str | None = None) -> PoolSpec:
    p = Path(path) if path else _DEFAULT_PATH
    raw = yaml.safe_load(p.read_text())["pool"]
    return PoolSpec(
        lookback_m=int(raw["lookback_m"]),
        small_n_factor=int(raw["small_n_factor"]),
        significance=float(raw["significance"]),
        arl0_days=int(raw["arl0_days"]),
        diversification_bound=float(raw["diversification_bound"]),
        marginal_gate_min_n=int(raw["marginal_gate_min_n"]),
        book_size=float(raw["book_size"]),
        batch_ram_gb=float(raw.get("batch_ram_gb", 4.0)),
        batch_ram_overhead=float(raw.get("batch_ram_overhead", 15.0)),
        os_alive_confidence=float(raw.get("os_alive_confidence", 0.5)),
    )

