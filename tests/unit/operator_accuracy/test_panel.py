import datetime as dt
import numpy as np
import polars as pl

from operator_accuracy.panel import make_panel


def _frame():
    d = [dt.date(2024, 1, i) for i in (1, 2, 3)]
    return pl.DataFrame({
        "date": [d[0], d[1], d[2], d[0], d[2]],
        "security_id": ["B", "B", "B", "A", "A"],
        "x": [1.0, 2.0, None, 4.0, 5.0],
        "y": [0.0] * 5,
        "g": ["u"] * 5,
    })


def test_panel_sorted_and_x_t():
    p = make_panel(_frame())
    assert p.frame["security_id"].to_list() == ["A", "A", "B", "B", "B"]
    assert p.row_in_symbol().tolist() == [0, 1, 0, 1, 2]
    assert p.col("x_t").tolist() == [0.0, 1.0, 0.0, 1.0, 2.0]
    assert np.isnan(p.col("x")[4])


def test_panel_ragged_groups():
    p = make_panel(_frame())
    assert [g.tolist() for g in p.by_symbol()] == [[0, 1], [2, 3, 4]]
    assert [g.tolist() for g in p.by_date()] == [[0, 2], [3], [1, 4]]
