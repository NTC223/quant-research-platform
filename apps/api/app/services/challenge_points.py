from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import functools
import os
from pathlib import Path

import yaml

_DEFAULT_PATH = (
    Path(os.environ["CHALLENGE_CONFIG_DIR"]) / "points.yaml"
    if os.environ.get("CHALLENGE_CONFIG_DIR")
    else Path(__file__).resolve().parents[4] / "configs" / "challenge" / "points.yaml"
)


class PointsConfigError(ValueError):
    pass


@dataclass(frozen=True)
class PointsConfig:
    formula_version: str
    daily_cap: int
    universe_ref_size: int
    levels: dict[str, int]


@functools.lru_cache(maxsize=4)
def load_points_config(path: Path | str | None = None) -> PointsConfig:
    p = Path(path) if path else _DEFAULT_PATH
    raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    return PointsConfig(
        formula_version=str(raw["formula_version"]),
        daily_cap=int(raw["daily_cap"]),
        universe_ref_size=int(raw["universe_ref_size"]),
        levels={str(k): int(v) for k, v in raw["levels"].items()},
    )


def award(points_raw: Decimal, already_today: int, cap: int) -> int:
    rounded = int(points_raw.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    remaining_cap = cap - already_today
    return max(0, min(rounded, remaining_cap))


def level_for(total: int, levels: dict[str, int]) -> str:
    for lvl, threshold in sorted(levels.items(), key=lambda item: item[1], reverse=True):
        if total > threshold:
            return lvl
    return "none"


def next_level_for(total: int, levels: dict[str, int]) -> tuple[str, int] | None:
    for lvl, threshold in sorted(levels.items(), key=lambda item: item[1]):
        if total <= threshold:
            return lvl, threshold
    return None
