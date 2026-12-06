from __future__ import annotations

import datetime as dt

import polars as pl

EXCLUDED_PERIODS: tuple[tuple[dt.date, dt.date], ...] = ((dt.date(2020, 3, 1), dt.date(2020, 3, 31)),)


def is_excluded(d: dt.date) -> bool:
    return any(start <= d <= end for start, end in EXCLUDED_PERIODS)


def drop_excluded_days(df: pl.DataFrame, date_col: str = "date") -> pl.DataFrame:
    if not EXCLUDED_PERIODS:
        return df
    keep = pl.lit(True)
    for start, end in EXCLUDED_PERIODS:
        keep = keep & ~pl.col(date_col).is_between(start, end)
    return df.filter(keep)
