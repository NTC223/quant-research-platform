from __future__ import annotations

import datetime as dt


class InsufficientHistoryError(Exception):
    pass


def is_window_bounds(anchor_date: dt.date) -> tuple[dt.date, dt.date]:
    year = anchor_date.year
    return dt.date(year - 7, 1, 1), dt.date(year - 3, 12, 31)


def os_window_bounds(anchor_date: dt.date) -> tuple[dt.date, dt.date]:
    year = anchor_date.year
    return dt.date(year - 2, 1, 1), anchor_date
