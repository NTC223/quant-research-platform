import datetime as dt

import pytest

from app.pool.window import AlphaWindowSpec, pool_window, resolve_window


def test_pool_window_is_max_across_alphas_not_sum():
    specs = [
        AlphaWindowSpec(alpha_id=1, lookback_days=20, decay=4),
        AlphaWindowSpec(alpha_id=2, lookback_days=60, decay=1),
    ]
    assert pool_window(specs) == 60


def test_pool_window_includes_decay_warmup_minus_one():
    assert pool_window([AlphaWindowSpec(1, lookback_days=10, decay=4)]) == 13


def test_pool_window_of_empty_pool_is_zero():
    assert pool_window([]) == 0


def test_pool_window_floors_at_one_for_lookback_free_no_decay_alpha():
    assert pool_window([AlphaWindowSpec(1, lookback_days=0, decay=1)]) == 1


def test_resolve_window_counts_TRADING_days_not_calendar_days():
    trading = [dt.date(2026, 1, d) for d in (2, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16)]
    start, end = resolve_window(trading, dt.date(2026, 1, 15), pool_window=10)
    assert end == dt.date(2026, 1, 15)
    assert start == dt.date(2026, 1, 2)


def test_resolve_window_raises_when_history_too_short():
    trading = [dt.date(2026, 1, d) for d in (14, 15, 16)]
    with pytest.raises(ValueError, match="không đủ"):
        resolve_window(trading, dt.date(2026, 1, 16), pool_window=10)


def test_resolve_window_raises_when_logical_date_is_not_a_trading_day():
    trading = [dt.date(2026, 1, d) for d in (14, 15, 16)]
    with pytest.raises(ValueError, match="không phải ngày giao dịch"):
        resolve_window(trading, dt.date(2026, 1, 17), pool_window=1)
