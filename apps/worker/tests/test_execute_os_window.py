import datetime as dt
from unittest.mock import AsyncMock, MagicMock
import polars as pl
import pytest

from alpha_dsl.registry import OPERATOR_REGISTRY_VERSION
from alpha_dsl.serde import DSL_VERSION
from app.services import backtest as bt
from app.services.backtest import BacktestService, OSComputed, persist_os
from app.services.metrics import Metrics
from app.services.os_window import OSWindow, resolve_os_window
from pipelines.modeling.build_log import BuildRow
import pipelines.modeling.build_log as bl


def _artifact():
    return {
        "dsl_version": DSL_VERSION,
        "operator_registry_version": OPERATOR_REGISTRY_VERSION,
        "dependencies": {"fields": ["close"], "lookback_days": 5},
        "dag": {"outputs": {"alpha": "n1"}, "nodes": {}},
    }


def _setup_mocks(monkeypatch, end_date=dt.date(2026, 9, 1)):
    ready_through = {
        "curated.curated_dim_date": end_date,
        "curated.curated_fields_price_daily": end_date,
        "curated.curated_universe_top500": end_date,
        "curated.curated_fields_vwap_daily": end_date,
    }
    fake_build = BuildRow(
        data_build_id="BUILD_IS",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={},
        ready_through=ready_through,
        endpoint_watermark={},
    )
    monkeypatch.setattr(bl, "build_by_id", lambda cat, bid: fake_build)
    monkeypatch.setattr(bt, "load_catalog", lambda _n: object())

    days = [dt.date(2018, 1, 1) + dt.timedelta(days=i) for i in range(3214)]

    def _mock_load_trading_days(catalog, win_start, end_date, build=None, build_id=None):
        return [d for d in days if d <= end_date]

    monkeypatch.setattr(bt, "load_trading_days", _mock_load_trading_days)

    mock_metrics = Metrics(
        returns=0.1, volatility=0.1, sharpe=1.5, max_drawdown=-0.05, turnover=0.2,
        fitness=1.0, margin=0.001, win_rate=0.55, long_count=100, short_count=100,
    )
    mock_prov = MagicMock(data_build_id="BUILD_IS", snapshot_ids={})
    mock_run_isolated = AsyncMock(
        return_value=(mock_metrics, MagicMock(), pl.DataFrame(), mock_prov, MagicMock(), [], MagicMock(), pl.DataFrame())
    )
    monkeypatch.setattr(bt, "run_window_isolated", mock_run_isolated)

    mock_write_result = AsyncMock()
    monkeypatch.setattr(bt, "write_result", mock_write_result)

    class _MockCtx:
        async def __aenter__(self):
            return "fake_conn"

        async def __aexit__(self, *a):
            pass

    monkeypatch.setattr(bt, "get_conn", lambda: _MockCtx())

    return {
        "days": days,
        "mock_run_isolated": mock_run_isolated,
        "mock_write_result": mock_write_result,
        "end_date": end_date,
    }


@pytest.mark.asyncio
async def test_compute_os_with_explicit_window_uses_bounds_despite_larger_all_days(monkeypatch):
    mocks = _setup_mocks(monkeypatch, end_date=dt.date(2026, 9, 1))

    explicit_window = OSWindow(
        anchor_date=dt.date(2024, 12, 31),
        os_start_date=dt.date(2022, 1, 1),
        os_end_date=dt.date(2024, 12, 31),
    )

    svc = BacktestService()
    computed = await svc.compute_os(
        artifact=_artifact(),
        settings={},
        build_id="BUILD_IS",
        os_window=explicit_window,
    )

    assert isinstance(computed, OSComputed)
    assert computed.os_window == explicit_window
    assert computed.os_window.anchor_date == dt.date(2024, 12, 31)
    assert computed.os_window.os_start_date == dt.date(2022, 1, 1)
    assert computed.os_window.os_end_date == dt.date(2024, 12, 31)

    call_kwargs = mocks["mock_run_isolated"].call_args.kwargs
    passed_window = call_kwargs["window"]
    assert passed_window.is_start_date == dt.date(2022, 1, 1)
    assert passed_window.is_end_date == dt.date(2024, 12, 31)
    assert passed_window.anchor_date == dt.date(2024, 12, 31)

    assert mocks["mock_write_result"].call_count == 0


@pytest.mark.asyncio
async def test_compute_os_without_window_resolves_from_max_all_days(monkeypatch):
    mocks = _setup_mocks(monkeypatch, end_date=dt.date(2026, 9, 1))

    svc = BacktestService()
    computed = await svc.compute_os(
        artifact=_artifact(),
        settings={},
        build_id="BUILD_IS",
    )

    assert isinstance(computed, OSComputed)
    expected_os_window = resolve_os_window(mocks["end_date"], [d for d in mocks["days"] if d <= mocks["end_date"]])
    assert computed.os_window.anchor_date == expected_os_window.anchor_date
    assert computed.os_window.os_start_date == expected_os_window.os_start_date
    assert computed.os_window.os_end_date == expected_os_window.os_end_date

    call_kwargs = mocks["mock_run_isolated"].call_args.kwargs
    passed_window = call_kwargs["window"]
    assert passed_window.is_start_date == expected_os_window.os_start_date
    assert passed_window.is_end_date == expected_os_window.os_end_date

    assert mocks["mock_write_result"].call_count == 0


@pytest.mark.asyncio
async def test_persist_os_calls_write_result(monkeypatch):
    mocks = _setup_mocks(monkeypatch)
    svc = BacktestService()
    computed = await svc.compute_os(
        artifact=_artifact(),
        settings={},
        build_id="BUILD_IS",
    )
    assert mocks["mock_write_result"].call_count == 0

    fake_conn = MagicMock()
    await persist_os(fake_conn, run_id=123, computed=computed)

    mocks["mock_write_result"].assert_called_once_with(fake_conn, 123, computed.row)


@pytest.mark.asyncio
async def test_execute_os_preserves_signature_and_writes(monkeypatch):
    mocks = _setup_mocks(monkeypatch, end_date=dt.date(2026, 9, 1))

    svc = BacktestService()
    res = await svc.execute_os(
        run_id=456,
        artifact=_artifact(),
        settings={},
        build_id="BUILD_IS",
    )

    assert mocks["mock_write_result"].call_count == 1
    assert res["os_end_date"] == dt.date(2026, 9, 1)
    assert res["trading_days"][-1] == dt.date(2026, 9, 1)
    assert res["anchor_date"] == dt.date(2026, 9, 1)
    assert "sharpe" in res
    assert "returns" in res


@pytest.mark.asyncio
async def test_execute_os_with_explicit_window_passes_to_compute_os(monkeypatch):
    mocks = _setup_mocks(monkeypatch, end_date=dt.date(2026, 9, 1))
    explicit_window = OSWindow(
        anchor_date=dt.date(2024, 12, 31),
        os_start_date=dt.date(2022, 1, 1),
        os_end_date=dt.date(2024, 12, 31),
    )

    svc = BacktestService()
    res = await svc.execute_os(
        run_id=789,
        artifact=_artifact(),
        settings={},
        build_id="BUILD_IS",
        os_window=explicit_window,
    )

    assert mocks["mock_write_result"].call_count == 1
    assert res["os_end_date"] == dt.date(2024, 12, 31)
    assert res["anchor_date"] == dt.date(2024, 12, 31)
    assert res["os_start_date"] == dt.date(2022, 1, 1)

