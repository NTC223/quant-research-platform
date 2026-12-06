from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import Any

import polars as pl

CRITICAL: frozenset[str] = frozenset({"price", "universe", "group"})
NON_CRITICAL: frozenset[str] = frozenset({"vwap", "fundamental", "ratios", "macro"})


def missing_critical(ready_through: dict[str, dt.date], d: dt.date) -> set[str]:
    missing: set[str] = set()
    for fam in CRITICAL:
        rt = ready_through.get(fam)
        if rt is None or rt < d:
            missing.add(fam)
    return missing


def fill_after_ready(
    frame: pl.DataFrame,
    fields: Sequence[str],
    ready_through_by_field: dict[str, dt.date],
) -> pl.DataFrame:
    if frame.is_empty() or "date" not in frame.columns:
        return frame

    exprs: list[pl.Expr] = []
    has_security_id = "security_id" in frame.columns

    date_dtype = frame.schema["date"]
    if date_dtype in (pl.String, pl.Utf8):
        date_expr = pl.col("date").str.to_date()
    elif isinstance(date_dtype, pl.Datetime) or date_dtype == pl.Datetime:
        date_expr = pl.col("date").dt.date()
    else:
        date_expr = pl.col("date")

    for f in fields:
        if f not in frame.columns:
            continue
        rt = ready_through_by_field.get(f)
        if rt is None:
            continue
        if has_security_id:
            filled_val = pl.col(f).forward_fill().over("security_id")
        else:
            filled_val = pl.col(f).forward_fill()

        exprs.append(
            pl.when(date_expr > pl.lit(rt))
            .then(filled_val)
            .otherwise(pl.col(f))
            .alias(f)
        )

    if not exprs:
        return frame

    sort_cols = ["security_id", "date"] if has_security_id else ["date"]
    order = "__row_order__"
    return (
        frame.with_row_index(order)
        .sort(sort_cols)
        .with_columns(exprs)
        .sort(order)
        .drop(order)
    )


def filled_report(
    *args: Any,
    frame: pl.DataFrame | None = None,
    fields: Sequence[str] | None = None,
    ready_through_by_field: dict[str, dt.date] | None = None,
    alpha_fields: dict[str, Sequence[str]] | None = None,
    trading_days: Sequence[dt.date] | None = None,
    d: dt.date | None = None,
    **kwargs: Any,
) -> dict[str, dict[str, int]]:
    for arg in args:
        if isinstance(arg, pl.DataFrame):
            frame = arg
        elif isinstance(arg, dict):
            if not arg:
                continue
            sample_val = next(iter(arg.values()))
            if isinstance(sample_val, dt.date):
                ready_through_by_field = arg
            elif isinstance(sample_val, (list, set, tuple, frozenset)):
                alpha_fields = arg
        elif isinstance(arg, (list, tuple, set, frozenset)):
            if not arg:
                continue
            sample_elem = next(iter(arg))
            if isinstance(sample_elem, str):
                fields = list(arg)
            elif isinstance(sample_elem, dt.date):
                trading_days = list(arg)
        elif isinstance(arg, dt.date):
            d = arg

    if ready_through_by_field is None:
        return {}

    all_dates: list[dt.date] = []
    if frame is not None and "date" in frame.columns:
        date_dtype = frame.schema["date"]
        if date_dtype in (pl.String, pl.Utf8):
            all_dates = frame["date"].str.to_date().unique().to_list()
        elif isinstance(date_dtype, pl.Datetime) or date_dtype == pl.Datetime:
            all_dates = frame["date"].dt.date().unique().to_list()
        else:
            all_dates = frame["date"].unique().to_list()
    elif trading_days is not None:
        all_dates = list(trading_days)
    elif d is not None:
        all_dates = [d]

    if fields is None:
        fields = list(ready_through_by_field.keys())

    field_days: dict[str, int] = {}
    for f in fields:
        rt = ready_through_by_field.get(f)
        if rt is None:
            continue
        count = len([date_val for date_val in all_dates if date_val > rt])
        if count > 0:
            field_days[f] = count

    report: dict[str, dict[str, int]] = {}
    if alpha_fields is not None:
        for alpha_id, afs in alpha_fields.items():
            alpha_report: dict[str, int] = {}
            for f in afs:
                if f in field_days:
                    alpha_report[f] = field_days[f]
            if alpha_report:
                report[str(alpha_id)] = alpha_report
    else:
        for f, count in field_days.items():
            report[f] = {"days": count}

    return report
