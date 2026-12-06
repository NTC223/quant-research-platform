import datetime as dt
import polars as pl
import pytest

from app.services.is_window import ISWindow
from app.services.os_window import OSWindow, resolve_os_window

DAYS = [dt.date(2018, 1, 1) + dt.timedelta(days=i) for i in range(3000)]


def test_as_backtest_window_maps_os_bounds_onto_the_result_columns():
    w = resolve_os_window(DAYS[-1], DAYS).as_backtest_window()
    assert isinstance(w, ISWindow)
    assert w.anchor_date == DAYS[-1]
    assert w.is_end_date == DAYS[-1]
    assert w.test_start_date is None, "run OS không có train/test split"


@pytest.mark.asyncio
async def test_execute_os_pins_the_build_id_it_was_given(monkeypatch):
    from app.services import backtest as bt
    from pipelines.modeling.build_log import BuildRow
    import pipelines.modeling.build_log as bl

    seen = {}

    def _spy_fields(catalog, fields, win_start, end_date, build=None, *, build_id=None):
        seen["fields_build"] = build_id or (build.data_build_id if build else None)
        raise RuntimeError("stop-after-load")

    fake_build = BuildRow("BUILD_IS", dt.datetime.now(dt.timezone.utc), {}, {}, {})
    monkeypatch.setattr(bl, "build_by_id", lambda cat, bid: fake_build)
    monkeypatch.setattr(bt, "load_fields", _spy_fields)
    monkeypatch.setattr(bt, "load_trading_days", lambda *a, **k: DAYS)
    monkeypatch.setattr(bt, "load_catalog", lambda _n: object())

    svc = bt.BacktestService()
    with pytest.raises(RuntimeError, match="stop-after-load"):
        await svc.execute_os(run_id=1, artifact=_artifact(), settings={}, build_id="BUILD_IS")

    assert seen["fields_build"] == "BUILD_IS"


@pytest.mark.asyncio
async def test_execute_os_fails_loudly_when_build_id_missing(monkeypatch):
    from app.services import backtest as bt
    import pipelines.modeling.build_log as bl

    def _missing_build(catalog, build_id):
        raise ValueError(f"Build '{build_id}' not found in curated_build_log")

    monkeypatch.setattr(bl, "build_by_id", _missing_build)
    monkeypatch.setattr(bt, "load_catalog", lambda _n: object())

    svc = bt.BacktestService()
    with pytest.raises(ValueError, match="not found in curated_build_log"):
        await svc.execute_os(run_id=1, artifact=_artifact(), settings={}, build_id="NON_EXISTENT")


def _artifact():
    from alpha_dsl.registry import OPERATOR_REGISTRY_VERSION
    from alpha_dsl.serde import DSL_VERSION
    return {
        "dsl_version": DSL_VERSION,
        "operator_registry_version": OPERATOR_REGISTRY_VERSION,
        "dependencies": {"fields": ["close"], "lookback_days": 5},
        "dag": {"outputs": {"alpha": "n1"}, "nodes": {}},
    }


@pytest.mark.asyncio
async def test_execute_os_never_evaluates_the_is_gate(monkeypatch):
    from app.services import backtest as bt

    called = {"gate": 0}
    monkeypatch.setattr(bt, "evaluate_is_gate",
                        lambda *a, **k: (called.__setitem__("gate", called["gate"] + 1), ([], False))[1])
    monkeypatch.setattr(bt, "load_catalog", lambda _n: (_ for _ in ()).throw(RuntimeError("stop")))

    svc = bt.BacktestService()
    with pytest.raises(RuntimeError):
        await svc.execute_os(run_id=1, artifact=_artifact(), settings={}, build_id="B")
    assert called["gate"] == 0


@pytest.mark.asyncio
async def test_execute_os_cuts_by_needed_tables_ready_through(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock
    from app.services import backtest as bt
    from pipelines.modeling.build_log import BuildRow
    import pipelines.modeling.build_log as bl
    from alpha_engine.iceberg_reader import ENGINE_MARTS
    ready_through = {
        "curated.curated_dim_date": dt.date(2026, 10, 18),
        ENGINE_MARTS["price"]: dt.date(2026, 9, 1),
        ENGINE_MARTS["universe"]: dt.date(2026, 10, 18),
        "curated.curated_fields_vwap_daily": dt.date(2026, 10, 18),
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

    from app.services.metrics import Metrics
    mock_metrics = Metrics(
        returns=0.1, volatility=0.1, sharpe=1.5, max_drawdown=-0.05, turnover=0.2,
        fitness=1.0, margin=0.001, win_rate=0.55, long_count=100, short_count=100,
    )
    mock_prov = MagicMock(data_build_id="BUILD_IS", snapshot_ids={})
    monkeypatch.setattr(
        bt,
        "run_window_isolated",
        AsyncMock(return_value=(mock_metrics, MagicMock(), pl.DataFrame(), mock_prov, MagicMock(), [], MagicMock(), pl.DataFrame())),
    )
    monkeypatch.setattr(bt, "write_result", AsyncMock())

    class _MockCtx:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *a):
            pass

    monkeypatch.setattr(bt, "get_conn", lambda: _MockCtx())

    svc = bt.BacktestService()
    res = await svc.execute_os(
        run_id=1,
        artifact=_artifact(),
        settings={},
        build_id="BUILD_IS",
    )

    assert res["os_end_date"] == dt.date(2026, 9, 1)
    assert res["trading_days"][-1] == dt.date(2026, 9, 1)
    assert res["anchor_date"] == dt.date(2026, 9, 1)


@pytest.mark.asyncio
async def test_execute_os_wraps_missing_snapshot_into_pinned_build_missing_error(monkeypatch):
    from app.services import backtest as bt
    from app.services.errors import PinnedBuildMissingError
    from pipelines.modeling.build_log import BuildRow
    import pipelines.modeling.build_log as bl

    fake_build = BuildRow("BUILD_MISSING_SNAP", dt.datetime.now(dt.timezone.utc), {}, {}, {})
    monkeypatch.setattr(bl, "build_by_id", lambda cat, bid: fake_build)
    monkeypatch.setattr(bt, "load_catalog", lambda _n: object())
    monkeypatch.setattr(bt, "load_trading_days", lambda *a, **k: DAYS)

    def _snap_fail(*a, **k):
        raise ValueError("curated.fact_price_bars_daily: not present in build BUILD_MISSING_SNAP")

    monkeypatch.setattr(bt, "run_window_isolated", _snap_fail)

    svc = bt.BacktestService()
    with pytest.raises(PinnedBuildMissingError) as exc_info:
        await svc.execute_os(run_id=1, artifact=_artifact(), settings={}, build_id="BUILD_MISSING_SNAP")
    assert exc_info.value.build_id == "BUILD_MISSING_SNAP"
    assert "not present in build" in str(exc_info.value)


@pytest.mark.asyncio
async def test_execute_os_passes_configured_timeout(monkeypatch):
    from unittest.mock import MagicMock, AsyncMock
    from app.services import backtest as bt
    from app.services.metrics import Metrics
    from pipelines.modeling.build_log import BuildRow
    import pipelines.modeling.build_log as bl

    fake_build = BuildRow("BUILD_IS", dt.datetime.now(dt.timezone.utc), {}, {}, {})
    monkeypatch.setattr(bl, "build_by_id", lambda cat, bid: fake_build)
    monkeypatch.setattr(bt, "load_catalog", lambda _n: object())
    monkeypatch.setattr(bt, "load_trading_days", lambda *a, **k: DAYS)

    mock_metrics = Metrics(
        returns=0.1, volatility=0.1, sharpe=1.5, max_drawdown=-0.05, turnover=0.2,
        fitness=1.0, margin=0.001, win_rate=0.55, long_count=100, short_count=100,
    )
    mock_prov = MagicMock(data_build_id="BUILD_IS", snapshot_ids={})
    mock_run_isolated = AsyncMock(
        return_value=(mock_metrics, MagicMock(), pl.DataFrame(), mock_prov, MagicMock(), [], MagicMock(), pl.DataFrame())
    )
    monkeypatch.setattr(bt, "run_window_isolated", mock_run_isolated)
    monkeypatch.setattr(bt, "write_result", AsyncMock())

    class _MockCtx:
        async def __aenter__(self):
            return None
        async def __aexit__(self, *a):
            pass

    monkeypatch.setattr(bt, "get_conn", lambda: _MockCtx())
    monkeypatch.setattr(bt.get_settings(), "simulation_timeout_seconds", 99)

    svc = bt.BacktestService()
    await svc.execute_os(
        run_id=1,
        artifact=_artifact(),
        settings={},
        build_id="BUILD_IS",
    )
    assert mock_run_isolated.call_count == 1
    assert mock_run_isolated.call_args[1].get("timeout") == 99


@pytest.mark.asyncio
async def test_compute_os_receives_8_elements_and_passes_traded_df_to_build_result_row(monkeypatch):
    from unittest.mock import MagicMock, AsyncMock
    import polars as pl
    from app.services import backtest as bt
    from app.services.metrics import Metrics
    from pipelines.modeling.build_log import BuildRow
    import pipelines.modeling.build_log as bl

    fake_build = BuildRow("BUILD_IS", dt.datetime.now(dt.timezone.utc), {}, {}, {})
    monkeypatch.setattr(bl, "build_by_id", lambda cat, bid: fake_build)
    monkeypatch.setattr(bt, "load_catalog", lambda _n: object())
    monkeypatch.setattr(bt, "load_trading_days", lambda *a, **k: DAYS)

    mock_metrics = Metrics(
        returns=0.1, volatility=0.1, sharpe=1.5, max_drawdown=-0.05, turnover=0.2,
        fitness=1.0, margin=0.001, win_rate=0.55, long_count=100, short_count=100,
    )
    mock_prov = MagicMock(data_build_id="BUILD_IS", snapshot_ids={})
    fake_pnl_df = pl.DataFrame({"date": [DAYS[-1]], "pnl": [5000.0]})
    fake_weights = pl.DataFrame({"date": [DAYS[-1]], "security_id": ["A"], "w": [1000.0]})
    fake_weights_full = pl.DataFrame({"date": [DAYS[-1]], "security_id": ["A"], "w": [1000.0], "w_eff": [1000.0], "returns": [0.01]})
    fake_traded_df = pl.DataFrame({"date": [DAYS[-1]], "traded": [1000.0]})

    mock_run_isolated = AsyncMock(
        return_value=(mock_metrics, fake_weights, fake_pnl_df, mock_prov, MagicMock(), [], fake_weights_full, fake_traded_df)
    )
    monkeypatch.setattr(bt, "run_window_isolated", mock_run_isolated)

    spy_build_row = MagicMock(return_value={})
    monkeypatch.setattr(bt, "build_result_row", spy_build_row)

    svc = bt.BacktestService()
    computed = await svc.compute_os(
        artifact=_artifact(),
        settings={},
        build_id="BUILD_IS",
    )
    assert computed.pnl_df.equals(fake_pnl_df)
    assert spy_build_row.call_count == 1
    call_kwargs = spy_build_row.call_args[1]
    assert call_kwargs.get("traded_df") is fake_traded_df


