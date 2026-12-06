import asyncio
from pathlib import Path
from unittest import mock
import datetime as dt
import polars as pl
import pytest

from app.services.backtest import BacktestService, FingerprintMismatchError
from app.services.settings_validation import SettingsError
from app.services.is_window import ISWindow, InsufficientHistoryError
from app.services.settings_validation import ResolvedSettings
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.iceberg_reader import LoadProvenance
from alpha_dsl import compile_alpha, load_catalog_dir
from alpha_dsl.serde import DSL_VERSION
from alpha_dsl.registry import OPERATOR_REGISTRY_VERSION

def _run():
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
            "test_period_years": 0
        },
    }

def test_no_mock_left_in_backtest_service() -> None:
    src = Path("apps/worker/app/services/backtest.py").read_text(encoding="utf-8")
    assert "import random" not in src
    assert "time.sleep" not in src

def test_version_mismatch_fails_before_loading_data() -> None:
    artifact = {"dsl_version": "0.0.0-old", "operator_registry_version": "x", "dag": {}}
    with pytest.raises(FingerprintMismatchError):
        asyncio.run(BacktestService().execute(simulation_id="test-sim-id", artifact=artifact, settings={}))

def test_invalid_settings_fail_before_loading_data() -> None:
    seen = []
    with pytest.raises(SettingsError):
        asyncio.run(BacktestService().execute(
            simulation_id="test-sim-id",
            artifact={"dsl_version": DSL_VERSION, "operator_registry_version": OPERATOR_REGISTRY_VERSION},
            settings={"book_size": 0},
            progress_callback=lambda p, s: seen.append(s)
        ))
    assert "loading_data" not in seen

_MOCK_DAYS = [dt.date(2010, 1, 1) + dt.timedelta(days=i) for i in range(5000)]

@mock.patch("app.services.backtest.load_catalog")
@mock.patch("app.services.backtest.load_trading_days")
@mock.patch("app.services.backtest.load_fields")
@mock.patch("app.services.backtest.load_universe_membership")
@mock.patch("app.services.backtest.compute_catalog_version")
@mock.patch("app.services.backtest.get_conn")
@mock.patch("app.services.backtest.write_result")
def test_progress_stages_match_spec(mock_write, mock_db, mock_cat_ver, mock_univ, mock_fields, mock_days, mock_catalog) -> None:
    mock_days.return_value = _MOCK_DAYS
    d1 = _MOCK_DAYS[-1]
    df = pl.DataFrame({
        "date": [d1, d1],
        "security_id": ["A", "B"],
        "close": [10.0, 20.0],
        "vwap": [10.0, 20.0],
        "returns": [0.01, -0.01]
    }).with_columns(
        pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))
    mock_fields.return_value = (df, LoadProvenance("b1", {}))
    mock_univ.return_value = pl.DataFrame({
        "date": [d1],
        "security_id": ["A"],
        "in_top3000": [True]
    })
    mock_cat_ver.return_value = "v1"

    seen = []
    
    async def cb(p, s):
        seen.append((p, s))

    asyncio.run(BacktestService().execute(**_run(), progress_callback=cb))
    
    assert seen == [
        (10, "loading_data"),
        (40, "evaluating_dag"),
        (60, "building_portfolio"),
        (80, "computing_metrics"),
        (90, "persisting")
    ]

@mock.patch("app.services.backtest.load_catalog")
@mock.patch("app.services.backtest.load_trading_days")
@mock.patch("app.services.backtest.load_fields")
@mock.patch("app.services.backtest.load_universe_membership")
@mock.patch("app.services.backtest.compute_catalog_version")
@mock.patch("app.services.backtest.get_conn")
@mock.patch("app.services.backtest.write_result")
def test_same_input_twice_gives_identical_metrics(mock_write, mock_db, mock_cat_ver, mock_univ, mock_fields, mock_days, mock_catalog) -> None:
    mock_days.return_value = _MOCK_DAYS
    d1 = _MOCK_DAYS[-1]
    df = pl.DataFrame({
        "date": [d1, d1],
        "security_id": ["A", "B"],
        "close": [10.0, 20.0],
        "vwap": [10.0, 20.0],
        "returns": [0.01, -0.01]
    }).with_columns(
        pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))
    mock_fields.return_value = (df, LoadProvenance("b1", {}))
    mock_univ.return_value = pl.DataFrame({
        "date": [d1],
        "security_id": ["A"],
        "in_top3000": [True]
    })
    mock_cat_ver.return_value = "v1"

    a = asyncio.run(BacktestService().execute(**_run()))
    b = asyncio.run(BacktestService().execute(**_run()))
    assert a["sharpe"] == b["sharpe"] and a["turnover"] == b["turnover"]


@mock.patch("app.services.backtest.load_catalog")
@mock.patch("app.services.backtest.load_trading_days")
@mock.patch("app.services.backtest.load_fields")
@mock.patch("app.services.backtest.load_universe_membership")
@mock.patch("app.services.backtest.compute_catalog_version")
@mock.patch("app.services.backtest.get_conn")
@mock.patch("app.services.backtest.write_result")
def test_lookback_days_extends_load_window_backward(mock_write, mock_db, mock_cat_ver, mock_univ, mock_fields, mock_days, mock_catalog) -> None:
    mock_days.return_value = _MOCK_DAYS
    d1 = _MOCK_DAYS[-1]

    from app.services.is_window import resolve_is_window
    window = resolve_is_window(d1, _MOCK_DAYS, 0)
    sorted_days = sorted(_MOCK_DAYS)
    is_start_idx = sorted_days.index(window.is_start_date)
    expected_load_start = sorted_days[is_start_idx - 22]
    padding_day = sorted_days[is_start_idx - 1]

    p2 = sorted_days[is_start_idx - 2]
    df = pl.DataFrame({
        "date": [p2, p2, padding_day, padding_day, window.is_start_date, window.is_start_date],
        "security_id": ["A", "B", "A", "B", "A", "B"],
        "close": [10.0, 20.0, 10.0, 20.0, 11.0, 19.0],
        "vwap": [10.0, 20.0, 10.0, 20.0, 11.0, 19.0],
        "returns": [0.01, -0.01, 0.01, -0.01, 0.02, -0.02],
    }).with_columns(
        pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))
    mock_fields.return_value = (df, LoadProvenance("b1", {}))
    mock_univ.return_value = pl.DataFrame({
        "date": [p2, padding_day, window.is_start_date],
        "security_id": ["A", "A", "A"],
        "in_top3000": [True, True, True],
    })
    mock_cat_ver.return_value = "v1"

    run_kwargs = _run()
    run_kwargs["artifact"]["dependencies"]["lookback_days"] = 20
    asyncio.run(BacktestService().execute(**run_kwargs))

    requested_start = mock_fields.call_args[0][2]
    assert requested_start == expected_load_start
    assert requested_start < window.is_start_date

    written_row = mock_write.call_args[0][2]
    written_dates = written_row["daily_returns"]["dates"]
    assert written_dates, "expected at least the is_start_date row to survive trimming"
    assert padding_day.isoformat() not in written_dates, (
        "padding/warm-up day leaked past the is_start_date trim into the written result"
    )
    assert min(written_dates) == window.is_start_date.isoformat()


@mock.patch("app.services.backtest.load_catalog")
@mock.patch("app.services.backtest.load_trading_days")
@mock.patch("app.services.backtest.load_fields")
@mock.patch("app.services.backtest.load_universe_membership")
@mock.patch("app.services.backtest.compute_catalog_version")
@mock.patch("app.services.backtest.get_conn")
@mock.patch("app.services.backtest.write_result")
def test_decay_delay_padding_gives_nonnull_w_eff_at_is_start_date(mock_write, mock_db, mock_cat_ver, mock_univ, mock_fields, mock_days, mock_catalog) -> None:
    mock_days.return_value = _MOCK_DAYS
    d1 = _MOCK_DAYS[-1]

    from app.services.is_window import resolve_is_window
    window = resolve_is_window(d1, _MOCK_DAYS, 0)
    sorted_days = sorted(_MOCK_DAYS)
    is_start_idx = sorted_days.index(window.is_start_date)
    padding_day = sorted_days[is_start_idx - 2]
    mid_day = sorted_days[is_start_idx - 1]

    df = pl.DataFrame({
        "date": [padding_day, padding_day, window.is_start_date, window.is_start_date],
        "security_id": ["A", "B", "A", "B"],
        "close": [1.0, 1.0, 1.0, 1.0],
        "vwap": [1.0, 1.0, 1.0, 1.0],
        "returns": [10.0, -10.0, 0.10, -0.05],
    }).with_columns(
        pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))
    mock_fields.return_value = (df, LoadProvenance("b1", {}))
    mock_univ.return_value = pl.DataFrame({
        "date": [padding_day, padding_day, mid_day, mid_day, window.is_start_date, window.is_start_date],
        "security_id": ["A", "B", "A", "B", "A", "B"],
        "in_top3000": [True, True, True, True, True, True],
    })
    mock_cat_ver.return_value = "v1"

    run_kwargs = _run()
    run_kwargs["artifact"]["dependencies"]["lookback_days"] = 0
    run_kwargs["settings"]["truncation"] = 0
    asyncio.run(BacktestService().execute(**run_kwargs))

    written_row = mock_write.call_args[0][2]
    dr = written_row["daily_returns"]
    idx = dr["dates"].index(window.is_start_date.isoformat())
    pnl_at_is_start = dr["values"][idx]

    assert pnl_at_is_start == pytest.approx(1_500_000.0)


@mock.patch("app.services.backtest.load_catalog")
@mock.patch("app.services.backtest.load_trading_days")
def test_lookback_days_beyond_available_history_fails_loud(mock_days, mock_catalog) -> None:
    mock_days.return_value = _MOCK_DAYS
    run_kwargs = _run()
    run_kwargs["artifact"]["dependencies"]["lookback_days"] = 10**9
    with pytest.raises(InsufficientHistoryError):
        asyncio.run(BacktestService().execute(**run_kwargs))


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
def test_run_window_with_top200_loads_columns_and_passes_mask_col(
    mock_metrics, mock_pnl, mock_weights, mock_eval, mock_restrict, mock_prep, mock_univ, mock_fields, mock_days, mock_catalog
) -> None:
    from app.services.universe_mask import PNL_RETURNS_COL
    d1 = _MOCK_DAYS[-1]
    mock_days.return_value = _MOCK_DAYS
    df = pl.DataFrame({
        "date": [d1],
        "security_id": ["A"],
        "close": [10.0],
        "vwap": [10.0],
        "returns": [0.01],
    }).with_columns(
        pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))
    mock_fields.return_value = (df, LoadProvenance("b1", {}))
    mock_univ.return_value = pl.DataFrame({
        "date": [d1],
        "security_id": ["A"],
        "dollar_volume_rank": [1],
        "in_top200": [True],
    })
    grid_mock = df.with_columns(
        pl.lit(True).alias("in_universe"),
        pl.col("returns").alias(PNL_RETURNS_COL),
    )
    mock_prep.return_value = grid_mock
    mock_eval.return_value = pl.DataFrame({"date": [d1], "security_id": ["A"], "n1": [1.0]})
    mock_restrict.return_value = pl.DataFrame({"date": [d1], "security_id": ["A"], "signal": [1.0], "pnl_exec": [0.0], PNL_RETURNS_COL: [0.01]})
    mock_weights.return_value = pl.DataFrame({"date": [d1], "security_id": ["A"], "weight": [1.0]})
    mock_pnl.return_value = pl.DataFrame({"date": [d1], "pnl": [100.0]})
    mock_metrics.return_value = mock.MagicMock(sharpe=1.0, returns=0.1)

    from app.services.is_window import resolve_is_window
    window = resolve_is_window(d1, _MOCK_DAYS, 0)
    from app.services.settings_validation import validate_settings
    settings = validate_settings({"universe": "TOP200", "test_period_years": 0})
    artifact = {
        "dsl_version": DSL_VERSION,
        "operator_registry_version": OPERATOR_REGISTRY_VERSION,
        "dependencies": {"fields": ["close"], "lookback_days": 0},
        "dag": {"outputs": {"alpha": "n1"}, "nodes": {}},
    }

    async def _noop(p, s):
        pass

    svc = BacktestService()
    asyncio.run(svc._run_window(
        artifact=artifact,
        resolved_settings=settings,
        window=window,
        all_days=_MOCK_DAYS,
        build_id=None,
        catalog=mock_catalog,
        update_progress=_noop,
    ))

    assert mock_univ.call_count == 1
    call_kw = mock_univ.call_args[1]
    assert call_kw.get("columns") == ("in_top200",)

    assert mock_prep.call_count == 1
    assert mock_prep.call_args[1].get("mask_col") == "in_top200"

    assert mock_restrict.call_count == 1
    assert mock_restrict.call_args[1].get("mask_col") == "in_top200"

    assert mock_eval.call_count == 1
    assert mock_eval.call_args[1].get("nan_handling") == "off"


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
def test_run_window_passes_nan_handling_on_to_evaluate_artifact(
    mock_metrics, mock_pnl, mock_weights, mock_eval, mock_restrict, mock_prep, mock_univ, mock_fields, mock_days, mock_catalog
) -> None:
    from app.services.universe_mask import PNL_RETURNS_COL
    d1 = _MOCK_DAYS[-1]
    mock_days.return_value = _MOCK_DAYS
    df = pl.DataFrame({
        "date": [d1],
        "security_id": ["A"],
        "close": [10.0],
        "vwap": [10.0],
        "returns": [0.01],
    }).with_columns(
        pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))
    mock_fields.return_value = (df, LoadProvenance("b1", {}))
    mock_univ.return_value = pl.DataFrame({
        "date": [d1],
        "security_id": ["A"],
        "in_top3000": [True],
    })
    mock_prep.return_value = df.with_columns(
        pl.lit(True).alias("in_universe"),
        pl.col("returns").alias(PNL_RETURNS_COL),
    )
    mock_eval.return_value = pl.DataFrame({"date": [d1], "security_id": ["A"], "n1": [1.0]})
    mock_restrict.return_value = pl.DataFrame({"date": [d1], "security_id": ["A"], "signal": [1.0], "pnl_exec": [0.0], PNL_RETURNS_COL: [0.01]})
    mock_weights.return_value = pl.DataFrame({"date": [d1], "security_id": ["A"], "weight": [1.0]})
    mock_pnl.return_value = pl.DataFrame({"date": [d1], "pnl": [100.0]})
    mock_metrics.return_value = mock.MagicMock(sharpe=1.0, returns=0.1)

    from app.services.is_window import resolve_is_window
    window = resolve_is_window(d1, _MOCK_DAYS, 0)
    from app.services.settings_validation import validate_settings
    settings = validate_settings({"nan_handling": "on", "test_period_years": 0})
    artifact = {
        "dsl_version": DSL_VERSION,
        "operator_registry_version": OPERATOR_REGISTRY_VERSION,
        "dependencies": {"fields": ["close"], "lookback_days": 0},
        "dag": {"outputs": {"alpha": "n1"}, "nodes": {}},
    }

    async def _noop(p, s):
        pass

    svc = BacktestService()
    asyncio.run(svc._run_window(
        artifact=artifact,
        resolved_settings=settings,
        window=window,
        all_days=_MOCK_DAYS,
        build_id=None,
        catalog=mock_catalog,
        update_progress=_noop,
    ))

    assert mock_eval.call_count == 1
    assert mock_eval.call_args[1].get("nan_handling") == "on"


@mock.patch("app.services.backtest.load_catalog")
@mock.patch("app.services.backtest.load_trading_days")
@mock.patch("app.services.backtest.load_fields")
@mock.patch("app.services.backtest.load_universe_membership")
@mock.patch("app.services.backtest.compute_catalog_version")
@mock.patch("app.services.backtest.get_conn")
@mock.patch("app.services.backtest.write_result")
@mock.patch("app.services.backtest.compute_subuniverse_sharpe")
def test_execute_calls_compute_subuniverse_sharpe_with_sub_mask_col(
    mock_sub_sharpe, mock_write, mock_db, mock_cat_ver, mock_univ, mock_fields, mock_days, mock_catalog
) -> None:
    mock_days.return_value = _MOCK_DAYS
    d1 = _MOCK_DAYS[-1]
    df = pl.DataFrame({
        "date": [d1],
        "security_id": ["A"],
        "close": [10.0],
        "vwap": [10.0],
        "returns": [0.01],
    }).with_columns(
        pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL))
    mock_fields.return_value = (df, LoadProvenance("b1", {}))
    mock_univ.return_value = pl.DataFrame({
        "date": [d1],
        "security_id": ["A"],
        "in_top3000": [True],
        "in_top1000": [True],
    })
    mock_cat_ver.return_value = "v1"
    mock_sub_sharpe.return_value = 1.5

    run_kwargs = _run()
    run_kwargs["settings"]["universe"] = "TOP3000"
    asyncio.run(BacktestService().execute(**run_kwargs))

    assert mock_sub_sharpe.call_count == 1
    args, kwargs = mock_sub_sharpe.call_args
    sub_col_passed = kwargs.get("sub_mask_col") or (args[3] if len(args) > 3 else None)
    assert sub_col_passed == "in_top1000"

    mock_sub_sharpe.reset_mock()
    run_kwargs = _run()
    run_kwargs["settings"]["universe"] = "TOP200"
    mock_univ.return_value = pl.DataFrame({
        "date": [d1],
        "security_id": ["A"],
        "in_top200": [True],
    })
    asyncio.run(BacktestService().execute(**run_kwargs))
    assert mock_sub_sharpe.call_count == 0


@mock.patch("app.services.backtest.load_catalog")
@mock.patch("pipelines.modeling.build_log.latest_build")
@mock.patch("app.services.backtest.load_trading_days")
@mock.patch("app.services.backtest.run_window_isolated")
@mock.patch("app.services.backtest.split_train_test")
@mock.patch("app.services.backtest.yearly_metrics")
@mock.patch("app.services.backtest.evaluate_is_gate")
@mock.patch("app.services.backtest.compute_catalog_version")
@mock.patch("app.services.backtest.get_conn")
@mock.patch("app.services.backtest.write_result")
def test_parent_pins_one_build_row_for_child(
    mock_write, mock_db, mock_cat_ver, mock_gate, mock_yearly, mock_train_test,
    mock_run_isolated, mock_days, mock_latest_build, mock_catalog
) -> None:
    from pipelines.modeling.build_log import BuildRow
    expected_build = BuildRow(
        data_build_id="BUILD_PINNED_PARENT",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={"curated.curated_fields_price_daily": 101},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 10, 15)},
        endpoint_watermark={},
    )
    mock_latest_build.return_value = expected_build
    mock_days.return_value = _MOCK_DAYS
    mock_train_test.return_value = (mock.MagicMock(), mock.MagicMock())
    mock_yearly.return_value = {}
    mock_gate.return_value = ([], True)
    mock_cat_ver.return_value = "v1"

    dummy_metrics = mock.MagicMock(
        sharpe=1.0, returns=0.1, volatility=0.1, max_drawdown=0.05,
        turnover=0.2, win_rate=0.5, fitness=1.0, margin=0.01,
    )
    mock_run_isolated.return_value = (
        dummy_metrics, pl.DataFrame(), pl.DataFrame(),
        LoadProvenance("BUILD_PINNED_PARENT", {}), pl.DataFrame(), _MOCK_DAYS[:10],
        pl.DataFrame(), pl.DataFrame(),
    )

    asyncio.run(BacktestService().execute(**_run()))

    assert mock_run_isolated.call_count == 1
    passed_build = mock_run_isolated.call_args[1].get("build")
    assert passed_build == expected_build


@mock.patch("app.services.backtest.load_catalog")
@mock.patch("pipelines.modeling.build_log.latest_build")
@mock.patch("app.services.backtest.load_trading_days")
@mock.patch("app.services.backtest.run_window_isolated")
@mock.patch("app.services.backtest.split_train_test")
@mock.patch("app.services.backtest.yearly_metrics")
@mock.patch("app.services.backtest.evaluate_is_gate")
@mock.patch("app.services.backtest.compute_catalog_version")
@mock.patch("app.services.backtest.get_conn")
@mock.patch("app.services.backtest.write_result")
def test_is_end_date_is_min_ready_through_of_needed_marts(
    mock_write, mock_db, mock_cat_ver, mock_gate, mock_yearly, mock_train_test,
    mock_run_isolated, mock_days, mock_latest_build, mock_catalog
) -> None:
    from pipelines.modeling.build_log import BuildRow

    build = BuildRow(
        data_build_id="BUILD_CUT_TEST",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={},
        ready_through={
            "curated.curated_fields_price_daily": dt.date(2020, 12, 31),
            "curated.curated_fields_vwap_daily": dt.date(2020, 6, 30),
            "curated.curated_universe_membership": dt.date(2020, 12, 31),
        },
        endpoint_watermark={},
    )
    mock_latest_build.return_value = build
    mock_days.return_value = _MOCK_DAYS
    mock_train_test.return_value = (mock.MagicMock(), mock.MagicMock())
    mock_yearly.return_value = {}
    mock_gate.return_value = ([], True)
    mock_cat_ver.return_value = "v1"

    dummy_metrics = mock.MagicMock(
        sharpe=1.0, returns=0.1, volatility=0.1, max_drawdown=0.05,
        turnover=0.2, win_rate=0.5, fitness=1.0, margin=0.01,
    )
    mock_run_isolated.return_value = (
        dummy_metrics, pl.DataFrame(), pl.DataFrame(),
        LoadProvenance("BUILD_CUT_TEST", {}), pl.DataFrame(), _MOCK_DAYS[:10],
        pl.DataFrame(), pl.DataFrame(),
    )

    asyncio.run(BacktestService().execute(**_run()))

    assert mock_run_isolated.call_count == 1
    passed_window = mock_run_isolated.call_args[1].get("window")
    assert passed_window.anchor_date == dt.date(2020, 6, 30)
    assert passed_window.is_end_date <= dt.date(2020, 6, 30)
    assert passed_window.is_end_date == dt.date(2017, 12, 31)

    run_with_test = _run()
    run_with_test["settings"]["test_period_years"] = 2
    asyncio.run(BacktestService().execute(**run_with_test))
    passed_window_test = mock_run_isolated.call_args[1].get("window")
    assert passed_window_test.anchor_date == dt.date(2020, 6, 30)
    assert passed_window_test.test_start_date is not None
    assert passed_window_test.is_start_date < passed_window_test.test_start_date < passed_window_test.is_end_date


@pytest.mark.asyncio
async def test_execute_passes_configured_timeout(monkeypatch):
    import app.services.backtest as bt
    monkeypatch.setattr(bt, "load_catalog", lambda _n: object())
    monkeypatch.setattr(bt, "load_trading_days", lambda *a, **k: _MOCK_DAYS)
    from pipelines.modeling.build_log import BuildRow
    import pipelines.modeling.build_log as bl
    fake_build = BuildRow("BUILD_TIMEOUT_TEST", dt.datetime.now(dt.timezone.utc), {}, {}, {})
    monkeypatch.setattr(bl, "latest_build", lambda _cat: fake_build)
    monkeypatch.setattr(bt, "split_train_test", lambda *a, **k: (mock.MagicMock(), mock.MagicMock()))
    monkeypatch.setattr(bt, "yearly_metrics", lambda *a, **k: {})
    monkeypatch.setattr(bt, "evaluate_is_gate", lambda *a, **k: ([], True))
    monkeypatch.setattr(bt, "compute_catalog_version", lambda *a, **k: "v1")
    monkeypatch.setattr(bt, "get_conn", mock.MagicMock())
    monkeypatch.setattr(bt, "write_result", mock.AsyncMock())
    dummy_metrics = mock.MagicMock(
        sharpe=1.0, returns=0.1, volatility=0.1, max_drawdown=0.05,
        turnover=0.2, win_rate=0.5, fitness=1.0, margin=0.01,
    )
    mock_run_isolated = mock.AsyncMock(
        return_value=(
            dummy_metrics, pl.DataFrame(), pl.DataFrame(),
            LoadProvenance("BUILD_TIMEOUT_TEST", {}), pl.DataFrame(), _MOCK_DAYS[:10],
            pl.DataFrame(), pl.DataFrame(),
        )
    )
    monkeypatch.setattr(bt, "run_window_isolated", mock_run_isolated)
    monkeypatch.setattr(bt.get_settings(), "simulation_timeout_seconds", 42)

    await bt.BacktestService().execute(**_run())
    assert mock_run_isolated.call_count == 1
    assert mock_run_isolated.call_args[1].get("timeout") == 42


