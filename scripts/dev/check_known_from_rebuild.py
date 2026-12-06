#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
import sys
from typing import Any

import polars as pl

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PACKAGES_DIR = _REPO_ROOT / "packages"
if str(_PACKAGES_DIR) not in sys.path:
    sys.path.insert(0, str(_PACKAGES_DIR))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

try:
    from common.publication_calendar import ET_ZONE, SessionCalendar, l2_known_from
except ImportError:
    from packages.common.publication_calendar import ET_ZONE, SessionCalendar, l2_known_from

ENGINE_MARTS = [
    "curated.curated_fields_price_daily",
    "curated.curated_fields_vwap_daily",
    "curated.curated_fields_fundamental_daily",
    "curated.curated_fields_group_daily",
    "curated.curated_fields_ratios_daily",
    "curated.curated_fields_rolling_daily",
    "curated.curated_macro_daily",
    "curated.curated_universe_membership",
]

KNOWN_FROM_STANDARDIZE_TABLES = [
    "std_ac_balance_sheet_statement",
    "std_ac_cash_flow_statement",
    "std_ac_income_statement",
    "std_ac_valuation_metric",
    "std_ar_index_membership",
    "std_ar_listing",
    "std_cm_macro_observation",
    "std_ev_cash_dividend",
    "std_ev_delisting_event",
    "std_ev_ipo_event",
    "std_ev_material_event",
    "std_ev_merger_acquisition",
    "std_ev_spinoff",
    "std_ev_stock_split",
    "std_ev_symbol_change_event",
    "std_ip_legal_entity",
    "std_pd_share_count_observation",
    "std_pr_institutional_holding_summary",
    "std_tx_daily_price_bar",
    "std_tx_insider_transaction",
]


def _parse_date(val: Any) -> date | None:
    if val is None or val == "" or str(val).lower() == "none":
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    val_str = str(val).split("T")[0].strip()
    try:
        return date.fromisoformat(val_str)
    except Exception:
        return None


def load_macro_series_metadata(seed_path: Path | None = None) -> dict[str, dict[str, Any]]:
    if seed_path is None:
        seed_path = _REPO_ROOT / "analytics" / "dbt" / "seeds" / "seed_macro_series.csv"
    meta: dict[str, dict[str, Any]] = {}
    if not seed_path.exists():
        return meta
    with open(seed_path, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sid = row["series_id"].strip()
            field_name = row["field_name"].strip()
            revisable = row.get("revisable", "").strip().lower() == "true"
            lag_days = row.get("publication_lag_days", "").strip()
            lag_days_int = int(lag_days) if lag_days else None
            offset_str = row.get("publication_day_offset", "").strip()
            offset_int = int(offset_str) if offset_str else None
            f_v_d = row.get("first_vintage_date", "").strip() or None
            first_v_date = date.fromisoformat(f_v_d) if f_v_d else None

            item = {
                "series_id": sid,
                "field_name": field_name,
                "frequency": row.get("frequency", "").strip(),
                "unit": row.get("unit", "").strip(),
                "tenor": row.get("tenor", "").strip(),
                "revisable": revisable,
                "publication_lag_days": lag_days_int,
                "first_vintage_date": first_v_date,
                "publication_calendar": row.get("publication_calendar", "NYSE").strip().upper(),
                "publication_day_offset": offset_int,
                "publication_time_et": row.get("publication_time_et", "16:15").strip(),
            }
            meta[sid] = item
            meta[field_name] = item
    return meta


def get_default_calendar() -> SessionCalendar:
    seed_path = _REPO_ROOT / "analytics" / "dbt" / "seeds" / "seed_market_calendar.csv"
    return SessionCalendar.from_seed(seed_path)


def compute_expected_known_from(
    series_id: str,
    observation_date: date,
    vintage_date: date,
    version_number: int = 1,
    cal: SessionCalendar | None = None,
    series_meta: dict[str, dict[str, Any]] | None = None,
) -> date:
    if cal is None:
        cal = get_default_calendar()
    if series_meta is None:
        series_meta = load_macro_series_metadata()

    meta = series_meta.get(series_id, {})
    is_rev = meta.get("revisable", False)
    pub_cal = meta.get("publication_calendar", "NYSE")
    offset = meta.get("publication_day_offset")
    pub_time = meta.get("publication_time_et", "16:15")
    h, mn = map(int, pub_time.split(":"))

    if not is_rev:
        if offset == 0 and cal.is_business_day(pub_cal, observation_date):
            target_d = observation_date
        else:
            target_d = cal.next_business_day(pub_cal, observation_date)
        dt = datetime(target_d.year, target_d.month, target_d.day, h, mn, tzinfo=ET_ZONE)
        return l2_known_from(dt, cal)

    if version_number > 1:
        dt = datetime(vintage_date.year, vintage_date.month, vintage_date.day, 23, 59, 59, tzinfo=ET_ZONE)
        return l2_known_from(dt, cal)

    dt_pri = datetime(vintage_date.year, vintage_date.month, vintage_date.day, h, mn, tzinfo=ET_ZONE)
    kf_pri = l2_known_from(dt_pri, cal)

    first_v_date = meta.get("first_vintage_date")
    lag_days = meta.get("publication_lag_days")
    if first_v_date and observation_date < first_v_date and lag_days:
        assumed_d = observation_date + timedelta(days=lag_days)
        dt_ass = datetime(assumed_d.year, assumed_d.month, assumed_d.day, h, mn, tzinfo=ET_ZONE)
        kf_ass = l2_known_from(dt_ass, cal)
        if kf_ass < kf_pri:
            return kf_ass

    return kf_pri


def verify_macro_observations(
    df: pl.DataFrame,
    cal: SessionCalendar | None = None,
    series_meta: dict[str, dict[str, Any]] | None = None,
) -> tuple[bool, pl.DataFrame]:
    if cal is None:
        cal = get_default_calendar()
    if series_meta is None:
        series_meta = load_macro_series_metadata()

    if len(df) == 0:
        empty_schema = {
            "series_id": pl.String,
            "observation_date": pl.Date,
            "vintage_date": pl.Date,
            "known_from": pl.Date,
            "expected_known_from": pl.Date,
        }
        return True, pl.DataFrame(schema=empty_schema)

    vintage_col = "vintage_date" if "vintage_date" in df.columns else "realtime_start"
    if vintage_col not in df.columns:
        raise ValueError("DataFrame must contain 'vintage_date' or 'realtime_start' column")

    run_col = "source_run_date" if "source_run_date" in df.columns else ("run_date" if "run_date" in df.columns else None)

    sort_cols = ["series_id", "observation_date", vintage_col]
    if run_col:
        sort_cols.append(run_col)

    df_sorted = df.sort(sort_cols, descending=False).with_columns(
        pl.int_range(1, pl.len() + 1).over(["series_id", "observation_date"]).alias("version_number")
    )

    sids = df_sorted["series_id"].to_list()
    obs_dates = df_sorted["observation_date"].to_list()
    vint_dates = df_sorted[vintage_col].to_list()
    v_nums = df_sorted["version_number"].to_list()

    expected_kfs = [
        compute_expected_known_from(
            series_id=s,
            observation_date=_parse_date(o),
            vintage_date=_parse_date(v),
            version_number=vn,
            cal=cal,
            series_meta=series_meta,
        )
        for s, o, v, vn in zip(sids, obs_dates, vint_dates, v_nums)
    ]

    df_with_expected = df_sorted.with_columns(pl.Series("expected_known_from", expected_kfs))

    if "known_from" not in df_with_expected.columns:
        raise ValueError("std_cm_macro_observation thiếu cột known_from")

    mismatches_a1 = df_with_expected.filter(
        pl.col("known_from").is_null() | pl.col("known_from").ne_missing(pl.col("expected_known_from"))
    )

    duplicates_a2 = df_with_expected.filter(
        pl.struct(["series_id", "observation_date", "known_from"]).is_duplicated()
    )

    all_issues = pl.concat([mismatches_a1, duplicates_a2]).unique()
    is_valid = len(all_issues) == 0

    cols_to_select = ["series_id", "observation_date", vintage_col, "known_from", "expected_known_from"]
    if run_col:
        cols_to_select.append(run_col)
    mismatches_out = all_issues.select(cols_to_select)

    return is_valid, mismatches_out


def simulate_macro_collision_dedupe(
    df: pl.DataFrame,
    vintage_col: str = "vintage_date",
    run_col: str | None = None,
) -> pl.DataFrame:
    v_col = vintage_col if vintage_col in df.columns else ("realtime_start" if "realtime_start" in df.columns else "vintage_date")
    r_col = run_col if run_col else ("source_run_date" if "source_run_date" in df.columns else ("run_date" if "run_date" in df.columns else None))

    collision_sort_cols = [v_col]
    collision_descending = [True]
    if r_col:
        collision_sort_cols.append(r_col)
        collision_descending.append(True)

    return df.sort(
        collision_sort_cols, descending=collision_descending
    ).unique(
        subset=["series_id", "observation_date", "known_from"],
        keep="first",
    )


def verify_curated_macro_daily(
    df_curated: pl.DataFrame,
    df_std: pl.DataFrame,
    series_meta: dict[str, dict[str, Any]] | None = None,
) -> tuple[bool, pl.DataFrame]:
    if series_meta is None:
        series_meta = load_macro_series_metadata()

    macro_fields: list[tuple[str, str]] = []
    seen_sids: set[str] = set()
    for item in series_meta.values():
        sid = item["series_id"]
        if sid not in seen_sids:
            seen_sids.add(sid)
            macro_fields.append((sid, item["field_name"]))

    mismatch_rows: list[dict[str, Any]] = []

    std_req_cols = ["series_id", "observation_date", "known_from", "observation_value"]
    for c in std_req_cols:
        if c not in df_std.columns:
            raise ValueError(f"df_std must contain column '{c}'")

    std_prepared = df_std.select(std_req_cols).with_columns(
        (pl.col("known_from") + pl.duration(days=90)).alias("known_from_max")
    )

    dates_df = df_curated.select("date").sort("date")

    for sid, fname in macro_fields:
        if fname not in df_curated.columns:
            mismatch_rows.append(
                {
                    "date": None,
                    "series_id": sid,
                    "field_name": fname,
                    "actual_value": None,
                    "expected_value": None,
                }
            )
            continue

        s_std = std_prepared.filter(pl.col("series_id") == sid)

        joined = (
            dates_df.join_where(
                s_std,
                pl.col("known_from") <= pl.col("date"),
                pl.col("date") <= pl.col("known_from_max"),
            )
            .sort(
                ["date", "observation_date", "known_from"],
                descending=[False, True, True],
            )
            .unique(subset=["date"], keep="first")
        )

        recomputed = dates_df.join(
            joined.select(["date", "observation_value"]),
            on="date",
            how="left",
        )

        actual = df_curated.select(["date", fname])
        cmp = actual.join(recomputed, on="date")

        diff_cond = (
            (pl.col(fname).is_null() != pl.col("observation_value").is_null())
            | (pl.col(fname).is_nan() != pl.col("observation_value").is_nan())
            | (
                pl.col(fname).is_not_null()
                & ~pl.col(fname).is_nan()
                & pl.col("observation_value").is_not_null()
                & ~pl.col("observation_value").is_nan()
                & ((pl.col(fname) - pl.col("observation_value")).abs() > 1e-6)
            )
        )

        diffs = cmp.filter(diff_cond)
        if len(diffs) > 0:
            for row in diffs.to_dicts():
                mismatch_rows.append(
                    {
                        "date": row["date"],
                        "series_id": sid,
                        "field_name": fname,
                        "actual_value": row[fname],
                        "expected_value": row["observation_value"],
                    }
                )

    schema = {
        "date": pl.Date,
        "series_id": pl.String,
        "field_name": pl.String,
        "actual_value": pl.Float64,
        "expected_value": pl.Float64,
    }
    if mismatch_rows:
        return False, pl.DataFrame(mismatch_rows)
    return True, pl.DataFrame(schema=schema)


def report_known_from_changes(
    df_old: pl.DataFrame,
    df_new: pl.DataFrame,
    series_meta: dict[str, dict[str, Any]] | None = None,
) -> pl.DataFrame:
    if series_meta is None:
        series_meta = load_macro_series_metadata()

    v_col_old = "vintage_date" if "vintage_date" in df_old.columns else "realtime_start"
    v_col_new = "vintage_date" if "vintage_date" in df_new.columns else "realtime_start"

    df_old_std = df_old.select(
        [
            pl.col("series_id"),
            pl.col("observation_date"),
            pl.col(v_col_old).alias("vintage_date"),
            pl.col("known_from").alias("known_from_old"),
        ]
    )

    df_new_std = df_new.select(
        [
            pl.col("series_id"),
            pl.col("observation_date"),
            pl.col(v_col_new).alias("vintage_date"),
            pl.col("known_from").alias("known_from_new"),
        ]
    )

    joined = df_old_std.join(
        df_new_std,
        on=["series_id", "observation_date", "vintage_date"],
        how="inner",
    )

    diff_cond = (
        (pl.col("known_from_old") != pl.col("known_from_new"))
        | (pl.col("known_from_old").is_null() != pl.col("known_from_new").is_null())
    )
    changed = joined.filter(diff_cond)

    if len(changed) == 0:
        return pl.DataFrame(schema={"series_id": pl.String, "suggested_label": pl.String, "count": pl.UInt32})

    def _suggest_label(sid: str, obs_d: Any, vint_d: Any) -> str:
        m = series_meta.get(sid, {})
        cal = m.get("publication_calendar", "")
        time_et = m.get("publication_time_et", "16:15")
        is_rev = m.get("revisable", False)

        if sid == "SP500":
            return "SP500 cùng ngày"
        if time_et < "09:00":
            return "công bố trước giờ chốt"
        if cal in ("FED", "SIFMA"):
            return "lịch FED/SIFMA nghỉ"
        if is_rev and obs_d and vint_d and obs_d != vint_d:
            return "bản sửa cuối ngày"
        return "lịch thị trường / làm tròn L2"

    labels = [
        _suggest_label(s, o, v)
        for s, o, v in zip(changed["series_id"], changed["observation_date"], changed["vintage_date"])
    ]

    changed = changed.with_columns(pl.Series("suggested_label", labels))

    summary = (
        changed.group_by(["series_id", "suggested_label"])
        .agg(pl.len().alias("count"))
        .sort(["series_id", "suggested_label"])
    )
    return summary


def verify_time_travel_tables(catalog: Any, before_data: dict[str, dict[str, Any]]) -> tuple[bool, list[str]]:
    errors: list[str] = []
    for table_name, info in before_data.items():
        expected_rows = info.get("rows")
        snap_id = info.get("snapshot_id")
        if snap_id is None or expected_rows is None:
            continue

        try:
            tbl = catalog.load_table(table_name)
            first_col = tbl.schema().fields[0].name
            actual_rows = 0
            reader = tbl.scan(snapshot_id=snap_id, selected_fields=[first_col]).to_arrow_batch_reader()
            for batch in reader:
                actual_rows += len(batch)

            if actual_rows != expected_rows:
                errors.append(
                    f"{table_name}: snapshot {snap_id} có {actual_rows} dòng, kỳ vọng {expected_rows} dòng"
                )
        except Exception as e:
            errors.append(f"{table_name}: lỗi time-travel snapshot {snap_id}: {e}")

    return len(errors) == 0, errors


def take_snapshot(catalog: Any, target_tables: list[str] | None = None) -> dict[str, dict[str, Any]]:
    if target_tables is None:
        target_tables = list(ENGINE_MARTS)
        discovered_std: list[str] = []
        try:
            for ident in catalog.list_tables("standardize"):
                t_str = ".".join(ident) if isinstance(ident, (tuple, list)) else str(ident)
                try:
                    tbl = catalog.load_table(t_str)
                    fields = [f.name for f in tbl.schema().fields]
                    if "known_from" in fields:
                        discovered_std.append(t_str)
                except Exception:
                    continue
        except Exception:
            pass

        if discovered_std:
            target_tables.extend(discovered_std)
        else:
            target_tables.extend([f"standardize.{t}" for t in KNOWN_FROM_STANDARDIZE_TABLES])

    snapshot_data: dict[str, dict[str, Any]] = {}
    for table_name in target_tables:
        try:
            tbl = catalog.load_table(table_name)
            snap = tbl.current_snapshot()
            if snap is None:
                snapshot_data[table_name] = {"snapshot_id": None, "rows": 0}
                continue

            snap_id = snap.snapshot_id
            rows: int | None = None

            summary = getattr(snap, "summary", None)
            if summary is not None:
                props = getattr(summary, "additional_properties", {})
                if "total-records" in props:
                    try:
                        rows = int(props["total-records"])
                    except (ValueError, TypeError):
                        pass
                elif hasattr(summary, "get") and summary.get("total-records") is not None:
                    try:
                        rows = int(summary.get("total-records"))
                    except (ValueError, TypeError):
                        pass

            if rows is None:
                first_col = tbl.schema().fields[0].name
                reader = tbl.scan(snapshot_id=snap_id, selected_fields=[first_col]).to_arrow_batch_reader()
                count = 0
                for batch in reader:
                    count += len(batch)
                rows = count

            snapshot_data[table_name] = {"snapshot_id": snap_id, "rows": rows}
        except Exception as e:
            snapshot_data[table_name] = {"error": str(e), "snapshot_id": None, "rows": None}

    return snapshot_data


def cmd_snapshot(catalog: Any, output_file: str | Path | None = None) -> None:
    data = take_snapshot(catalog)
    json_str = json.dumps(data, indent=2)
    if output_file:
        out_path = Path(output_file)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json_str, encoding="utf-8")
        print(f"Snapshot written to {out_path}")
    else:
        print(json_str)


def cmd_check(catalog: Any, before_snapshot_path: str | Path, after: bool = True) -> int:
    path = Path(before_snapshot_path)
    if not path.exists():
        print(f"ERROR: Before-snapshot JSON not found: {path}", file=sys.stderr)
        return 1

    before_data = json.loads(path.read_text(encoding="utf-8"))
    cal = get_default_calendar()
    series_meta = load_macro_series_metadata()

    print("=== (D) Kiểm chứng time-travel mọi bảng đã lưu ===")
    d_ok, d_errors = verify_time_travel_tables(catalog, before_data)
    if not d_ok:
        for err in d_errors:
            print(f"[FAIL] {err}", file=sys.stderr)
        print("ERROR: Time-travel verification failed (D)!", file=sys.stderr)
    else:
        print("[PASS] Tất cả các bảng đọc lại bằng snapshot_id cũ đều khớp số dòng.")

    print("\n=== (A) Tái tính known_from mới trên standardize.std_cm_macro_observation ===")
    std_tbl = catalog.load_table("standardize.std_cm_macro_observation")
    std_fields = ["series_id", "observation_date", "vintage_date", "source_run_date", "known_from", "observation_value"]
    avail_fields = [f.name for f in std_tbl.schema().fields]
    selected_std = [f for f in std_fields if f in avail_fields]

    df_std_new = pl.from_arrow(std_tbl.scan(selected_fields=selected_std).to_arrow())
    a_ok, a_mismatches = verify_macro_observations(df_std_new, cal=cal, series_meta=series_meta)
    if not a_ok:
        total_mismatch = len(a_mismatches)
        print(f"[FAIL] (A) Có {total_mismatch} dòng lệch expected_known_from so với known_from thực tế!", file=sys.stderr)
        print("Hiển thị tối đa 20 dòng lệch đầu tiên:", file=sys.stderr)
        print(a_mismatches.head(20), file=sys.stderr)
    else:
        print(f"[PASS] Toàn bộ {len(df_std_new)} dòng của std_cm_macro_observation khớp 100% expected_known_from.")

    print("\n=== (B) Tái tính curated_macro_daily từ std_cm_macro_observation ===")
    cur_tbl = catalog.load_table("curated.curated_macro_daily")
    macro_cols = sorted(list({meta["field_name"] for meta in series_meta.values()}))
    selected_cur = ["date", *[col for col in macro_cols if col in [f.name for f in cur_tbl.schema().fields]]]

    df_cur_new = pl.from_arrow(cur_tbl.scan(selected_fields=selected_cur).to_arrow())
    b_ok, b_mismatches = verify_curated_macro_daily(df_cur_new, df_std_new, series_meta=series_meta)
    if not b_ok:
        total_cur_mismatch = len(b_mismatches)
        missing_cols = b_mismatches.filter(pl.col("date").is_null())
        if len(missing_cols) > 0:
            missing_names = missing_cols["field_name"].unique().to_list()
            print(f"[FAIL] (B) curated_macro_daily thiếu các cột series: {missing_names}", file=sys.stderr)
        val_mismatches = b_mismatches.filter(pl.col("date").is_not_null())
        if len(val_mismatches) > 0:
            print(f"[FAIL] (B) Có {len(val_mismatches)} ô lệch giữa curated_macro_daily và as-of tái tính!", file=sys.stderr)
            print("Hiển thị tối đa 20 dòng lệch đầu tiên:", file=sys.stderr)
            print(val_mismatches.head(20), file=sys.stderr)
        elif len(missing_cols) == 0:
            print(f"[FAIL] (B) Có {total_cur_mismatch} ô lệch giữa curated_macro_daily và as-of tái tính!", file=sys.stderr)
            print(b_mismatches.head(20), file=sys.stderr)
    else:
        print(f"[PASS] Toàn bộ các ô của curated_macro_daily khớp 100% as-of từ std_cm_macro_observation.")

    print("\n=== (C) Báo cáo: so known_from cũ và mới theo series ===")
    std_snap_info = before_data.get("standardize.std_cm_macro_observation")
    if std_snap_info and std_snap_info.get("snapshot_id") is not None:
        try:
            old_std_snap_id = std_snap_info["snapshot_id"]
            df_std_old = pl.from_arrow(std_tbl.scan(snapshot_id=old_std_snap_id, selected_fields=selected_std).to_arrow())
            summary_c = report_known_from_changes(df_std_old, df_std_new, series_meta=series_meta)
            if len(summary_c) > 0:
                print("Thống kê số dòng đổi known_from theo series và nhãn gợi ý:")
                for r in summary_c.to_dicts():
                    print(f"  - {r['series_id']} | {r['suggested_label']}: {r['count']} dòng")
            else:
                print("Không có dòng nào đổi known_from giữa hai snapshot.")
        except Exception as e:
            print(f"[WARN] Không thể đọc snapshot cũ của std_cm_macro_observation để lập báo cáo (C): {e}")
    else:
        print("[INFO] Không tìm thấy snapshot cũ của std_cm_macro_observation trong JSON.")

    if not (a_ok and b_ok and d_ok):
        print("\n[FAIL] Kiểm chứng thất bại: một hoặc nhiều phép kiểm (A), (B), (D) không đạt!", file=sys.stderr)
        return 1

    print("\n[PASS] Tất cả các phép kiểm (A), (B), (D) đều thành công. Kiểm chứng hoàn tất.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kiểm chứng rebuild known_from theo L2")
    subparsers = parser.add_subparsers(dest="subcommand")

    snap_parser = subparsers.add_parser("snapshot", help="Chụp snapshot_id và row count")
    snap_parser.add_argument("output", nargs="?", default=None, help="Đường dẫn file JSON xuất ra")
    snap_parser.add_argument("-o", "--output-file", dest="output_opt", default=None, help="Đường dẫn file JSON xuất ra")

    parser.add_argument("--before-snapshot", type=str, help="Đường dẫn file JSON chụp trước rebuild")
    parser.add_argument("--after", action="store_true", help="Kiểm chứng trạng thái sau rebuild")
    parser.add_argument("--catalog", type=str, default="default", help="Tên catalog PyIceberg")

    args = parser.parse_args(argv)

    def _get_catalog():
        from pyiceberg.catalog import load_catalog
        return load_catalog(args.catalog)

    if args.subcommand == "snapshot":
        cat = _get_catalog()
        out_path = args.output or args.output_opt
        cmd_snapshot(cat, output_file=out_path)
        return 0

    if args.before_snapshot:
        path = Path(args.before_snapshot)
        if not path.exists():
            print(f"ERROR: Before-snapshot JSON not found: {path}", file=sys.stderr)
            return 1
        cat = _get_catalog()
        return cmd_check(cat, before_snapshot_path=path, after=args.after)

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
