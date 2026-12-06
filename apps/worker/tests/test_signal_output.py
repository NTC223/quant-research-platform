from __future__ import annotations

import asyncio
import datetime as dt
from unittest import mock

import polars as pl
import pytest

from alpha_dsl.registry import OPERATOR_REGISTRY_VERSION
from alpha_dsl.serde import DSL_VERSION
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from app.services.backtest import BacktestService, select_signal_output
from app.services.is_window import resolve_is_window
from app.services.settings_validation import validate_settings
from app.services.universe_mask import PNL_RETURNS_COL
from alpha_engine.iceberg_reader import LoadProvenance

_MOCK_DAYS = [dt.date(2010, 1, 1) + dt.timedelta(days=i) for i in range(5000)]


@pytest.mark.parametrize("outputs", [
    {"441.se": "n_se", "441.final": "n_final", "441.slope": "n_slope"},
    {"441.final": "n_final", "441.se": "n_se"},
    {"441.slope": "n_slope", "441.se": "n_se", "441.final": "n_final"},
    {"102.ret": "n_ret", "102.final": "n_final"},
])
def test_selects_final_in_any_key_order(outputs: dict[str, str]) -> None:
    assert select_signal_output(outputs) == "n_final"


def test_single_output_without_final_is_used() -> None:
    assert select_signal_output({"alpha": "n1"}) == "n1"


def test_several_outputs_without_final_raises() -> None:
    with pytest.raises(ValueError, match="final"):
        select_signal_output({"441.a": "n1", "441.b": "n2"})


def test_no_output_raises() -> None:
    with pytest.raises(ValueError):
        select_signal_output({})


def test_jsonb_key_order_is_why_final_is_not_first() -> None:
    keys = sorted(["441.final", "441.se", "441.slope"], key=lambda k: (len(k), k))
    assert keys[0] == "441.se"


@mock.patch("app.services.backtest.load_catalog")
@mock.patch("app.services.backtest.load_trading_days")
@mock.patch("app.services.backtest.load_fields")
@mock.patch("app.services.backtest.load_universe_membership")
@mock.patch("app.services.backtest.prepare_grid")
@mock.patch("app.services.backtest.restrict_to_universe")
@mock.patch("app.services.backtest.evaluate_artifact")
@mock.patch("app.services.backtest.build_weights")
@mock.patch("app.services.backtest.compute_pnl")
@mock.patch("app.services.backtest.compute_metrics")
def test_run_window_builds_portfolio_from_final_column(
    mock_metrics, mock_pnl, mock_weights, mock_eval, mock_restrict, mock_prep, mock_univ, mock_fields, mock_days, mock_catalog
) -> None:
    d1 = _MOCK_DAYS[-1]
    mock_days.return_value = _MOCK_DAYS
    df = pl.DataFrame({
        "date": [d1], "security_id": ["A"], "close": [10.0], "vwap": [10.0], "returns": [0.01],
    }).with_columns(pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))
    mock_fields.return_value = (df, LoadProvenance("b1", {}))
    mock_univ.return_value = pl.DataFrame({"date": [d1], "security_id": ["A"], "in_top3000": [True]})
    mock_prep.return_value = df.with_columns(pl.lit(True).alias("in_universe"), pl.col("returns").alias(PNL_RETURNS_COL))
    mock_eval.return_value = pl.DataFrame({
        "date": [d1], "security_id": ["A"], "n_se": [1.0], "n_final": [2.0], "n_slope": [3.0],
    })
    mock_restrict.side_effect = lambda evaluated, *a, **k: evaluated.with_columns(
        pl.lit(0.0).alias("pnl_exec"), pl.lit(0.01).alias(PNL_RETURNS_COL))
    mock_weights.return_value = pl.DataFrame({"date": [d1], "security_id": ["A"], "weight": [1.0]})
    mock_pnl.return_value = pl.DataFrame({"date": [d1], "pnl": [100.0]})
    mock_metrics.return_value = mock.MagicMock(sharpe=1.0, returns=0.1)

    artifact = {
        "dsl_version": DSL_VERSION,
        "operator_registry_version": OPERATOR_REGISTRY_VERSION,
        "dependencies": {"fields": ["close"], "lookback_days": 0},
        "dag": {"outputs": {"441.se": "n_se", "441.final": "n_final", "441.slope": "n_slope"}, "nodes": {}},
    }

    async def _noop(p, s):
        pass

    asyncio.run(BacktestService()._run_window(
        artifact=artifact,
        resolved_settings=validate_settings({"decay": 1, "neutralization": "market", "test_period_years": 0}),
        window=resolve_is_window(d1, _MOCK_DAYS, 0),
        all_days=_MOCK_DAYS,
        build_id=None,
        catalog=mock_catalog,
        update_progress=_noop,
    ))

    assert mock_weights.call_args[0][0]["signal"].to_list() == [2.0]
