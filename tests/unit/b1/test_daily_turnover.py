import datetime as dt

import polars as pl

from app.services.result_writer import _daily_turnover
from alpha_engine.entity import ENTITY_KEY


def test_daily_turnover_matches_abs_delta_over_book():
    d = [dt.date(2024, 1, i) for i in (2, 3, 4)]
    w = pl.DataFrame({
        "date": d * 2,
        ENTITY_KEY: [1, 1, 1, 2, 2, 2],
        "w": [10.0, 20.0, 20.0, -10.0, -10.0, 0.0],
    })
    out = _daily_turnover(w, [x.isoformat() for x in d] + ["2024-01-09"], 100.0)
    assert out == [None, 0.1, 0.1, None]


def test_daily_turnover_empty_weights():
    assert _daily_turnover(None, ["2024-01-02"], 100.0) == [None]
