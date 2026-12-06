import datetime as dt

import pytest

from pipelines.modeling.build_plan import (
    BuildPlan, LoadLogRun, Selection, SourceGateError, UnbackfilledEndpointError, Watermark,
    load_log_summary, month_start, plan_build, selection_for, source_gate,
)

UTC = dt.timezone.utc
D = dt.date
WINDOWS = {
    "sharadar": {"stocks": 10, "daily": 10, "fundamentals": 30, "actions": 10, "events": 10, "sp500": 10,
                 "insiders": 30, "holdings_ticker": 75, "funds": 10},
    "alpaca": {"daily_bars": 10},
    "fred": {"series_observations": 30},
}
MART = [("sharadar", "stocks"), ("sharadar", "daily"), ("sharadar", "fundamentals"), ("sharadar", "actions"),
        ("sharadar", "tickers"), ("sharadar", "sp500"), ("sharadar", "funds"), ("alpaca", "daily_bars"), ("fred", "series_observations")]
ENABLED = {(s, e) for s, eps in WINDOWS.items() for e in eps} | {("sharadar", "tickers")}


def _at(day: dt.date, hour: int = 12) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, tzinfo=UTC)


def _daily(days: list[dt.date], endpoints=ENABLED, mode="incremental") -> list[LoadLogRun]:
    return [LoadLogRun(s, e, d, mode, _at(d)) for d in days for (s, e) in sorted(endpoints)]


def test_month_start():
    assert month_start(D(2026, 9, 20)) == D(2026, 9, 1)


def test_normal_day_matches_the_walkthrough():
    runs = _daily([D(2026, 10, 20), D(2026, 10, 21)])
    plan = plan_build(runs, WINDOWS, MART, Watermark(_at(D(2026, 10, 20), 23), D(2026, 10, 20)), D(2026, 10, 21))
    assert not plan.empty_warehouse
    assert plan.recompute_from == D(2026, 9, 1)
    assert plan.rewrite_floors["sharadar"]["stocks"] == "2026-10-01"
    assert plan.rewrite_floors["sharadar"]["fundamentals"] == "2026-09-01"
    assert plan.applied_through == _at(D(2026, 10, 21))


def test_recompute_from_after_a_month_of_failed_builds():
    days = [D(2026, 9, 30)] + [D(2026, 10, d) for d in range(1, 32)]
    plan = plan_build(_daily(days), WINDOWS, MART, Watermark(_at(D(2026, 9, 30), 23), D(2026, 9, 30)), D(2026, 10, 31))
    assert plan.recompute_from == D(2026, 8, 1)
    assert plan.rewrite_floors["sharadar"]["stocks"] == "2026-09-01"


def test_rerun_of_the_latest_run_after_a_build_anchors_at_its_previous_run():
    runs = _daily([D(2026, 10, 20), D(2026, 10, 21)])
    rerun = [LoadLogRun(r.source, r.endpoint, r.run_date, r.mode, _at(D(2026, 10, 22)))
             for r in runs if r.run_date == D(2026, 10, 21)]
    runs = [r for r in runs if r.run_date != D(2026, 10, 21)] + rerun
    plan = plan_build(runs, WINDOWS, MART, Watermark(_at(D(2026, 10, 21), 23), D(2026, 10, 21)), D(2026, 10, 21))
    assert plan.recompute_from == D(2026, 9, 1)
    assert plan.rewrite_floors["sharadar"]["stocks"] == "2026-10-01"


def test_only_tickers_changed():
    built = _daily([D(2026, 11, 2)])
    new = [LoadLogRun("sharadar", "tickers", D(2026, 11, 3), "incremental", _at(D(2026, 11, 3)))]
    plan = plan_build(built + new, WINDOWS, MART, Watermark(_at(D(2026, 11, 2), 23), D(2026, 11, 2)), D(2026, 11, 3))
    assert plan.recompute_from == D(2026, 11, 1)
    assert plan.rewrite_floors["sharadar"]["stocks"] == "2026-11-01"


def test_empty_warehouse_plans_no_recompute():
    runs = [LoadLogRun("sharadar", "funds", D(2026, 10, 20), "incremental", _at(D(2026, 10, 20)))]
    plan = plan_build(runs, WINDOWS, MART, None, D(2026, 10, 20))
    assert plan.empty_warehouse is True
    assert plan.recompute_from is None
    assert plan.rewrite_floors == {}


def test_first_delivery_of_endpoint_after_watermark_recomputes_from_start():
    built = _daily([D(2026, 10, 20)])
    watermark = {f"{s}.{e}": (_at(D(2026, 10, 20), 23), D(2026, 10, 20)) for s, e in ENABLED if not (s == "sharadar" and e == "funds")}
    built_without_funds = [r for r in built if not (r.source == "sharadar" and r.endpoint == "funds")]
    new_funds = [LoadLogRun("sharadar", "funds", D(2026, 10, 21), "incremental", _at(D(2026, 10, 21)))]
    runs = built_without_funds + new_funds
    plan = plan_build(runs, WINDOWS, MART, watermark, D(2026, 10, 21))
    assert not plan.empty_warehouse
    assert plan.recompute_from == D(1900, 1, 1)
    assert plan.rewrite_floors["sharadar"]["funds"] == "1900-01-01"


def test_correction_mode_is_not_special():
    runs_inc = _daily([D(2026, 10, 20), D(2026, 10, 21)])
    wm = Watermark(_at(D(2026, 10, 20), 23), D(2026, 10, 20))
    plan_inc = plan_build(runs_inc, WINDOWS, MART, wm, D(2026, 10, 21))

    runs_corr = _daily([D(2026, 10, 20)]) + [
        LoadLogRun(s, e, D(2026, 10, 21), "incremental+correction" if (s, e) == ("sharadar", "stocks") else "incremental", _at(D(2026, 10, 21)))
        for (s, e) in sorted(ENABLED)
    ]
    plan_corr = plan_build(runs_corr, WINDOWS, MART, wm, D(2026, 10, 21))
    assert plan_corr.recompute_from == plan_inc.recompute_from
    assert plan_corr.rewrite_floors == plan_inc.rewrite_floors
    assert plan_corr.empty_warehouse == plan_inc.empty_warehouse


def test_build_plan_has_no_full_refresh_field():
    assert "full_refresh" not in BuildPlan.__dataclass_fields__
    assert "reasons" not in BuildPlan.__dataclass_fields__


def test_source_gate_passes_when_every_enabled_endpoint_delivered():
    assert source_gate(_daily([D(2026, 10, 21)]), ENABLED, D(2026, 10, 21), set()) == []


def test_source_gate_blocks_a_missing_source():
    runs = [r for r in _daily([D(2026, 10, 21)]) if r.source != "fred"]
    with pytest.raises(SourceGateError, match="fred.series_observations"):
        source_gate(runs, ENABLED, D(2026, 10, 21), set())


def test_allow_missing_lets_the_admin_proceed_and_is_reported():
    runs = [r for r in _daily([D(2026, 10, 21)]) if r.source != "fred"]
    assert source_gate(runs, ENABLED, D(2026, 10, 21), {"fred.series_observations"}) == ["fred.series_observations"]


def test_allow_missing_typo_is_an_error():
    with pytest.raises(ValueError, match="fred.series_observation"):
        source_gate(_daily([D(2026, 10, 21)]), ENABLED, D(2026, 10, 21), {"fred.series_observation"})


def test_backfill_day_satisfies_the_source_gate():
    runs = _daily([D(2026, 10, 20)], mode="backfill")
    assert source_gate(runs, ENABLED, D(2026, 10, 20), set()) == []
    runs = _daily([D(2026, 10, 20)], mode="backfill+incremental")
    assert source_gate(runs, ENABLED, D(2026, 10, 20), set()) == []


def test_load_log_summary_keeps_only_the_run():
    rows = [
        {"source": "sharadar", "endpoint": "stocks", "run_date": D(2026, 10, 21), "mode": "incremental",
         "rows_delivered": 100, "rows_refused": 3, "refused_age_max": 40, "rows_new": 90, "rows_changed": 5},
        {"source": "sharadar", "endpoint": "stocks", "run_date": D(2026, 10, 20), "mode": "incremental",
         "rows_delivered": 99, "rows_refused": 0, "refused_age_max": None, "rows_new": 99, "rows_changed": 0},
    ]
    summary = load_log_summary(rows, D(2026, 10, 21))
    assert summary == {"sharadar.stocks": {"mode": "incremental", "rows_delivered": 100, "rows_refused": 3,
                                           "refused_age_max": 40, "rows_new": 90, "rows_changed": 5}}


def _mock_manifest_for_selection() -> dict:
    return {
        "nodes": {
            "model.alpha_lakehouse_dbt.std_tx_insider_transaction": {
                "name": "std_tx_insider_transaction",
                "resource_type": "model",
                "tags": ["layer::standardize"],
                "depends_on": {"nodes": ["source.alpha_lakehouse_dbt.raw.raw_sharadar_insiders"]},
            },
            "model.alpha_lakehouse_dbt.curated_fact_insider_transaction": {
                "name": "curated_fact_insider_transaction",
                "resource_type": "model",
                "tags": ["layer::curated", "star_table"],
                "depends_on": {"nodes": ["model.alpha_lakehouse_dbt.std_tx_insider_transaction"]},
            },
            "model.alpha_lakehouse_dbt.std_pr_stock_bar": {
                "name": "std_pr_stock_bar",
                "resource_type": "model",
                "tags": ["layer::standardize"],
                "depends_on": {"nodes": ["source.alpha_lakehouse_dbt.raw.raw_sharadar_stocks"]},
            },
            "model.alpha_lakehouse_dbt.std_pd_security": {
                "name": "std_pd_security",
                "resource_type": "model",
                "tags": ["layer::standardize"],
                "depends_on": {"nodes": ["source.alpha_lakehouse_dbt.raw.raw_sharadar_tickers"]},
            },
            "model.alpha_lakehouse_dbt.curated_dim_security": {
                "name": "curated_dim_security",
                "resource_type": "model",
                "tags": ["layer::curated", "star_table"],
                "depends_on": {"nodes": ["model.alpha_lakehouse_dbt.std_pd_security"]},
            },
            "model.alpha_lakehouse_dbt.curated_pit_test_insider": {
                "name": "curated_pit_test_insider",
                "resource_type": "model",
                "tags": ["layer::curated", "curated_pit_test"],
                "depends_on": {"nodes": ["model.alpha_lakehouse_dbt.std_tx_insider_transaction"]},
            },
            "model.alpha_lakehouse_dbt.curated_fields_price_daily": {
                "name": "curated_fields_price_daily",
                "resource_type": "model",
                "tags": ["layer::curated", "engine_table"],
                "depends_on": {"nodes": ["model.alpha_lakehouse_dbt.std_pr_stock_bar"]},
            },
            "model.alpha_lakehouse_dbt.std_cm_session_calendar": {
                "name": "std_cm_session_calendar",
                "resource_type": "model",
                "tags": ["layer::standardize"],
                "depends_on": {"nodes": []},
            },
            "model.alpha_lakehouse_dbt.std_cm_publisher_calendar": {
                "name": "std_cm_publisher_calendar",
                "resource_type": "model",
                "tags": ["layer::standardize"],
                "depends_on": {"nodes": []},
            },
        },
        "sources": {
            "source.alpha_lakehouse_dbt.raw.raw_sharadar_insiders": {
                "name": "raw_sharadar_insiders",
                "identifier": "raw_sharadar_insiders",
            },
            "source.alpha_lakehouse_dbt.raw.raw_sharadar_stocks": {
                "name": "raw_sharadar_stocks",
                "identifier": "raw_sharadar_stocks",
            },
            "source.alpha_lakehouse_dbt.raw.raw_sharadar_tickers": {
                "name": "raw_sharadar_tickers",
                "identifier": "raw_sharadar_tickers",
            },
        },
    }


def test_selection_for_cold_start_builds_seed_only_models():
    manifest = _mock_manifest_for_selection()
    manifest["nodes"]["model.alpha_lakehouse_dbt.std_cm_currency"] = {
        "name": "std_cm_currency",
        "resource_type": "model",
        "tags": ["layer::standardize"],
        "depends_on": {"nodes": ["seed.alpha_lakehouse_dbt.seed_iso_4217_currency"]},
    }
    manifest["nodes"]["model.alpha_lakehouse_dbt.curated_dim_date"] = {
        "name": "curated_dim_date",
        "resource_type": "model",
        "tags": ["layer::curated"],
        "depends_on": {"nodes": ["seed.alpha_lakehouse_dbt.seed_calendar"]},
    }

    daily = selection_for({"sharadar.insiders"}, manifest)
    assert "std_cm_currency" not in daily.standardize
    assert "curated_dim_date" not in daily.curated

    cold = selection_for({"sharadar.insiders"}, manifest, cold_start=True)
    assert "std_cm_currency" in cold.standardize
    assert "std_pr_stock_bar" in cold.standardize
    assert "curated_dim_date" in cold.curated
    assert "curated_fields_price_daily" in cold.curated
    assert "curated_pit_test_insider" not in cold.curated


def test_selection_for_empty_changed_endpoints():
    manifest = _mock_manifest_for_selection()
    assert selection_for(set(), manifest) == Selection([], [])


def test_selection_for_insiders_includes_curated_star_table():
    manifest = _mock_manifest_for_selection()
    selection = selection_for({"sharadar.insiders"}, manifest)
    assert selection.curated == ["curated_fact_insider_transaction"]
    assert "std_tx_insider_transaction" in selection.standardize
    assert "std_cm_session_calendar" in selection.standardize
    assert "std_cm_publisher_calendar" in selection.standardize


def test_selection_for_insiders_excludes_unrelated_star_table():
    manifest = _mock_manifest_for_selection()
    selection = selection_for({"sharadar.insiders"}, manifest)
    assert "curated_dim_security" not in selection.curated


def test_selection_for_insiders_excludes_pit_fixture():
    manifest = _mock_manifest_for_selection()
    selection = selection_for({"sharadar.insiders"}, manifest)
    assert "curated_pit_test_insider" not in selection.curated


def test_selection_for_stocks_includes_curated_engine_table():
    manifest = _mock_manifest_for_selection()
    selection = selection_for({"sharadar.stocks"}, manifest)
    assert selection.curated == ["curated_fields_price_daily"]
    assert "std_pr_stock_bar" in selection.standardize
    assert "std_cm_session_calendar" in selection.standardize
    assert "std_cm_publisher_calendar" in selection.standardize


def test_plan_build_with_empty_selected_marts_returns_none_recompute_from():
    runs = _daily([D(2026, 10, 20), D(2026, 10, 21)])
    plan = plan_build(
        runs,
        WINDOWS,
        MART,
        Watermark(_at(D(2026, 10, 20), 23), D(2026, 10, 20)),
        D(2026, 10, 21),
        selected_marts=set(),
    )
    assert not plan.empty_warehouse
    assert plan.recompute_from is None


def test_plan_build_with_endpoint_watermark_dict():
    runs = _daily([D(2026, 10, 20), D(2026, 10, 21)])
    wm = {f"{s}.{e}": (_at(D(2026, 10, 20), 23), D(2026, 10, 20)) for s, e in ENABLED}
    plan = plan_build(runs, WINDOWS, MART, wm, D(2026, 10, 21))
    assert not plan.empty_warehouse
    assert plan.recompute_from == D(2026, 9, 1)


def test_reapply_from_D_floor_is_prev_minus_window():
    days = [D(2026, 10, 20), D(2026, 10, 25), D(2026, 10, 30)]
    built = _daily(days)
    wm = Watermark(_at(D(2026, 10, 30), 23), D(2026, 10, 30))
    reapplied = [
        LoadLogRun(r.source, r.endpoint, r.run_date, r.mode, _at(D(2026, 11, 1)))
        for r in built if r.run_date in (D(2026, 10, 25), D(2026, 10, 30))
    ]
    runs = [r for r in built if r.run_date == D(2026, 10, 20)] + reapplied
    plan = plan_build(runs, WINDOWS, MART, wm, D(2026, 10, 30))
    assert not plan.empty_warehouse
    assert plan.recompute_from == D(2026, 9, 1)
    assert plan.rewrite_floors["sharadar"]["stocks"] == "2026-10-01"


def test_any_new_backfill_recomputes_from_start():
    built = _daily([D(2026, 10, 20)])
    wm = Watermark(_at(D(2026, 10, 20), 23), D(2026, 10, 20))
    new_runs = [
        LoadLogRun("sharadar", "stocks", D(2026, 10, 25), "incremental", _at(D(2026, 10, 25))),
        LoadLogRun("sharadar", "stocks", D(2026, 10, 30), "backfill", _at(D(2026, 10, 30))),
    ]
    runs = built + new_runs
    plan = plan_build(runs, WINDOWS, MART, wm, D(2026, 10, 30))
    assert plan.recompute_from == D(1900, 1, 1)
    assert plan.rewrite_floors["sharadar"]["stocks"] == "1900-01-01"


def test_first_ever_delivery_recomputes_from_start():
    built = _daily([D(2026, 10, 20)])
    wm = Watermark(_at(D(2026, 10, 20), 23), D(2026, 10, 20))
    built_without_funds = [r for r in built if not (r.source == "sharadar" and r.endpoint == "funds")]
    new_funds = [LoadLogRun("sharadar", "funds", D(2026, 10, 21), "incremental", _at(D(2026, 10, 21)))]
    runs = built_without_funds + new_funds
    plan = plan_build(runs, WINDOWS, MART, wm, D(2026, 10, 21))
    assert not plan.empty_warehouse
    assert plan.recompute_from == D(1900, 1, 1)
    assert plan.rewrite_floors["sharadar"]["funds"] == "1900-01-01"


def test_mart_endpoint_without_runs_raises_unbackfilled():
    runs = [r for r in _daily([D(2026, 10, 20), D(2026, 10, 21)]) if not (r.source == "sharadar" and r.endpoint == "funds")]
    wm = Watermark(_at(D(2026, 10, 20), 23), D(2026, 10, 20))
    with pytest.raises(UnbackfilledEndpointError) as exc_info:
        plan_build(runs, WINDOWS, MART, wm, D(2026, 10, 21))
    assert exc_info.value.endpoints == ["sharadar.funds"]
    assert "sharadar.funds" in str(exc_info.value)


