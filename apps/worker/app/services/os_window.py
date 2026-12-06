from __future__ import annotations

import datetime as dt
from bisect import bisect_left
from dataclasses import dataclass
from typing import Sequence

from app.services.is_window import InsufficientHistoryError


@dataclass(frozen=True)
class OSWindow:
    anchor_date: dt.date
    os_start_date: dt.date
    os_end_date: dt.date

    def as_backtest_window(self) -> "ISWindow":
        from app.services.is_window import ISWindow

        return ISWindow(
            anchor_date=self.anchor_date,
            is_start_date=self.os_start_date,
            is_end_date=self.os_end_date,
            test_start_date=None,
        )


def resolve_os_window(anchor_date: dt.date, trading_days: Sequence[dt.date]) -> OSWindow:
    if not trading_days:
        raise InsufficientHistoryError("Cannot resolve OS window: trading_days is empty.")

    days = sorted(set(trading_days))
    raw_start = dt.date(anchor_date.year - 2, 1, 1)

    idx = bisect_left(days, raw_start)
    if idx >= len(days) or days[idx] > anchor_date:
        raise InsufficientHistoryError(
            f"Insufficient trading history: requires a trading day on/after {raw_start} "
            f"(OS window start) up to anchor {anchor_date}, but none found."
        )
    os_start_date = days[idx]
    if (os_start_date - raw_start).days > 4:
        raise InsufficientHistoryError(
            f"Insufficient trading history: requires at least 2 years of history before anchor {anchor_date} "
            f"(target OS start {raw_start}), but earliest available trading day at/after that is {os_start_date}."
        )
    return OSWindow(anchor_date=anchor_date, os_start_date=os_start_date, os_end_date=anchor_date)


def os_window_bounds(anchor_date: dt.date) -> tuple[dt.date, dt.date]:
    year = anchor_date.year
    return dt.date(year - 2, 1, 1), anchor_date

