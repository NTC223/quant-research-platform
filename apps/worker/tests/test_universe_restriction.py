import asyncio
import datetime as dt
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
NAMES = ["A", "B", "C"]
RET = {"A": 0.01, "B": 0.0, "C": 0.05}
BOOK = 20_000_000.0
WINDOW = resolve_is_window(DAYS[-1], DAYS, 0)
EXIT_DAY = WINDOW.is_start_date + dt.timedelta(days=30)


def _fields():
    close_vals = [10.0 + i for _ in DAYS for i in range(len(NAMES))]
    return pl.DataFrame({
        "date": [d for d in DAYS for _ in NAMES],
        "security_id": NAMES * len(DAYS),
        "close": close_vals,
        "vwap": close_vals,
        "returns": [RET[n] for _ in DAYS for n in NAMES],
    }).with_columns(pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))


def _membership(a_out_on=None):
    rows = []
    for d in DAYS:
        for n in NAMES:
            inside = n != "C" and not (n == "A" and d == a_out_on)
            rows.append((d, n, inside))
    return pl.DataFrame(rows, schema=["date", "security_id", "in_top3000"], orient="row")


def _artifact(expression):
    return compile_alpha(
        expression, alpha_id="t", field_catalog=load_catalog_dir(Path("configs/fields")),
        operator_registry=OperatorRegistry(),
    ).to_dict()


def _run(expression, *, pasteurize="on", a_out_on=None):
    settings = validate_settings({"neutralization": "none", "pasteurize": pasteurize, "truncation": 0.0,
                                  "decay": 0, "book_size": BOOK, "test_period_years": 0})

    async def _no_progress(_p, _s):
        return None

    with mock.patch("app.services.backtest.load_fields", return_value=(_fields(), LoadProvenance("b1", {}))), \
         mock.patch("app.services.backtest.load_universe_membership", return_value=_membership(a_out_on)):
        _metrics, weights, pnl_df, _prov, _memb, _days, *_rest = asyncio.run(BacktestService()._run_window(
            artifact=_artifact(expression), resolved_settings=settings, window=WINDOW, all_days=DAYS,
            build_id=None, catalog=None, update_progress=_no_progress,
        ))
    return weights, pnl_df


def _held(weights, name):
    return weights.filter((pl.col("security_id") == name) & pl.col("w").is_not_null() & (pl.col("w") != 0.0))


def test_constant_alpha_holds_only_universe_members():
    weights, _ = _run("1")
    assert _held(weights, "C").is_empty()
    assert not _held(weights, "A").is_empty() and not _held(weights, "B").is_empty()


def test_alpha_on_returns_is_computed_inside_the_universe_only():
    weights, _ = _run("rank(returns)")
    assert _held(weights, "C").is_empty()


def test_pasteurize_off_still_restricts_positions():
    weights, _ = _run("1", pasteurize="off")
    assert _held(weights, "C").is_empty()


def test_universe_flag_is_delayed_like_fields():
    weights, pnl_df = _run("1", a_out_on=EXIT_DAY)
    pnl = dict(zip(pnl_df["date"].to_list(), pnl_df["pnl"].to_list()))
    next_day = EXIT_DAY + dt.timedelta(days=1)

    def a_w(day):
        return weights.filter((pl.col("security_id") == "A") & (pl.col("date") == day))["w"].to_list()

    assert a_w(EXIT_DAY) == [pytest.approx(BOOK / 2)]
    assert a_w(next_day) in ([None], [0.0])
    assert pnl[next_day] == pytest.approx(BOOK / 2 * RET["A"] + BOOK / 2 * RET["B"])
