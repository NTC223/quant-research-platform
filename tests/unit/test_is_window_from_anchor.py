from __future__ import annotations

import datetime as dt
import pytest

from app.services.is_window import resolve_is_window, is_window_bounds
from app.services.os_window import resolve_os_window, os_window_bounds


def _mock_trading_days(start: dt.date, end: dt.date) -> list[dt.date]:
    days = []
    curr = start
    while curr <= end:
        if curr.weekday() < 5 and not (curr.month == 1 and curr.day == 1):
            days.append(curr)
        curr += dt.timedelta(days=1)
    return days


DEV_RUN_1 = {
    "anchor": dt.date(2026, 10, 29),
    "is_start": dt.date(2019, 1, 2),
    "is_end": dt.date(2023, 12, 29),
    "test_start": dt.date(2023, 1, 2),
    "test_period_years": 1,
}
DEV_RUN_2 = {
    "anchor": dt.date(2026, 11, 2),
    "is_start": dt.date(2019, 1, 2),
    "is_end": dt.date(2023, 12, 29),
    "test_start": None,
    "test_period_years": 0,
}
DEV_RUN_3 = {
    "anchor": dt.date(2026, 11, 3),
    "is_start": dt.date(2019, 1, 2),
    "is_end": dt.date(2023, 12, 29),
    "test_start": None,
    "test_period_years": 0,
}
DEV_RUN_OS = {
    "anchor": dt.date(2026, 11, 3),
    "os_start": dt.date(2024, 1, 2),
    "os_end": dt.date(2026, 11, 3),
}


def test_window_matches_old_columns() -> None:
    trading_days = _mock_trading_days(dt.date(2018, 1, 1), dt.date(2026, 11, 30))

    w1 = resolve_is_window(
        DEV_RUN_1["anchor"], trading_days, test_period_years=DEV_RUN_1["test_period_years"]
    )
    assert w1.is_start_date == DEV_RUN_1["is_start"]
    assert w1.is_end_date == DEV_RUN_1["is_end"]
    assert w1.test_start_date == DEV_RUN_1["test_start"]

    w2 = resolve_is_window(
        DEV_RUN_2["anchor"], trading_days, test_period_years=DEV_RUN_2["test_period_years"]
    )
    assert w2.is_start_date == DEV_RUN_2["is_start"]
    assert w2.is_end_date == DEV_RUN_2["is_end"]
    assert w2.test_start_date is None

    w3 = resolve_is_window(
        DEV_RUN_3["anchor"], trading_days, test_period_years=DEV_RUN_3["test_period_years"]
    )
    assert w3.is_start_date == DEV_RUN_3["is_start"]
    assert w3.is_end_date == DEV_RUN_3["is_end"]
    assert w3.test_start_date is None

    w_os = resolve_os_window(DEV_RUN_OS["anchor"], trading_days)
    assert w_os.os_start_date == DEV_RUN_OS["os_start"]
    assert w_os.os_end_date == DEV_RUN_OS["os_end"]


def test_raw_window_bounds() -> None:
    is_bounds = is_window_bounds(DEV_RUN_1["anchor"])
    assert is_bounds == (dt.date(2019, 1, 1), dt.date(2023, 12, 31))

    os_bounds = os_window_bounds(DEV_RUN_OS["anchor"])
    assert os_bounds == (dt.date(2024, 1, 1), DEV_RUN_OS["anchor"])
