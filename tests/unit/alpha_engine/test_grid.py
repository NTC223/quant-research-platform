import datetime as dt
import polars as pl
from alpha_engine.grid import build_grid

D = [dt.date(2026, 1, 5), dt.date(2026, 1, 6), dt.date(2026, 1, 7)]


def test_grid_is_full_cross_product() -> None:
    sparse = pl.DataFrame({"date": [D[0], D[2]], "security_id": ["A", "B"], "close": [1.0, 2.0]})
    grid = build_grid(D, ["A", "B"], sparse)
    assert grid.height == 6


def test_missing_cells_are_null_not_dropped() -> None:
    sparse = pl.DataFrame({"date": [D[0]], "security_id": ["A"], "close": [1.0]})
    grid = build_grid(D, ["A", "B"], sparse)
    assert grid["close"].null_count() == 5


def test_sorted_by_symbol_then_date() -> None:
    sparse = pl.DataFrame({"date": [], "security_id": [], "close": []},
                          schema={"date": pl.Date, "security_id": pl.Utf8, "close": pl.Float64})
    grid = build_grid(D, ["B", "A"], sparse)
    assert grid["security_id"].to_list() == ["A", "A", "A", "B", "B", "B"]
    assert grid.filter(pl.col("security_id") == "A")["date"].to_list() == D
