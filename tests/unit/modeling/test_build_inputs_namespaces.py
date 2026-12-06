from __future__ import annotations

import datetime as dt
import json
import pytest
import pyarrow as pa
from pyiceberg.schema import Schema
from pyiceberg.types import BooleanType, DateType, NestedField, StringType, TimestampType

from pipelines.modeling import build_inputs, stamp_build_id

ENGINE_TABLE_BASES = [
    "curated_fields_price_daily",
    "curated_fields_vwap_daily",
    "curated_fields_fundamental_daily",
    "curated_fields_group_daily",
    "curated_fields_ratios_daily",
    "curated_fields_rolling_daily",
    "curated_macro_daily",
    "curated_universe_membership",
    "curated_dim_date",
]


def _setup_namespace_tables(cat, raw_ns: str, std_ns: str, cur_ns: str, run_date: dt.date):
    log_schema = Schema(
        NestedField(1, "source", StringType(), required=False),
        NestedField(2, "endpoint", StringType(), required=False),
        NestedField(3, "run_date", DateType(), required=False),
        NestedField(4, "mode", StringType(), required=False),
        NestedField(5, "applied_at", TimestampType(), required=False),
    )
    log_tbl = cat.create_table(f"{raw_ns}.raw_load_log", schema=log_schema)
    endpoints = [
        ("sharadar", "stocks"),
        ("sharadar", "daily"),
        ("sharadar", "fundamentals"),
        ("sharadar", "actions"),
        ("sharadar", "tickers"),
        ("sharadar", "sp500"),
        ("sharadar", "funds"),
        ("alpaca", "daily_bars"),
        ("fred", "series_observations"),
    ]
    log_tbl.append(
        pa.Table.from_pydict({
            "source": [e[0] for e in endpoints],
            "endpoint": [e[1] for e in endpoints],
            "run_date": [run_date] * len(endpoints),
            "mode": ["incremental"] * len(endpoints),
            "applied_at": [dt.datetime(run_date.year, run_date.month, run_date.day, 10, 0)] * len(endpoints),
        })
    )

    cur_tables = [f"{cur_ns}.{t}" for t in ENGINE_TABLE_BASES]
    for identifier in cur_tables:
        if identifier not in cat._tables:
            if identifier.endswith("curated_dim_date"):
                dim_schema = Schema(
                    NestedField(1, "date", DateType(), required=False),
                    NestedField(2, "is_trading_day", BooleanType(), required=False),
                )
                tbl = cat.create_table(identifier, schema=dim_schema)
                tbl.append(pa.Table.from_pydict({
                    "date": [run_date],
                    "is_trading_day": [True],
                }))
            else:
                cat.create_table(identifier)

    stamp_build_id.stamp(
        cur_tables,
        "2026-10-12T10-00-00Z",
        catalog=cat,
        extra={
            stamp_build_id.RAW_APPLIED_THROUGH_PROPERTY: "2026-10-12T09:30:00+00:00",
            stamp_build_id.RAW_RUN_DATE_PROPERTY: "2026-10-12",
        },
    )

    day_schema = Schema(NestedField(1, "trade_date", DateType(), required=False))
    day_tbl = cat.create_table(f"{std_ns}.std_cm_trading_day", schema=day_schema)
    day_tbl.append(pa.Table.from_pydict({"trade_date": [run_date]}))

    sec_schema = Schema(
        NestedField(1, "security_id", StringType(), required=False),
        NestedField(2, "is_universe_candidate", BooleanType(), required=False),
        NestedField(3, "candidate_since_run", DateType(), required=False),
        NestedField(4, "first_price_date", DateType(), required=False),
    )
    sec_tbl = cat.create_table(f"{std_ns}.std_pd_security", schema=sec_schema)
    sec_tbl.append(pa.Table.from_pydict({
        "security_id": ["AAPL"],
        "is_universe_candidate": [True],
        "candidate_since_run": [run_date],
        "first_price_date": [dt.date(2020, 1, 1)],
    }))


def test_build_inputs_main_custom_namespaces(catalog, capsys):
    _setup_namespace_tables(catalog, "fx_raw", "fx_std", "fx_cur", dt.date(2026, 10, 13))

    build_inputs.main([
        "--print-vars",
        "--run-date", "2026-10-13",
        "--raw-namespace", "fx_raw",
        "--standardize-namespace", "fx_std",
        "--curated-namespace", "fx_cur",
    ], catalog=catalog)

    out = capsys.readouterr().out.strip()
    data = json.loads(out)
    assert "recompute_from" in data or "empty_warehouse" in data


def test_build_inputs_main_default_namespaces(catalog, capsys):
    _setup_namespace_tables(catalog, "raw", "standardize", "curated", dt.date(2026, 10, 13))

    build_inputs.main([
        "--print-vars",
        "--run-date", "2026-10-13",
    ], catalog=catalog)

    out = capsys.readouterr().out.strip()
    data = json.loads(out)
    assert "recompute_from" in data or "empty_warehouse" in data


def test_stamp_build_id_main_custom_namespace(catalog):
    cur_tables = [f"fx_cur.{t}" for t in ENGINE_TABLE_BASES]
    for identifier in cur_tables:
        if identifier not in catalog._tables:
            catalog.create_table(identifier)

    build_id = stamp_build_id.main(["--curated-namespace", "fx_cur"], catalog=catalog)
    for identifier in cur_tables:
        tbl = catalog.load_table(identifier)
        assert tbl.current_snapshot().summary[stamp_build_id.DATA_BUILD_ID_PROPERTY] == build_id


def test_stamp_build_id_main_default_namespace(catalog):
    cur_tables = [f"curated.{t}" for t in ENGINE_TABLE_BASES]
    for identifier in cur_tables:
        if identifier not in catalog._tables:
            catalog.create_table(identifier)

    build_id = stamp_build_id.main([], catalog=catalog)
    for identifier in cur_tables:
        tbl = catalog.load_table(identifier)
        assert tbl.current_snapshot().summary[stamp_build_id.DATA_BUILD_ID_PROPERTY] == build_id
