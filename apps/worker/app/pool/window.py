from __future__ import annotations

import datetime as dt
from dataclasses import dataclass


@dataclass(frozen=True)
class AlphaWindowSpec:
    alpha_id: int
    lookback_days: int
    decay: int


def pool_window(specs: list[AlphaWindowSpec]) -> int:
    if not specs:
        return 0
    return max(1, max(spec.lookback_days + spec.decay - 1 for spec in specs))


def resolve_window(
    trading_days: list[dt.date], logical_date: dt.date, pool_window: int
) -> tuple[dt.date, dt.date]:
    try:
        end_idx = trading_days.index(logical_date)
    except ValueError:
        raise ValueError(
            f"logical_date {logical_date} không phải ngày giao dịch trong dim_date"
        ) from None

    start_idx = end_idx - pool_window + 1
    if start_idx < 0:
        raise ValueError(
            f"Lịch sử không đủ: cần {pool_window} ngày giao dịch tính đến "
            f"{logical_date}, chỉ có {end_idx + 1}"
        )
    return trading_days[start_idx], trading_days[end_idx]
