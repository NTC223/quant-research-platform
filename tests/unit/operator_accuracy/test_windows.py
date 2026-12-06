from __future__ import annotations

import datetime as dt
import numpy as np
import pandas as pd
import polars as pl
import pytest

from operator_accuracy.panel import make_panel
from operator_accuracy.windows import per_group, sliding


def test_sliding_matches_pandas_rolling_identity():
    v = np.array([1.0, 2.0, np.nan, 4.0, 5.0, 6.0])
    w = sliding(v, 3)
    assert w.shape == (6, 3)
    assert np.isnan(w[0, :2]).all() and w[0, 2] == 1.0
    exp = (
        pd.Series(v)
        .rolling(3, min_periods=1)
        .apply(lambda a: a[-1], raw=True)
        .to_numpy()
    )
    assert np.array_equal(w[:, -1], v, equal_nan=True) and np.array_equal(exp, v, equal_nan=True)
    assert w[5].tolist() == [4.0, 5.0, 6.0]


def test_per_group_execution():
    df = pl.DataFrame({
        "date": [dt.date(2024, 1, 1)] * 4,
        "security_id": ["A", "B", "C", "D"],
        "x": [10.0, 20.0, 30.0, 40.0],
        "g": ["G1", "G1", "G2", "G2"],
    })
    p = make_panel(df)
    res = per_group(p, p.by_symbol(), lambda x: x * 2, "x")
    assert res.tolist() == [20.0, 40.0, 60.0, 80.0]
