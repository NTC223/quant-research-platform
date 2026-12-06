from __future__ import annotations

from typing import Iterable
from app.services.portfolio import EXECUTION_PRICE

GROUP_COL_BY_NEUTRALIZATION = {
    "sector": "vendor_sector",
    "industry": "fama_industry",
}
_GROUP_FIELDS = GROUP_COL_BY_NEUTRALIZATION


def fields_needed(
    artifact_fields: Iterable[str],
    neutralization: str | None = None,
    execution_price: str | None = None,
) -> frozenset[str]:
    needed = set(artifact_fields)
    needed.add("returns")
    exec_price = execution_price if execution_price is not None else EXECUTION_PRICE
    if exec_price == "vwap":
        needed.update({"close", "vwap"})
    if neutralization:
        group_col = GROUP_COL_BY_NEUTRALIZATION.get(neutralization)
        if group_col:
            needed.add(group_col)
        elif neutralization in {"vendor_sector", "vendor_industry", "fama_industry"}:
            needed.add(neutralization)
    return frozenset(needed)
