import datetime as dt
import numpy as np
import polars as pl

from operator_accuracy.cases import OperatorCase
from operator_accuracy.engine_runner import run_case
from operator_accuracy.panel import make_panel


def _ts(vals):
    n = len(vals)
    return make_panel(pl.DataFrame({
        "date": [dt.date(2024, 1, 1) + dt.timedelta(i) for i in range(n)],
        "security_id": ["A"] * n,
        "x": vals,
        "y": [1.0] * n,
        "g": ["u"] * n,
    }))


def test_run_case_not_rounded():
    p = _ts([1.0, 2.0, 4.0])
    c = OperatorCase("divide", "divide", "divide(x, 3)", {}, "elementwise")
    out = run_case(c, p)
    assert out[0] == 1.0 / 3.0


def test_run_case_null_is_nan_and_order():
    p = _ts([6.0, 2.0, 8.0, 5.0, 9.0])
    out = run_case(OperatorCase("m", "ts_mean", "ts_mean(x, 5)", {"d": 5}, "time_series"), p)
    assert np.isnan(out[:4]).all() and out[4] == 6.0
