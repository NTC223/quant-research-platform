import pytest

from app.pool.daily import DailyPoint, compute_daily_point


def test_pnl_uses_yesterdays_weights_not_todays():
    point = compute_daily_point(
        weights_today={"A": 1.0, "B": -1.0},
        weights_yesterday={"A": 2.0, "B": 0.0},
        returns_today={"A": 0.10, "B": 0.50},
    )
    assert point.daily_pnl == pytest.approx(0.20)


def test_first_day_in_pool_has_zero_pnl_but_still_produces_a_point():
    point = compute_daily_point(
        weights_today={"A": 1.0},
        weights_yesterday=None,
        returns_today={"A": 0.10},
    )
    assert point.daily_pnl == 0.0
    assert point.holdings == {"A": 1.0}


def test_symbol_missing_from_returns_contributes_zero_not_nan():
    point = compute_daily_point(
        weights_today={"A": 1.0},
        weights_yesterday={"A": 1.0, "GONE": 5.0},
        returns_today={"A": 0.10},
    )
    assert point.daily_pnl == pytest.approx(0.10)


def test_turnover_is_absolute_weight_change_from_yesterday():
    point = compute_daily_point(
        weights_today={"A": 1.0, "B": 0.0},
        weights_yesterday={"A": 0.0, "B": 1.0},
        returns_today={"A": 0.0, "B": 0.0},
    )
    assert point.turnover == pytest.approx(2.0)


def test_turnover_on_first_day_is_full_book():
    point = compute_daily_point(
        weights_today={"A": 1.0, "B": -1.0},
        weights_yesterday=None,
        returns_today={},
    )
    assert point.turnover == pytest.approx(2.0)


def test_daily_point_is_stable_when_only_the_display_symbol_changes() -> None:
    from app.pool.daily import compute_daily_point

    yesterday = {"S00000000000A001": 0.5, "S00000000000A002": -0.5}
    today = {"S00000000000A001": 0.5, "S00000000000A002": -0.5}
    returns = {"S00000000000A001": 0.02, "S00000000000A002": 0.01}
    point = compute_daily_point(today, yesterday, returns)
    assert point.turnover == 0.0


def test_daily_point_adds_intraday_execution_on_traded_weight():
    point = compute_daily_point({"A": 150.0}, {"A": 100.0}, {"A": 0.01}, exec_today={"A": 0.02})
    assert point.daily_pnl == pytest.approx(2.0)


def test_daily_point_without_exec_is_unchanged():
    assert compute_daily_point({"A": 150.0}, {"A": 100.0}, {"A": 0.01}).daily_pnl == pytest.approx(1.0)


def test_daily_point_first_day_has_zero_pnl_even_with_exec_today():
    point = compute_daily_point({"A": 150.0}, None, {"A": 0.01}, exec_today={"A": 0.02})
    assert point.daily_pnl == 0.0


