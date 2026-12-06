import asyncio
import time
from pathlib import Path
from unittest import mock

import polars as pl
import pytest

import app.services.backtest as bt
from alpha_dsl import compile_alpha, load_catalog_dir
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.iceberg_reader import LoadProvenance
from app.services.backtest import BacktestService

import datetime as dt

_MOCK_DAYS = [dt.date(2010, 1, 1) + dt.timedelta(days=i) for i in range(5000)]

SLOW = 0.4
MAX_LAG = 0.2


def _run() -> dict:
    return {
        "simulation_id": "12345",
        "artifact": {
            **compile_alpha("returns", alpha_id="t",
                            field_catalog=load_catalog_dir(Path("configs/fields"))).to_dict(),
            "dependencies": {"fields": ["close"], "lookback_days": 10},
        },
        "settings": {
            "book_size": 20000000.0,
            "neutralization": "none",
            "pasteurize": "off",
            "test_period_years": 0,
        },
    }


def _slow(fn):
    def wrapper(*args, **kwargs):
        time.sleep(SLOW)
        return fn(*args, **kwargs)
    return wrapper


async def _max_loop_lag(coro) -> float:
    worst = 0.0
    done = False

    async def beat():
        nonlocal worst
        last = time.monotonic()
        while not done:
            await asyncio.sleep(0.01)
            now = time.monotonic()
            worst = max(worst, now - last - 0.01)
            last = now

    task = asyncio.create_task(beat())
    await asyncio.sleep(0)
    try:
        await coro
    finally:
        done = True
        await task
    return worst


def _wire_data(mock_cat_ver, mock_univ, mock_fields):
    d1 = _MOCK_DAYS[-1]
    df = pl.DataFrame({
        "date": [d1, d1],
        "security_id": ["A", "B"],
        "close": [10.0, 20.0],
        "vwap": [10.0, 20.0],
        "returns": [0.01, -0.01],
    }).with_columns(
        pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))
    mock_fields.return_value = (df, LoadProvenance("b1", {}))
    mock_univ.return_value = pl.DataFrame({
        "date": [d1],
        "security_id": ["A"],
        "in_top3000": [True],
    })
    mock_cat_ver.return_value = "v1"


@pytest.mark.parametrize(
    "slow_target",
    [
        "load_trading_days",
        "split_train_test",
        "yearly_metrics",
        "evaluate_is_gate",
        "build_result_row",
    ],
)
@mock.patch("app.services.backtest.write_result")
@mock.patch("app.services.backtest.get_conn")
@mock.patch("app.services.backtest.compute_catalog_version")
@mock.patch("app.services.backtest.load_universe_membership")
@mock.patch("app.services.backtest.load_fields")
@mock.patch("app.services.backtest.load_trading_days")
@mock.patch("app.services.backtest.load_catalog")
def test_execute_keeps_event_loop_responsive(
    mock_catalog, mock_days, mock_fields, mock_univ, mock_cat_ver, mock_db, mock_write, slow_target,
) -> None:
    mock_days.return_value = _MOCK_DAYS
    _wire_data(mock_cat_ver, mock_univ, mock_fields)

    with mock.patch.object(bt, slow_target, side_effect=_slow(getattr(bt, slow_target))):
        lag = asyncio.run(_max_loop_lag(BacktestService().execute(**_run())))

    assert lag < MAX_LAG, (
        f"event loop đứng {lag:.2f}s trong lúc {slow_target} chạy -- heartbeat Kafka sẽ không được gửi"
    )


@pytest.mark.parametrize("slow_target", ["load_trading_days", "build_result_row"])
def test_compute_os_keeps_event_loop_responsive(monkeypatch, slow_target) -> None:
    import pipelines.modeling.build_log as bl
    from pipelines.modeling.build_log import BuildRow

    from app.services.metrics import Metrics

    fake_build = BuildRow("BUILD_IS", dt.datetime.now(dt.timezone.utc), {}, {}, {})
    monkeypatch.setattr(bl, "build_by_id", lambda cat, bid: fake_build)
    monkeypatch.setattr(bt, "load_catalog", lambda _n: object())
    monkeypatch.setattr(bt, "load_trading_days", lambda *a, **k: _MOCK_DAYS)
    monkeypatch.setattr(bt, "build_result_row", lambda **k: {})
    monkeypatch.setattr(bt, slow_target, _slow(getattr(bt, slow_target)))

    metrics = Metrics(
        returns=0.1, volatility=0.1, sharpe=1.5, max_drawdown=-0.05, turnover=0.2,
        fitness=1.0, margin=0.001, win_rate=0.55, long_count=100, short_count=100,
    )
    prov = mock.MagicMock(data_build_id="BUILD_IS", snapshot_ids={})
    monkeypatch.setattr(bt, "run_window_isolated", mock.AsyncMock(
        return_value=(metrics, mock.MagicMock(), pl.DataFrame(), prov, mock.MagicMock(), [], mock.MagicMock(), pl.DataFrame()),
    ))

    run = _run()
    lag = asyncio.run(_max_loop_lag(BacktestService().compute_os(
        artifact=run["artifact"], settings=run["settings"], build_id="BUILD_IS",
    )))

    assert lag < MAX_LAG, (
        f"event loop đứng {lag:.2f}s trong lúc {slow_target} chạy -- heartbeat Kafka sẽ không được gửi"
    )
