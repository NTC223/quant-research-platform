from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from pathlib import Path
from typing import Any, Sequence
from unittest.mock import patch

import polars as pl

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ALPHAS = ["R11-01", "R11-05", "R16-14"]


def decay_signal_non_null_weighted(
    frame: pl.DataFrame,
    columns: Sequence[str],
    decay: int,
) -> pl.DataFrame:
    if decay <= 1:
        return frame
    from alpha_engine.entity import ENTITY_KEY

    d_int = int(decay)
    order = "__row_order__"
    exprs = []
    for c in columns:
        x = pl.col(c)
        num_terms = [(d_int - k) * pl.coalesce(x.shift(k), 0.0) for k in range(d_int)]
        den_terms = [
            (d_int - k) * pl.when(x.shift(k).is_not_null()).then(1.0).otherwise(0.0)
            for k in range(d_int)
        ]
        num = num_terms[0]
        for t in num_terms[1:]:
            num = num + t
        den = den_terms[0]
        for t in den_terms[1:]:
            den = den + t

        row_idx = pl.int_range(pl.len())
        res = (
            pl.when((row_idx >= d_int - 1) & (den > 0.0))
            .then(num / den)
            .otherwise(None)
            .over(ENTITY_KEY)
        )
        exprs.append(res.alias(c))

    return (
        frame.with_row_index(order)
        .sort([ENTITY_KEY, "date"])
        .with_columns(exprs)
        .sort(order)
        .drop(order)
    )


def decay_signal_dense(
    frame: pl.DataFrame,
    columns: Sequence[str],
    decay: int,
) -> pl.DataFrame:
    if decay <= 1:
        return frame
    from alpha_engine.entity import ENTITY_KEY
    from alpha_engine.polars_ops.timeseries import _ts_decay_linear

    order = "__row_order__"
    return (
        frame.with_row_index(order)
        .sort([ENTITY_KEY, "date"])
        .with_columns([_ts_decay_linear(pl.col(c), decay, dense=True).alias(c) for c in columns])
        .sort(order)
        .drop(order)
    )


def decay_signal_non_dense(
    frame: pl.DataFrame,
    columns: Sequence[str],
    decay: int,
) -> pl.DataFrame:
    if decay <= 1:
        return frame
    from alpha_engine.entity import ENTITY_KEY
    from alpha_engine.polars_ops.timeseries import _ts_decay_linear

    order = "__row_order__"
    return (
        frame.with_row_index(order)
        .sort([ENTITY_KEY, "date"])
        .with_columns([_ts_decay_linear(pl.col(c), decay, dense=False).alias(c) for c in columns])
        .sort(order)
        .drop(order)
    )


def pearson_corr(
    series_a: Sequence[tuple[str, float]],
    series_b: Sequence[tuple[str, float]],
) -> float | None:
    map_b = dict(series_b)
    pairs = [(v, map_b[d]) for d, v in series_a if d in map_b]
    if len(pairs) < 3:
        return None
    xa = [p[0] for p in pairs]
    xb = [p[1] for p in pairs]
    mean_a = sum(xa) / len(xa)
    mean_b = sum(xb) / len(xb)
    var_a = sum((x - mean_a) ** 2 for x in xa)
    var_b = sum((x - mean_b) ** 2 for x in xb)
    if var_a <= 1e-18 or var_b <= 1e-18:
        return 0.0
    cov = sum((x - mean_a) * (y - mean_b) for x, y in pairs)
    return round(float(cov / math.sqrt(var_a * var_b)), 4)


def restrict_then_decay_and_restrict(
    frame: pl.DataFrame,
    membership: pl.DataFrame,
    columns: Sequence[str],
    decay: int,
    *,
    mask_col: str = "in_top3000",
) -> pl.DataFrame:
    from app.services.universe_mask import restrict_to_universe

    restricted = restrict_to_universe(frame, membership, columns, mask_col=mask_col)
    if decay > 1:
        decayed = decay_signal_non_dense(restricted, columns, decay)
        return restrict_to_universe(decayed, membership, columns, mask_col=mask_col)
    return restricted


def compute_daily_turnover(
    weights: pl.DataFrame,
    book_size: float = 20_000_000.0,
) -> list[tuple[str, float]]:
    if weights is None or weights.is_empty():
        return []
    entity_col = (
        "security_id"
        if "security_id" in weights.columns
        else ("symbol" if "symbol" in weights.columns else None)
    )
    if entity_col is None or "date" not in weights.columns or "w" not in weights.columns:
        return []
    if book_size <= 0.0:
        return []

    unique_dates = weights.select("date").unique().sort("date")["date"].to_list()
    if len(unique_dates) <= 1:
        return []
    first_date = unique_dates[0]

    sorted_w = weights.sort([entity_col, "date"])
    delta_df = sorted_w.with_columns(
        abs_delta=(
            pl.col("w").fill_null(0.0)
            - pl.col("w").fill_null(0.0).shift(1).over(entity_col).fill_null(0.0)
        ).abs()
    )
    turnover_df = (
        delta_df.group_by("date")
        .agg((pl.col("abs_delta").sum() / book_size).alias("turnover"))
        .filter(pl.col("date") > first_date)
        .sort("date")
    )
    return [
        (d.isoformat() if hasattr(d, "isoformat") else str(d), round(float(v), 6))
        for d, v in zip(turnover_df["date"].to_list(), turnover_df["turnover"].to_list())
    ]


def make_decay_after_restrict_run_window(original_run_window):
    async def _run_window_decay_after_restrict(self, **kwargs):
        from app.services.universe_mask import restrict_to_universe

        original_restrict = restrict_to_universe

        state = {"pending_decay": 0}

        def _deferred_decay(frame, columns, decay):
            state["pending_decay"] = decay
            return frame

        def _restrict_then_decay(frame, membership, columns, *, mask_col: str = "in_top3000", **kwargs):
            restricted = original_restrict(frame, membership, columns, mask_col=mask_col, **kwargs)
            if state["pending_decay"] > 1:
                decayed = decay_signal_non_dense(restricted, columns, state["pending_decay"])
                return original_restrict(decayed, membership, columns, mask_col=mask_col, **kwargs)
            return restricted

        with patch("app.services.backtest.decay_signal", side_effect=_deferred_decay), \
             patch("app.services.backtest.restrict_to_universe", side_effect=_restrict_then_decay):
            return await original_run_window(self, **kwargs)

    return _run_window_decay_after_restrict


def run_decay_probe(
    alphas_file: Path | str,
    rounds_dir: Path | str,
    out_path: Path | str,
    alpha_ids: list[str] | None = None,
    catalog_name: str = "default",
) -> dict[str, Any]:
    from pyiceberg.catalog import load_catalog
    from engine_parity.alphas import load_alphas
    from engine_parity.results import read_result
    from engine_parity.runner import run_alpha
    from app.services.backtest import BacktestService

    catalog = load_catalog(catalog_name)
    all_specs = load_alphas(alphas_file)
    target_ids = set(alpha_ids or DEFAULT_ALPHAS)
    specs = [s for s in all_specs if s.id in target_ids]

    results: dict[str, Any] = {}

    variants = [
        ("a_current", "decay hiện tại (sparse, trước restrict)"),
        ("b_non_null_weighted", "decay chỉ tính trên các ngày non-null"),
        ("c_decay_after_restrict", "decay sau restrict_to_universe"),
        ("d_dense", "decay dense (NaN lan truyền)"),
    ]

    for spec in specs:
        print(f"=== Chạy kiểm tra decay cho {spec.id} ({spec.expression}) ===", flush=True)
        brain_res = None
        try:
            brain_res = read_result(rounds_dir, "brain", spec.id)
        except Exception as e:
            print(f"Cảnh báo: Không đọc được kết quả chuẩn cho {spec.id}: {e}", flush=True)

        spec_results: dict[str, Any] = {}
        for var_key, var_desc in variants:
            print(f"  Biến thể: {var_key} ({var_desc})...", flush=True)
            res = None
            weights = None
            try:
                if var_key == "a_current":
                    res, weights = run_alpha(spec, catalog=catalog)
                elif var_key == "b_non_null_weighted":
                    with patch("app.services.backtest.decay_signal", side_effect=decay_signal_non_null_weighted):
                        res, weights = run_alpha(spec, catalog=catalog)
                elif var_key == "c_decay_after_restrict":
                    orig = BacktestService._run_window
                    patched_method = make_decay_after_restrict_run_window(orig)
                    with patch.object(BacktestService, "_run_window", patched_method):
                        res, weights = run_alpha(spec, catalog=catalog)
                elif var_key == "d_dense":
                    with patch("app.services.backtest.decay_signal", side_effect=decay_signal_dense):
                        res, weights = run_alpha(spec, catalog=catalog)
            except Exception as exc:
                print(f"    Lỗi khi chạy biến thể {var_key}: {exc}", flush=True)
                spec_results[var_key] = {"error": str(exc)}
                continue

            var_stats: dict[str, Any] = {
                "description": var_desc,
                "summary": res.summary if res else None,
                "comparison": None,
            }

            if res is not None and brain_res is not None:
                pnl_corr = pearson_corr(res.daily, brain_res.daily)
                book_sz = 20_000_000.0
                if hasattr(spec, "settings") and isinstance(spec.settings, dict):
                    book_sz = float(spec.settings.get("book_size", 20_000_000.0))
                our_turnover = compute_daily_turnover(weights, book_size=book_sz)
                res.turnover_daily = our_turnover
                brain_turnover = getattr(brain_res, "turnover_daily", [])

                turnover_corr = None
                turnover_reason = None
                if not our_turnover and not brain_turnover:
                    turnover_reason = "missing_both: neither our engine weights nor brain result has daily turnover"
                elif not our_turnover:
                    turnover_reason = "missing_ours: engine did not produce weights or daily turnover is empty"
                elif not brain_turnover:
                    turnover_reason = "missing_brain: brain result does not contain turnover_daily (e.g. no turnover_daily.csv in rounds_dir)"
                else:
                    turnover_corr = pearson_corr(our_turnover, brain_turnover)
                    if turnover_corr is None:
                        turnover_reason = "insufficient_data: fewer than 3 overlapping dates or zero variance"

                var_stats["comparison"] = {
                    "pnl_correlation": pnl_corr,
                    "turnover_correlation": turnover_corr,
                    "turnover_correlation_reason": turnover_reason,
                    "sharpe": {"ours": res.summary.get("sharpe"), "brain": brain_res.summary.get("sharpe")},
                    "turnover": {"ours": res.summary.get("turnover"), "brain": brain_res.summary.get("turnover")},
                    "long_count": {"ours": res.summary.get("long_count"), "brain": brain_res.summary.get("long_count")},
                    "short_count": {"ours": res.summary.get("short_count"), "brain": brain_res.summary.get("short_count")},
                }

            spec_results[var_key] = var_stats

        results[spec.id] = {
            "expression": spec.expression,
            "settings": spec.settings,
            "variants": spec_results,
        }

    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Đã ghi kết quả chẩn đoán decay ra {out_file}", flush=True)
    return results


def run_adv20_probe(
    catalog_name: str = "default",
    threshold: float = 0.01,
) -> dict[str, Any]:
    from pyiceberg.catalog import load_catalog

    catalog = load_catalog(catalog_name)
    print("Đang đọc cột date, security_id, raw_volume, adv20, split_basis_factor từ curated_fields_price_daily...", flush=True)
    tbl = catalog.load_table("curated.curated_fields_price_daily")
    scan = tbl.scan(selected_fields=("date", "security_id", "raw_volume", "adv20", "split_basis_factor"))
    df = pl.from_arrow(scan.to_arrow())

    dim_table = catalog.load_table("curated.curated_dim_date")
    dim_arrow = dim_table.scan(selected_fields=("date", "is_trading_day")).to_arrow()
    dim_df = pl.from_arrow(dim_arrow).filter(pl.col("is_trading_day"))
    trading_days = sorted(dim_df["date"].unique().to_list())

    t_map = pl.DataFrame({
        "date": trading_days,
        "trading_day_no": range(1, len(trading_days) + 1),
    })
    df = df.join(t_map, on="date", how="inner")

    df = df.with_columns(
        vol_hat=pl.col("raw_volume") / pl.coalesce(pl.col("split_basis_factor"), 1.0)
    ).sort(["security_id", "trading_day_no"])

    df = df.with_columns(
        vol_hat_prev=pl.col("vol_hat").shift(1).over("security_id")
    )

    rolled = df.rolling(
        index_column="trading_day_no",
        period="20i",
        group_by="security_id",
    ).agg(
        pl.col("vol_hat_prev").mean().alias("mean_vol_hat_prev20"),
        pl.col("vol_hat_prev").count().alias("count_prev20"),
    )

    df = df.join(rolled, on=["security_id", "trading_day_no"], how="left")

    df = df.with_columns(
        mean_vol_prev20_seen=pl.col("mean_vol_hat_prev20") * pl.coalesce(pl.col("split_basis_factor"), 1.0)
    )

    df = df.with_columns(
        diff_pct=(pl.col("adv20") / pl.col("mean_vol_prev20_seen") - 1.0).abs()
    ).with_columns(
        is_deviated=(pl.col("count_prev20") == 20) & (pl.col("diff_pct") > threshold)
    )

    daily_summary = (
        df.filter(pl.col("count_prev20") == 20)
        .group_by("date")
        .agg(
            pl.len().alias("total_valid_instruments"),
            pl.col("is_deviated").sum().alias("deviated_instruments"),
        )
        .with_columns(
            deviation_rate=pl.col("deviated_instruments") / pl.col("total_valid_instruments"),
            year=pl.col("date").dt.year(),
        )
        .sort("date")
    )

    yearly_summary = (
        daily_summary.group_by("year")
        .agg(
            pl.col("deviated_instruments").mean().round(2).alias("mean_deviated_per_day"),
            pl.col("total_valid_instruments").mean().round(2).alias("mean_total_per_day"),
            pl.col("deviation_rate").mean().round(4).alias("mean_deviation_rate"),
        )
        .sort("year")
    )

    summary_records = yearly_summary.to_dicts()
    print("=== Thống kê adv20 lệch so với 20 phiên trước quy nền (không gồm hôm nay) ===")
    for rec in summary_records:
        print(f"  Năm {rec['year']}: {rec['mean_deviated_per_day']} / {rec['mean_total_per_day']} mã/ngày ({rec['mean_deviation_rate'] * 100:.2f}%)")

    return {
        "threshold": threshold,
        "yearly": summary_records,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Chẩn đoán biến thể decay và kiểm định adv20 (Task 2 Step 5)"
    )
    parser.add_argument(
        "--rounds-dir",
        default="docs/engine-parity/runs/round-16",
        help="Thư mục chứa kết quả lượt 16 (mặc định docs/engine-parity/runs/round-16)",
    )
    parser.add_argument(
        "--out",
        default="docs/engine-parity/experiments/round-16/decay.json",
        help="File JSON đầu ra (mặc định docs/engine-parity/experiments/round-16/decay.json)",
    )
    parser.add_argument(
        "--alphas-file",
        default="docs/engine-parity/alphas.yaml",
        help="File cấu hình alphas.yaml (mặc định docs/engine-parity/alphas.yaml)",
    )
    parser.add_argument(
        "--alphas",
        nargs="+",
        default=DEFAULT_ALPHAS,
        help="Danh sách alpha ID cần chạy (mặc định R11-01 R11-05 R16-14)",
    )
    parser.add_argument(
        "--catalog",
        default="default",
        help="Tên catalog PyIceberg (mặc định 'default')",
    )
    parser.add_argument(
        "--adv20",
        action="store_true",
        help="Chạy kiểm định adv20 trên mart",
    )
    parser.add_argument(
        "--adv20-threshold",
        type=float,
        default=0.01,
        help="Ngưỡng lệch adv20 (mặc định 0.01)",
    )
    args = parser.parse_args(argv)

    if args.adv20:
        run_adv20_probe(catalog_name=args.catalog, threshold=args.adv20_threshold)
        return 0

    run_decay_probe(
        alphas_file=args.alphas_file,
        rounds_dir=args.rounds_dir,
        out_path=args.out,
        alpha_ids=args.alphas,
        catalog_name=args.catalog,
    )
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
