from __future__ import annotations

from typing import Any


def classify_error(status: int, payload: Any = None) -> str:
    if 200 <= status < 300:
        return "unknown"
    if status == 429:
        return "quota_exhausted"
    return "unknown"
