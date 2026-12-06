from __future__ import annotations

NEUTRALIZATION_VALUES: frozenset[str] = frozenset({"none", "market", "sector", "industry"})
PASTEURIZE_VALUES: frozenset[str] = frozenset({"on", "off"})
NAN_HANDLING_VALUES: frozenset[str] = PASTEURIZE_VALUES

__all__ = [
    "NAN_HANDLING_VALUES",
    "NEUTRALIZATION_VALUES",
    "PASTEURIZE_VALUES",
]
