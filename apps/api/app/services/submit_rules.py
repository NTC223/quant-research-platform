from __future__ import annotations

from typing import Any


def is_gate_passes(is_gate: dict | list | None) -> bool:
    if is_gate is None:
        return False
    if isinstance(is_gate, dict):
        checks = is_gate.get("checks", list(is_gate.values()))
    elif isinstance(is_gate, list):
        checks = is_gate
    else:
        return False

    if not checks:
        return False

    for c in checks:
        if isinstance(c, dict) and c.get("status") == "FAIL":
            return False
    return True
