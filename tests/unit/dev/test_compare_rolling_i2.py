from __future__ import annotations

import datetime as dt
import polars as pl
import pytest

from scripts.dev.compare_rolling_i2 import compare_rolling_i2, I2Report, _load_parquet


def test_rel_diff_within_tolerance_passes() -> None:
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 1, 1), dt.date(2026, 1, 2)],
        "security_id": ["S1", "S2"],
        "price": [100.0, 50.0],
    })
    df_after = pl.DataFrame({
        "date": [dt.date(2026, 1, 1), dt.date(2026, 1, 2)],
        "security_id": ["S1", "S2"],
        "price": [100.0 + 1e-8, 50.0 + 5e-9],
    })

    report = compare_rolling_i2(df_before, df_after, key=("date", "security_id"), rel_tol=1e-9)

    assert report.common_rows == 2
    assert report.mismatched_columns == []
    assert pytest.approx(report.max_rel_diff["price"], rel=1e-5) == 1e-10


def test_rel_diff_exceeding_tolerance_fails() -> None:
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "price": [100.0],
    })
    df_after = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "price": [100.0 + 1e-6],
    })

    report = compare_rolling_i2(df_before, df_after, key=("date", "security_id"), rel_tol=1e-9)

    assert report.common_rows == 1
    assert "price" in report.mismatched_columns
    assert report.max_rel_diff["price"] > 1e-9


def test_discrepant_rows_on_one_side_listed_separately() -> None:
    df_before = pl.DataFrame({
        "date": [
            dt.date(2026, 1, 1),
            dt.date(2026, 1, 2),
            dt.date(2026, 1, 5),
            dt.date(2026, 1, 1),
        ],
        "security_id": ["S_BEFORE", "S_BEFORE", "S_BEFORE", "S_COMMON"],
        "val": [10.0, 20.0, 30.0, 100.0],
    })
    df_after = pl.DataFrame({
        "date": [
            dt.date(2026, 1, 3),
            dt.date(2026, 1, 4),
            dt.date(2026, 1, 1),
        ],
        "security_id": ["S_AFTER", "S_AFTER", "S_COMMON"],
        "val": [40.0, 50.0, 100.0],
    })

    report = compare_rolling_i2(df_before, df_after, key=("date", "security_id"), rel_tol=1e-9)

    assert report.common_rows == 1
    assert report.mismatched_columns == []

    assert len(report.only_before) == 1
    b_item = report.only_before[0]
    assert b_item["security_id"] == "S_BEFORE"
    assert b_item["min_date"] == dt.date(2026, 1, 1)
    assert b_item["max_date"] == dt.date(2026, 1, 5)
    assert b_item["row_count"] == 3

    assert len(report.only_after) == 1
    a_item = report.only_after[0]
    assert a_item["security_id"] == "S_AFTER"
    assert a_item["min_date"] == dt.date(2026, 1, 3)
    assert a_item["max_date"] == dt.date(2026, 1, 4)
    assert a_item["row_count"] == 2


def test_both_null_matches() -> None:
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "val": [None],
    }, schema={"date": pl.Date, "security_id": pl.String, "val": pl.Float64})

    df_after = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "val": [None],
    }, schema={"date": pl.Date, "security_id": pl.String, "val": pl.Float64})

    report = compare_rolling_i2(df_before, df_after, key=("date", "security_id"), rel_tol=1e-9)

    assert report.common_rows == 1
    assert report.mismatched_columns == []
    assert report.max_rel_diff["val"] == 0.0
    assert report.null_mismatches.get("val", 0) == 0


def test_one_side_null_mismatches() -> None:
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "val": [10.0],
    })
    df_after = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "val": [None],
    }, schema={"date": pl.Date, "security_id": pl.String, "val": pl.Float64})

    report = compare_rolling_i2(df_before, df_after, key=("date", "security_id"), rel_tol=1e-9)

    assert report.common_rows == 1
    assert "val" in report.mismatched_columns
    assert report.null_mismatches["val"] == 1


def test_both_zeros_matches() -> None:
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "val": [0.0],
    })
    df_after = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "val": [0.0],
    })

    report = compare_rolling_i2(df_before, df_after, key=("date", "security_id"), rel_tol=1e-9)

    assert report.common_rows == 1
    assert report.mismatched_columns == []
    assert report.max_rel_diff["val"] == 0.0


def test_metadata_columns_and_keys_excluded() -> None:
    now = dt.datetime(2026, 10, 28, 12, 0, 0)
    later = dt.datetime(2026, 10, 28, 14, 0, 0)
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "loaded_at": [now],
        "created_at": [now],
        "val": [42.0],
    })
    df_after = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "loaded_at": [later],
        "created_at": [later],
        "val": [42.0],
    })

    report = compare_rolling_i2(df_before, df_after, key=("date", "security_id"), rel_tol=1e-9)

    assert "loaded_at" not in report.max_rel_diff
    assert "created_at" not in report.max_rel_diff
    assert "date" not in report.max_rel_diff
    assert "security_id" not in report.max_rel_diff
    assert "val" in report.max_rel_diff
    assert report.mismatched_columns == []


def test_nan_vs_real_number_fails() -> None:
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "price": [100.0],
    })
    df_after = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "price": [float("nan")],
    })

    report = compare_rolling_i2(df_before, df_after, key=("date", "security_id"), rel_tol=1e-9)

    assert report.common_rows == 1
    assert "price" in report.mismatched_columns
    assert report.max_rel_diff["price"] == float("inf")


def test_both_nan_matches() -> None:
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "price": [float("nan")],
    })
    df_after = pl.DataFrame({
        "date": [dt.date(2026, 1, 1)],
        "security_id": ["S1"],
        "price": [float("nan")],
    })

    report = compare_rolling_i2(df_before, df_after, key=("date", "security_id"), rel_tol=1e-9)

    assert report.common_rows == 1
    assert report.mismatched_columns == []
    assert report.max_rel_diff["price"] == 0.0


def test_load_parquet_pushdown_and_selection(tmp_path) -> None:
    pq_path = tmp_path / "sample.parquet"
    df = pl.DataFrame({
        "date": [dt.date(2026, 1, 1), dt.date(2026, 1, 2), dt.date(2026, 1, 3)],
        "security_id": ["S1", "S1", "S1"],
        "val1": [1.0, 2.0, 3.0],
        "val2": [10.0, 20.0, 30.0],
        "val3": [100.0, 200.0, 300.0],
    })
    df.write_parquet(pq_path)

    loaded = _load_parquet(
        pq_path,
        key_cols=["date", "security_id"],
        columns=["val1"],
        date_from=dt.date(2026, 1, 2),
    )

    assert set(loaded.columns) == {"date", "security_id", "val1"}
    assert "val2" not in loaded.columns
    assert "val3" not in loaded.columns
    assert len(loaded) == 2
    assert loaded["date"].min() == dt.date(2026, 1, 2)
    assert loaded["date"].max() == dt.date(2026, 1, 3)
