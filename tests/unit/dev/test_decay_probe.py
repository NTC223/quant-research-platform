import datetime as dt
import polars as pl
import pytest

from scripts.dev.decay_probe import (
    compute_daily_turnover,
    decay_signal_dense,
    decay_signal_non_null_weighted,
    pearson_corr,
    restrict_then_decay_and_restrict,
)


def test_decay_signal_non_null_weighted():
    days = [dt.date(2024, 1, d) for d in range(2, 5)]
    df = pl.DataFrame({
        "security_id": ["A", "A", "A", "B", "B", "B"],
        "date": [days[0], days[1], days[2], days[0], days[1], days[2]],
        "signal": [10.0, None, 30.0, 5.0, 5.0, 5.0],
    })
    res = decay_signal_non_null_weighted(df, ["signal"], decay=2)
    res_a = res.filter(pl.col("security_id") == "A").sort("date")["signal"].to_list()
    res_b = res.filter(pl.col("security_id") == "B").sort("date")["signal"].to_list()

    assert res_a[0] is None
    assert res_b[0] is None

    assert res_a[1] == 10.0
    assert res_a[2] == 30.0

    assert res_b[1] == 5.0
    assert res_b[2] == 5.0


def test_decay_signal_dense():
    days = [dt.date(2024, 1, d) for d in range(2, 5)]
    df = pl.DataFrame({
        "security_id": ["A", "A", "A", "B", "B", "B"],
        "date": [days[0], days[1], days[2], days[0], days[1], days[2]],
        "signal": [10.0, None, 30.0, 5.0, 5.0, 5.0],
    })
    res = decay_signal_dense(df, ["signal"], decay=2)
    res_a = res.filter(pl.col("security_id") == "A").sort("date")["signal"].to_list()
    res_b = res.filter(pl.col("security_id") == "B").sort("date")["signal"].to_list()

    assert res_a[0] is None
    assert res_a[1] is None
    assert res_a[2] is None

    assert res_b[0] is None
    assert res_b[1] == 5.0
    assert res_b[2] == 5.0


def test_compute_daily_turnover():
    days = [dt.date(2024, 1, 2), dt.date(2024, 1, 3), dt.date(2024, 1, 4)]
    weights = pl.DataFrame([
        {"date": days[0], "security_id": "A", "w": 10_000_000.0},
        {"date": days[0], "security_id": "B", "w": -10_000_000.0},
        {"date": days[1], "security_id": "A", "w": 10_000_000.0},
        {"date": days[1], "security_id": "B", "w": None},
        {"date": days[1], "security_id": "C", "w": -10_000_000.0},
        {"date": days[2], "security_id": "A", "w": 10_000_000.0},
        {"date": days[2], "security_id": "B", "w": None},
        {"date": days[2], "security_id": "C", "w": -10_000_000.0},
    ])
    to = compute_daily_turnover(weights, book_size=20_000_000.0)

    assert len(to) == 2
    assert to[0] == ("2024-01-03", 1.0)
    assert to[1] == ("2024-01-04", 0.0)


def test_restrict_then_decay_and_restrict_no_leak_finding3():
    days = [dt.date(2024, 1, 2), dt.date(2024, 1, 3)]
    frame = pl.DataFrame([
        {"date": days[0], "security_id": "A", "signal": 10.0},
        {"date": days[0], "security_id": "B", "signal": 20.0},
        {"date": days[1], "security_id": "A", "signal": 30.0},
        {"date": days[1], "security_id": "B", "signal": 40.0},
    ])
    membership = pl.DataFrame([
        {"date": days[0], "security_id": "A", "in_top3000": True},
        {"date": days[0], "security_id": "B", "in_top3000": False},
        {"date": days[1], "security_id": "A", "in_top3000": False},
        {"date": days[1], "security_id": "B", "in_top3000": True},
    ])

    out = restrict_then_decay_and_restrict(
        frame=frame,
        membership=membership,
        columns=["signal"],
        decay=2,
    )

    day2_a = out.filter((pl.col("date") == days[1]) & (pl.col("security_id") == "A"))["signal"].to_list()[0]
    day2_b = out.filter((pl.col("date") == days[1]) & (pl.col("security_id") == "B"))["signal"].to_list()[0]

    assert day2_a is None
    assert day2_b is not None


def test_pearson_corr():
    s1 = [("2024-01-02", 1.0), ("2024-01-03", 2.0), ("2024-01-04", 3.0)]
    s2 = [("2024-01-02", 2.0), ("2024-01-03", 4.0), ("2024-01-04", 6.0)]
    assert pearson_corr(s1, s2) == 1.0

    s_short = [("2024-01-02", 1.0), ("2024-01-03", 2.0)]
    assert pearson_corr(s_short, s2) is None

    s_const = [("2024-01-02", 5.0), ("2024-01-03", 5.0), ("2024-01-04", 5.0)]
    assert pearson_corr(s1, s_const) == 0.0
