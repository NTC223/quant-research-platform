import asyncio
import datetime as dt
from pathlib import Path
from unittest import mock

import polars as pl

from alpha_dsl import OperatorRegistry, compile_alpha
from alpha_dsl.yaml_catalog import load_catalog_dir
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.iceberg_reader import LoadProvenance
from app.services.backtest import BacktestService
from app.services.excluded_periods import EXCLUDED_PERIODS, drop_excluded_days, is_excluded
from app.services.is_window import resolve_is_window
from app.services.settings_validation import validate_settings

DAYS = [dt.date(2015, 1, 1) + dt.timedelta(days=i) for i in range(3650)]
WINDOW = resolve_is_window(dt.date(2026, 6, 1), DAYS, 0)


def test_the_period_is_march_2020():
    assert EXCLUDED_PERIODS == ((dt.date(2020, 3, 1), dt.date(2020, 3, 31)),)
    assert is_excluded(dt.date(2020, 3, 16)) and not is_excluded(dt.date(2020, 4, 1))
    assert not is_excluded(dt.date(2020, 2, 28))


def test_drop_excluded_days_keeps_everything_else():
    df = pl.DataFrame({"date": [dt.date(2020, 2, 28), dt.date(2020, 3, 2), dt.date(2020, 4, 1)], "x": [1, 2, 3]})
    assert drop_excluded_days(df)["x"].to_list() == [1, 3]


def test_excluded_period_absent_from_every_output():
    fields = pl.DataFrame([(d, s, 10.0, 10.0, 0.01 if s == "A" else -0.01) for d in DAYS for s in ("A", "B")],
                          schema=["date", "security_id", "close", "vwap", "returns"], orient="row",
                          ).with_columns(pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))
    memb = pl.DataFrame([(d, s, True) for d in DAYS for s in ("A", "B")],
                        schema=["date", "security_id", "in_top3000"], orient="row")
    artifact = compile_alpha("returns", alpha_id="t", field_catalog=load_catalog_dir(Path("configs/fields")),
                             operator_registry=OperatorRegistry()).to_dict()
    settings = validate_settings({"neutralization": "none", "pasteurize": "on", "truncation": 0.0,
                                  "decay": 0, "book_size": 20_000_000.0, "test_period_years": 0})

    async def _no_progress(_p, _s):
        return None

    with mock.patch("app.services.backtest.load_fields", return_value=(fields, LoadProvenance("b1", {}))), \
         mock.patch("app.services.backtest.load_universe_membership", return_value=memb):
        _m, weights, pnl_df, _p, _mm, is_days, *_rest = asyncio.run(BacktestService()._run_window(
            artifact=artifact, resolved_settings=settings, window=WINDOW, all_days=DAYS,
            build_id=None, catalog=None, update_progress=_no_progress,
        ))
    for name, dates in (("pnl", pnl_df["date"].to_list()), ("weights", weights["date"].unique().to_list()),
                        ("is_days", is_days)):
        assert not [d for d in dates if is_excluded(d)], name
        assert any(d.year == 2020 and d.month == 4 for d in dates), name
