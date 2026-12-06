import datetime as dt

import polars as pl
import pytest

from wq_e2e import run_expr, ts_frame


def test_counter_increments_per_day():
    assert run_expr("ts_step(1)", ts_frame(x=[5.0, 6.0, 7.0])) == [1.0, 2.0, 3.0]


def test_counter_scaled_by_d():
    assert run_expr("ts_step(2)", ts_frame(x=[5.0, 6.0, 7.0])) == [2.0, 4.0, 6.0]


def test_counter_same_for_every_symbol():
    f = pl.DataFrame({"date": [dt.date(2024, 6, 1), dt.date(2024, 6, 2)] * 2,
                      "security_id": ["A", "A", "B", "B"], "x": [1.0, 2.0, 3.0, 4.0]})
    assert run_expr("ts_step(1)", f) == [1.0, 2.0, 1.0, 2.0]


def test_wq_example_regression_on_ts_step_gives_slope():
    f = ts_frame(y=[3.0, 6.0, 9.0, 12.0, 15.0])
    assert run_expr("ts_regression(y, ts_step(1), 5, rettype=2)", f)[-1] == pytest.approx(3.0)
