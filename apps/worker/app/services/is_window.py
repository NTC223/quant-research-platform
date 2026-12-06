from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
import datetime as dt
from typing import Sequence


class InsufficientHistoryError(Exception):
    pass


@dataclass(frozen=True)
class ISWindow:
    anchor_date: dt.date
    is_start_date: dt.date
    is_end_date: dt.date
    test_start_date: dt.date | None = None


def _snap_forward(target: dt.date, sorted_days: Sequence[dt.date]) -> dt.date | None:
    idx = bisect_left(sorted_days, target)
    return sorted_days[idx] if idx < len(sorted_days) else None


def _snap_backward(target: dt.date, sorted_days: Sequence[dt.date]) -> dt.date | None:
    idx = bisect_right(sorted_days, target) - 1
    return sorted_days[idx] if idx >= 0 else None


def resolve_is_window(
    anchor_date: dt.date,
    trading_days: Sequence[dt.date],
    test_period_years: int = 0,
) -> ISWindow:
    if not trading_days:
        raise InsufficientHistoryError(
            "Cannot resolve IS window: trading_days is empty. Requires at least 7 years of history."
        )

    if test_period_years < 0:
        raise ValueError(f"test_period_years must be >= 0, got {test_period_years}")

    sorted_days = sorted(set(trading_days))

    year = anchor_date.year
    raw_is_start = dt.date(year - 7, 1, 1)
    raw_is_end = dt.date(year - 3, 12, 31)

    is_start_date = _snap_forward(raw_is_start, sorted_days)
    is_end_date = _snap_backward(raw_is_end, sorted_days)

    if is_start_date is None or is_end_date is None or (is_start_date - raw_is_start).days > 4:
        raise InsufficientHistoryError(
            f"Insufficient trading history: requires at least 7 years of history before anchor {anchor_date} "
            f"(target IS start {raw_is_start}), but earliest available trading day is {sorted_days[0]}."
        )

    test_start_date: dt.date | None = None
    if test_period_years > 0:
        boundary = dt.date(is_end_date.year - test_period_years, 12, 31)
        idx = bisect_right(sorted_days, boundary)
        test_start_date = sorted_days[idx] if idx < len(sorted_days) else is_end_date

        if not (is_start_date < test_start_date < is_end_date):
            raise ValueError(
                f"test_start_date ({test_start_date}) must be strictly between "
                f"is_start_date ({is_start_date}) and is_end_date ({is_end_date}) "
                f"for test_period_years={test_period_years}."
            )

    return ISWindow(
        anchor_date=anchor_date,
        is_start_date=is_start_date,
        is_end_date=is_end_date,
        test_start_date=test_start_date,
    )


def is_window_bounds(anchor_date: dt.date) -> tuple[dt.date, dt.date]:
    year = anchor_date.year
    return dt.date(year - 7, 1, 1), dt.date(year - 3, 12, 31)

