from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Tolerance:
    ne: float
    exact: bool = False


DEFAULT_CONFIG_PATH = Path(__file__).parent / "config" / "tolerances.yaml"


def load_tolerances(path: Path | None = None) -> dict[str, Tolerance]:
    cfg_path = path or DEFAULT_CONFIG_PATH
    with open(cfg_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    tolerances: dict[str, Tolerance] = {}
    for name, values in data.items():
        tolerances[name] = Tolerance(
            ne=float(values.get("ne", 0.0)),
            exact=bool(values.get("exact", False)),
        )
    return tolerances
