#!/usr/bin/env python
from __future__ import annotations

import argparse
import datetime as dt
import math
from pathlib import Path
import random
import sys
from typing import Any, Sequence

import polars as pl

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

ROLLING_COLUMNS = [
    "historical_volatility_10",
    "historical_volatility_20",
    "historical_volatility_30",
    "historical_volatility_60",
    "historical_volatility_90",
    "historical_volatility_120",
    "historical_volatility_150",
    "historical_volatility_180",
    "parkinson_volatility_10",
    "parkinson_volatility_20",
    "parkinson_volatility_30",
    "parkinson_volatility_60",
    "parkinson_volatility_90",
    "parkinson_volatility_120",
    "parkinson_volatility_150",
    "parkinson_volatility_180",
    "beta_last_30_days_spy",
    "beta_last_60_days_spy",
    "beta_last_90_days_spy",
    "beta_last_360_days_spy",
    "correlation_last_30_days_spy",
    "correlation_last_60_days_spy",
    "correlation_last_360_days_spy",
    "systematic_risk_last_60_days",
    "systematic_risk_last_90_days",
    "systematic_risk_last_360_days",
    "unsystematic_risk_last_30_days",
    "unsystematic_risk_last_60_days",
    "unsystematic_risk_last_90_days",
    "unsystematic_risk_last_360_days",
    "atr14",
    "atr_ratio",
    "adv30",
    "volume_sum_252",
    "adjustment_factor_daily",
]

FUNDAMENTAL_A_COLUMNS = [
    "operating_expense",
    "ebit",
    "non_current_liabilities",
    "income_before_extraordinary",
    "cash",
    "sales_per_share",
]

PRICE_SCAN_COLUMNS: tuple[str, ...] = (
    "date",
    "security_id",
    "log_return",
    "raw_high",
    "raw_low",
    "raw_volume",
    "prev_close_asof",
    "price_basis_factor",
    "split_basis_factor",
)


def verify_benchmark(
    bench_df: pl.DataFrame, std_bench_df: pl.DataFrame
) -> tuple[bool, float, int]:
    if len(bench_df) == 0 or len(std_bench_df) == 0:
        return False, 0.0, 0

    if "known_from" in std_bench_df.columns:
        filtered_std = (
            std_bench_df.sort(["trade_date", "known_from"])
            .unique(subset=["trade_date"], keep="last")
        )
    else:
        filtered_std = std_bench_df

    std_bench_sorted = filtered_std.sort("trade_date").to_dicts()
    bench_map = dict(bench_df.select(["date", "log_return"]).iter_rows())

    bench_ok = True
    max_bench_diff = 0.0
    matched_pairs = 0

    for k in range(1, len(std_bench_sorted)):
        prev_row = std_bench_sorted[k - 1]
        curr_row = std_bench_sorted[k]
        curr_d = curr_row["trade_date"]
        v_curr = curr_row.get("vendor_adjusted_close")
        v_prev = prev_row.get("vendor_adjusted_close")
        log_ret = bench_map.get(curr_d)

        if v_curr is not None and v_prev is not None and float(v_prev) > 0.0 and log_ret is not None:
            matched_pairs += 1
            vendor_ratio = float(v_curr) / float(v_prev)
            oracle_ratio = math.exp(float(log_ret))
            diff = abs(vendor_ratio - oracle_ratio)
            if diff > max_bench_diff:
                max_bench_diff = diff
            rounding_bound = 0.0005 * (1.0 / float(v_prev) + vendor_ratio / float(v_curr)) + 1e-9
            if diff > rounding_bound:
                bench_ok = False

    if matched_pairs == 0:
        bench_ok = False

    return bench_ok, max_bench_diff, matched_pairs


def _n_min(n_days: int) -> int:
    return max(3, math.ceil((2.0 / 3.0) * float(n_days) * 252.0 / 365.0))


def compute_fundamental_a(stmt: pl.DataFrame) -> pl.DataFrame:
    if "shares_basic" in stmt.columns:
        denom = pl.col("shares_basic")
    else:
        denom = pl.col("shares_basic_adj") * pl.col("split_adj_factor")
    sps = (
        pl.when(denom.is_not_null() & (denom != 0.0) & pl.col("revenue").is_not_null())
        .then(pl.col("revenue").cast(pl.Float64) / denom.cast(pl.Float64))
        .otherwise(None)
    )
    income_dis = pl.col("net_income_from_discontinued_operations").fill_null(0.0)
    income_before_extra = pl.col("net_income") - income_dis

    return stmt.select([
        pl.col("operating_expenses").alias("operating_expense"),
        pl.col("ebit"),
        pl.col("non_current_liabilities"),
        income_before_extra.alias("income_before_extraordinary"),
        pl.col("cash_and_equivalents").alias("cash"),
        sps.alias("sales_per_share"),
    ])


def asof_join_statement(
    target_df: pl.DataFrame,
    stmt_df: pl.DataFrame,
    value_cols: Sequence[str],
    max_staleness_days: int | None = 180,
) -> pl.DataFrame:
    stmt = stmt_df
    if "period" in stmt.columns:
        stmt = stmt.filter(pl.col("period").is_in(["ARQ", "Q1", "Q2", "Q3", "Q4"]))
    if "reporting_security_id" in stmt.columns and "security_id" not in stmt.columns:
        stmt = stmt.rename({"reporting_security_id": "security_id"})

    if stmt["known_from"].dtype == pl.Utf8 or stmt["known_from"].dtype == pl.String:
        stmt = stmt.with_columns(pl.col("known_from").str.to_date())
    elif stmt["known_from"].dtype in (pl.Datetime, pl.Datetime("ms"), pl.Datetime("us"), pl.Datetime("ns")):
        stmt = stmt.with_columns(pl.col("known_from").dt.date())

    if "period_end_date" in stmt.columns:
        if stmt["period_end_date"].dtype == pl.Utf8 or stmt["period_end_date"].dtype == pl.String:
            stmt = stmt.with_columns(pl.col("period_end_date").str.to_date())
        elif stmt["period_end_date"].dtype in (pl.Datetime, pl.Datetime("ms"), pl.Datetime("us"), pl.Datetime("ns")):
            stmt = stmt.with_columns(pl.col("period_end_date").dt.date())

    stmt = stmt.with_columns(pl.col("security_id").cast(pl.String))

    sort_cols = ["security_id", "known_from"]
    if "period_end_date" in stmt.columns:
        sort_cols.append("period_end_date")
    stmt = (
        stmt.sort(sort_cols)
        .unique(subset=["security_id", "known_from"], keep="last")
        .sort("known_from")
    )

    target = target_df
    if target["date"].dtype == pl.Utf8 or target["date"].dtype == pl.String:
        target = target.with_columns(pl.col("date").str.to_date())
    elif target["date"].dtype in (pl.Datetime, pl.Datetime("ms"), pl.Datetime("us"), pl.Datetime("ns")):
        target = target.with_columns(pl.col("date").dt.date())

    target = target.with_columns(pl.col("security_id").cast(pl.String)).sort("date")

    cols_to_join = ["security_id", "known_from"] + [c for c in value_cols if c in stmt.columns]
    joined = target.join_asof(
        stmt.select(cols_to_join),
        left_on="date",
        right_on="known_from",
        by="security_id",
        strategy="backward",
    )

    joined_val_cols = [c for c in value_cols if c in stmt.columns]
    if max_staleness_days is not None and joined_val_cols:
        is_stale = pl.col("known_from").is_not_null() & (
            pl.col("date") > pl.col("known_from") + dt.timedelta(days=max_staleness_days)
        )
        joined = joined.with_columns([
            pl.when(is_stale).then(None).otherwise(pl.col(c)).alias(c)
            for c in joined_val_cols
        ])

    return joined.drop("known_from")


def compute_asof_fundamental(
    mart_df: pl.DataFrame,
    income_df: pl.DataFrame,
    balance_df: pl.DataFrame,
    max_staleness_days: int | None = 180,
) -> pl.DataFrame:
    keys = mart_df.select(["date", "security_id", "revenue", "shares_basic"])
    inc_joined = asof_join_statement(
        keys.select(["date", "security_id"]),
        income_df,
        ["operating_expenses", "ebit", "net_income", "net_income_from_discontinued_operations"],
        max_staleness_days=max_staleness_days,
    )
    bal_joined = asof_join_statement(
        keys.select(["date", "security_id"]),
        balance_df,
        ["non_current_liabilities", "cash_and_equivalents"],
        max_staleness_days=max_staleness_days,
    )
    combined = (
        keys.join(inc_joined, on=["date", "security_id"])
        .join(bal_joined, on=["date", "security_id"])
    )
    fnd_cols = compute_fundamental_a(combined)
    return combined.select(["date", "security_id"]).with_columns([fnd_cols[c] for c in FUNDAMENTAL_A_COLUMNS])


def compare_fundamental_fields(
    mart_df: pl.DataFrame,
    oracle_df: pl.DataFrame,
) -> tuple[bool, dict[str, dict[str, Any]]]:
    joined = mart_df.join(oracle_df, on=["date", "security_id"], suffix="_oracle")
    results: dict[str, dict[str, Any]] = {}
    all_passed = len(joined) > 0

    for col in FUNDAMENTAL_A_COLUMNS:
        m_col = pl.col(col)
        o_col = pl.col(f"{col}_oracle")

        if col in ("operating_expense", "ebit", "non_current_liabilities", "cash"):
            eq_expr = (
                (m_col.is_null() & o_col.is_null())
                | (m_col.is_not_null() & o_col.is_not_null() & (m_col == o_col))
            )
        else:
            m_f = m_col.cast(pl.Float64)
            o_f = o_col.cast(pl.Float64)
            rel_diff = (
                pl.when(m_col.is_null() & o_col.is_null())
                .then(0.0)
                .when(m_col.is_null() | o_col.is_null())
                .then(float("inf"))
                .otherwise((m_f - o_f).abs() / pl.max_horizontal(m_f.abs(), o_f.abs(), pl.lit(1.0)))
            )
            eq_expr = rel_diff <= 1e-9

        mismatches_df = joined.filter(~eq_expr)
        m_count = len(mismatches_df)
        if m_count > 0:
            all_passed = False

        examples = mismatches_df.select([
            "security_id",
            "date",
            pl.col(col).alias("mart"),
            pl.col(f"{col}_oracle").alias("oracle"),
        ]).head(3).to_dicts()

        results[col] = {
            "compared_rows": len(joined),
            "mismatches": m_count,
            "examples": examples,
            "status": "PASS" if m_count == 0 else "FAIL",
        }

    return all_passed, results


def compute_rolling(
    price: pl.DataFrame,
    bench: pl.DataFrame,
    trading_days: list[dt.date],
) -> pl.DataFrame:
    if price.is_empty():
        schema = {"date": pl.Date, "security_id": price.schema.get("security_id", pl.Int64)}
        for c in ROLLING_COLUMNS:
            schema[c] = pl.Float64
        return pl.DataFrame([], schema=schema)

    sorted_tds = sorted(set(trading_days))
    prev_td_map: dict[dt.date, dt.date] = {
        sorted_tds[i]: sorted_tds[i - 1] for i in range(1, len(sorted_tds))
    }

    bench_dict: dict[dt.date, float] = {}
    for row in bench.iter_rows(named=True):
        d_val = row["date"]
        r_val = row["log_return"]
        if d_val is not None and r_val is not None:
            bench_dict[d_val] = float(r_val)

    vol_windows = [10, 20, 30, 60, 90, 120, 150, 180]
    reg_windows = [30, 60, 90, 360]
    n_min_map = {n: _n_min(n) for n in set(vol_windows + reg_windows)}

    results = []

    for sec_id, group in price.group_by(["security_id"]):
        sec_key = sec_id[0] if isinstance(sec_id, tuple) else sec_id
        sec_df = group.sort("date")
        rows = sec_df.to_dicts()
        n_rows = len(rows)

        tr_list: list[float | None] = []
        is_valid_pair: list[bool] = []
        bench_m_list: list[float | None] = []

        for i in range(n_rows):
            curr = rows[i]
            d = curr["date"]
            h = curr["raw_high"]
            l = curr["raw_low"]
            pc = curr["prev_close_asof"]

            if h is not None and l is not None:
                h_f = float(h)
                l_f = float(l)
                if pc is None:
                    tr = h_f - l_f
                else:
                    pc_f = float(pc)
                    tr = max(h_f - l_f, abs(h_f - pc_f), abs(l_f - pc_f))
                tr_list.append(tr)
            else:
                tr_list.append(None)

            r = curr["log_return"]
            m = bench_dict.get(d)
            bench_m_list.append(m)

            valid_p = False
            if r is not None and m is not None and i > 0:
                prev_d = rows[i - 1]["date"]
                expected_prev_d = prev_td_map.get(d)
                if expected_prev_d is not None and prev_d == expected_prev_d:
                    valid_p = True
            is_valid_pair.append(valid_p)

        for i in range(n_rows):
            curr = rows[i]
            d = curr["date"]
            g_d = float(curr["price_basis_factor"]) if curr["price_basis_factor"] is not None else 1.0
            gs_d = float(curr["split_basis_factor"]) if curr["split_basis_factor"] is not None else 1.0

            out_row: dict[str, Any] = {
                "date": d,
                "security_id": sec_key,
            }

            if i == 0:
                out_row["adjustment_factor_daily"] = None
            else:
                prev_g = rows[i - 1]["price_basis_factor"]
                if prev_g is not None and g_d != 0.0:
                    out_row["adjustment_factor_daily"] = float(prev_g) / g_d
                else:
                    out_row["adjustment_factor_daily"] = None

            if i < 13:
                out_row["atr14"] = None
            else:
                window_14 = range(i - 13, i + 1)
                sum_tr_14 = 0.0
                valid_14 = True
                for idx in window_14:
                    tr_val = tr_list[idx]
                    g_e = rows[idx]["price_basis_factor"]
                    if tr_val is None or g_e is None or g_d == 0.0:
                        valid_14 = False
                        break
                    sum_tr_14 += tr_val * (float(g_e) / g_d)
                out_row["atr14"] = (sum_tr_14 / 14.0) if valid_14 else None

            if i < 20:
                out_row["atr_ratio"] = None
            else:
                window_20_prior = range(i - 20, i)
                sum_tr_20 = 0.0
                valid_20 = True
                for idx in window_20_prior:
                    tr_val = tr_list[idx]
                    g_e = rows[idx]["price_basis_factor"]
                    if tr_val is None or g_e is None or g_d == 0.0:
                        valid_20 = False
                        break
                    sum_tr_20 += tr_val * (float(g_e) / g_d)
                if not valid_20:
                    out_row["atr_ratio"] = None
                else:
                    atr20_prior = sum_tr_20 / 20.0
                    h_d = curr["raw_high"]
                    l_d = curr["raw_low"]
                    if atr20_prior != 0.0 and h_d is not None and l_d is not None:
                        out_row["atr_ratio"] = (float(h_d) - float(l_d)) / atr20_prior
                    else:
                        out_row["atr_ratio"] = None

            if i < 30:
                out_row["adv30"] = None
            else:
                window_30_prior = range(i - 30, i)
                sum_vol_30 = 0.0
                valid_30 = True
                for idx in window_30_prior:
                    v_e = rows[idx]["raw_volume"]
                    gs_e = rows[idx]["split_basis_factor"]
                    if v_e is None or gs_e is None or float(gs_e) == 0.0:
                        valid_30 = False
                        break
                    sum_vol_30 += float(v_e) * (gs_d / float(gs_e))
                out_row["adv30"] = (sum_vol_30 / 30.0) if valid_30 else None

            if i < 251:
                out_row["volume_sum_252"] = None
            else:
                window_252 = range(i - 251, i + 1)
                sum_vol_252 = 0.0
                valid_252 = True
                for idx in window_252:
                    v_e = rows[idx]["raw_volume"]
                    gs_e = rows[idx]["split_basis_factor"]
                    if v_e is None or gs_e is None or float(gs_e) == 0.0:
                        valid_252 = False
                        break
                    sum_vol_252 += float(v_e) * (gs_d / float(gs_e))
                out_row["volume_sum_252"] = sum_vol_252 if valid_252 else None

            for n_days in vol_windows:
                cutoff = d - dt.timedelta(days=n_days)
                n_min = n_min_map[n_days]

                r_vals = []
                hl_vals = []

                k = i
                while k >= 0:
                    e_date = rows[k]["date"]
                    if e_date <= cutoff:
                        break
                    r_k = rows[k]["log_return"]
                    if r_k is not None:
                        r_vals.append(float(r_k))
                    h_k = rows[k]["raw_high"]
                    l_k = rows[k]["raw_low"]
                    if h_k is not None and l_k is not None:
                        h_f = float(h_k)
                        l_f = float(l_k)
                        if h_f > 0.0 and l_f > 0.0 and h_f >= l_f:
                            hl_vals.append((h_f, l_f))
                    k -= 1

                n_r = len(r_vals)
                if n_r < n_min:
                    out_row[f"historical_volatility_{n_days}"] = None
                else:
                    sum_r = sum(r_vals)
                    sum_r2 = sum(x * x for x in r_vals)
                    var_r = (n_r * sum_r2 - sum_r * sum_r) / (n_r * (n_r - 1.0))
                    if var_r < 0.0:
                        var_r = 0.0
                    out_row[f"historical_volatility_{n_days}"] = math.sqrt(var_r) * math.sqrt(252.0)

                n_hl = len(hl_vals)
                if n_hl < n_min:
                    out_row[f"parkinson_volatility_{n_days}"] = None
                else:
                    sum_ln2 = sum(math.log(h_val / l_val) ** 2 for h_val, l_val in hl_vals)
                    avg_ln2 = sum_ln2 / float(n_hl)
                    park_var = avg_ln2 / (4.0 * math.log(2.0))
                    if park_var < 0.0:
                        park_var = 0.0
                    out_row[f"parkinson_volatility_{n_days}"] = math.sqrt(park_var) * math.sqrt(252.0)

            for n_days in reg_windows:
                cutoff = d - dt.timedelta(days=n_days)
                n_min = n_min_map[n_days]

                pairs: list[tuple[float, float]] = []
                k = i
                while k >= 0:
                    e_date = rows[k]["date"]
                    if e_date <= cutoff:
                        break
                    if is_valid_pair[k]:
                        r_k = float(rows[k]["log_return"])
                        m_k = float(bench_m_list[k])  # type: ignore[arg-type]
                        pairs.append((r_k, m_k))
                    k -= 1

                n_p = len(pairs)
                if n_p < n_min:
                    beta_val = None
                    corr_val = None
                    sys_val = None
                    unsys_val = None
                else:
                    n_f = float(n_p)
                    sr = sum(p[0] for p in pairs)
                    sm = sum(p[1] for p in pairs)
                    srm = sum(p[0] * p[1] for p in pairs)
                    srr = sum(p[0] * p[0] for p in pairs)
                    smm = sum(p[1] * p[1] for p in pairs)

                    vm = n_f * smm - sm * sm
                    vr = n_f * srr - sr * sr
                    crm = n_f * srm - sr * sm

                    if vm > 0.0:
                        beta_val = crm / vm
                    else:
                        beta_val = None

                    if vr > 0.0 and vm > 0.0:
                        denom_corr = math.sqrt(vr * vm)
                        corr_val = crm / denom_corr if denom_corr > 0.0 else None
                        if corr_val is not None:
                            corr_val = max(-1.0, min(1.0, corr_val))
                    else:
                        corr_val = None

                    if beta_val is not None and vm >= 0.0:
                        var_m = vm / (n_f * (n_f - 1.0))
                        sigma_m = math.sqrt(max(0.0, var_m))
                        sys_val = abs(beta_val) * sigma_m * math.sqrt(252.0)
                    else:
                        sys_val = None

                    if beta_val is not None and vr >= 0.0 and vm >= 0.0:
                        un_num = max(0.0, vr - (beta_val ** 2) * vm)
                        var_un = un_num / (n_f * (n_f - 1.0))
                        unsys_val = math.sqrt(max(0.0, var_un)) * math.sqrt(252.0)
                    else:
                        unsys_val = None

                if f"beta_last_{n_days}_days_spy" in ROLLING_COLUMNS:
                    out_row[f"beta_last_{n_days}_days_spy"] = beta_val
                if f"correlation_last_{n_days}_days_spy" in ROLLING_COLUMNS:
                    out_row[f"correlation_last_{n_days}_days_spy"] = corr_val
                if f"systematic_risk_last_{n_days}_days" in ROLLING_COLUMNS:
                    out_row[f"systematic_risk_last_{n_days}_days"] = sys_val
                if f"unsystematic_risk_last_{n_days}_days" in ROLLING_COLUMNS:
                    out_row[f"unsystematic_risk_last_{n_days}_days"] = unsys_val

            results.append(out_row)

    schema = {"date": pl.Date, "security_id": price.schema.get("security_id", pl.Int64)}
    for c in ROLLING_COLUMNS:
        schema[c] = pl.Float64

    res_df = pl.DataFrame(results, schema=schema)
    cols = ["date", "security_id"] + ROLLING_COLUMNS
    return res_df.select(cols)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Oracle độc lập tính lại 41 field (35 rolling + 6 fundamental A) và so với mart."
    )
    parser.add_argument("--securities", type=int, default=20, help="Số chứng khoán chọn ngẫu nhiên (mặc định: 20)")
    parser.add_argument("--years", type=float, default=2.0, help="Khoảng năm gần nhất để lấy mẫu (mặc định: 2.0)")
    parser.add_argument("--seed", type=int, default=7, help="Seed ngẫu nhiên (mặc định: 7)")
    parser.add_argument("--catalog", default="default", help="Tên PyIceberg catalog (mặc định: default)")
    args = parser.parse_args(argv)

    print(
        f"=== Check Rolling Oracle (securities={args.securities}, years={args.years}, seed={args.seed}) ==="
    )

    try:
        from pyiceberg.catalog import load_catalog
        cat = load_catalog(args.catalog)
    except Exception as exc:
        print(f"Error loading Iceberg catalog {args.catalog!r}: {exc}", file=sys.stderr)
        return 1

    build_row = None
    try:
        from pipelines.modeling.build_log import latest_build
        build_row = latest_build(cat)
    except Exception:
        pass

    bench_ok = True
    max_bench_diff = 0.0
    try:
        bench_table = cat.load_table("curated.__fam_benchmark")
        bench_df = pl.from_arrow(bench_table.scan(selected_fields=("date", "log_return")).to_arrow())

        import hashlib
        spy_sec_id = f"S{hashlib.sha256(b'sharadar:permaticker:118691').hexdigest()[:15].upper()}"
        std_price_table = cat.load_table("standardize.std_tx_daily_price_bar")
        std_bench_df = (
            pl.from_arrow(
                std_price_table.scan(
                    selected_fields=("security_id", "trade_date", "vendor_adjusted_close", "known_from")
                ).to_arrow()
            )
            .filter(pl.col("security_id") == spy_sec_id)
            .drop("security_id")
        )

        bench_ok, max_bench_diff, matched_pairs = verify_benchmark(bench_df, std_bench_df)
        if matched_pairs == 0:
            print("[FAIL] Benchmark oracle: 0 matched pairs found between curated.__fam_benchmark and standardize.std_tx_daily_price_bar (SPY)")
        else:
            print(f"Benchmark oracle max diff vs vendor ratio ({matched_pairs} matched pairs): {max_bench_diff:.3e} (status: {'PASS' if bench_ok else 'FAIL'})")
    except Exception as exc:
        print(f"[FAIL] Could not verify benchmark against vendor_adjusted_close: {exc}")
        bench_ok = False

    rolling_ok = True
    try:
        mart_table = cat.load_table("curated.curated_fields_rolling_daily")
        mart_snap = getattr(getattr(mart_table, "current_snapshot", lambda: None)(), "snapshot_id", None)
        if build_row is not None and "curated.curated_fields_rolling_daily" in build_row.snapshot_ids:
            mart_snap = build_row.snapshot_ids["curated.curated_fields_rolling_daily"]

        snap_kwargs: dict[str, Any] = {"snapshot_id": mart_snap} if mart_snap else {}
        mart_df = pl.from_arrow(mart_table.scan(selected_fields=("date", "security_id"), **snap_kwargs).to_arrow())

        max_date = mart_df.select(pl.col("date").max()).item()
        if max_date is None:
            print("No rolling mart data available.")
            return 1
        cutoff_date = max_date - dt.timedelta(days=int(args.years * 365.25))
        lookback_date = cutoff_date - dt.timedelta(days=370)

        recent_secs = (
            mart_df.filter(pl.col("date") >= cutoff_date)
            .select("security_id")
            .unique()
            .to_series()
            .to_list()
        )
        if not recent_secs:
            print(f"No securities found in rolling mart since {cutoff_date}.")
            return 1

        rng = random.Random(args.seed)
        sampled_secs = rng.sample(recent_secs, min(args.securities, len(recent_secs)))
        print(f"Sampled {len(sampled_secs)} securities over {args.years} years (cutoff {cutoff_date}).")

        from pyiceberg.expressions import And, GreaterThanOrEqual, In

        mart_sec_type = mart_table.schema().find_field("security_id").field_type
        mart_literals = {str(s) for s in sampled_secs} if mart_sec_type.__class__.__name__ == "StringType" else {int(s) for s in sampled_secs}
        mart_df = pl.from_arrow(
            mart_table.scan(
                row_filter=And(GreaterThanOrEqual("date", str(cutoff_date)), In("security_id", mart_literals)),
                selected_fields=("date", "security_id", *ROLLING_COLUMNS),
                **snap_kwargs,
            ).to_arrow()
        )

        fam_price_table = cat.load_table("curated.__fam_price")
        price_kwargs: dict[str, Any] = {"selected_fields": PRICE_SCAN_COLUMNS}
        if build_row is not None and "curated.__fam_price" in build_row.snapshot_ids:
            price_kwargs["snapshot_id"] = build_row.snapshot_ids["curated.__fam_price"]

        try:
            from pyiceberg.expressions import And, GreaterThanOrEqual, In
            from pyiceberg.types import StringType

            sec_type = fam_price_table.schema().find_field("security_id").field_type
            if isinstance(sec_type, StringType):
                sec_literals = {str(s) for s in sampled_secs}
            else:
                sec_literals = {int(s) for s in sampled_secs}

            price_kwargs["row_filter"] = And(
                GreaterThanOrEqual("date", str(lookback_date)),
                In("security_id", sec_literals),
            )
        except Exception:
            pass

        price_df = pl.from_arrow(fam_price_table.scan(**price_kwargs).to_arrow())

        bench_table = cat.load_table("curated.__fam_benchmark")
        bench_df = pl.from_arrow(bench_table.scan(selected_fields=("date", "log_return")).to_arrow())

        try:
            td_table = cat.load_table("curated.curated_dim_date")
            td_df = pl.from_arrow(td_table.scan(selected_fields=("date", "is_trading_day")).to_arrow())
            trading_days = [r[0] for r in td_df.filter(pl.col("is_trading_day") == True).select("date").iter_rows()]
        except Exception:
            trading_days = [r[0] for r in bench_df.select("date").iter_rows()]

        sample_price = price_df.filter(
            (pl.col("security_id").is_in(sampled_secs)) & (pl.col("date") >= lookback_date)
        )

        oracle_rolling = compute_rolling(sample_price, bench_df, trading_days)
        oracle_eval = oracle_rolling.filter(pl.col("date") >= cutoff_date)

        joined = oracle_eval.join(
            mart_df.select(["date", "security_id"] + ROLLING_COLUMNS),
            on=["date", "security_id"],
            suffix="_mart",
        )

        if len(joined) == 0:
            print("[FAIL] 0 overlapping rows between oracle evaluation and mart.")
            rolling_ok = False
        else:
            print(f"\n--- Rolling Fields Comparison ({len(joined)} rows, tolerance <= 1e-9) ---")
            for col_name in ROLLING_COLUMNS:
                oracle_col = pl.col(col_name)
                mart_col = pl.col(f"{col_name}_mart")

                diff_expr = (
                    pl.when(oracle_col.is_null() & mart_col.is_null())
                    .then(0.0)
                    .when(oracle_col.is_null() | mart_col.is_null())
                    .then(float("inf"))
                    .otherwise(
                        (oracle_col - mart_col).abs()
                        / pl.max_horizontal(oracle_col.abs(), mart_col.abs(), pl.lit(1.0))
                    )
                )

                max_diff = joined.select(diff_expr.max()).item()
                status = "PASS" if max_diff is not None and max_diff <= 1e-9 else "FAIL"
                if status == "FAIL":
                    rolling_ok = False
                diff_str = f"{max_diff:.3e}" if max_diff is not None and not math.isinf(max_diff) else ("INF" if max_diff and math.isinf(max_diff) else "0.0")
                print(f"  {col_name:<35}: max_rel_diff={diff_str:<10} [{status}]")

    except Exception as exc:
        print(f"[FAIL] Error checking rolling mart: {exc}")
        rolling_ok = False

    print("\n--- Fundamental A Fields Comparison ---")
    fundamental_ok = True
    try:
        from pyiceberg.expressions import And, GreaterThanOrEqual, In

        fnd_table = cat.load_table("curated.curated_fields_fundamental_daily")
        fnd_snap = getattr(getattr(fnd_table, "current_snapshot", lambda: None)(), "snapshot_id", None)
        if build_row is not None and "curated.curated_fields_fundamental_daily" in build_row.snapshot_ids:
            fnd_snap = build_row.snapshot_ids["curated.curated_fields_fundamental_daily"]
        fnd_snap_kwargs: dict[str, Any] = {"snapshot_id": fnd_snap} if fnd_snap else {}

        fnd_sec_type = fnd_table.schema().find_field("security_id").field_type
        fnd_literals = {str(s) for s in sampled_secs} if fnd_sec_type.__class__.__name__ == "StringType" else {int(s) for s in sampled_secs}
        fnd_mart_df = pl.from_arrow(
            fnd_table.scan(
                row_filter=And(
                    GreaterThanOrEqual("date", str(cutoff_date)),
                    In("security_id", fnd_literals),
                ),
                selected_fields=(
                    "date",
                    "security_id",
                    *FUNDAMENTAL_A_COLUMNS,
                    "revenue",
                    "shares_basic",
                ),
                **fnd_snap_kwargs,
            ).to_arrow()
        )

        inc_table = cat.load_table("standardize.std_ac_income_statement")
        inc_snap = getattr(getattr(inc_table, "current_snapshot", lambda: None)(), "snapshot_id", None)
        if build_row is not None and "standardize.std_ac_income_statement" in build_row.snapshot_ids:
            inc_snap = build_row.snapshot_ids["standardize.std_ac_income_statement"]
        inc_snap_kwargs: dict[str, Any] = {"snapshot_id": inc_snap} if inc_snap else {}

        inc_sec_type = inc_table.schema().find_field("reporting_security_id").field_type
        inc_literals = {str(s) for s in sampled_secs} if inc_sec_type.__class__.__name__ == "StringType" else {int(s) for s in sampled_secs}
        inc_df = pl.from_arrow(
            inc_table.scan(
                row_filter=In("reporting_security_id", inc_literals),
                selected_fields=(
                    "reporting_security_id",
                    "period",
                    "period_end_date",
                    "known_from",
                    "operating_expenses",
                    "ebit",
                    "net_income",
                    "net_income_from_discontinued_operations",
                    "revenue",
                ),
                **inc_snap_kwargs,
            ).to_arrow()
        )

        bal_table = cat.load_table("standardize.std_ac_balance_sheet_statement")
        bal_snap = getattr(getattr(bal_table, "current_snapshot", lambda: None)(), "snapshot_id", None)
        if build_row is not None and "standardize.std_ac_balance_sheet_statement" in build_row.snapshot_ids:
            bal_snap = build_row.snapshot_ids["standardize.std_ac_balance_sheet_statement"]
        bal_snap_kwargs: dict[str, Any] = {"snapshot_id": bal_snap} if bal_snap else {}

        bal_sec_type = bal_table.schema().find_field("reporting_security_id").field_type
        bal_literals = {str(s) for s in sampled_secs} if bal_sec_type.__class__.__name__ == "StringType" else {int(s) for s in sampled_secs}
        bal_df = pl.from_arrow(
            bal_table.scan(
                row_filter=In("reporting_security_id", bal_literals),
                selected_fields=(
                    "reporting_security_id",
                    "period",
                    "period_end_date",
                    "known_from",
                    "non_current_liabilities",
                    "cash_and_equivalents",
                ),
                **bal_snap_kwargs,
            ).to_arrow()
        )

        if len(fnd_mart_df) == 0:
            print("[FAIL] 0 rows in fundamental mart for sampled securities.")
            fundamental_ok = False
        else:
            oracle_fundamental = compute_asof_fundamental(fnd_mart_df, inc_df, bal_df)
            fundamental_ok, field_stats = compare_fundamental_fields(fnd_mart_df, oracle_fundamental)

            for col_name in FUNDAMENTAL_A_COLUMNS:
                st = field_stats[col_name]
                print(f"  {col_name:<30}: compared={st['compared_rows']}, mismatches={st['mismatches']:<5} [{st['status']}]")
                if st["mismatches"] > 0:
                    for ex in st["examples"]:
                        print(f"    mismatch: security_id={ex['security_id']}, date={ex['date']}, mart={ex['mart']}, oracle={ex['oracle']}")

    except Exception as exc:
        print(f"[FAIL] Error checking fundamental A mart: {exc}")
        fundamental_ok = False

    if bench_ok and rolling_ok and fundamental_ok:
        print("\nALL ROLLING ORACLE CHECKS PASSED.")
        return 0
    else:
        print("\nONE OR MORE CHECKS FAILED.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
