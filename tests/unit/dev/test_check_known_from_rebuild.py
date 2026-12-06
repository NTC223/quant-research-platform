from __future__ import annotations

from datetime import date
from pathlib import Path
import sys
from typing import Any

import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[3]
PACKAGES_DIR = ROOT / "packages"
if str(PACKAGES_DIR) not in sys.path:
    sys.path.insert(0, str(PACKAGES_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.publication_calendar import SessionCalendar
from scripts.dev.check_known_from_rebuild import (
    cmd_check,
    compute_expected_known_from,
    load_macro_series_metadata,
    report_known_from_changes,
    simulate_macro_collision_dedupe,
    verify_curated_macro_daily,
    verify_macro_observations,
    verify_time_travel_tables,
    main,
)


@pytest.fixture(scope="module")
def calendar() -> SessionCalendar:
    seed_path = ROOT / "analytics" / "dbt" / "seeds" / "seed_market_calendar.csv"
    return SessionCalendar.from_seed(seed_path)


@pytest.fixture(scope="module")
def series_metadata() -> dict[str, dict[str, Any]]:
    return load_macro_series_metadata()


def test_oracle_cases(calendar: SessionCalendar, series_metadata: dict[str, dict[str, Any]]) -> None:
    kf_dgs10 = compute_expected_known_from(
        series_id="DGS10",
        observation_date=date(2024, 10, 11),
        vintage_date=date(2024, 10, 11),
        version_number=1,
        cal=calendar,
        series_meta=series_metadata,
    )
    assert kf_dgs10 == date(2024, 10, 15)

    kf_sofr = compute_expected_known_from(
        series_id="SOFR",
        observation_date=date(2024, 10, 11),
        vintage_date=date(2024, 10, 11),
        version_number=1,
        cal=calendar,
        series_meta=series_metadata,
    )
    assert kf_sofr == date(2024, 10, 14)

    kf_sp500 = compute_expected_known_from(
        series_id="SP500",
        observation_date=date(2026, 10, 13),
        vintage_date=date(2026, 10, 13),
        version_number=1,
        cal=calendar,
        series_meta=series_metadata,
    )
    assert kf_sp500 == date(2026, 10, 13)

    kf_vix = compute_expected_known_from(
        series_id="VIXCLS",
        observation_date=date(2026, 10, 13),
        vintage_date=date(2026, 10, 13),
        version_number=1,
        cal=calendar,
        series_meta=series_metadata,
    )
    assert kf_vix == date(2026, 10, 14)

    kf_icsa_v1 = compute_expected_known_from(
        series_id="ICSA",
        observation_date=date(2026, 10, 10),
        vintage_date=date(2026, 10, 15),
        version_number=1,
        cal=calendar,
        series_meta=series_metadata,
    )
    assert kf_icsa_v1 == date(2026, 10, 14)

    kf_icsa_v2 = compute_expected_known_from(
        series_id="ICSA",
        observation_date=date(2026, 10, 10),
        vintage_date=date(2026, 10, 22),
        version_number=2,
        cal=calendar,
        series_meta=series_metadata,
    )
    assert kf_icsa_v2 == date(2026, 10, 22)


def test_verify_macro_observations_oracle_df(
    calendar: SessionCalendar,
    series_metadata: dict[str, dict[str, Any]],
) -> None:
    data = [
        {"series_id": "DGS10", "observation_date": date(2024, 10, 11), "vintage_date": date(2024, 10, 11), "known_from": date(2024, 10, 15)},
        {"series_id": "SOFR", "observation_date": date(2024, 10, 11), "vintage_date": date(2024, 10, 11), "known_from": date(2024, 10, 14)},
        {"series_id": "SP500", "observation_date": date(2026, 10, 13), "vintage_date": date(2026, 10, 13), "known_from": date(2026, 10, 13)},
        {"series_id": "VIXCLS", "observation_date": date(2026, 10, 13), "vintage_date": date(2026, 10, 13), "known_from": date(2026, 10, 14)},
        {"series_id": "ICSA", "observation_date": date(2026, 10, 10), "vintage_date": date(2026, 10, 15), "known_from": date(2026, 10, 14)},
        {"series_id": "ICSA", "observation_date": date(2026, 10, 10), "vintage_date": date(2026, 10, 22), "known_from": date(2026, 10, 22)},
    ]
    df = pl.DataFrame(data)
    is_valid, mismatches = verify_macro_observations(df, cal=calendar, series_meta=series_metadata)
    assert is_valid is True
    assert len(mismatches) == 0


def test_verify_macro_observations_detects_mismatch(
    calendar: SessionCalendar,
    series_metadata: dict[str, dict[str, Any]],
) -> None:
    data = [
        {"series_id": "DGS10", "observation_date": date(2024, 10, 11), "vintage_date": date(2024, 10, 11), "known_from": date(2024, 10, 14)},
        {"series_id": "SP500", "observation_date": date(2026, 10, 13), "vintage_date": date(2026, 10, 13), "known_from": date(2026, 10, 13)},
    ]
    df = pl.DataFrame(data)
    is_valid, mismatches = verify_macro_observations(df, cal=calendar, series_meta=series_metadata)
    assert is_valid is False
    assert len(mismatches) == 1
    mismatch_row = mismatches.to_dicts()[0]
    assert mismatch_row["series_id"] == "DGS10"
    assert mismatch_row["known_from"] == date(2024, 10, 14)
    assert mismatch_row["expected_known_from"] == date(2024, 10, 15)


def test_verify_macro_observations_known_from_null(
    calendar: SessionCalendar,
    series_metadata: dict[str, dict[str, Any]],
) -> None:
    data = [
        {"series_id": "DGS10", "observation_date": date(2024, 10, 11), "vintage_date": date(2024, 10, 11), "known_from": None},
        {"series_id": "SP500", "observation_date": date(2026, 10, 13), "vintage_date": date(2026, 10, 13), "known_from": date(2026, 10, 13)},
    ]
    df = pl.DataFrame(data)
    is_valid, mismatches = verify_macro_observations(df, cal=calendar, series_meta=series_metadata)
    assert is_valid is False
    assert len(mismatches) == 1
    row = mismatches.to_dicts()[0]
    assert row["series_id"] == "DGS10"
    assert row["known_from"] is None
    assert row["expected_known_from"] == date(2024, 10, 15)


def test_verify_macro_observations_two_rows_same_expected_one_wrong(
    calendar: SessionCalendar,
    series_metadata: dict[str, dict[str, Any]],
) -> None:
    data = [
        {"series_id": "DGS10", "observation_date": date(2024, 10, 11), "vintage_date": date(2024, 10, 11), "source_run_date": date(2024, 10, 11), "known_from": date(2024, 10, 15)},
        {"series_id": "DGS10", "observation_date": date(2024, 10, 11), "vintage_date": date(2024, 10, 11), "source_run_date": date(2024, 10, 12), "known_from": date(2024, 10, 14)},
    ]
    df = pl.DataFrame(data)
    is_valid, mismatches = verify_macro_observations(df, cal=calendar, series_meta=series_metadata)
    assert is_valid is False
    assert len(mismatches) == 1
    mismatch_row = mismatches.to_dicts()[0]
    assert mismatch_row["known_from"] == date(2024, 10, 14)
    assert mismatch_row["expected_known_from"] == date(2024, 10, 15)


def test_verify_macro_observations_collision_dedupe(
    calendar: SessionCalendar,
    series_metadata: dict[str, dict[str, Any]],
) -> None:
    raw_data = [
        {"series_id": "ICSA", "observation_date": date(2026, 10, 10), "vintage_date": date(2026, 10, 17), "known_from": date(2026, 10, 16)},
        {"series_id": "ICSA", "observation_date": date(2026, 10, 10), "vintage_date": date(2026, 10, 18), "known_from": date(2026, 10, 16)},
    ]
    raw_df = pl.DataFrame(raw_data)

    is_valid_raw, mismatches_raw = verify_macro_observations(raw_df, cal=calendar, series_meta=series_metadata)
    assert is_valid_raw is False
    assert len(mismatches_raw) == 2

    deduped_df = simulate_macro_collision_dedupe(raw_df)
    assert len(deduped_df) == 1
    assert deduped_df["vintage_date"][0] == date(2026, 10, 18)

    is_valid_clean, mismatches_clean = verify_macro_observations(deduped_df, cal=calendar, series_meta=series_metadata)
    assert is_valid_clean is True
    assert len(mismatches_clean) == 0


def test_revisable_first_vintage_assumed_lag(
    calendar: SessionCalendar,
    series_metadata: dict[str, dict[str, Any]],
) -> None:
    obs_d = date(2010, 1, 1)
    vintage_d = date(2014, 9, 26)
    kf = compute_expected_known_from(
        series_id="A191RL1Q225SBEA",
        observation_date=obs_d,
        vintage_date=vintage_d,
        version_number=1,
        cal=calendar,
        series_meta=series_metadata,
    )
    assert kf == date(2010, 4, 30)


def test_verify_curated_macro_daily_success(
    series_metadata: dict[str, dict[str, Any]],
) -> None:
    test_meta = {k: series_metadata[k] for k in ["DGS10", "SP500"]}
    df_std = pl.DataFrame(
        [
            {"series_id": "DGS10", "observation_date": date(2026, 10, 12), "known_from": date(2026, 10, 13), "observation_value": 4.12},
            {"series_id": "DGS10", "observation_date": date(2026, 10, 13), "known_from": date(2026, 10, 14), "observation_value": 4.15},
            {"series_id": "SP500", "observation_date": date(2026, 10, 13), "known_from": date(2026, 10, 13), "observation_value": 5815.0},
        ]
    )

    df_curated = pl.DataFrame(
        [
            {"date": date(2026, 10, 12), "yield_10y": None, "sp500_index": None},
            {"date": date(2026, 10, 13), "yield_10y": 4.12, "sp500_index": 5815.0},
            {"date": date(2026, 10, 14), "yield_10y": 4.15, "sp500_index": 5815.0},
        ]
    )

    is_valid, mismatches = verify_curated_macro_daily(df_curated, df_std, series_meta=test_meta)
    assert is_valid is True
    assert len(mismatches) == 0


def test_verify_curated_macro_daily_detects_mismatch(
    series_metadata: dict[str, dict[str, Any]],
) -> None:
    test_meta = {"DGS10": series_metadata["DGS10"]}
    df_std = pl.DataFrame(
        [
            {"series_id": "DGS10", "observation_date": date(2026, 10, 13), "known_from": date(2026, 10, 14), "observation_value": 4.15},
        ]
    )

    df_curated = pl.DataFrame(
        [
            {"date": date(2026, 10, 14), "yield_10y": 4.20},
        ]
    )

    is_valid, mismatches = verify_curated_macro_daily(df_curated, df_std, series_meta=test_meta)
    assert is_valid is False
    assert len(mismatches) == 1
    row = mismatches.to_dicts()[0]
    assert row["series_id"] == "DGS10"
    assert row["field_name"] == "yield_10y"
    assert row["actual_value"] == 4.20
    assert row["expected_value"] == 4.15


def test_verify_curated_macro_daily_staleness_90_days(
    series_metadata: dict[str, dict[str, Any]],
) -> None:
    test_meta = {"DGS10": series_metadata["DGS10"]}
    df_std = pl.DataFrame(
        [
            {"series_id": "DGS10", "observation_date": date(2026, 1, 1), "known_from": date(2026, 1, 2), "observation_value": 4.00},
        ]
    )

    df_curated = pl.DataFrame(
        [
            {"date": date(2026, 4, 10), "yield_10y": 4.00},
        ]
    )

    is_valid, mismatches = verify_curated_macro_daily(df_curated, df_std, series_meta=test_meta)
    assert is_valid is False
    assert len(mismatches) == 1
    assert mismatches.to_dicts()[0]["expected_value"] is None


def test_verify_curated_macro_daily_missing_column(
    series_metadata: dict[str, dict[str, Any]],
) -> None:
    test_meta = {"DGS10": series_metadata["DGS10"], "SP500": series_metadata["SP500"]}
    df_std = pl.DataFrame(
        [
            {"series_id": "DGS10", "observation_date": date(2026, 10, 13), "known_from": date(2026, 10, 14), "observation_value": 4.15},
            {"series_id": "SP500", "observation_date": date(2026, 10, 13), "known_from": date(2026, 10, 13), "observation_value": 5815.0},
        ]
    )

    df_curated = pl.DataFrame(
        [
            {"date": date(2026, 10, 14), "yield_10y": 4.15},
        ]
    )

    is_valid, mismatches = verify_curated_macro_daily(df_curated, df_std, series_meta=test_meta)
    assert is_valid is False
    assert len(mismatches) == 1
    row = mismatches.to_dicts()[0]
    assert row["series_id"] == "SP500"
    assert row["field_name"] == "sp500_index"
    assert row["date"] is None


def test_report_known_from_changes(
    series_metadata: dict[str, dict[str, Any]],
) -> None:
    df_old = pl.DataFrame(
        [
            {"series_id": "DGS10", "observation_date": date(2024, 10, 11), "vintage_date": date(2024, 10, 11), "known_from": date(2024, 10, 14)},
            {"series_id": "SP500", "observation_date": date(2026, 10, 13), "vintage_date": date(2026, 10, 13), "known_from": date(2026, 10, 14)},
            {"series_id": "SOFR", "observation_date": date(2024, 10, 11), "vintage_date": date(2024, 10, 11), "known_from": date(2024, 10, 14)},
        ]
    )
    df_new = pl.DataFrame(
        [
            {"series_id": "DGS10", "observation_date": date(2024, 10, 11), "vintage_date": date(2024, 10, 11), "known_from": date(2024, 10, 15)},
            {"series_id": "SP500", "observation_date": date(2026, 10, 13), "vintage_date": date(2026, 10, 13), "known_from": date(2026, 10, 13)},
            {"series_id": "SOFR", "observation_date": date(2024, 10, 11), "vintage_date": date(2024, 10, 11), "known_from": date(2024, 10, 14)},
        ]
    )
    summary = report_known_from_changes(df_old, df_new, series_meta=series_metadata)
    assert len(summary) == 2
    sids = summary["series_id"].to_list()
    assert "DGS10" in sids
    assert "SP500" in sids
    assert "SOFR" not in sids


class MockIcebergTable:
    def __init__(self, name: str, row_count: int | None = None, df: pl.DataFrame | None = None) -> None:
        import pyarrow as pa
        self.name = name
        if df is not None:
            self.arrow_table = df.to_arrow()
            self.row_count = len(df)
        else:
            self.row_count = row_count if row_count is not None else 0
            self.arrow_table = pa.Table.from_arrays([pa.array(range(self.row_count))], names=["dummy_col"])

    class _Schema:
        def __init__(self, col_names: list[str]) -> None:
            class _Field:
                def __init__(self, n: str) -> None:
                    self.name = n
            self.fields = [_Field(n) for n in col_names]

    def schema(self):
        return self._Schema(self.arrow_table.column_names)

    def scan(self, snapshot_id: int | None = None, selected_fields: list[str] | None = None):
        import pyarrow as pa
        t = self.arrow_table
        if selected_fields:
            existing = [f for f in selected_fields if f in t.column_names]
            t = t.select(existing)

        class _Scan:
            def __init__(self, tbl: pa.Table, rows: int):
                self.tbl = tbl
                self.rows = rows

            def to_arrow(self):
                return self.tbl

            def to_arrow_batch_reader(self):
                return self.tbl.to_batches()

        return _Scan(t, self.row_count)


class MockCatalog:
    def __init__(self, tables: dict[str, Any]) -> None:
        self.tables: dict[str, MockIcebergTable] = {}
        for name, val in tables.items():
            if isinstance(val, MockIcebergTable):
                self.tables[name] = val
            elif isinstance(val, int):
                self.tables[name] = MockIcebergTable(name, row_count=val)
            elif isinstance(val, pl.DataFrame):
                self.tables[name] = MockIcebergTable(name, df=val)
            else:
                raise TypeError(f"Unsupported table type: {type(val)}")

    def load_table(self, name: str):
        if name in self.tables:
            return self.tables[name]
        raise ValueError(f"Table not found: {name}")


def test_verify_time_travel_tables_mock() -> None:
    catalog = MockCatalog(
        {
            "curated.curated_macro_daily": 3668,
            "curated.curated_fields_price_daily": 10000,
        }
    )

    before_data = {
        "curated.curated_macro_daily": {"snapshot_id": 12345, "rows": 3668},
        "curated.curated_fields_price_daily": {"snapshot_id": 67890, "rows": 10000},
    }

    ok, errors = verify_time_travel_tables(catalog, before_data)
    assert ok is True
    assert len(errors) == 0

    before_data_mismatch = {
        "curated.curated_macro_daily": {"snapshot_id": 12345, "rows": 9999},
    }
    ok2, errors2 = verify_time_travel_tables(catalog, before_data_mismatch)
    assert ok2 is False
    assert len(errors2) == 1
    assert "9999" in errors2[0]


@pytest.fixture
def valid_cmd_check_setup(series_metadata: dict[str, dict[str, Any]], tmp_path: Path):
    import json
    macro_cols = sorted(list({m["field_name"] for m in series_metadata.values()}))

    std_df = pl.DataFrame(
        [
            {
                "series_id": "DGS10",
                "observation_date": date(2024, 10, 11),
                "vintage_date": date(2024, 10, 11),
                "source_run_date": date(2024, 10, 11),
                "known_from": date(2024, 10, 15),
                "observation_value": 4.10,
            }
        ]
    )

    cur_data: dict[str, list[Any]] = {"date": [date(2024, 10, 15)]}
    for col in macro_cols:
        cur_data[col] = [4.10 if col == "yield_10y" else None]
    cur_df = pl.DataFrame(cur_data)

    before_data = {
        "standardize.std_cm_macro_observation": {"snapshot_id": 101, "rows": 1},
        "curated.curated_macro_daily": {"snapshot_id": 201, "rows": 1},
    }
    snap_path = tmp_path / "before_snapshot.json"
    snap_path.write_text(json.dumps(before_data), encoding="utf-8")

    return std_df, cur_df, snap_path


def test_cmd_check_exit_code_0_on_success(valid_cmd_check_setup) -> None:
    std_df, cur_df, snap_path = valid_cmd_check_setup
    cat = MockCatalog({
        "standardize.std_cm_macro_observation": std_df,
        "curated.curated_macro_daily": cur_df,
    })
    code = cmd_check(cat, snap_path, after=True)
    assert code == 0


def test_cmd_check_exit_code_1_on_time_travel_failure(valid_cmd_check_setup, tmp_path: Path) -> None:
    import json
    std_df, cur_df, _ = valid_cmd_check_setup
    bad_snap_path = tmp_path / "bad_d_snapshot.json"
    bad_snap_path.write_text(json.dumps({
        "curated.curated_macro_daily": {"snapshot_id": 201, "rows": 999},
    }), encoding="utf-8")
    cat = MockCatalog({
        "standardize.std_cm_macro_observation": std_df,
        "curated.curated_macro_daily": cur_df,
    })
    code = cmd_check(cat, bad_snap_path, after=True)
    assert code == 1


def test_cmd_check_exit_code_1_on_std_mismatch(valid_cmd_check_setup) -> None:
    std_df, cur_df, snap_path = valid_cmd_check_setup
    std_df_null = std_df.with_columns(pl.lit(None, dtype=pl.Date).alias("known_from"))
    cat = MockCatalog({
        "standardize.std_cm_macro_observation": std_df_null,
        "curated.curated_macro_daily": cur_df,
    })
    code = cmd_check(cat, snap_path, after=True)
    assert code == 1


def test_cmd_check_exit_code_1_on_curated_missing_column(valid_cmd_check_setup) -> None:
    std_df, cur_df, snap_path = valid_cmd_check_setup
    cur_df_missing = cur_df.drop("sp500_index")
    cat = MockCatalog({
        "standardize.std_cm_macro_observation": std_df,
        "curated.curated_macro_daily": cur_df_missing,
    })
    code = cmd_check(cat, snap_path, after=True)
    assert code == 1


def test_cmd_check_exit_code_1_on_curated_value_mismatch(valid_cmd_check_setup) -> None:
    std_df, cur_df, snap_path = valid_cmd_check_setup
    cur_df_bad_val = cur_df.with_columns(pl.lit(9.99).alias("yield_10y"))
    cat = MockCatalog({
        "standardize.std_cm_macro_observation": std_df,
        "curated.curated_macro_daily": cur_df_bad_val,
    })
    code = cmd_check(cat, snap_path, after=True)
    assert code == 1


def test_cli_help(capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    assert excinfo.value.code == 0
    captured = capsys.readouterr()
    assert "--before-snapshot" in captured.out
    assert "snapshot" in captured.out


def test_cli_missing_snapshot_file(tmp_path: Path) -> None:
    non_existent = tmp_path / "does_not_exist.json"
    code = main(["--before-snapshot", str(non_existent), "--after"])
    assert code == 1
