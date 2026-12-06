from datetime import date, datetime
from pathlib import Path
import sys
from zoneinfo import ZoneInfo
import polars as pl
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.dev.measure_v1_delivery_lag import select_v1_records, LagStats


def test_v1_incremental_plus_v2_incremental_counts_v1_once() -> None:
    key_cols = ["permaticker", "date"]
    inc_run_dates = {date(2026, 10, 15), date(2026, 10, 16)}

    full_keys_df = pl.DataFrame({
        "permaticker": [1001, 1001],
        "date": [date(2026, 10, 14), date(2026, 10, 14)],
        "valid_from_run": [date(2026, 10, 15), date(2026, 10, 16)],
    })

    inc_df = pl.DataFrame({
        "permaticker": [1001, 1001],
        "date": [date(2026, 10, 14), date(2026, 10, 14)],
        "valid_from_run": [date(2026, 10, 15), date(2026, 10, 16)],
        "requested_at": [
            datetime(2026, 10, 15, 20, 0, tzinfo=ZoneInfo("UTC")),
            datetime(2026, 10, 16, 20, 0, tzinfo=ZoneInfo("UTC")),
        ],
        "price": [150.0, 152.0],
    })

    v1_df = select_v1_records(
        full_keys_df=full_keys_df,
        inc_df=inc_df,
        key_cols=key_cols,
        incremental_run_dates=inc_run_dates,
    )

    assert len(v1_df) == 1
    assert v1_df["valid_from_run"][0] == date(2026, 10, 15)
    assert v1_df["price"][0] == 150.0


def test_v1_backfill_plus_v2_incremental_excluded() -> None:
    key_cols = ["permaticker", "date"]
    inc_run_dates = {date(2026, 10, 15), date(2026, 10, 16)}

    full_keys_df = pl.DataFrame({
        "permaticker": [2002, 2002],
        "date": [date(2026, 7, 31), date(2026, 7, 31)],
        "valid_from_run": [date(2026, 8, 1), date(2026, 10, 16)],
    })

    inc_df = pl.DataFrame({
        "permaticker": [2002],
        "date": [date(2026, 7, 31)],
        "valid_from_run": [date(2026, 10, 16)],
        "requested_at": [datetime(2026, 10, 16, 20, 0, tzinfo=ZoneInfo("UTC"))],
        "price": [210.0],
    })

    v1_df = select_v1_records(
        full_keys_df=full_keys_df,
        inc_df=inc_df,
        key_cols=key_cols,
        incremental_run_dates=inc_run_dates,
    )

    assert len(v1_df) == 0


def test_v1_empty_no_error() -> None:
    key_cols = ["permaticker", "date"]
    inc_run_dates = {date(2026, 10, 15), date(2026, 10, 16)}

    full_keys_df = pl.DataFrame({
        "permaticker": [3003],
        "date": [date(2026, 8, 1)],
        "valid_from_run": [date(2026, 8, 1)],
    })
    inc_df_empty = pl.DataFrame(
        schema={
            "permaticker": pl.Int64,
            "date": pl.Date,
            "valid_from_run": pl.Date,
            "requested_at": pl.Datetime(time_zone="UTC"),
        }
    )
    v1_df_1 = select_v1_records(
        full_keys_df=full_keys_df,
        inc_df=inc_df_empty,
        key_cols=key_cols,
        incremental_run_dates=inc_run_dates,
    )
    assert len(v1_df_1) == 0

    inc_df_v2_only = pl.DataFrame({
        "permaticker": [3003],
        "date": [date(2026, 8, 1)],
        "valid_from_run": [date(2026, 10, 16)],
        "requested_at": [datetime(2026, 10, 16, 20, 0, tzinfo=ZoneInfo("UTC"))],
    })
    full_keys_with_v2 = pl.DataFrame({
        "permaticker": [3003, 3003],
        "date": [date(2026, 8, 1), date(2026, 8, 1)],
        "valid_from_run": [date(2026, 8, 1), date(2026, 10, 16)],
    })
    v1_df_2 = select_v1_records(
        full_keys_df=full_keys_with_v2,
        inc_df=inc_df_v2_only,
        key_cols=key_cols,
        incremental_run_dates=inc_run_dates,
    )
    assert len(v1_df_2) == 0


def test_mixed_keys_scenario() -> None:
    key_cols = ["permaticker", "date"]
    inc_run_dates = {date(2026, 10, 15), date(2026, 10, 16)}

    full_keys_df = pl.DataFrame({
        "permaticker": [1, 1, 2, 2, 3, 4],
        "date": [
            date(2026, 10, 1),
            date(2026, 10, 1),
            date(2026, 7, 1),
            date(2026, 7, 1),
            date(2026, 10, 2),
            date(2026, 6, 1),
        ],
        "valid_from_run": [
            date(2026, 10, 15),
            date(2026, 10, 16),
            date(2026, 8, 1),
            date(2026, 10, 16),
            date(2026, 10, 16),
            date(2026, 8, 1),
        ],
    })

    inc_df = pl.DataFrame({
        "permaticker": [1, 1, 2, 3],
        "date": [
            date(2026, 10, 1),
            date(2026, 10, 1),
            date(2026, 7, 1),
            date(2026, 10, 2),
        ],
        "valid_from_run": [
            date(2026, 10, 15),
            date(2026, 10, 16),
            date(2026, 10, 16),
            date(2026, 10, 16),
        ],
        "value": ["v1_1", "v2_1", "v2_2", "v1_3"],
    })

    v1_df = select_v1_records(
        full_keys_df=full_keys_df,
        inc_df=inc_df,
        key_cols=key_cols,
        incremental_run_dates=inc_run_dates,
    )

    assert len(v1_df) == 2
    tickers = set(v1_df["permaticker"].to_list())
    assert tickers == {1, 3}
    values = set(v1_df["value"].to_list())
    assert values == {"v1_1", "v1_3"}
