import math

from app.pool.sharpe import trailing_sharpe


def test_returns_none_when_fewer_points_than_window() -> None:
    assert trailing_sharpe([1.0] * 59, window=60) is None


def test_uses_last_window_points_only() -> None:
    pnl = [-100.0] * 100 + [12.0, 8.0] * 30
    got = trailing_sharpe(pnl, window=60)
    assert got is not None and got > 0.0


def test_annualised_with_ddof_one() -> None:
    pnl = [1.0, 2.0, 3.0, 4.0]
    mean, sd = 2.5, math.sqrt(((1.5**2) + (0.5**2) + (0.5**2) + (1.5**2)) / 3)
    assert trailing_sharpe(pnl, window=4) == (mean / sd) * math.sqrt(250)


def test_zero_variance_returns_none_not_inf() -> None:
    assert trailing_sharpe([5.0] * 60, window=60) is None


def test_counts_rows_not_calendar_days() -> None:
    assert trailing_sharpe([1.0, -1.0] * 30, window=60) is not None
