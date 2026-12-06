import pytest

from app.pool.drawdown import compute_drawdown

BOOK = 20_000_000.0


def test_drawdown_denominator_is_half_book_not_peak_equity():
    drop = 0.22 * 0.5 * BOOK
    assert compute_drawdown([0.0, -drop], BOOK) == pytest.approx(-0.22)


def test_drawdown_denominator_does_not_drift_with_profit():
    drop = 0.10 * 0.5 * BOOK
    early = compute_drawdown([0.0, -drop], BOOK)
    late = compute_drawdown([1_000_000.0, 1_000_000.0, -drop], BOOK)
    assert early == pytest.approx(late)


def test_drawdown_is_max_to_date_not_current_drawdown():
    drop = 0.15 * 0.5 * BOOK
    assert compute_drawdown([0.0, -drop, drop], BOOK) == pytest.approx(-0.15)


def test_drawdown_of_monotonically_rising_equity_is_zero():
    assert compute_drawdown([100.0, 200.0, 300.0], BOOK) == pytest.approx(0.0)


def test_drawdown_of_empty_series_is_zero():
    assert compute_drawdown([], BOOK) == 0.0


def test_book_size_comes_from_one_shared_constant():
    from app.pool.drawdown import BOOK_SIZE_DEFAULT
    from app.services.result_writer import BOOK_SIZE_DEFAULT as WRITER_BOOK

    assert BOOK_SIZE_DEFAULT is WRITER_BOOK


def test_pool_drawdown_matches_engine():
    import polars as pl
    from app.services.metrics import compute_metrics

    pnl = [-1_000_000.0, -1_000_000.0, 3_000_000.0, -1_000_000.0]
    weights = pl.DataFrame(schema={"date": pl.Date, "security_id": pl.String, "w": pl.Float64})
    m = compute_metrics(pnl, weights, book_size=BOOK)
    dd_pool = compute_drawdown(pnl, book_size=BOOK)
    assert dd_pool == pytest.approx(m.max_drawdown)
    assert dd_pool == pytest.approx(-0.1)

