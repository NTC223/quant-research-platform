import datetime as dt
import pytest
from app.services.is_window import InsufficientHistoryError, resolve_is_window
from app.services.os_window import resolve_os_window

DAYS = [dt.date(2018, 1, 1) + dt.timedelta(days=i) for i in range(3000)]


def test_os_window_starts_first_calendar_year_after_is_end():
    anchor = DAYS[-1]
    w = resolve_os_window(anchor, DAYS)
    assert w.os_end_date == anchor
    assert w.os_start_date.year == anchor.year - 2
    assert w.os_start_date >= dt.date(anchor.year - 2, 1, 1)
    assert (w.os_start_date - dt.date(anchor.year - 2, 1, 1)).days <= 4


def test_is_and_os_are_adjacent_calendar_years_no_gap_no_overlap():
    anchor = DAYS[-1]
    is_window = resolve_is_window(anchor, DAYS, test_period_years=0)
    os_window = resolve_os_window(anchor, DAYS)
    assert is_window.is_end_date.year == anchor.year - 3
    assert os_window.os_start_date.year == anchor.year - 2
    assert is_window.is_end_date < os_window.os_start_date


def test_fails_loud_when_history_is_shorter_than_two_years():
    short = [dt.date(2025, 1, 1) + dt.timedelta(days=i) for i in range(30)]
    with pytest.raises(InsufficientHistoryError):
        resolve_os_window(short[-1], short)
