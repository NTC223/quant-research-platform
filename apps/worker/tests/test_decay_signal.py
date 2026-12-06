import asyncio
import datetime as dt
import random
from pathlib import Path
from unittest import mock

import polars as pl
import pytest

from alpha_dsl import OperatorRegistry, compile_alpha
from alpha_dsl.yaml_catalog import load_catalog_dir
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.iceberg_reader import LoadProvenance
from app.services.backtest import BacktestService
from app.services.is_window import resolve_is_window
from app.services.settings_validation import validate_settings

DAYS = [dt.date(2010, 1, 1) + dt.timedelta(days=i) for i in range(5000)]
WINDOW = resolve_is_window(DAYS[-1], DAYS, 0)
NAMES = ["A", "B", "C", "D"]
BOOK = 20_000_000.0
LEAVE_DAY = WINDOW.is_start_date + dt.timedelta(days=40)


def _fields():
    rng = random.Random(7)
    rows = [(d, s, 10.0, 10.0, rng.uniform(-0.05, 0.05)) for d in DAYS for s in NAMES]
    return pl.DataFrame(
        rows, schema=["date", "security_id", "close", "vwap", "returns"], orient="row",
    ).with_columns(pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))


def _membership(d_out=None):
    rows = [(d, s, not (s == "D" and d_out is not None and d >= d_out)) for d in DAYS for s in NAMES]
    return pl.DataFrame(rows, schema=["date", "security_id", "in_top3000"], orient="row")


def _run(expression, *, decay, neutralization="market", d_out=None):
    artifact = compile_alpha(expression, alpha_id="t", field_catalog=load_catalog_dir(Path("configs/fields")),
                             operator_registry=OperatorRegistry()).to_dict()
    settings = validate_settings({"neutralization": neutralization, "pasteurize": "on", "truncation": 0.0,
                                  "decay": decay, "book_size": BOOK, "test_period_years": 0})

    async def _no_progress(_p, _s):
        return None

    with mock.patch("app.services.backtest.load_fields", return_value=(_fields(), LoadProvenance("b1", {}))), \
         mock.patch("app.services.backtest.load_universe_membership", return_value=_membership(d_out)):
        _m, weights, pnl_df, _p, _mm, _d, *_rest = asyncio.run(BacktestService()._run_window(
            artifact=artifact, resolved_settings=settings, window=WINDOW, all_days=DAYS,
            build_id=None, catalog=None, update_progress=_no_progress,
        ))
    return weights, pnl_df


def test_setting_decay_matches_decay_operator_up_to_neutralization_order():
    _, by_setting = _run("rank(-returns)", decay=5)
    _, by_operator = _run("ts_decay_linear(rank(-returns), 5, dense = false)", decay=0)
    a = dict(zip(by_setting["date"].to_list(), by_setting["pnl"].to_list()))
    b = dict(zip(by_operator["date"].to_list(), by_operator["pnl"].to_list()))
    assert a.keys() == b.keys()
    assert max(abs(a[d] - b[d]) for d in a) < 1e-4


def test_decay_keeps_full_book():
    weights, _ = _run("returns", decay=5, neutralization="none")
    gross = (weights.filter(pl.col("w").is_not_null())
             .group_by("date").agg(pl.col("w").abs().sum().alias("g"))["g"].to_list())
    assert gross and all(g == pytest.approx(BOOK) for g in gross)


def test_decayed_signal_outside_universe_has_no_position():
    weights, _ = _run("rank(-returns)", decay=5, d_out=LEAVE_DAY)
    held = weights.filter((pl.col("security_id") == "D") & (pl.col("date") > LEAVE_DAY)
                          & pl.col("w").is_not_null() & (pl.col("w") != 0.0))
    assert held.is_empty()


def test_decay_signal_sparse_treats_nan_as_zero_hand_computed_3_stocks_8_days():
    from app.services.universe_mask import decay_signal

    days = [dt.date(2024, 1, d) for d in range(1, 9)]
    rows = []
    vals_a = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    vals_b = [10.0, 20.0, 30.0, None, 50.0, 60.0, 70.0, 80.0]
    vals_c = [None, None, 12.0, 18.0, 24.0, None, None, 30.0]

    for d, a, b, c in zip(days, vals_a, vals_b, vals_c):
        rows.append({"date": d, "security_id": "A", "signal": a})
        rows.append({"date": d, "security_id": "B", "signal": b})
        rows.append({"date": d, "security_id": "C", "signal": c})

    df = pl.DataFrame(rows, schema={"date": pl.Date, "security_id": pl.Utf8, "signal": pl.Float64})
    out = decay_signal(df, ["signal"], decay=3)

    res_a = out.filter(pl.col("security_id") == "A").sort("date")["signal"].to_list()
    res_b = out.filter(pl.col("security_id") == "B").sort("date")["signal"].to_list()
    res_c = out.filter(pl.col("security_id") == "C").sort("date")["signal"].to_list()

    exp_a = [
        None,
        None,
        pytest.approx((3 * 3.0 + 2 * 2.0 + 1 * 1.0) / 6.0),
        pytest.approx((3 * 4.0 + 2 * 3.0 + 1 * 2.0) / 6.0),
        pytest.approx((3 * 5.0 + 2 * 4.0 + 1 * 3.0) / 6.0),
        pytest.approx((3 * 6.0 + 2 * 5.0 + 1 * 4.0) / 6.0),
        pytest.approx((3 * 7.0 + 2 * 6.0 + 1 * 5.0) / 6.0),
        pytest.approx((3 * 8.0 + 2 * 7.0 + 1 * 6.0) / 6.0),
    ]
    assert res_a == exp_a

    exp_b = [
        None,
        None,
        pytest.approx((3 * 30.0 + 2 * 20.0 + 1 * 10.0) / 6.0),
        pytest.approx((3 * 0.0 + 2 * 30.0 + 1 * 20.0) / 6.0),
        pytest.approx((3 * 50.0 + 2 * 0.0 + 1 * 30.0) / 6.0),
        pytest.approx((3 * 60.0 + 2 * 50.0 + 1 * 0.0) / 6.0),
        pytest.approx((3 * 70.0 + 2 * 60.0 + 1 * 50.0) / 6.0),
        pytest.approx((3 * 80.0 + 2 * 70.0 + 1 * 60.0) / 6.0),
    ]
    assert res_b == exp_b

    exp_c = [
        None,
        None,
        pytest.approx((3 * 12.0) / 6.0),
        pytest.approx((3 * 18.0 + 2 * 12.0) / 6.0),
        pytest.approx((3 * 24.0 + 2 * 18.0 + 1 * 12.0) / 6.0),
        pytest.approx((2 * 24.0 + 1 * 18.0) / 6.0),
        pytest.approx((1 * 24.0) / 6.0),
        pytest.approx((3 * 30.0) / 6.0),
    ]
    assert res_c == exp_c


def test_setting_decay_matches_operator_sparse_with_nulls():
    from app.services.universe_mask import decay_signal
    from alpha_engine.polars_ops.timeseries import _ts_decay_linear

    days = [dt.date(2024, 1, d) for d in range(1, 15)]
    rows = []
    for s in ["A", "B", "C"]:
        for i, d in enumerate(days):
            val = float(i + 1) if (i % 4 != 2) else None
            rows.append({"date": d, "security_id": s, "signal": val})
    df = pl.DataFrame(rows, schema={"date": pl.Date, "security_id": pl.Utf8, "signal": pl.Float64})

    out = decay_signal(df, ["signal"], decay=4)
    expected = (
        df.sort(["security_id", "date"])
        .select(_ts_decay_linear(pl.col("signal"), 4, dense=False).alias("signal"))["signal"]
        .to_list()
    )
    got = out.sort(["security_id", "date"])["signal"].to_list()
    assert got == expected


def test_neutralize_before_decay_removes_group_mean_over_members_only():
    from app.services.universe_mask import neutralize_before_decay

    day = dt.date(2024, 1, 2)
    frame = pl.DataFrame(
        {
            "date": [day] * 5,
            "security_id": ["A", "B", "C", "D", "OUT"],
            "signal": [1.0, 3.0, 10.0, 20.0, 1000.0],
            "grp": ["g1", "g1", "g2", "g2", "g1"],
        }
    )
    membership = pl.DataFrame(
        {"date": [day] * 5, "security_id": ["A", "B", "C", "D", "OUT"], "in_top3000": [True, True, True, True, False]}
    )
    out = neutralize_before_decay(
        frame, membership, ["signal"], mask_col="in_top3000", neutralization="industry", group_col="grp"
    ).sort("security_id")
    got = dict(zip(out["security_id"].to_list(), out["signal"].to_list()))
    assert got["A"] == pytest.approx(-1.0) and got["B"] == pytest.approx(1.0)
    assert got["C"] == pytest.approx(-5.0) and got["D"] == pytest.approx(5.0)
    assert got["OUT"] is None

    market = neutralize_before_decay(
        frame, membership, ["signal"], mask_col="in_top3000", neutralization="market", group_col=None
    ).sort("security_id")
    assert sum(v for v in market["signal"].to_list() if v is not None) == pytest.approx(0.0)

    none = neutralize_before_decay(
        frame, membership, ["signal"], mask_col="in_top3000", neutralization="none", group_col=None
    )
    assert none.equals(frame)
