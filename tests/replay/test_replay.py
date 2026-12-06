from __future__ import annotations

import csv
import datetime as dt
import hashlib
import math
from pathlib import Path
from typing import Any
import pytest
import polars as pl
from pyiceberg.expressions import EqualTo, LessThan

from scripts.dev.check_recompute_invariant import (
    check_table_invariant,
    compare_polars_dataframes,
    get_d9_tables,
)
from tests.replay.run_replay import EXCLUDED_RAW_WRITE_TIME_COLUMNS
from tests.replay.scenario import (
    CASE_CALENDAR_GAP_TEN_DAYS,
    CASE_DELISTED_OVER_TEN_YEARS_KEPT,
    CASE_DIVIDEND_POST_SPLIT_D7,
    CASE_FUNDAMENTAL_POST_SPLIT_D7_W,
    CASE_FUNDAMENTAL_RESTATED_FILING,
    CASE_FUNDAMENTAL_SPLIT_REPLAY,
    CASE_RECOMPUTE_SATURDAY_SUSPENDED,
    CASE_RERUN_LATEST_VS_OLD,
    CASE_SPLIT_ANCIENT_SURVIVES,
    CASE_SPLIT_DELAYED_APPLICATION,
    CASE_SPLIT_REPLAY,
    CASE_TICKER_RENAME_DELIVERED,
    CASE_TICKER_RENAME_IRLA,
    CASE_VOLUME_REVISION_OLD_REFUSED,
    CASE_VOLUME_REVISION_RECENT,
    CASE_WEEKEND_HOLIDAY_D7_SESSION,
    RUNS,
    SECURITIES,
)

pytestmark = pytest.mark.replay

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_DIR = REPO_ROOT / "tests" / "replay" / "expected"
FLOAT_TOLERANCE = 1e-9


def _read_expected_csv(filename: str) -> list[dict[str, str]]:
    path = EXPECTED_DIR / filename
    assert path.is_file(), f"File kỳ vọng {path} không tồn tại"
    with path.open("r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _load_polars_table(
    catalog: Any,
    table_name: str,
    snapshot_id: int | None = None,
) -> pl.DataFrame:
    tbl = catalog.load_table(table_name)
    if snapshot_id is not None:
        arrow_table = tbl.scan(snapshot_id=snapshot_id).to_arrow()
    else:
        arrow_table = tbl.scan().to_arrow()
    return pl.from_arrow(arrow_table)


def _assert_val_close(actual: Any, expected: Any, col_name: str = "") -> None:
    if actual is None or expected is None or expected == "":
        assert (actual is None or actual == "") and (expected is None or expected == ""), (
            f"Cột {col_name} lệch null: actual={actual!r}, expected={expected!r}"
        )
        return

    if col_name.endswith(".target_table") or col_name == "target_table":
        act_table = str(actual).split(".")[-1]
        exp_table = str(expected).split(".")[-1]
        assert act_table == exp_table, (
            f"Cột {col_name} lệch giá trị target_table: actual={act_table!r}, expected={exp_table!r}"
        )
        return

    try:
        f_act = float(actual)
        f_exp = float(expected)
        assert math.isclose(f_act, f_exp, rel_tol=FLOAT_TOLERANCE, abs_tol=FLOAT_TOLERANCE), (
            f"Cột {col_name} vượt dung sai 1e-9: actual={f_act}, expected={f_exp}"
        )
        return
    except (ValueError, TypeError):
        pass

    if isinstance(actual, bool) or str(expected).lower() in ("true", "false"):
        assert str(actual).lower() == str(expected).lower(), (
            f"Cột {col_name} lệch bool: actual={actual}, expected={expected}"
        )
        return

    assert str(actual) == str(expected), (
        f"Cột {col_name} lệch giá trị: actual={actual!r}, expected={expected!r}"
    )


def _compute_security_id(permaticker: int) -> str:
    h = hashlib.sha256(f"sharadar:permaticker:{permaticker}".encode("utf-8")).hexdigest()[:15].upper()
    return f"S{h}"


def _build_static_symbol_map() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for sym, info in SECURITIES.items():
        pm = info["permaticker"]
        mapping[sym] = _compute_security_id(pm)
    mapping["FXC_NEW"] = _compute_security_id(900003)
    mapping["FXD_NEW"] = _compute_security_id(900004)
    return mapping


def _build_symbol_to_security_id_map(
    catalog: Any = None,
    ns_prefix: str = "fx",
) -> dict[str, str]:
    if catalog is not None and hasattr(catalog, "_tables"):
        mapping: dict[str, str] = {}
        std_ns = f"{ns_prefix}_std"
        try:
            df_listing = _load_polars_table(catalog, f"{std_ns}.std_ar_listing")
            for r in df_listing.to_dicts():
                sec_id = str(r.get("security_id", ""))
                sym = str(r.get("symbol", ""))
                if sec_id and sym:
                    mapping[sym] = sec_id
        except Exception:
            pass
        try:
            df_ident = _load_polars_table(catalog, f"{std_ns}.std_pd_security_identifier")
            for r in df_ident.to_dicts():
                sec_id = str(r.get("security_id", ""))
                scheme = str(r.get("scheme", ""))
                ident_val = str(r.get("identifier_value", ""))
                if sec_id and ident_val:
                    if scheme in ("ticker", "sharadar_permaticker"):
                        mapping[ident_val] = sec_id
        except Exception:
            pass
        return mapping

    return _build_static_symbol_map()


def _compare_expected_subset(
    df: pl.DataFrame,
    expected_rows: list[dict[str, str]],
    key_cols: list[str],
    symbol_map: dict[str, str] | None = None,
    table_name: str = "",
) -> None:
    assert len(expected_rows) > 0, f"Danh sách kỳ vọng rỗng cho bảng {table_name}"
    df_rows = df.to_dicts()

    df_map = {}
    for r in df_rows:
        k = tuple(str(r.get(c, "")).split(".")[-1] if c == "target_table" else str(r.get(c, "")) for c in key_cols)
        df_map[k] = r

    for orig_exp_row in expected_rows:
        exp_row = dict(orig_exp_row)
        if symbol_map and "security_id" in exp_row:
            sym = exp_row["security_id"]
            if sym in symbol_map:
                exp_row["security_id"] = symbol_map[sym]

        k = tuple(str(exp_row.get(c, "")).split(".")[-1] if c == "target_table" else str(exp_row.get(c, "")) for c in key_cols)
        assert k in df_map, (
            f"Bảng {table_name or 'dữ liệu'}: Không tìm thấy khoá {k} (các cột khoá: {key_cols}) trong bảng dữ liệu."
        )
        actual_row = df_map[k]
        for col, exp_val in exp_row.items():
            assert col in actual_row, (
                f"Bảng {table_name or 'dữ liệu'}: Thiếu cột '{col}' so với kỳ vọng (các cột thực tế: {list(actual_row.keys())})"
            )
            _assert_val_close(actual_row[col], exp_val, col_name=f"{table_name}.{col}" if table_name else col)


def _compare_two_dataframes_with_tolerance(
    df1: pl.DataFrame,
    df2: pl.DataFrame,
    table_name: str,
) -> None:
    assert len(df1) == len(df2), (
        f"Bảng {table_name}: Số dòng giữa stepwise ({len(df1)}) và replay ({len(df2)}) khác nhau!"
    )

    excluded_write_time = EXCLUDED_RAW_WRITE_TIME_COLUMNS
    cols1 = set(df1.columns) - excluded_write_time
    cols2 = set(df2.columns) - excluded_write_time
    assert cols1 == cols2, (
        f"Bảng {table_name}: Tập cột khác nhau sau khi loại write-time columns: {cols1} vs {cols2}"
    )
    cols = sorted(cols1)

    def _normalize_df(df: pl.DataFrame) -> pl.DataFrame:
        exprs = []
        for c in cols:
            if c == "landing_key":
                exprs.append(
                    pl.col(c).cast(pl.Utf8).str.replace(r"/fixture-landing/fx2/", "/fixture-landing/fx/").alias(c)
                )
            elif c == "target_table":
                exprs.append(
                    pl.col(c).cast(pl.Utf8).str.replace(r"^fx2_", "fx_").alias(c)
                )
            else:
                exprs.append(pl.col(c))
        return df.select(exprs)

    df1_norm = _normalize_df(df1)
    df2_norm = _normalize_df(df2)

    key_cols: list[str] | None = None
    if "date" in cols and "security_id" in cols:
        key_cols = ["date", "security_id"]
    elif "date" in cols and "macro" in table_name:
        key_cols = ["date"]

    if key_cols:
        keys1 = set(tuple(r[k] for k in key_cols) for r in df1_norm.select(key_cols).to_dicts())
        keys2 = set(tuple(r[k] for k in key_cols) for r in df2_norm.select(key_cols).to_dicts())
        assert len(keys1) == len(df1_norm), (
            f"Bảng {table_name}: Stepwise có trùng lặp khoá {key_cols} ({len(keys1)} khoá duy nhất / {len(df1_norm)} dòng)"
        )
        assert len(keys2) == len(df2_norm), (
            f"Bảng {table_name}: Replay có trùng lặp khoá {key_cols} ({len(keys2)} khoá duy nhất / {len(df2_norm)} dòng)"
        )
        assert keys1 == keys2, (
            f"Bảng {table_name}: Tập khoá {key_cols} khác nhau giữa stepwise ({len(keys1)}) và replay ({len(keys2)})!\n"
            f"Chỉ có ở stepwise: {list(keys1 - keys2)[:5]}\n"
            f"Chỉ có ở replay: {list(keys2 - keys1)[:5]}"
        )
        df1_sorted = df1_norm.sort(key_cols)
        df2_sorted = df2_norm.sort(key_cols)
    else:
        df1_sorted = df1_norm.sort(cols)
        df2_sorted = df2_norm.sort(cols)

    d1 = df1_sorted.to_dicts()
    d2 = df2_sorted.to_dicts()

    for idx, (r1, r2) in enumerate(zip(d1, d2)):
        for c in cols:
            _assert_val_close(r1[c], r2[c], col_name=f"{table_name}[{idx}].{c}")


def test_a_expected_load_log(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    expected_rows = _read_expected_csv("expected_load_log.csv")
    df = _load_polars_table(catalog, "fx_raw.raw_load_log")

    key_cols = ["run_date", "source", "endpoint"]
    _compare_expected_subset(df, expected_rows, key_cols, table_name="fx_raw.raw_load_log")


def test_a_expected_raw_stocks(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    stepwise_runs = replay_execution["stepwise"]["runs"]

    for k in range(6):
        run_name = f"R{k}"
        snap_id = stepwise_runs[run_name]["snapshots"].get("fx_raw.raw_sharadar_stocks")
        df = _load_polars_table(catalog, "fx_raw.raw_sharadar_stocks", snapshot_id=snap_id)
        expected_rows = _read_expected_csv(f"expected_raw_stocks_R{k}.csv")
        _compare_expected_subset(
            df,
            expected_rows,
            ["permaticker", "date", "valid_from_run"],
            table_name=f"fx_raw.raw_sharadar_stocks_R{k}",
        )


def test_a_expected_raw_tickers(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    stepwise_runs = replay_execution["stepwise"]["runs"]

    for k in [0, 2]:
        run_name = f"R{k}"
        snap_id = stepwise_runs[run_name]["snapshots"].get("fx_raw.raw_sharadar_tickers")
        df = _load_polars_table(catalog, "fx_raw.raw_sharadar_tickers", snapshot_id=snap_id)
        df = df.filter(pl.col("source_table") == "SEP")
        expected_rows = _read_expected_csv(f"expected_raw_tickers_R{k}.csv")
        _compare_expected_subset(
            df,
            expected_rows,
            ["permaticker", "valid_from_run"],
            table_name=f"fx_raw.raw_sharadar_tickers_R{k}",
        )


def test_a_expected_raw_actions(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    stepwise_runs = replay_execution["stepwise"]["runs"]

    for k in range(6):
        run_name = f"R{k}"
        snap_id = stepwise_runs[run_name]["snapshots"].get("fx_raw.raw_sharadar_actions")
        df = _load_polars_table(catalog, "fx_raw.raw_sharadar_actions", snapshot_id=snap_id)
        expected_rows = _read_expected_csv(f"expected_raw_actions_R{k}.csv")
        _compare_expected_subset(
            df,
            expected_rows,
            ["permaticker", "date", "action", "contraname", "valid_from_run"],
            table_name=f"fx_raw.raw_sharadar_actions_R{k}",
        )


def test_a_expected_raw_fundamentals(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    stepwise_runs = replay_execution["stepwise"]["runs"]

    for k in range(3):
        run_name = f"R{k}"
        snap_id = stepwise_runs[run_name]["snapshots"].get("fx_raw.raw_sharadar_fundamentals")
        df = _load_polars_table(catalog, "fx_raw.raw_sharadar_fundamentals", snapshot_id=snap_id)
        expected_rows = _read_expected_csv(f"expected_raw_fundamentals_R{k}.csv")
        _compare_expected_subset(
            df,
            expected_rows,
            ["permaticker", "dimension", "date", "reportperiod", "valid_from_run"],
            table_name=f"fx_raw.raw_sharadar_fundamentals_R{k}",
        )


def test_a_expected_standardize(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    stepwise_runs = replay_execution["stepwise"]["runs"]
    r5_snaps = stepwise_runs["R5"]["snapshots"]
    symbol_map = _build_static_symbol_map()

    df_price = _load_polars_table(catalog, "fx_std.std_tx_daily_price_bar", snapshot_id=r5_snaps.get("fx_std.std_tx_daily_price_bar"))
    _compare_expected_subset(
        df_price,
        _read_expected_csv("expected_std_tx_daily_price_bar.csv"),
        ["security_id", "trade_date", "known_from"],
        symbol_map=symbol_map,
        table_name="fx_std.std_tx_daily_price_bar",
    )

    df_sec = _load_polars_table(catalog, "fx_std.std_pd_security", snapshot_id=r5_snaps.get("fx_std.std_pd_security"))
    expected_sec_rows = [
        {k: v for k, v in r.items() if k != "symbol"}
        for r in _read_expected_csv("expected_std_pd_security.csv")
    ]
    _compare_expected_subset(
        df_sec,
        expected_sec_rows,
        ["security_id"],
        symbol_map=symbol_map,
        table_name="fx_std.std_pd_security",
    )

    df_split = _load_polars_table(catalog, "fx_std.std_ev_stock_split", snapshot_id=r5_snaps.get("fx_std.std_ev_stock_split"))
    _compare_expected_subset(
        df_split,
        _read_expected_csv("expected_std_ev_stock_split.csv"),
        ["security_id", "split_effective_date", "known_from"],
        symbol_map=symbol_map,
        table_name="fx_std.std_ev_stock_split",
    )

    df_div = _load_polars_table(catalog, "fx_std.std_ev_cash_dividend", snapshot_id=r5_snaps.get("fx_std.std_ev_cash_dividend"))
    _compare_expected_subset(
        df_div,
        _read_expected_csv("expected_std_ev_cash_dividend.csv"),
        ["security_id", "ex_dividend_date", "known_from"],
        symbol_map=symbol_map,
        table_name="fx_std.std_ev_cash_dividend",
    )


def test_a_expected_marts(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    stepwise_runs = replay_execution["stepwise"]["runs"]
    r5_snaps = stepwise_runs["R5"]["snapshots"]
    symbol_map = _build_static_symbol_map()

    df_price = _load_polars_table(catalog, "fx_cur.curated_fields_price_daily", snapshot_id=r5_snaps.get("fx_cur.curated_fields_price_daily"))
    df_fund = _load_polars_table(catalog, "fx_cur.curated_fields_fundamental_daily", snapshot_id=r5_snaps.get("fx_cur.curated_fields_fundamental_daily"))
    df_alpha = df_price.join(df_fund.select(["date", "security_id", "eps_basic"]), on=["date", "security_id"], how="left")
    _compare_expected_subset(
        df_alpha,
        _read_expected_csv("expected_mart_alpha_fields.csv"),
        ["security_id", "date"],
        symbol_map=symbol_map,
        table_name="fx_cur.curated_fields_price_daily+fundamental",
    )

    df_univ = _load_polars_table(catalog, "fx_cur.curated_universe_membership", snapshot_id=r5_snaps.get("fx_cur.curated_universe_membership"))
    _compare_expected_subset(
        df_univ,
        _read_expected_csv("expected_mart_universe_membership.csv"),
        ["security_id", "date"],
        symbol_map=symbol_map,
        table_name="fx_cur.curated_universe_membership",
    )


def test_b_invariant_i2_stepwise_vs_replay(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]

    tables_to_compare = [
        ("fx_raw.raw_sharadar_stocks", "fx2_raw.raw_sharadar_stocks"),
        ("fx_raw.raw_sharadar_tickers", "fx2_raw.raw_sharadar_tickers"),
        ("fx_raw.raw_sharadar_actions", "fx2_raw.raw_sharadar_actions"),
        ("fx_raw.raw_sharadar_fundamentals", "fx2_raw.raw_sharadar_fundamentals"),
        ("fx_raw.raw_sharadar_daily", "fx2_raw.raw_sharadar_daily"),
        ("fx_raw.raw_alpaca_daily_bars", "fx2_raw.raw_alpaca_daily_bars"),
        ("fx_raw.raw_fred_series_observations", "fx2_raw.raw_fred_series_observations"),
        ("fx_std.std_tx_daily_price_bar", "fx2_std.std_tx_daily_price_bar"),
        ("fx_std.std_pd_security", "fx2_std.std_pd_security"),
        ("fx_std.std_ev_stock_split", "fx2_std.std_ev_stock_split"),
        ("fx_std.std_ev_cash_dividend", "fx2_std.std_ev_cash_dividend"),
        ("fx_std.std_cm_session_calendar", "fx2_std.std_cm_session_calendar"),
        ("fx_cur.curated_fields_price_daily", "fx2_cur.curated_fields_price_daily"),
        ("fx_cur.curated_fields_vwap_daily", "fx2_cur.curated_fields_vwap_daily"),
        ("fx_cur.curated_fields_fundamental_daily", "fx2_cur.curated_fields_fundamental_daily"),
        ("fx_cur.curated_fields_group_daily", "fx2_cur.curated_fields_group_daily"),
        ("fx_cur.curated_fields_ratios_daily", "fx2_cur.curated_fields_ratios_daily"),
        ("fx_cur.curated_macro_daily", "fx2_cur.curated_macro_daily"),
        ("fx_cur.curated_universe_membership", "fx2_cur.curated_universe_membership"),
        ("fx_cur.curated_fact_daily_price", "fx2_cur.curated_fact_daily_price"),
        ("fx_cur.curated_fact_alpaca_daily_bar", "fx2_cur.curated_fact_alpaca_daily_bar"),
        ("fx_cur.curated_fact_valuation_metric", "fx2_cur.curated_fact_valuation_metric"),
    ]

    for tbl_fx, tbl_fx2 in tables_to_compare:
        df1 = _load_polars_table(catalog, tbl_fx)
        df2 = _load_polars_table(catalog, tbl_fx2)
        if tbl_fx.startswith("fx_cur.") and "symbol" in df1.columns:
            df1, df2 = df1.drop("symbol"), df2.drop("symbol")
        _compare_two_dataframes_with_tolerance(df1, df2, table_name=tbl_fx)


def test_c_invariant_i3_d9_recompute(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    stepwise_runs = replay_execution["stepwise"]["runs"]
    d9_tables = get_d9_tables()

    for k in range(5):
        run_curr = f"R{k}"
        run_next = f"R{k+1}"

        gate = stepwise_runs[run_next].get("gate", {})
        recompute_from = (
            gate.get("curated_vars", {}).get("recompute_from")
            or (stepwise_runs[run_next]["plan"].get("recompute_from") if stepwise_runs[run_next].get("plan") else None)
        )
        if not recompute_from:
            continue

        for t_name in d9_tables:
            full_name = f"fx_cur.{t_name}"

            cap_before = stepwise_runs[run_curr].get("captures", {}).get(full_name)
            cap_after = stepwise_runs[run_next].get("captures", {}).get(full_name)
            p_before = Path(cap_before) if cap_before else None
            p_after = Path(cap_after) if cap_after else None
            if p_before and not p_before.is_file():
                alt = Path("tests/replay/_landing/captures") / run_curr / f"{full_name}.parquet"
                if alt.is_file():
                    p_before = alt
            if p_after and not p_after.is_file():
                alt = Path("tests/replay/_landing/captures") / run_next / f"{full_name}.parquet"
                if alt.is_file():
                    p_after = alt

            if p_before and p_after and p_before.is_file() and p_after.is_file():
                df_before = pl.read_parquet(p_before)
                df_after = pl.read_parquet(p_after)
                res = compare_polars_dataframes(
                    df_before=df_before,
                    df_after=df_after,
                    recompute_from=recompute_from,
                )
            else:
                snap_before = stepwise_runs[run_curr]["snapshots"].get(full_name)
                snap_after = stepwise_runs[run_next]["snapshots"].get(full_name)

                if snap_before is None or snap_after is None:
                    continue

                tbl = catalog.load_table(full_name)
                res = check_table_invariant(
                    table=tbl,
                    table_name=full_name,
                    before_snapshot_id=snap_before,
                    after_snapshot_id=snap_after,
                    recompute_from=recompute_from,
                )

            assert res["only_before"] == 0, (
                f"I3 vi phạm trên {full_name} giữa {run_curr} và {run_next}: "
                f"only_before={res['only_before']} dòng (recompute_from={recompute_from})"
            )
            assert res["only_after"] == 0, (
                f"I3 vi phạm trên {full_name} giữa {run_curr} và {run_next}: "
                f"only_after={res['only_after']} dòng (recompute_from={recompute_from})"
            )


def test_d_invariant_i10_raw_as_of(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    stepwise_runs = replay_execution["stepwise"]["runs"]

    d_r2 = dt.date.fromisoformat(RUNS[2].run_date)

    snap_r2 = stepwise_runs["R2"]["snapshots"]["fx_raw.raw_sharadar_stocks"]
    snap_r5 = stepwise_runs["R5"]["snapshots"]["fx_raw.raw_sharadar_stocks"]

    tbl = catalog.load_table("fx_raw.raw_sharadar_stocks")

    df_r2 = pl.from_arrow(tbl.scan(snapshot_id=snap_r2).to_arrow())
    df_r2_asof = df_r2.filter(
        (pl.col("valid_from_run") <= d_r2)
        & (pl.col("valid_to_run").is_null() | (pl.col("valid_to_run") > d_r2))
    )

    df_r5 = pl.from_arrow(tbl.scan(snapshot_id=snap_r5).to_arrow())
    df_r5_asof = df_r5.filter(
        (pl.col("valid_from_run") <= d_r2)
        & (pl.col("valid_to_run").is_null() | (pl.col("valid_to_run") > d_r2))
    )

    _compare_two_dataframes_with_tolerance(df_r2_asof, df_r5_asof, table_name="fx_raw.raw_sharadar_stocks_asof_R2")


def test_invariant_i1_idempotence(replay_execution: dict[str, Any]) -> None:
    special = replay_execution["stepwise"]["runs"]["R5"]["special_cases"]
    assert special.get("rerun_decisions", {}).get("rerun_r5") == "PASSED"


def test_invariant_i4_rows_refused_counts(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    df = _load_polars_table(catalog, "fx_raw.raw_load_log")

    d_r3 = dt.date.fromisoformat("2026-11-22")
    d_r4 = dt.date.fromisoformat("2026-11-25")

    r3_stocks = df.filter((pl.col("run_date") == d_r3) & (pl.col("endpoint") == "stocks"))
    assert r3_stocks.select("rows_refused").item() == 1

    r3_actions = df.filter((pl.col("run_date") == d_r3) & (pl.col("endpoint") == "actions"))
    assert r3_actions.select("rows_refused").item() == 1

    r4_stocks = df.filter(
        (pl.col("run_date") == d_r4)
        & (pl.col("endpoint") == "stocks")
        & (pl.col("mode") == "incremental")
    )
    assert r4_stocks.select("rows_refused").item() == 1


def test_invariant_i5_ticker_rename_single_identity(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    df_listing = _load_polars_table(catalog, "fx_std.std_ar_listing")

    rows = df_listing.filter(pl.col("symbol").is_in(["FXC", "FXC_NEW"])).to_dicts()
    assert len(rows) > 0
    distinct_sec_ids = {r["security_id"] for r in rows}
    assert len(distinct_sec_ids) == 1

    current_rows = [
        r for r in rows
        if r.get("valid_to") is None or str(r.get("valid_to", "")).strip() in ("", "None")
    ]
    assert len(current_rows) == 1
    assert current_rows[0]["symbol"] == "FXC_NEW"


def test_invariant_i6_split_replay_standardize_stability(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    stepwise_runs = replay_execution["stepwise"]["runs"]

    d_target = dt.date.fromisoformat("2026-10-30")

    cap_raw = stepwise_runs["R1"].get("captures", {}).get("fx_raw.raw_sharadar_stocks")
    p_raw = Path(cap_raw) if cap_raw else None
    if p_raw and not p_raw.is_file():
        alt = Path("tests/replay/_landing/captures/R1/fx_raw.raw_sharadar_stocks.parquet")
        if alt.is_file():
            p_raw = alt
    if p_raw and p_raw.is_file():
        df_raw = pl.read_parquet(p_raw)
    else:
        df_raw = _load_polars_table(catalog, "fx_raw.raw_sharadar_stocks", snapshot_id=stepwise_runs["R1"]["snapshots"]["fx_raw.raw_sharadar_stocks"])
    fxa_versions = df_raw.filter((pl.col("permaticker") == 900001) & (pl.col("date") == d_target)).to_dicts()
    assert len(fxa_versions) == 2

    cap_std = stepwise_runs["R1"].get("captures", {}).get("fx_std.std_tx_daily_price_bar")
    p_std = Path(cap_std) if cap_std else None
    if p_std and not p_std.is_file():
        alt = Path("tests/replay/_landing/captures/R1/fx_std.std_tx_daily_price_bar.parquet")
        if alt.is_file():
            p_std = alt
    if p_std and p_std.is_file():
        df_std = pl.read_parquet(p_std)
    else:
        df_std = _load_polars_table(catalog, "fx_std.std_tx_daily_price_bar", snapshot_id=stepwise_runs["R1"]["snapshots"]["fx_std.std_tx_daily_price_bar"])
    symbol_map = _build_static_symbol_map()
    fxa_sec_id = symbol_map.get("FXA", "FXA")
    fxa_std = df_std.filter((pl.col("security_id") == fxa_sec_id) & (pl.col("trade_date") == d_target)).to_dicts()
    assert len(fxa_std) == 1
    assert fxa_std[0]["raw_close"] == 100.0


def test_invariant_i7_monotonic_universe_scope(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    df_interval = _load_polars_table(catalog, "fx_cur.__universe_candidate_interval")
    fxg_id = _build_static_symbol_map().get("FXG")

    fxg_rows = df_interval.filter(pl.col("security_id") == fxg_id).to_dicts()
    assert len(fxg_rows) == 1
    assert fxg_rows[0]["candidate_to"] == dt.date(2026, 11, 16)

    df_member = _load_polars_table(catalog, "fx_cur.curated_universe_membership")
    fxg_member = df_member.filter(
        (pl.col("security_id") == fxg_id) & (pl.col("date") >= dt.date(2026, 11, 16))
    ).to_dicts()
    assert len(fxg_member) == 0


def test_case_19_correction_landing_applied(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    stepwise_runs = replay_execution["stepwise"]["runs"]

    r4_special = stepwise_runs["R4"].get("special_cases", {})
    assert r4_special.get("correction_applied") is True

    df_log = _load_polars_table(catalog, "fx_raw.raw_load_log")
    corr_modes = df_log.filter(pl.col("mode").str.contains("correction")).to_dicts()
    assert len(corr_modes) == 0


def test_case_23_nano_universe_transition(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]
    nano_id = _build_static_symbol_map().get("NANO")

    df_price = _load_polars_table(catalog, "fx_std.std_tx_daily_price_bar")
    nano_r0_price = df_price.filter(
        (pl.col("security_id") == nano_id) & (pl.col("trade_date") == dt.date(2026, 11, 6))
    ).to_dicts()
    assert len(nano_r0_price) >= 1

    df_interval = _load_polars_table(catalog, "fx_cur.__universe_candidate_interval")
    nano_interval = df_interval.filter(pl.col("security_id") == nano_id).to_dicts()
    assert len(nano_interval) == 1
    assert nano_interval[0]["candidate_from"] == dt.date(2026, 11, 12)

    df_member = _load_polars_table(catalog, "fx_cur.curated_universe_membership")
    nano_pre_r2 = df_member.filter(
        (pl.col("security_id") == nano_id) & (pl.col("date") == dt.date(2026, 11, 6))
    ).to_dicts()
    assert len(nano_pre_r2) == 0

    nano_post_r2 = df_member.filter(
        (pl.col("security_id") == nano_id) & (pl.col("date") == dt.date(2026, 11, 20))
    ).to_dicts()
    assert len(nano_post_r2) == 1
    assert nano_post_r2[0]["in_top3000"] is True

    df_alpha = _load_polars_table(catalog, "fx_cur.curated_fields_price_daily")
    nano_alpha = df_alpha.filter(
        (pl.col("security_id") == nano_id) & (pl.col("date") == dt.date(2026, 11, 20))
    ).to_dicts()
    assert len(nano_alpha) == 1
    assert nano_alpha[0]["adv20"] is not None


def test_case_24_spy_benchmark(replay_execution: dict[str, Any]) -> None:
    catalog = replay_execution["catalog"]

    df_funds = _load_polars_table(catalog, "fx_raw.raw_sharadar_funds")
    spy_rows = df_funds.filter(pl.col("permaticker") == 118691).to_dicts()
    assert len(spy_rows) > 0

    df_log = _load_polars_table(catalog, "fx_raw.raw_load_log")
    funds_logs = df_log.filter(
        (pl.col("source") == "sharadar") & (pl.col("endpoint") == "funds")
    ).to_dicts()
    assert len(funds_logs) == 6
