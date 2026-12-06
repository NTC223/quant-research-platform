from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal

import numpy as np


class Level(str, Enum):
    NATIVE = "native"
    KERNEL = "kernel"
    COMPOSED = "composed"
    DEFINITION = "definition"
    EXTERNAL = "external"


class Label(str, Enum):
    MATCH = "MATCH"
    MATCH_WITH_SHIM = "MATCH_WITH_SHIM"
    MISMATCH = "MISMATCH"
    KNOWN_DIVERGENCE = "KNOWN_DIVERGENCE"
    GATE_FAILED = "GATE_FAILED"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    NOT_INSTALLED = "NOT_INSTALLED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


LABEL_SEVERITY: dict[Label, int] = {
    Label.MISMATCH: 7,
    Label.GATE_FAILED: 6,
    Label.KNOWN_DIVERGENCE: 5,
    Label.MATCH_WITH_SHIM: 4,
    Label.MATCH: 3,
    Label.INSUFFICIENT_DATA: 2,
    Label.NOT_APPLICABLE: 1,
    Label.NOT_INSTALLED: 0,
}


@dataclass(frozen=True)
class Convention:
    name: str
    kind: Literal["input_prep", "output_shim"]
    formula: str
    reason: str


@dataclass
class SourceOutput:
    value: np.ndarray
    raw: np.ndarray | None
    conventions: tuple[Convention, ...]
    level: Level
    core: str


class NotApplicable(Exception):
    pass
