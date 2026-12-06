from __future__ import annotations

import argparse
from dataclasses import dataclass
import datetime as dt
import hashlib
from pathlib import Path
import sys
from typing import Any, Sequence

from dateutil.relativedelta import relativedelta
import polars as pl
import yaml

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "configs" / "universes" / "universe.yaml"


def compute_sharadar_security_id(permaticker: int | str) -> str:
    token = f"sharadar:permaticker:{permaticker}".encode("utf-8")
    h = hashlib.sha256(token).hexdigest()
    return "S" + h[:15].upper()


def load_universe_rule_config(
    config_path: Path | str | None = None,
) -> tuple[list[str], list[int], int]:
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    if path.is_file():
        with open(path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        rule = cfg.get("rule", {})
        where = rule.get("where", {})
        where_not = rule.get("where_not", {})
        categories = [str(c) for c in where.get("category", [])]
        excluded_sic = [int(s) for s in where_not.get("siccode", [])]
        window_years = int(cfg.get("window_years", 10))
        return categories, excluded_sic, window_years

    default_categories = [
        "Domestic Common Stock",
        "Domestic Common Stock Primary Class",
        "Domestic Common Stock Secondary Class",
        "ADR Common Stock",
        "ADR Common Stock Primary Class",
        "ADR Common Stock Secondary Class",
    ]
    return default_categories, [6770], 10


def candidate_intervals(
    tickers: pl.DataFrame,
    categories: Sequence[str] | None = None,
    excluded_siccodes: Sequence[int] | None = None,
    window_years: int = 10,
) -> pl.DataFrame:
    output_schema = {
        "security_id": pl.String,
        "candidate_from": pl.Date,
        "candidate_to": pl.Date,
    }

    if len(tickers) == 0:
        return pl.DataFrame(schema=output_schema)

    if categories is None or excluded_siccodes is None:
        cfg_cats, cfg_sics, cfg_wy = load_universe_rule_config()
        if categories is None:
            categories = cfg_cats
        if excluded_siccodes is None:
            excluded_siccodes = cfg_sics
        if window_years == 10:
            window_years = cfg_wy

    if "source_table" not in tickers.columns:
        return pl.DataFrame(schema=output_schema)

    df_sep = tickers.filter(pl.col("source_table") == "SEP")
    if len(df_sep) == 0:
        return pl.DataFrame(schema=output_schema)

    date_cols_to_cast = []
    for col in ("valid_from_run", "valid_to_run", "lastpricedate"):
        if col in df_sep.columns:
            if df_sep.schema[col] == pl.String:
                date_cols_to_cast.append(pl.col(col).str.to_date("%Y-%m-%d", strict=False).alias(col))
            elif df_sep.schema[col] == pl.Datetime:
                date_cols_to_cast.append(pl.col(col).cast(pl.Date).alias(col))
    if date_cols_to_cast:
        df_sep = df_sep.with_columns(date_cols_to_cast)

    df_sep = df_sep.with_columns(
        pl.col("valid_from_run").min().over("permaticker").alias("_min_valid_from")
    )
    df_sep = df_sep.with_columns(
        pl.when(pl.col("valid_from_run") == pl.col("_min_valid_from"))
        .then(pl.lit(dt.date(1900, 1, 1)))
        .otherwise(pl.col("valid_from_run"))
        .alias("eff_from"),
        pl.col("valid_to_run").alias("eff_to"),
    )

    cat_set = set(categories)
    sic_excluded_set = set(int(s) for s in excluded_siccodes)

    cond_cat = pl.col("category").is_in(cat_set)
    cond_sic = pl.col("siccode").is_null() | (~pl.col("siccode").cast(pl.Int64).is_in(sic_excluded_set))

    df_eligible = df_sep.filter(cond_cat & cond_sic)
    if len(df_eligible) == 0:
        return pl.DataFrame(schema=output_schema)

    records = df_eligible.select(
        "permaticker", "eff_from", "eff_to", "lastpricedate"
    ).iter_rows(named=True)

    raw_intervals: list[dict[str, Any]] = []
    for r in records:
        eff_from = r["eff_from"]
        eff_to = r["eff_to"]
        lpd = r["lastpricedate"]

        if lpd is None:
            continue

        if isinstance(lpd, str):
            lpd = dt.date.fromisoformat(lpd)
        elif isinstance(lpd, dt.datetime):
            lpd = lpd.date()

        window_end = lpd + relativedelta(months=12 * window_years) + dt.timedelta(days=1)

        if eff_to is not None:
            candidate_to = min(eff_to, window_end)
        else:
            candidate_to = window_end

        if isinstance(eff_from, dt.datetime):
            eff_from = eff_from.date()
        if isinstance(candidate_to, dt.datetime):
            candidate_to = candidate_to.date()

        if candidate_to is not None and candidate_to <= eff_from:
            continue

        raw_intervals.append({
            "security_id": compute_sharadar_security_id(r["permaticker"]),
            "candidate_from": eff_from,
            "candidate_to": candidate_to,
        })

    if not raw_intervals:
        return pl.DataFrame(schema=output_schema)

    def sort_key(item: dict[str, Any]) -> tuple[str, dt.date, dt.date]:
        c_to = item["candidate_to"] if item["candidate_to"] is not None else dt.date(9999, 12, 31)
        return (item["security_id"], item["candidate_from"], c_to)

    raw_intervals.sort(key=sort_key)

    merged_rows: list[dict[str, Any]] = []
    current_sid: str | None = None
    current_intervals: list[list[Any]] = []

    def flush_current() -> None:
        if not current_sid or not current_intervals:
            return
        merged: list[list[Any]] = []
        for c_from, c_to in current_intervals:
            if not merged:
                merged.append([c_from, c_to])
                continue
            prev_from, prev_to = merged[-1]
            if prev_to is None:
                continue
            if c_from <= prev_to:
                if c_to is None:
                    merged[-1][1] = None
                elif c_to > prev_to:
                    merged[-1][1] = c_to
            else:
                merged.append([c_from, c_to])

        for m_from, m_to in merged:
            merged_rows.append({
                "security_id": current_sid,
                "candidate_from": m_from,
                "candidate_to": m_to,
            })

    for row in raw_intervals:
        sid = row["security_id"]
        if sid != current_sid:
            flush_current()
            current_sid = sid
            current_intervals = []
        current_intervals.append([row["candidate_from"], row["candidate_to"]])

    flush_current()

    res = pl.DataFrame(merged_rows, schema=output_schema)
    return res.sort(["security_id", "candidate_from"])


@dataclass
class OracleComparisonResult:
    n_oracle: int
    n_target: int
    n_matched: int
    n_diff: int
    only_in_oracle: pl.DataFrame
    only_in_target: pl.DataFrame
    is_match: bool


def compare_candidate_intervals(
    df_oracle: pl.DataFrame,
    df_target: pl.DataFrame,
) -> OracleComparisonResult:
    df_target_clean = df_target.select(
        pl.col("security_id").cast(pl.String),
        pl.col("candidate_from").cast(pl.Date),
        pl.col("candidate_to").cast(pl.Date),
    ).sort(["security_id", "candidate_from"])

    n_oracle = len(df_oracle)
    n_target = len(df_target_clean)

    df_o_keyed = df_oracle.with_columns(
        pl.col("candidate_to").fill_null(dt.date(9999, 12, 31)).alias("_c_to_key")
    )
    df_t_keyed = df_target_clean.with_columns(
        pl.col("candidate_to").fill_null(dt.date(9999, 12, 31)).alias("_c_to_key")
    )

    join_keys = ["security_id", "candidate_from", "_c_to_key"]
    common = df_o_keyed.join(df_t_keyed, on=join_keys, how="inner")
    n_matched = len(common)

    only_in_oracle = df_o_keyed.join(df_t_keyed, on=join_keys, how="anti")
    only_in_target = df_t_keyed.join(df_o_keyed, on=join_keys, how="anti")
    n_diff = len(only_in_oracle) + len(only_in_target)

    is_match = (n_diff == 0 and n_oracle == n_target and n_matched == n_oracle)

    return OracleComparisonResult(
        n_oracle=n_oracle,
        n_target=n_target,
        n_matched=n_matched,
        n_diff=n_diff,
        only_in_oracle=only_in_oracle,
        only_in_target=only_in_target,
        is_match=is_match,
    )


def _scan_raw_tickers(raw_tbl: Any) -> Any:
    from pyiceberg.expressions import EqualTo

    needed_fields = (
        "permaticker",
        "source_table",
        "category",
        "siccode",
        "valid_from_run",
        "valid_to_run",
        "lastpricedate",
    )
    return raw_tbl.scan(
        row_filter=EqualTo("source_table", "SEP"),
        selected_fields=needed_fields,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Oracle độc lập tính lại khoảng ứng viên universe từ raw_sharadar_tickers và so với curated."
    )
    parser.add_argument("--namespace", default="curated", help="Namespace bảng đích (mặc định: curated)")
    parser.add_argument("--table", default="__universe_candidate_interval", help="Tên bảng đích (mặc định: __universe_candidate_interval)")
    parser.add_argument("--raw-table", default="raw.raw_sharadar_tickers", help="Tên bảng raw tickers (mặc định: raw.raw_sharadar_tickers)")
    parser.add_argument("--catalog", default="default", help="Tên PyIceberg catalog (mặc định: default)")
    parser.add_argument("--config", help="Đường dẫn file universe.yaml (mặc định: configs/universes/universe.yaml)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    from pyiceberg.catalog import load_catalog

    print(f"Đang kết nối PyIceberg catalog '{args.catalog}'...")
    catalog = load_catalog(args.catalog)

    print(f"Đang nạp bảng raw: {args.raw_table}...")
    raw_tbl = catalog.load_table(args.raw_table)
    df_raw = pl.from_arrow(_scan_raw_tickers(raw_tbl).to_arrow())
    print(f"  -> Nạp {len(df_raw):,} dòng từ raw.")

    target_name = f"{args.namespace}.{args.table}"
    print(f"Đang nạp bảng đích: {target_name}...")
    target_tbl = catalog.load_table(target_name)
    target_fields = ("security_id", "candidate_from", "candidate_to")
    df_target = pl.from_arrow(target_tbl.scan(selected_fields=target_fields).to_arrow())
    print(f"  -> Nạp {len(df_target):,} dòng từ {target_name}.")

    print("Đang tính toán khoảng ứng viên từ oracle Polars...")
    categories, excluded_sic, window_years = load_universe_rule_config(args.config)
    df_oracle = candidate_intervals(
        df_raw,
        categories=categories,
        excluded_siccodes=excluded_sic,
        window_years=window_years,
    )

    cmp_res = compare_candidate_intervals(df_oracle, df_target)

    print("\n" + "=" * 60)
    print("BÁO CÁO ORACLE UNIVERSE CANDIDATE INTERVAL")
    print("=" * 60)
    print(f"Số khoảng phía Oracle : {cmp_res.n_oracle:,}")
    print(f"Số khoảng phía Target : {cmp_res.n_target:,}")
    print(f"Số khoảng khớp hoàn toàn: {cmp_res.n_matched:,}")

    if not cmp_res.is_match:
        print(f"\n[FAIL] Khác biệt phát hiện giữa Oracle và Target:")
        if cmp_res.n_oracle != cmp_res.n_target:
            print(f"  * Lệch tổng số khoảng: Oracle có {cmp_res.n_oracle:,}, Target có {cmp_res.n_target:,}")
        if cmp_res.n_matched != cmp_res.n_oracle:
            print(f"  * Số khoảng khớp inner join ({cmp_res.n_matched:,}) khác số khoảng Oracle ({cmp_res.n_oracle:,}) (nguy cơ trùng lặp dòng)")
        if cmp_res.n_diff > 0:
            print(f"  * Có {cmp_res.n_diff:,} khoảng chỉ xuất hiện ở một phía")
        if len(cmp_res.only_in_oracle) > 0:
            print(f"\nTop khác biệt chỉ có ở phía Oracle (tối đa 10):")
            for r in cmp_res.only_in_oracle.head(10).iter_rows(named=True):
                print(f"  + Oracle only: {r['security_id']} [{r['candidate_from']} .. {r['candidate_to']}]")
        if len(cmp_res.only_in_target) > 0:
            print(f"\nTop khác biệt chỉ có ở phía Target (tối đa 10):")
            for r in cmp_res.only_in_target.head(10).iter_rows(named=True):
                print(f"  + Target only: {r['security_id']} [{r['candidate_from']} .. {r['candidate_to']}]")
        print("=" * 60)
        return 1
    else:
        print("\n[PASS] Khớp 100%! Toàn bộ các khoảng ứng viên giữa Oracle và Target trùng khớp hoàn toàn.")
        print("=" * 60)
        return 0


if __name__ == "__main__":
    sys.exit(main())
