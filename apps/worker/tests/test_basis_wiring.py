import asyncio
import datetime as dt
import sys
from pathlib import Path
from unittest import mock

import polars as pl
import pytest

from alpha_dsl import OperatorRegistry, compile_alpha
from alpha_dsl.yaml_catalog import load_catalog_dir
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.iceberg_reader import LoadProvenance
from app.pool import runner as runner_mod
from app.services.backtest import BacktestService
from app.services.is_window import resolve_is_window
from app.services.settings_validation import validate_settings

CATALOG = load_catalog_dir(Path(__file__).resolve().parents[3] / "configs" / "fields")
DAYS = [dt.date(2010, 1, 1) + dt.timedelta(days=i) for i in range(5000)]
WINDOW = resolve_is_window(DAYS[-1], DAYS, 0)
BOOK = 20_000_000.0
I0 = DAYS.index(WINDOW.is_start_date) + 10
D0, D1, D2, D3 = DAYS[I0], DAYS[I0 + 1], DAYS[I0 + 2], DAYS[I0 + 3]


def _fields():
    a = [(D0, "A", 100.0, 100.0, 0.0, 1.0, 1.0), (D1, "A", 100.0, 100.0, 0.0, 1.0, 1.0),
         (D2, "A", 50.0, 50.0, 0.0, 2.0, 2.0), (D3, "A", 50.0, 50.0, 0.0, 2.0, 2.0)]
    b = [(d, "B", 30.0, 30.0, 0.0, 1.0, 1.0) for d in (D0, D1, D2, D3)]
    return pl.DataFrame(a + b, schema=["date", "security_id", "close", "vwap", "returns",
                                       BASIS_PRICE_COL, BASIS_SPLIT_COL], orient="row")


def _membership():
    return pl.DataFrame([(d, s, True) for d in DAYS for s in ("A", "B")],
                        schema=["date", "security_id", "in_top3000"], orient="row")


def test_backtest_delay_shifts_factor_columns_with_the_fields():
    artifact = compile_alpha("ts_mean(close, 2) > 80", alpha_id="t", field_catalog=CATALOG,
                             operator_registry=OperatorRegistry()).to_dict()
    settings = validate_settings({"neutralization": "none", "pasteurize": "on", "truncation": 0.0, "decay": 0,
                                  "book_size": BOOK, "test_period_years": 0})

    async def _no_progress(_p, _s):
        return None

    with mock.patch("app.services.backtest.load_fields", return_value=(_fields(), LoadProvenance("b1", {}))), \
         mock.patch("app.services.backtest.load_universe_membership", return_value=_membership()):
        _m, weights, _pnl, _p, _mm, _d, *_rest = asyncio.run(BacktestService()._run_window(
            artifact=artifact, resolved_settings=settings, window=WINDOW, all_days=DAYS,
            build_id=None, catalog=None, update_progress=_no_progress,
        ))

    def w_a(day):
        return weights.filter((pl.col("security_id") == "A") & (pl.col("date") == day))["w"].item()

    assert w_a(D2) == pytest.approx(BOOK)
    assert w_a(D3) == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_pool_runner_passes_factor_columns_to_apply_data_delay(monkeypatch):
    sys.modules.pop("test_runner", None)
    sys.path.insert(0, str(Path(__file__).resolve().parent / "pool"))
    import test_runner as pool_support

    pool_support._install_iceberg_stubs(monkeypatch)
    seen = []
    real = runner_mod.apply_data_delay

    def spy(grid, field_names, delay):
        seen.append(list(field_names))
        return real(grid, field_names, delay)

    monkeypatch.setattr(runner_mod, "apply_data_delay", spy)
    summary = await runner_mod.run_pool(
        pool_support._conn_with_live_alphas({"1": "rank(close)"}), pool_support.LOGICAL_DATE, "b1")
    assert summary.alphas_ok == 1
    assert seen and all(BASIS_PRICE_COL in names and BASIS_SPLIT_COL in names for names in seen)
