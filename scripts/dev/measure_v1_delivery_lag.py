#!/usr/bin/env python
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import gc
import os
from pathlib import Path
import sys
from typing import Any
from zoneinfo import ZoneInfo
import polars as pl
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
packages_path = REPO_ROOT / "packages"
if str(packages_path) not in sys.path:
    sys.path.insert(0, str(packages_path))

from common.publication_calendar import ET_ZONE, SessionCalendar, l2_known_from


SHARADAR_ENDPOINTS: dict[str, dict[str, Any]] = {
    "stocks": {
        "table_name": "raw_sharadar_stocks",
        "key_cols": ["permaticker", "date"],
        "date_col": "date",
    },
    "insiders": {
        "table_name": "raw_sharadar_insiders",
        "key_cols": ["permaticker", "date", "formtype", "ownername", "rownum"],
        "date_col": "date",
    },
    "fundamentals": {
        "table_name": "raw_sharadar_fundamentals",
        "key_cols": ["permaticker", "dimension", "date", "reportperiod"],
        "date_col": "date",
    },
    "actions": {
        "table_name": "raw_sharadar_actions",
        "key_cols": ["permaticker", "date", "action", "contraticker", "contraname"],
        "date_col": "date",
    },
    "events": {
        "table_name": "raw_sharadar_events",
        "key_cols": ["permaticker", "date"],
        "date_col": "date",
    },
    "daily": {
        "table_name": "raw_sharadar_daily",
        "key_cols": ["permaticker", "date"],
        "date_col": "date",
    },
}


@dataclass
class LagStats:
    endpoint: str
    table_name: str
    date_col: str
    pub_offset: int
    pub_time_et: str
    v1_count: int
    v2_count: int
    min_lag: int
    p50_lag: float
    p90_lag: float
    max_lag: int
    distribution: dict[int, int]


def load_publication_config(sources_yaml_path: Path) -> dict[str, dict[str, Any]]:
    with open(sources_yaml_path, mode="r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    sharadar_endpoints = data.get("sources", {}).get("sharadar", {}).get("endpoints", {})
    configs: dict[str, dict[str, Any]] = {}
    for ep, ep_cfg in sharadar_endpoints.items():
        if "publication" in ep_cfg:
            configs[ep] = ep_cfg["publication"]
    return configs


def get_catalog_properties(catalog_name: str) -> dict[str, str]:
    prefix = f"PYICEBERG_CATALOG__{catalog_name.upper()}__"
    c_type = os.environ.get(f"{prefix}TYPE", "hive")
    uri = os.environ.get(f"{prefix}URI", "thrift://localhost:9083")
    s3_endpoint = os.environ.get(f"{prefix}S3__ENDPOINT", os.environ.get("AWS_ENDPOINT_URL", "http://localhost:9000"))
    access_key = os.environ.get(f"{prefix}S3__ACCESS_KEY_ID", os.environ.get("AWS_ACCESS_KEY_ID", "admin"))
    secret_key = os.environ.get(f"{prefix}S3__SECRET_ACCESS_KEY", os.environ.get("AWS_SECRET_ACCESS_KEY", "password"))

    props = {
        "type": c_type,
        "uri": uri,
        "s3.endpoint": s3_endpoint,
        "s3.access-key-id": access_key,
        "s3.secret-access-key": secret_key,
    }
    return props


def select_v1_records(
    full_keys_df: pl.DataFrame,
    inc_df: pl.DataFrame,
    key_cols: list[str],
    incremental_run_dates: set[Any] | list[Any] | None = None,
) -> pl.DataFrame:
    if inc_df.is_empty() or full_keys_df.is_empty():
        return inc_df.clear()

    min_runs = full_keys_df.group_by(key_cols).agg(
        pl.col("valid_from_run").min().alias("first_valid_from_run")
    )

    if incremental_run_dates is not None:
        inc_dates_list = list(incremental_run_dates)
        min_runs = min_runs.filter(pl.col("first_valid_from_run").is_in(inc_dates_list))
        if min_runs.is_empty():
            return inc_df.clear()

    v1_df = inc_df.join(
        min_runs,
        left_on=[*key_cols, "valid_from_run"],
        right_on=[*key_cols, "first_valid_from_run"],
        how="inner",
    ).unique(subset=key_cols)

    return v1_df


def measure_endpoint_lag(
    catalog: Any,
    cal: SessionCalendar,
    endpoint: str,
    meta: dict[str, Any],
    pub_cfg: dict[str, Any],
    incremental_runs_df: Any,
) -> LagStats:
    t_name = meta["table_name"]
    key_cols = meta["key_cols"]
    date_col = meta["date_col"]

    day_offset = int(pub_cfg["day_offset"])
    pub_time_str = str(pub_cfg["time_et"]).strip()
    pub_time = datetime.strptime(pub_time_str, "%H:%M").time()

    tbl = catalog.load_table(("raw", t_name))

    if isinstance(incremental_runs_df, pl.DataFrame):
        inc_table_runs = incremental_runs_df.filter(pl.col("target_table") == f"raw.{t_name}")
        inc_run_dates = set(inc_table_runs["run_date"].to_list())
    else:
        inc_table_runs = incremental_runs_df[incremental_runs_df["target_table"] == f"raw.{t_name}"]
        inc_run_dates = set(inc_table_runs["run_date"].tolist())

    full_keys_scan = tbl.scan(
        selected_fields=tuple(key_cols + ["valid_from_run"])
    )
    full_keys_df = pl.from_arrow(full_keys_scan.to_arrow())

    inc_scan = tbl.scan(
        row_filter="load_mode == 'incremental'",
        selected_fields=tuple(set(key_cols + [date_col, "valid_from_run", "requested_at"])),
    )
    inc_df = pl.from_arrow(inc_scan.to_arrow())

    if inc_df.is_empty():
        del full_keys_df, inc_df
        gc.collect()
        return LagStats(
            endpoint=endpoint,
            table_name=t_name,
            date_col=date_col,
            pub_offset=day_offset,
            pub_time_et=pub_time_str,
            v1_count=0,
            v2_count=0,
            min_lag=0,
            p50_lag=0.0,
            p90_lag=0.0,
            max_lag=0,
            distribution={},
        )

    v1_df = select_v1_records(
        full_keys_df=full_keys_df,
        inc_df=inc_df,
        key_cols=key_cols,
        incremental_run_dates=inc_run_dates,
    )
    v1_count = len(v1_df)
    v2_count = len(inc_df) - v1_count

    del full_keys_df
    gc.collect()

    if v1_count == 0:
        return LagStats(
            endpoint=endpoint,
            table_name=t_name,
            date_col=date_col,
            pub_offset=day_offset,
            pub_time_et=pub_time_str,
            v1_count=0,
            v2_count=v2_count,
            min_lag=0,
            p50_lag=0.0,
            p90_lag=0.0,
            max_lag=0,
            distribution={},
        )

    lags: list[int] = []
    for row in v1_df.iter_rows(named=True):
        d_biz = row[date_col]
        if isinstance(d_biz, str):
            d_biz = date.fromisoformat(d_biz)
        elif isinstance(d_biz, datetime):
            d_biz = d_biz.date()
        elif hasattr(d_biz, "date") and not isinstance(d_biz, date):
            d_biz = d_biz.date()

        pub_d = d_biz + timedelta(days=day_offset)
        pub_dt = datetime.combine(pub_d, pub_time, tzinfo=ET_ZONE)
        kf_biz = l2_known_from(pub_dt, cal)

        req_at = row["requested_at"]
        if hasattr(req_at, "tzinfo") and req_at.tzinfo is None:
            req_at = req_at.replace(tzinfo=ZoneInfo("UTC"))
        elif not hasattr(req_at, "tzinfo"):
            req_at = datetime.fromisoformat(str(req_at)).replace(tzinfo=ZoneInfo("UTC"))

        kf_pull = l2_known_from(req_at, cal)
        lag = cal.sessions_between(kf_biz, kf_pull)
        lags.append(lag)

    series_lags = pl.Series("lag", lags)
    min_lag = int(series_lags.min())
    p50_lag = float(series_lags.quantile(0.50, interpolation="linear"))
    p90_lag = float(series_lags.quantile(0.90, interpolation="linear"))
    max_lag = int(series_lags.max())
    dist = {int(r["lag"]): int(r["count"]) for r in series_lags.value_counts().sort("lag").iter_rows(named=True)}

    return LagStats(
        endpoint=endpoint,
        table_name=t_name,
        date_col=date_col,
        pub_offset=day_offset,
        pub_time_et=pub_time_str,
        v1_count=v1_count,
        v2_count=v2_count,
        min_lag=min_lag,
        p50_lag=p50_lag,
        p90_lag=p90_lag,
        max_lag=max_lag,
        distribution=dist,
    )


def measure_all(
    catalog_name: str = "default",
    sources_yaml: Path = REPO_ROOT / "configs" / "sources" / "data_sources.yaml",
    calendar_seed: Path = REPO_ROOT / "analytics" / "dbt" / "seeds" / "seed_market_calendar.csv",
) -> list[LagStats]:
    from pyiceberg.catalog import load_catalog

    cal = SessionCalendar.from_seed(calendar_seed)
    pub_configs = load_publication_config(sources_yaml)

    props = get_catalog_properties(catalog_name)
    catalog = load_catalog(catalog_name, **props)
    log_tbl = catalog.load_table(("raw", "raw_load_log"))
    log_df = pl.from_arrow(log_tbl.scan().to_arrow())
    inc_runs = log_df.filter(pl.col("mode") == "incremental")

    results: list[LagStats] = []
    for endpoint, meta in SHARADAR_ENDPOINTS.items():
        if endpoint not in pub_configs:
            raise ValueError(f"Thiếu publication config cho endpoint {endpoint} trong {sources_yaml}")
        stats = measure_endpoint_lag(
            catalog=catalog,
            cal=cal,
            endpoint=endpoint,
            meta=meta,
            pub_cfg=pub_configs[endpoint],
            incremental_runs_df=inc_runs,
        )
        results.append(stats)
    return results


def format_markdown_table(results: list[LagStats]) -> str:
    lines = [
        "| Endpoint | Bảng raw SCD2 | Cột nghiệp vụ | Publication | Số V1 | p50 (phiên) | p90 (phiên) | Max (phiên) | p90 > 1 phiên? |",
        "|---|---|---|---|---:|---:|---:|---:|:---:|",
    ]
    for r in results:
        is_high = "**CÓ**" if r.p90_lag > 1.0 else "Không"
        if r.v1_count == 0:
            lines.append(
                f"| `{r.endpoint}` | `{r.table_name}` | `{r.date_col}` | "
                f"`+{r.pub_offset}d {r.pub_time_et}` | 0 | - | - | - | Không |"
            )
        else:
            lines.append(
                f"| `{r.endpoint}` | `{r.table_name}` | `{r.date_col}` | "
                f"`+{r.pub_offset}d {r.pub_time_et}` | {r.v1_count:,} | "
                f"{r.p50_lag:.1f} | {r.p90_lag:.1f} | {r.max_lag} | {is_high} |"
            )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Đo độ trễ giao V1 của Sharadar so với ngày nghiệp vụ theo L2.")
    parser.add_argument("--catalog", default="default", help="Tên catalog PyIceberg (default: default)")
    parser.add_argument("--config", type=Path, default=REPO_ROOT / "configs" / "sources" / "data_sources.yaml")
    parser.add_argument("--seed", type=Path, default=REPO_ROOT / "analytics" / "dbt" / "seeds" / "seed_market_calendar.csv")
    parser.add_argument("--markdown", action="store_true", help="Chỉ in bảng markdown")
    args = parser.parse_args()

    results = measure_all(
        catalog_name=args.catalog,
        sources_yaml=args.config,
        calendar_seed=args.seed,
    )

    if args.markdown:
        print(format_markdown_table(results))
        return

    print("================================================================================")
    print("KẾT QUẢ ĐO ĐỘ TRỄ GIAO V1 CỦA SHARADAR SO VỚI NGÀY NGHIỆP VỤ THEO LUẬT L2")
    print("================================================================================")
    print(f"{'Endpoint':<14} {'Bảng raw':<30} {'Số V1':>8} {'p50':>6} {'p90':>6} {'max':>6}  {'p90 > 1?'}")
    print("-" * 80)
    high_lag_tables: list[str] = []
    for r in results:
        if r.v1_count == 0:
            print(f"{r.endpoint:<14} {r.table_name:<30} {'0 V1':>8} {'-':>6} {'-':>6} {'-':>6}  Bỏ qua (0 V1)")
            continue
        flag = ">>> CẢNH BÁO: p90 > 1 phiên <<<" if r.p90_lag > 1.0 else "Bình thường"
        if r.p90_lag > 1.0:
            high_lag_tables.append(f"{r.endpoint} ({r.table_name})")
        print(f"{r.endpoint:<14} {r.table_name:<30} {r.v1_count:>8} {r.p50_lag:>6.1f} {r.p90_lag:>6.1f} {r.max_lag:>6}  {flag}")
    print("-" * 80)
    print()

    print("BẢNG MARKDOWN CHO TÀI LIỆU ĐO:")
    print(format_markdown_table(results))
    print()

    for r in results:
        print(f"Chi tiết phân phối độ trễ {r.endpoint} ({r.table_name}):")
        if r.v1_count == 0:
            print(f"  0 V1 (toàn bộ {r.v2_count:,} dòng là V2+ hoặc không có dữ liệu incremental)")
            print("  Bỏ qua phân vị vì không có V1.")
            print()
            continue
        print(f"  Tổng số V1: {r.v1_count:,} dòng (đã lọc bỏ {r.v2_count:,} dòng V2+)")
        print(f"  Phân vị: min={r.min_lag}, p50={r.p50_lag:.1f}, p90={r.p90_lag:.1f}, max={r.max_lag}")
        print("  Phân phối số phiên trễ:")
        for lag, cnt in sorted(r.distribution.items()):
            pct = (cnt / r.v1_count * 100.0) if r.v1_count > 0 else 0.0
            print(f"    Trễ {lag:>2} phiên: {cnt:>6} dòng ({pct:>5.1f}%)")
        print()

    if high_lag_tables:
        print(f"CÁC BẢNG CÓ p90 > 1 PHIÊN: {', '.join(high_lag_tables)}")
    else:
        print("Tất cả các bảng đều có p90 <= 1 phiên.")


if __name__ == "__main__":
    main()
