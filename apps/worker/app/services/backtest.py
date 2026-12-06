from typing import Any, Callable, Coroutine, Optional, Sequence
from bisect import bisect_left
from dataclasses import dataclass
from pathlib import Path
import asyncio
import datetime as dt

import structlog
import polars as pl

from pyiceberg.catalog import load_catalog

from app.config import get_settings
from app.db.pool import get_conn

from alpha_engine.iceberg_reader import (
    load_fields,
    load_trading_days,
    load_universe_membership,
)
from alpha_engine.basis import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.entity import ENTITY_KEY
from alpha_engine.grid import build_grid
from alpha_engine.polars_evaluator import evaluate_artifact
from app.services.settings_validation import validate_settings, SettingsError
from app.services.excluded_periods import drop_excluded_days, is_excluded
from app.services.is_window import resolve_is_window, InsufficientHistoryError
from app.services.os_window import OSWindow, resolve_os_window
from app.services.universe_mask import (
    PNL_EXEC_COL,
    PNL_RETURNS_COL,
    decay_signal,
    delay_grid_and_membership,
    neutralize_before_decay,
    prepare_grid,
    restrict_to_universe,
)
from app.services.portfolio import EXECUTION_PRICE, PortfolioError, build_weights, compute_pnl

from app.services.metrics import (
    compute_metrics,
    daily_traded,
    split_train_test,
    trim_leading_zero_days,
    yearly_metrics,
)
from app.services.is_gate import evaluate_is_gate, compute_subuniverse_sharpe
from app.services.universe_registry import get_universe, sub_universe_size, sub_universe_mask_column
from app.services.result_writer import build_result_row
from app.db.writer import write_result
from app.services.isolated import run_window_isolated
from app.services.resource_meter import UsageMeter
from app.services.fields_needed import GROUP_COL_BY_NEUTRALIZATION, fields_needed as compute_fields_needed

from alpha_dsl.serde import DSL_VERSION
from alpha_dsl.registry import OPERATOR_REGISTRY_VERSION
from alpha_dsl.yaml_catalog import compute_catalog_version

_FIELDS_DIR = (
    Path(get_settings().fields_config_dir)
    if get_settings().fields_config_dir
    else Path(__file__).resolve().parents[4] / "configs" / "fields"
)

settings = get_settings()
logger = structlog.get_logger()

ProgressCallback = Callable[[int, str], Coroutine[Any, Any, None]]

class FingerprintMismatchError(Exception):
    pass


def _compute_needed_tables_and_end_date(
    fields_needed: Sequence[str],
    build: Any | None,
) -> tuple[set[str], dt.date | None, dt.date]:
    from alpha_engine.iceberg_reader import _get_table_key, _mart_of, ENGINE_MARTS

    needed_tables = {ENGINE_MARTS["price"], ENGINE_MARTS["universe"]}
    for f in fields_needed:
        m = _mart_of(f)
        t = m if m.startswith("curated.") else f"curated.{m}"
        needed_tables.add(t)

    min_rt: dt.date | None = None
    if build is not None and getattr(build, "ready_through", None):
        ready_dates = [
            rt for t in needed_tables
            if (rt := _get_table_key(build.ready_through, t)) is not None
        ]
        if ready_dates:
            min_rt = min(ready_dates)

    dim_rt = (
        _get_table_key(build.ready_through, "curated.curated_dim_date")
        if (build and getattr(build, "ready_through", None))
        else None
    )
    end_date = dim_rt if dim_rt is not None else dt.date.today()
    if min_rt is not None and min_rt < end_date:
        end_date = min_rt
    return needed_tables, min_rt, end_date


def _is_pinned_build_missing_error(msg: str) -> bool:
    msg_lower = msg.lower()
    if "not present in build" in msg_lower:
        return True
    if "snapshot not found" in msg_lower:
        return True
    if "not found in" in msg_lower and ("build" in msg_lower or "curated_build_log" in msg_lower):
        return True
    if "not found" in msg_lower and "build" in msg_lower:
        return True
    return False


def select_signal_output(outputs: dict[str, str]) -> str:
    finals = [node for key, node in outputs.items() if key.endswith(".final")]
    if len(finals) == 1:
        return finals[0]
    if not finals and len(outputs) == 1:
        return next(iter(outputs.values()))
    raise ValueError(f"DAG không xác định được biểu thức cuối của alpha từ outputs {sorted(outputs)}: cần đúng một khoá '.final'")


class BacktestService:
    async def _run_window(
        self,
        *,
        artifact: dict,
        resolved_settings,
        window,
        all_days: list,
        build: Any | None = None,
        build_id: str | None = None,
        catalog,
        update_progress,
    ):
        group_col = GROUP_COL_BY_NEUTRALIZATION.get(resolved_settings.neutralization)
        fields_needed = sorted(
            compute_fields_needed(
                artifact.get("dependencies", {}).get("fields", []),
                resolved_settings.neutralization,
                execution_price=EXECUTION_PRICE,
            )
        )

        lookback_days = artifact.get("dependencies", {}).get("lookback_days", 0)
        total_padding_days = lookback_days + resolved_settings.decay + resolved_settings.delay + 1
        sorted_days = sorted(all_days)
        is_start_idx = bisect_left(sorted_days, window.is_start_date)
        load_start_idx = is_start_idx - total_padding_days
        if load_start_idx < 0:
            raise InsufficientHistoryError(
                f"Insufficient trading history: need {total_padding_days} lookback+decay+delay "
                f"day(s) before is_start_date {window.is_start_date}, but only {is_start_idx} "
                "are available."
            )
        load_start_date = sorted_days[load_start_idx]

        u_spec = get_universe(resolved_settings.universe)
        u_cols = [u_spec.mask_column, *([sub] if (sub := sub_universe_mask_column(u_spec)) else [])]

        await update_progress(10, "loading_data")
        frame, provenance = load_fields(
            catalog, fields_needed, load_start_date, window.is_end_date, build=build, build_id=build_id)
        membership = load_universe_membership(
            catalog, load_start_date, window.is_end_date, build=build, build_id=build_id, columns=tuple(u_cols))

        trading_days_in_window = [d for d in all_days if load_start_date <= d <= window.is_end_date]
        grid = build_grid(trading_days_in_window, sorted(frame[ENTITY_KEY].unique().to_list()), frame)

        grid = prepare_grid(
            grid, membership, fields_needed, resolved_settings.pasteurize == "on", mask_col=u_spec.mask_column
        )

        grid, membership = delay_grid_and_membership(
            grid, membership, [*fields_needed, BASIS_PRICE_COL, BASIS_SPLIT_COL], u_cols, resolved_settings.delay)

        await update_progress(40, "evaluating_dag")
        nan_handling = getattr(resolved_settings, "nan_handling", "off") or "off"
        evaluated = evaluate_artifact(artifact, grid, nan_handling=nan_handling)
        output_col = select_signal_output(artifact.get("dag", {}).get("outputs", {}))
        evaluated = evaluated.rename({output_col: "signal"})

        if resolved_settings.decay > 1:
            evaluated = neutralize_before_decay(
                evaluated, membership, ["signal"], mask_col=u_spec.mask_column,
                neutralization=resolved_settings.neutralization, group_col=group_col,
            )
        evaluated = decay_signal(evaluated, ["signal"], resolved_settings.decay)

        evaluated = restrict_to_universe(evaluated, membership, ["signal"], mask_col=u_spec.mask_column)

        cols_to_keep = ["date", ENTITY_KEY, "signal", pl.col(PNL_RETURNS_COL).alias("returns")]
        if group_col:
            cols_to_keep.append(group_col)
        if EXECUTION_PRICE == "vwap":
            if PNL_EXEC_COL not in evaluated.columns:
                raise PortfolioError("EXECUTION_PRICE = vwap nhưng thiếu cột close / vwap")
            cols_to_keep.append(pl.col(PNL_EXEC_COL))
            exec_col = PNL_EXEC_COL
        else:
            exec_col = None
            if PNL_EXEC_COL in evaluated.columns:
                cols_to_keep.append(pl.col(PNL_EXEC_COL))
        evaluated_for_portfolio = evaluated.select(cols_to_keep)

        await update_progress(60, "building_portfolio")
        weights = build_weights(evaluated_for_portfolio, resolved_settings, group_col=group_col)
        cols_weights_full = [c for c in weights.columns if c in {"date", ENTITY_KEY, "w", "w_eff", "returns", exec_col}]
        weights_full = weights.select(cols_weights_full)
        traded_df = daily_traded(weights_full, window.is_start_date)

        weights = weights.filter(pl.col("date") >= window.is_start_date)
        pnl_df = compute_pnl(weights, returns_col="returns", exec_col=exec_col)

        weights = drop_excluded_days(weights)
        pnl_df = drop_excluded_days(pnl_df)

        pnl_df_trimmed, traded_df_trimmed = trim_leading_zero_days(pnl_df, traded_df)

        await update_progress(80, "computing_metrics")
        traded_arg = (
            traded_df_trimmed["traded"].to_list()
            if traded_df_trimmed is not None and not traded_df_trimmed.is_empty() and "traded" in traded_df_trimmed.columns
            else None
        )
        full_metrics = compute_metrics(
            pnl_df_trimmed["pnl"].to_list() if "pnl" in pnl_df_trimmed.columns else [],
            weights,
            resolved_settings.book_size,
            traded=traded_arg,
        )

        is_window_trading_days = [
            d for d in all_days if window.is_start_date <= d <= window.is_end_date and not is_excluded(d)
        ]
        return full_metrics, weights, pnl_df, provenance, membership, is_window_trading_days, weights_full, traded_df


    async def execute(
        self,
        simulation_id: str,
        artifact: dict,
        settings: dict,
        progress_callback: Optional[ProgressCallback] = None,
        meter: Optional[UsageMeter] = None,
    ) -> dict:
        logger.info("backtest.executing", simulation_id=simulation_id)

        async def update_progress(progress: int, stage: str):
            if progress_callback:
                await progress_callback(progress, stage)

        try:
            resolved_settings = validate_settings(settings)

            if artifact.get("dsl_version") != DSL_VERSION or artifact.get("operator_registry_version") != OPERATOR_REGISTRY_VERSION:
                raise FingerprintMismatchError(
                    f"Version mismatch. Expected DSL {DSL_VERSION} / Registry {OPERATOR_REGISTRY_VERSION}, "
                    f"got {artifact.get('dsl_version')} / {artifact.get('operator_registry_version')}"
                )

            fields_needed = sorted(
                compute_fields_needed(
                    artifact.get("dependencies", {}).get("fields", []),
                    resolved_settings.neutralization,
                    execution_price=EXECUTION_PRICE,
                )
            )

            await update_progress(10, "loading_data")

            from pipelines.modeling.build_log import latest_build
            import dataclasses

            def _load_window():
                catalog = load_catalog("default")
                build = latest_build(catalog)
                needed_tables, min_rt, end_date = _compute_needed_tables_and_end_date(fields_needed, build)
                all_days = load_trading_days(
                    catalog,
                    win_start=dt.date(1990, 1, 1),
                    end_date=end_date,
                    build=build,
                )
                if min_rt is not None:
                    all_days = [d for d in all_days if d <= min_rt]

                anchor_date = max(all_days)
                window = resolve_is_window(anchor_date, all_days, resolved_settings.test_period_years)
                return build, all_days, window

            build, all_days, window = await asyncio.to_thread(_load_window)

            await update_progress(40, "evaluating_dag")
            full_metrics, weights, pnl_df, provenance, membership, trading_days_in_window, weights_full, traded_df = await run_window_isolated(
                artifact=artifact,
                resolved_settings=resolved_settings,
                window=window,
                all_days=all_days,
                build=build,
                timeout=get_settings().simulation_timeout_seconds,
                meter=meter,
            )
            await update_progress(60, "building_portfolio")
            await update_progress(80, "computing_metrics")

            def _is_only_metrics():
                pnl_df_trimmed, traded_df_trimmed = trim_leading_zero_days(pnl_df, traded_df)
                train_test = split_train_test(
                    pnl_df_trimmed, weights, resolved_settings.book_size, window.test_start_date, traded_df=traded_df_trimmed
                )
                yearly = yearly_metrics(pnl_df, weights, resolved_settings.book_size, traded_df=traded_df)
                universe_spec = get_universe(resolved_settings.universe)
                subuniverse_sharpe = 0.0
                sub_col = sub_universe_mask_column(universe_spec)
                if sub_col is not None:
                    sub_exec_col = PNL_EXEC_COL if EXECUTION_PRICE == "vwap" else None
                    subuniverse_sharpe = compute_subuniverse_sharpe(
                        weights_full,
                        resolved_settings.book_size,
                        membership,
                        sub_col,
                        is_start=window.is_start_date,
                        exec_col=sub_exec_col,
                    )
                checks, is_gate_pass = evaluate_is_gate(
                    full_metrics, weights, subuniverse_sharpe, universe_spec, trading_days_in_window,
                )
                return train_test, yearly, subuniverse_sharpe, checks, is_gate_pass

            train_test, yearly, subuniverse_sharpe, checks, is_gate_pass = await asyncio.to_thread(
                _is_only_metrics
            )

            await update_progress(90, "persisting")

            def _build_row():
                catalog_version = compute_catalog_version(sorted(_FIELDS_DIR.glob("*.yaml")))

                return build_result_row(
                    metrics=full_metrics,
                    is_gate_checks=checks,
                    is_gate_pass=is_gate_pass,
                    window=window,
                    settings_resolved=resolved_settings,
                    provenance=provenance,
                    pnl_df=pnl_df,
                    weights_df=weights,
                    train_test=train_test,
                    yearly=yearly,
                    subuniverse_sharpe=subuniverse_sharpe,
                    book_size=resolved_settings.book_size,
                    dsl_version=artifact["dsl_version"],
                    operator_registry_version=artifact["operator_registry_version"],
                    catalog_version=catalog_version,
                    traded_df=traded_df,
                )

            row = await asyncio.to_thread(_build_row)

            run_id = int(simulation_id)
            async with get_conn() as conn:
                await write_result(conn, run_id, row)

            results = {
                "sharpe": float(full_metrics.sharpe),
                "returns": float(full_metrics.returns),
                "volatility": float(full_metrics.volatility),
                "max_drawdown": float(full_metrics.max_drawdown),
                "turnover": float(full_metrics.turnover),
                "win_rate": float(full_metrics.win_rate),
                "fitness": float(full_metrics.fitness),
                "margin": float(full_metrics.margin),
                "is_gate_pass": is_gate_pass,
            }

            logger.info("backtest.completed", simulation_id=simulation_id, sharpe=results.get("sharpe"))
            return results

        except Exception as e:
            logger.error("backtest.failed", simulation_id=simulation_id, error=str(e))
            raise


    async def compute_os(
        self,
        artifact: dict,
        settings: dict,
        build_id: str,
        os_window: Optional["OSWindow"] = None,
        progress_callback: Optional[ProgressCallback] = None,
        meter: Optional[UsageMeter] = None,
    ) -> "OSComputed":
        async def update_progress(pct: int, stage: str):
            if progress_callback:
                await progress_callback(pct, stage)

        resolved_settings = validate_settings(settings)
        if (artifact.get("dsl_version") != DSL_VERSION
                or artifact.get("operator_registry_version") != OPERATOR_REGISTRY_VERSION):
            raise FingerprintMismatchError(
                f"Version mismatch. Expected DSL {DSL_VERSION} / Registry {OPERATOR_REGISTRY_VERSION}, "
                f"got {artifact.get('dsl_version')} / {artifact.get('operator_registry_version')}"
            )

        fields_needed = sorted(
            compute_fields_needed(
                artifact.get("dependencies", {}).get("fields", []),
                resolved_settings.neutralization,
                execution_price=EXECUTION_PRICE,
            )
        )

        await update_progress(10, "loading_data")

        from pipelines.modeling.build_log import build_by_id
        from app.services.errors import PinnedBuildMissingError

        def _load_window():
            catalog = load_catalog("default")
            build = build_by_id(catalog, build_id)
            needed_tables, min_rt, end_date = _compute_needed_tables_and_end_date(fields_needed, build)

            all_days = load_trading_days(
                catalog, win_start=dt.date(1990, 1, 1),
                end_date=end_date, build=build, build_id=build_id,
            )
            if min_rt is not None:
                all_days = [d for d in all_days if d <= min_rt]

            resolved_os_window = os_window if os_window is not None else resolve_os_window(max(all_days), all_days)
            window = resolved_os_window.as_backtest_window()
            return build, all_days, resolved_os_window, window

        try:
            build, all_days, resolved_os_window, window = await asyncio.to_thread(_load_window)

            await update_progress(40, "evaluating_dag")
            full_metrics, weights, pnl_df, provenance, _membership, _trading_days, _weights_full, traded_df = await run_window_isolated(
                artifact=artifact,
                resolved_settings=resolved_settings,
                window=window,
                all_days=all_days,
                build=build,
                build_id=build_id,
                timeout=get_settings().simulation_timeout_seconds,
                meter=meter,
            )
        except ValueError as e:
            if isinstance(e, PinnedBuildMissingError):
                raise
            msg = str(e)
            if _is_pinned_build_missing_error(msg):
                raise PinnedBuildMissingError(build_id, msg) from e
            raise

        await update_progress(60, "building_portfolio")

        def _build_row():
            catalog_version = compute_catalog_version(sorted(_FIELDS_DIR.glob("*.yaml")))
            return build_result_row(
                metrics=full_metrics, is_gate_checks=[], is_gate_pass=False, window=window,
                settings_resolved=resolved_settings, provenance=provenance, pnl_df=pnl_df,
                weights_df=weights, train_test=None, yearly=None, subuniverse_sharpe=0.0,
                book_size=resolved_settings.book_size, dsl_version=artifact["dsl_version"],
                operator_registry_version=artifact["operator_registry_version"],
                catalog_version=catalog_version,
                traded_df=traded_df,
            )

        row = await asyncio.to_thread(_build_row)

        return OSComputed(
            row=row,
            pnl_df=pnl_df,
            sharpe=float(full_metrics.sharpe),
            returns=float(full_metrics.returns),
            os_window=resolved_os_window,
            trading_days=all_days,
        )

    async def execute_os(
        self,
        run_id: int,
        artifact: dict,
        settings: dict,
        build_id: str,
        progress_callback: Optional[ProgressCallback] = None,
        os_window: Optional["OSWindow"] = None,
        meter: Optional[UsageMeter] = None,
    ) -> dict:
        computed = await self.compute_os(
            artifact=artifact,
            settings=settings,
            build_id=build_id,
            os_window=os_window,
            progress_callback=progress_callback,
            meter=meter,
        )

        if progress_callback:
            await progress_callback(90, "persisting")

        async with get_conn() as conn:
            await persist_os(conn, run_id, computed)

        return {
            "sharpe": computed.sharpe,
            "returns": computed.returns,
            "anchor_date": computed.os_window.anchor_date,
            "os_start_date": computed.os_window.os_start_date,
            "os_end_date": computed.os_window.os_end_date,
            "trading_days": computed.trading_days,
        }


@dataclass
class OSComputed:
    row: Any
    pnl_df: pl.DataFrame
    sharpe: float
    returns: float
    os_window: OSWindow
    trading_days: list[dt.date]


async def persist_os(conn, run_id: int, computed: OSComputed) -> None:
    await write_result(conn, run_id, computed.row)

