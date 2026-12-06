from __future__ import annotations

from typing import Any, Literal, TypedDict

CheckStatus = Literal["pass", "fail", "pending"]


class Check(TypedDict):
    stage: int
    name: str
    status: CheckStatus
    value: float | None
    threshold: float | None
    detail: dict[str, Any]


def check(
    stage: int,
    name: str,
    status: CheckStatus,
    value: float | None = None,
    threshold: float | None = None,
    **detail: Any,
) -> Check:
    d = detail.get("detail")
    if len(detail) == 1 and isinstance(d, dict):
        det = d
    else:
        det = detail
    return {
        "stage": stage,
        "name": name,
        "status": status,
        "value": value,
        "threshold": threshold,
        "detail": det,
    }
