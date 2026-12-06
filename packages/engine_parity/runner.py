from __future__ import annotations

import asyncio
from datetime import date
import datetime as dt
import subprocess
from pathlib import Path

from engine_parity.alphas import AlphaSpec, worker_settings
from engine_parity.results import AlphaResult

REPO_ROOT = Path(__file__).resolve().parents[2]
_METRIC_KEYS = ("sharpe", "turnover", "returns", "margin", "fitness", "long_count", "short_count")


def compile_expression(expression: str, alpha_id: str) -> dict:
    from alpha_dsl import OperatorRegistry, compile_alpha
    from alpha_dsl.yaml_catalog import load_catalog_dir

    artifact = compile_alpha(
        expression, alpha_id=alpha_id,
        field_catalog=load_catalog_dir(REPO_ROOT / "configs" / "fields"),
        operator_registry=OperatorRegistry(),
    )
    return artifact.to_dict()


def _metrics_dict(metrics, pnl_total: float) -> dict:
    row = {key: getattr(metrics, key) for key in _METRIC_KEYS}
    row["drawdown"] = abs(metrics.max_drawdown)
    row["pnl"] = pnl_total
    return row


def calendar_window(is_start: date, is_end: date) -> list[str]:
    return [f"{is_start.year}-01-01", f"{is_end.year}-12-31"]


def run_alpha(spec: AlphaSpec, *, catalog, anchor_date: dt.date | None = None):
    import polars as pl
    from alpha_engine.iceberg_reader import load_trading_days
    from pipelines.modeling.build_log import latest_build
    from app.services.backtest import BacktestService
    from app.services.is_window import resolve_is_window
    from app.services.metrics import yearly_metrics
    from app.services.settings_validation import validate_settings

    resolved = validate_settings(worker_settings(spec))
    artifact = compile_expression(spec.expression, spec.id)
    build = latest_build(catalog)
    all_days = load_trading_days(catalog, win_start=dt.date(1990, 1, 1), end_date=dt.date.today(), build=build)
    anchor = anchor_date or max(all_days)
    all_days = [d for d in all_days if d <= anchor]
    window = resolve_is_window(anchor, all_days, resolved.test_period_years)

    async def _no_progress(_progress: int, _stage: str) -> None:
        return None

    full_metrics, weights, pnl_df, provenance, _membership, _days, _weights_full, traded_df = asyncio.run(
        BacktestService()._run_window(
            artifact=artifact, resolved_settings=resolved, window=window, all_days=all_days,
            build=build, catalog=catalog, update_progress=_no_progress,
        )
    )
    pnl_df = pnl_df.sort("date")
    daily = [(d.isoformat(), float(p)) for d, p in zip(pnl_df["date"].to_list(), pnl_df["pnl"].to_list())]
    yearly = {}
    for year, metrics in yearly_metrics(pnl_df, weights, resolved.book_size, traded_df=traded_df).items():
        total = float(pnl_df.filter(pl.col("date").dt.year() == year)["pnl"].sum())
        yearly[int(year)] = _metrics_dict(metrics, total)
    summary = _metrics_dict(full_metrics, float(pnl_df["pnl"].sum()))
    result = AlphaResult(
        alpha_id=spec.id, side="ours", daily=daily, yearly=yearly, summary=summary,
        provenance={
            "data_build_id": provenance.data_build_id,
            "source_snapshot_ids": {k: int(v) for k, v in dict(provenance.source_snapshot_ids).items()},
            "git_commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip(),
            "git_dirty": bool(subprocess.run(["git", "status", "--porcelain", "--", "apps/worker", "packages"], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()),
            "dsl_version": artifact["dsl_version"], "operator_registry_version": artifact["operator_registry_version"],
            "anchor_date": anchor.isoformat(),
            "window": calendar_window(window.is_start_date, window.is_end_date),
            "window_trading_days": [window.is_start_date.isoformat(), window.is_end_date.isoformat()],
            "settings": worker_settings(spec), "expression": spec.expression,
        },
    )
    return result, weights.select(["date", "security_id", "w"])
