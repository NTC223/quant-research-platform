import datetime as dt

import polars as pl

from alpha_engine.polars_ops import POLARS_OPERATORS as P

D0 = dt.date(2024, 6, 1)


def _row(**cols):
    n = len(next(iter(cols.values())))
    return pl.DataFrame({"date": [D0] * n, "security_id": [f"S{i}" for i in range(n)], **cols})


def _eval(frame, expr):
    return frame.with_columns(expr.alias("r"))["r"].to_list()


def test_and_numeric_truthiness_and_null():
    f = _row(a=[1.0, 2.0, -1.0, 0.0, None], b=[1.0, -3.0, 1.0, 1.0, 1.0])
    assert _eval(f, P["and"](pl.col("a"), pl.col("b"))) == [True, True, True, False, None]


def test_or_numeric_truthiness_and_null():
    f = _row(a=[-1.0, 0.0, 0.5, None], b=[-2.0, 3.0, -1.0, 1.0])
    assert _eval(f, P["or"](pl.col("a"), pl.col("b"))) == [True, True, True, None]


def test_not_numeric():
    f = _row(a=[1.0, 0.0, -1.0, None])
    assert _eval(f, P["not"](pl.col("a"))) == [False, True, False, None]


def test_if_else_numeric_condition():
    f = _row(c=[1.0, -1.0, 0.0, None], a=[10.0] * 4, b=[20.0] * 4)
    assert _eval(f, P["if_else"](pl.col("c"), pl.col("a"), pl.col("b"))) == [10.0, 10.0, 20.0, None]


def _tw_frame(exit_values):
    n = 5
    return pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i) for i in range(n)], "security_id": ["A"] * n,
        "e": [1.0, 0.0, 1.0, 0.0, 0.0], "v": [1.0, 2.0, 3.0, 4.0, 5.0], "z": exit_values,
    })


def test_trade_when_exit_minus_one_never_exits():
    f = _tw_frame([-1.0] * 5)
    assert _eval(f, P["trade_when"](pl.col("e"), pl.col("v"), pl.col("z"))) == [1.0, 1.0, 3.0, 3.0, 3.0]


def test_trade_when_exit_scalar_minus_one():
    f = _tw_frame([0.0] * 5)
    assert _eval(f, P["trade_when"](pl.col("e"), pl.col("v"), -1)) == [1.0, 1.0, 3.0, 3.0, 3.0]


def test_trade_when_numeric_exit_fires_on_positive():
    f = _tw_frame([0.0, 0.0, 0.0, 1.0, 0.0])
    assert _eval(f, P["trade_when"](pl.col("e"), pl.col("v"), pl.col("z"))) == [1.0, 1.0, 3.0, None, None]


def test_trade_when_null_condition_does_not_fire():
    f = _tw_frame([None, None, None, None, None])
    assert _eval(f, P["trade_when"](pl.col("e"), pl.col("v"), pl.col("z"))) == [1.0, 1.0, 3.0, 3.0, 3.0]


def test_trade_when_null_entry_does_not_fire():
    f = _tw_frame([0.0] * 5).with_columns(pl.Series("e", [1.0, 0.0, None, 0.0, 0.0]))
    assert _eval(f, P["trade_when"](pl.col("e"), pl.col("v"), pl.col("z"))) == [1.0, 1.0, 1.0, 1.0, 1.0]
