from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from pathlib import Path
from typing import Any, Sequence

import polars as pl

REPO_ROOT = Path(__file__).resolve().parents[2]
UNIVERSE_ALPHAS = {
    2000: "R16-01",
    1000: "R16-02",
    500: "R16-03",
    200: "R16-04",
}
SP500_ALPHA = "R16-05"


def membership(
    frame: pl.DataFrame,
    top_n: int,
    exit_rank: int,
    window: int | None = None,
    rebalance: str = "daily",
) -> pl.DataFrame:
    all_dates = frame.select("date").unique().sort("date")["date"].to_list()
    if not all_dates:
        return frame.select(["date", "security_id"]).with_columns(member=pl.lit(False))

    if rebalance == "daily":
        rebal_dates = set(all_dates)
    elif rebalance == "monthly":
        by_month: dict[tuple[int, int], dt.date] = {}
        for d in all_dates:
            key = (d.year, d.month)
            if key not in by_month:
                by_month[key] = d
        rebal_dates = set(by_month.values())
    elif rebalance == "quarterly":
        by_quarter: dict[tuple[int, int], dt.date] = {}
        for d in all_dates:
            q = (d.month - 1) // 3 + 1
            key = (d.year, q)
            if key not in by_quarter:
                by_quarter[key] = d
        rebal_dates = set(by_quarter.values())
    else:
        raise ValueError(f"Tần suất tái cơ cấu không hỗ trợ: {rebalance}")

    rebal_mask = pl.col("date").is_in(list(rebal_dates))
    rebal_df = frame.filter(rebal_mask)

    rebal_df = rebal_df.sort(
        ["date", "eligible", "adv", "security_id"],
        descending=[False, True, True, False],
    )
    rebal_df = rebal_df.with_columns(
        rank=pl.int_range(1, pl.len() + 1).over("date")
    ).with_columns(
        event=pl.when((~pl.col("eligible")) | (pl.col("rank") > exit_rank))
        .then(False)
        .when(pl.col("rank") <= top_n)
        .then(True)
        .otherwise(None)
    ).sort(["security_id", "date"]).with_columns(
        member=pl.col("event").forward_fill().fill_null(False).over("security_id")
    )

    full = (
        frame.sort(["security_id", "date"])
        .join(
            rebal_df.select(["date", "security_id", "member"]),
            on=["date", "security_id"],
            how="left",
        )
        .with_columns(
            member=pl.col("member").forward_fill().fill_null(False).over("security_id")
        )
    )
    return full.select(["date", "security_id", "member"])


def adv_frame(
    catalog_or_frame: Any,
    window_days: int = 63,
    candidates: str = "top3000",
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
) -> pl.DataFrame:
    if isinstance(catalog_or_frame, pl.DataFrame):
        df = catalog_or_frame
        trading_days = df.select("date").unique().sort("date")["date"].to_list()
    else:
        from pyiceberg.expressions import And, GreaterThanOrEqual, LessThanOrEqual

        catalog = catalog_or_frame
        dim_table = catalog.load_table("curated.curated_dim_date")
        dim_scan = dim_table.scan(selected_fields=("date", "is_trading_day"))
        dim_arrow = dim_scan.to_arrow()
        dim_df = pl.from_arrow(dim_arrow).filter(pl.col("is_trading_day"))
        if start_date:
            dim_df = dim_df.filter(pl.col("date") >= start_date)
        if end_date:
            dim_df = dim_df.filter(pl.col("date") <= end_date)
        trading_days = sorted(dim_df["date"].unique().to_list())

        candidate_ids = None
        if candidates == "top3000":
            memb_table = catalog.load_table("curated.curated_universe_membership")
            memb_scan = memb_table.scan(selected_fields=("security_id", "in_top3000"))
            memb_df = pl.from_arrow(memb_scan.to_arrow())
            candidate_ids = set(
                memb_df.filter(pl.col("in_top3000"))["security_id"].unique().to_list()
            )

        row_filter = None
        if start_date and end_date:
            row_filter = And(GreaterThanOrEqual("date", start_date), LessThanOrEqual("date", end_date))
        elif start_date:
            row_filter = GreaterThanOrEqual("date", start_date)
        elif end_date:
            row_filter = LessThanOrEqual("date", end_date)

        price_table = catalog.load_table("curated.curated_fields_price_daily")
        price_kwargs: dict[str, Any] = {
            "selected_fields": ("date", "security_id", "raw_close", "raw_volume", "returns"),
        }
        if row_filter is not None:
            price_kwargs["row_filter"] = row_filter
        df_price = pl.from_arrow(price_table.scan(**price_kwargs).to_arrow())
        if candidate_ids is not None:
            df_price = df_price.filter(pl.col("security_id").is_in(list(candidate_ids)))

        ratios_table = catalog.load_table("curated.curated_fields_ratios_daily")
        ratios_kwargs: dict[str, Any] = {
            "selected_fields": ("date", "security_id", "cap"),
        }
        if row_filter is not None:
            ratios_kwargs["row_filter"] = row_filter
        df_ratios = pl.from_arrow(ratios_table.scan(**ratios_kwargs).to_arrow())
        if candidate_ids is not None:
            df_ratios = df_ratios.filter(pl.col("security_id").is_in(list(candidate_ids)))

        df = df_price.join(df_ratios, on=["date", "security_id"], how="left")

    if "trading_day_no" not in df.columns:
        t_map = pl.DataFrame({
            "date": trading_days,
            "trading_day_no": range(1, len(trading_days) + 1),
        })
        df = df.join(t_map, on="date", how="inner")

    if "dollar_volume" not in df.columns and "raw_close" in df.columns and "raw_volume" in df.columns:
        df = df.with_columns(
            dollar_volume=pl.col("raw_close") * pl.col("raw_volume")
        )

    if "eligible" not in df.columns:
        new_cols = {}
        if "prev_close" not in df.columns:
            new_cols["prev_close"] = (
                pl.col("raw_close").shift(1).over("security_id")
                if "raw_close" in df.columns
                else pl.lit(None)
            )
        if "prev_cap" not in df.columns:
            new_cols["prev_cap"] = (
                pl.col("cap").shift(1).over("security_id")
                if "cap" in df.columns
                else pl.lit(None)
            )
        if new_cols:
            df = df.sort(["security_id", "trading_day_no"]).with_columns(**new_cols)

        cap_eligible = pl.col("prev_cap").is_null() | (pl.col("prev_cap") >= 50.0)
        df = df.with_columns(
            eligible=(pl.col("prev_close").fill_null(0.0) >= 1.0) & cap_eligible
        )

    if "adv" in df.columns:
        df = df.drop("adv")
    rolled = df.rolling(
        index_column="trading_day_no",
        period=f"{window_days}i",
        group_by="security_id",
    ).agg(pl.col("dollar_volume").mean().alias("adv"))

    df = df.join(rolled, on=["security_id", "trading_day_no"], how="left")
    base_cols = [
        "date",
        "security_id",
        "adv",
        "eligible",
        "returns",
        "trading_day_no",
        "dollar_volume",
        "raw_close",
        "raw_volume",
        "cap",
        "prev_close",
        "prev_cap",
    ]
    return df.select([c for c in base_cols if c in df.columns])


def equal_weight_stats(
    members: pl.DataFrame,
    returns: pl.DataFrame,
    book_size: float = 20_000_000.0,
) -> dict[str, Any]:
    joined = members.join(returns, on=["date", "security_id"], how="inner")

    daily_count = (
        joined.filter(pl.col("member"))
        .group_by("date")
        .agg(pl.len().alias("count"))
        .with_columns(year=pl.col("date").dt.year())
    )
    yearly_count = (
        daily_count.group_by("year")
        .agg(pl.col("count").mean().alias("mean_count"))
        .sort("year")
    )
    count_by_year = {
        int(row["year"]): round(float(row["mean_count"]), 2)
        for row in yearly_count.iter_rows(named=True)
    }

    joined = joined.with_columns(
        n_members=pl.col("member").sum().over("date")
    ).with_columns(
        w=pl.when(pl.col("member") & (pl.col("n_members") > 0))
        .then(book_size / pl.col("n_members"))
        .otherwise(0.0)
    )

    sorted_w = joined.sort(["security_id", "date"])
    unique_dates = joined.select("date").unique().sort("date")["date"].to_list()
    if len(unique_dates) > 1:
        first_date = unique_dates[0]
        turnover_df = (
            sorted_w.with_columns(
                abs_delta=(
                    pl.col("w").fill_null(0.0)
                    - pl.col("w").shift(1).fill_null(0.0).over("security_id")
                ).abs()
            )
            .group_by("date")
            .agg((pl.col("abs_delta").sum() / book_size).alias("turnover"))
            .filter(pl.col("date") > first_date)
            .sort("date")
        )
        turnover_daily = [
            (d.isoformat() if hasattr(d, "isoformat") else str(d), round(float(v), 6))
            for d, v in zip(turnover_df["date"].to_list(), turnover_df["turnover"].to_list())
        ]
    else:
        turnover_daily = []

    pnl_df = (
        sorted_w.with_columns(
            w_eff=pl.col("w").shift(1).over("security_id")
        )
        .with_columns(
            sym_pnl=pl.col("w_eff") * pl.col("returns").fill_null(0.0)
        )
        .group_by("date")
        .agg(pl.col("sym_pnl").sum().fill_null(0.0).alias("pnl"))
        .sort("date")
    )
    pnl_daily = [
        (d.isoformat(), round(float(v), 4))
        for d, v in zip(pnl_df["date"].to_list(), pnl_df["pnl"].to_list())
    ]

    return {
        "count_by_year": count_by_year,
        "turnover_daily": turnover_daily,
        "pnl_daily": pnl_daily,
    }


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


def sp500_membership(
    catalog_or_frame: Any,
    trading_days: list[dt.date],
    include_assumed_before_snapshot: bool = True,
    earliest_snapshot: dt.date | None = None,
) -> pl.DataFrame:
    if isinstance(catalog_or_frame, pl.DataFrame):
        sp_df = catalog_or_frame
    else:
        tbl = catalog_or_frame.load_table("standardize.std_ar_index_membership")
        arrow_df = tbl.scan(selected_fields=("security_id", "valid_from", "valid_to", "known_from_basis")).to_arrow()
        sp_df = pl.from_arrow(arrow_df)

    if not include_assumed_before_snapshot and earliest_snapshot is not None:
        sp_df = sp_df.with_columns(
            eff_valid_from=pl.when(
                (pl.col("known_from_basis") == "assumed_since_ipo")
                & (pl.col("valid_from") < earliest_snapshot)
            )
            .then(earliest_snapshot)
            .otherwise(pl.col("valid_from"))
        )
    else:
        sp_df = sp_df.with_columns(eff_valid_from=pl.col("valid_from"))

    sp_df = sp_df.filter(
        pl.col("valid_to").is_null() | (pl.col("eff_valid_from") < pl.col("valid_to"))
    )

    t_df = pl.DataFrame({"date": trading_days})
    joined = t_df.join(sp_df, how="cross").filter(
        (pl.col("date") >= pl.col("eff_valid_from"))
        & (pl.col("valid_to").is_null() | (pl.col("date") < pl.col("valid_to")))
    )
    members = joined.select(["date", "security_id"]).unique().with_columns(member=pl.lit(True))
    return members


def measure_earliest_sp500_snapshot(catalog: Any) -> dt.date | None:
    for tbl_name in ["raw.raw_sharadar_sp500", "standardize.raw_sharadar_sp500"]:
        try:
            tbl = catalog.load_table(tbl_name)
            from pyiceberg.expressions import EqualTo
            scan = tbl.scan(row_filter=EqualTo("action", "historical"), selected_fields=("date",))
            df = pl.from_arrow(scan.to_arrow())
            if not df.is_empty():
                min_d = df["date"].min()
                if min_d is not None:
                    return min_d.date() if isinstance(min_d, dt.datetime) else min_d
        except Exception:
            continue
    return None


def run_universe_probe(
    rounds_dir: Path | str,
    out_path: Path | str,
    candidates: str = "top3000",
    catalog_name: str = "default",
    earliest_snapshot_date: dt.date | None = None,
) -> dict[str, Any]:
    from pyiceberg.catalog import load_catalog
    from engine_parity.results import read_result

    catalog = load_catalog(catalog_name)
    windows = [20, 63, 126, 252]
    exit_multipliers = [1.00, 1.05, 1.10]
    rebalances = ["daily", "monthly", "quarterly"]
    top_ns = [2000, 1000, 500, 200]

    results: dict[str, Any] = {"universes": {}, "topsp500": {}}

    print("Đang nạp dữ liệu mart cơ sở từ PyIceberg...", flush=True)
    base_data = adv_frame(catalog, window_days=252, candidates=candidates)
    returns_df = base_data.select(["date", "security_id", "returns"])

    for n in top_ns:
        alpha_id = UNIVERSE_ALPHAS[n]
        print(f"--- Dò rổ TOP{n} ({alpha_id}) ---", flush=True)
        brain_res = None
        try:
            brain_res = read_result(rounds_dir, "brain", alpha_id)
        except Exception as e:
            print(f"Cảnh báo: không đọc được kết quả chuẩn {alpha_id}: {e}", flush=True)

        n_results: list[dict[str, Any]] = []
        for w in windows:
            w_frame = adv_frame(base_data, window_days=w) if w != 252 else base_data
            for mult in exit_multipliers:
                exit_rank = int(round(n * mult))
                for reb in rebalances:
                    m = membership(w_frame, top_n=n, exit_rank=exit_rank, window=w, rebalance=reb)
                    stats = equal_weight_stats(m, returns_df)

                    variant_data: dict[str, Any] = {
                        "window": w,
                        "exit_mult": mult,
                        "exit_rank": exit_rank,
                        "rebalance": reb,
                        "count_by_year": stats["count_by_year"],
                        "turnover_corr": None,
                        "pnl_corr": None,
                        "count_deviation_pct_by_year": {},
                    }

                    if brain_res is not None:
                        variant_data["pnl_corr"] = pearson_corr(
                            stats["pnl_daily"], brain_res.daily
                        )
                        brain_turnover = getattr(brain_res, "turnover_daily", [])
                        if brain_turnover:
                            variant_data["turnover_corr"] = pearson_corr(
                                stats["turnover_daily"], brain_turnover
                            )
                        for year, our_cnt in stats["count_by_year"].items():
                            brain_cnt = (brain_res.yearly.get(year) or {}).get("long_count")
                            if brain_cnt:
                                dev = (our_cnt / brain_cnt - 1.0) * 100
                                variant_data["count_deviation_pct_by_year"][year] = round(dev, 2)

                    n_results.append(variant_data)

        results["universes"][f"TOP{n}"] = {
            "alpha_id": alpha_id,
            "variants": n_results,
        }

    print(f"--- Dò rổ TOPSP500 ({SP500_ALPHA}) ---", flush=True)
    all_trading_days = base_data.select("date").unique().sort("date")["date"].to_list()
    brain_sp = None
    try:
        brain_sp = read_result(rounds_dir, "brain", SP500_ALPHA)
    except Exception as e:
        print(f"Cảnh báo: không đọc được kết quả chuẩn {SP500_ALPHA}: {e}", flush=True)

    measured_snapshot = earliest_snapshot_date or measure_earliest_sp500_snapshot(catalog)

    sp_variants: dict[str, Any] = {}
    for inc_assumed in [True, False]:
        v_name = "with_assumed_since_ipo" if inc_assumed else "without_assumed_before_snapshot"
        sp_m = sp500_membership(
            catalog,
            trading_days=all_trading_days,
            include_assumed_before_snapshot=inc_assumed,
            earliest_snapshot=measured_snapshot,
        )
        sp_full = base_data.select(["date", "security_id"]).join(
            sp_m, on=["date", "security_id"], how="left"
        ).with_columns(member=pl.col("member").fill_null(False))

        sp_stats = equal_weight_stats(sp_full, returns_df)
        v_data: dict[str, Any] = {
            "include_assumed_since_ipo": inc_assumed,
            "count_by_year": sp_stats["count_by_year"],
            "turnover_corr": None,
            "pnl_corr": None,
            "count_deviation_pct_by_year": {},
        }
        if brain_sp is not None:
            v_data["pnl_corr"] = pearson_corr(sp_stats["pnl_daily"], brain_sp.daily)
            brain_turnover = getattr(brain_sp, "turnover_daily", [])
            if brain_turnover:
                v_data["turnover_corr"] = pearson_corr(
                    sp_stats["turnover_daily"], brain_turnover
                )
            for year, our_cnt in sp_stats["count_by_year"].items():
                brain_cnt = (brain_sp.yearly.get(year) or {}).get("long_count")
                if brain_cnt:
                    dev = (our_cnt / brain_cnt - 1.0) * 100
                    v_data["count_deviation_pct_by_year"][year] = round(dev, 2)

        sp_variants[v_name] = v_data

    tbl_sp = catalog.load_table("standardize.std_ar_index_membership")
    sp_raw = pl.from_arrow(
        tbl_sp.scan(
            selected_fields=("security_id", "valid_from", "valid_to", "known_from_basis")
        ).to_arrow()
    )
    assumed_rows = sp_raw.filter(pl.col("known_from_basis") == "assumed_since_ipo")

    assumed_by_year: dict[int, int] = {}
    years = sorted({d.year for d in all_trading_days})
    for yr in years:
        yr_start = dt.date(yr, 1, 1)
        yr_end = dt.date(yr, 12, 31)
        cnt = (
            assumed_rows.filter(
                (pl.col("valid_from") <= yr_end)
                & (pl.col("valid_to").is_null() | (pl.col("valid_to") > yr_start))
            )
            .select("security_id")
            .n_unique()
        )
        assumed_by_year[yr] = cnt

    results["topsp500"] = {
        "alpha_id": SP500_ALPHA,
        "earliest_historical_snapshot": measured_snapshot.isoformat() if measured_snapshot else None,
        "assumed_since_ipo_instruments_by_year": assumed_by_year,
        "variants": sp_variants,
    }

    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Đã ghi kết quả chẩn đoán universe ra {out_file}", flush=True)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Chẩn đoán lưới biến thể rổ TOPn và TOPSP500 (Task 2)"
    )
    parser.add_argument(
        "--rounds-dir",
        default="docs/engine-parity/runs/round-16",
        help="Thư mục chứa kết quả lượt 16 (mặc định docs/engine-parity/runs/round-16)",
    )
    parser.add_argument(
        "--out",
        default="docs/engine-parity/experiments/round-16/universe.json",
        help="File JSON đầu ra (mặc định docs/engine-parity/experiments/round-16/universe.json)",
    )
    parser.add_argument(
        "--candidates",
        choices=["top3000", "mart"],
        default="top3000",
        help="Tập ứng viên: 'top3000' (từng vào in_top3000) hoặc 'mart' (mọi mã)",
    )
    parser.add_argument(
        "--catalog",
        default="default",
        help="Tên catalog PyIceberg (mặc định 'default')",
    )
    parser.add_argument(
        "--earliest-historical-snapshot",
        default=None,
        help="Ngày ảnh historical sớm nhất của S&P 500 (YYYY-MM-DD); nếu không truyền sẽ tự đo từ dữ liệu",
    )
    args = parser.parse_args(argv)
    earliest_snapshot_date = None
    if args.earliest_historical_snapshot:
        earliest_snapshot_date = dt.date.fromisoformat(args.earliest_historical_snapshot)
    run_universe_probe(
        rounds_dir=args.rounds_dir,
        out_path=args.out,
        candidates=args.candidates,
        catalog_name=args.catalog,
        earliest_snapshot_date=earliest_snapshot_date,
    )
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
