import datetime as dt
import pytest

from apps.worker.app.services.is_window import (
    ISWindow,
    InsufficientHistoryError,
    resolve_is_window,
)


def _trading_days(start: dt.date, end: dt.date) -> list[dt.date]:
    days = []
    curr = start
    while curr <= end:
        if curr.weekday() < 5:
            days.append(curr)
        curr += dt.timedelta(days=1)
    return days


def test_window_is_five_full_calendar_years_before_anchors_year() -> None:
    days = _trading_days(dt.date(1996, 1, 2), dt.date(2026, 9, 8))
    w = resolve_is_window(dt.date(2026, 9, 8), days, test_period_years=0)
    assert w.anchor_date == dt.date(2026, 9, 8)
    assert w.is_start_date.year == 2019 and w.is_start_date.month == 1
    assert w.is_end_date.year == 2023 and w.is_end_date.month == 12
    assert w.test_start_date is None


def test_boundaries_snap_inward_not_to_nearest() -> None:
    days = _trading_days(dt.date(1996, 1, 2), dt.date(2026, 9, 8))
    w = resolve_is_window(dt.date(2026, 9, 8), days, 0)
    assert w.is_start_date == dt.date(2019, 1, 1)
    assert w.is_end_date == dt.date(2023, 12, 29)
    assert w.is_start_date in days and w.is_end_date in days


def test_test_period_splits_inside_is() -> None:
    days = _trading_days(dt.date(1996, 1, 2), dt.date(2026, 9, 8))
    w = resolve_is_window(dt.date(2026, 9, 8), days, test_period_years=1)
    assert w.is_start_date < w.test_start_date < w.is_end_date


def test_insufficient_history_fails_loudly_with_numbers() -> None:
    days = _trading_days(dt.date(2023, 1, 3), dt.date(2026, 9, 8))
    with pytest.raises(InsufficientHistoryError) as exc:
        resolve_is_window(dt.date(2026, 9, 8), days, 0)
    assert "7" in str(exc.value)


def test_same_anchor_gives_same_window() -> None:
    days = _trading_days(dt.date(1996, 1, 2), dt.date(2026, 9, 8))
    a = resolve_is_window(dt.date(2026, 9, 8), days, 1)
    b = resolve_is_window(dt.date(2026, 9, 8), days, 1)
    assert a == b


_NYSE_2023_HOLIDAYS = {
    dt.date(2023, 1, 2), dt.date(2023, 1, 16), dt.date(2023, 2, 20), dt.date(2023, 4, 7),
    dt.date(2023, 5, 29), dt.date(2023, 6, 19), dt.date(2023, 7, 4), dt.date(2023, 9, 4),
    dt.date(2023, 11, 23), dt.date(2023, 12, 25),
}


def test_test_start_is_first_session_of_final_year() -> None:
    days = [d for d in _trading_days(dt.date(2015, 1, 2), dt.date(2026, 9, 8)) if d not in _NYSE_2023_HOLIDAYS]
    w = resolve_is_window(dt.date(2026, 9, 8), days, test_period_years=1)
    assert w.is_end_date == dt.date(2023, 12, 29)
    assert w.test_start_date == dt.date(2023, 1, 3)
    assert sum(1 for d in days if w.test_start_date <= d <= w.is_end_date) == 250


def test_test_period_zero_none() -> None:
    days = _trading_days(dt.date(2015, 1, 2), dt.date(2026, 9, 8))
    assert resolve_is_window(dt.date(2026, 9, 8), days, test_period_years=0).test_start_date is None
