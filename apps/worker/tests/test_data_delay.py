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
WINDOW = resolve_is_window(DAYS[-1], DAYS, 0)
BOOK = 20_000_000.0
I0 = DAYS.index(WINDOW.is_start_date) + 10
D0, D1, D2 = DAYS[I0], DAYS[I0 + 1], DAYS[I0 + 2]
RETURNS = {D0: {"A": 0.10, "B": -0.10}, D1: {"A": -0.10, "B": 0.10}, D2: {"A": 0.02, "B": -0.01}}


def _fields():
    rows = [(d, s, 10.0, 10.0, RETURNS[d][s]) for d in (D0, D1, D2) for s in ("A", "B")]
    return pl.DataFrame(
        rows, schema=["date", "security_id", "close", "vwap", "returns"], orient="row",
    ).with_columns(pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))


def _membership():
    rows = [(d, s, True) for d in DAYS for s in ("A", "B")]
    return pl.DataFrame(rows, schema=["date", "security_id", "in_top3000"], orient="row")


def test_delay_one_uses_data_through_the_day_before_the_position():
    artifact = compile_alpha("returns", alpha_id="t", field_catalog=load_catalog_dir(Path("configs/fields")),
                             operator_registry=OperatorRegistry()).to_dict()
    settings = validate_settings({"neutralization": "none", "pasteurize": "on", "truncation": 0.0, "decay": 0,
                                  "book_size": BOOK, "test_period_years": 0})

    async def _no_progress(_p, _s):
        return None

    with mock.patch("app.services.backtest.load_fields", return_value=(_fields(), LoadProvenance("b1", {}))), \
         mock.patch("app.services.backtest.load_universe_membership", return_value=_membership()):
        _m, _w, pnl_df, _p, _mm, _d, *_rest = asyncio.run(BacktestService()._run_window(
            artifact=artifact, resolved_settings=settings, window=WINDOW, all_days=DAYS,
            build_id=None, catalog=None, update_progress=_no_progress,
        ))
    pnl = dict(zip(pnl_df["date"].to_list(), pnl_df["pnl"].to_list()))
    assert pnl[D2] == pytest.approx(300_000.0)
