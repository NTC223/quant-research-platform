from __future__ import annotations

import argparse
from dataclasses import dataclass
import datetime as dt
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
from pyiceberg.catalog import load_catalog
from pyiceberg.exceptions import NoSuchTableError
from pyiceberg.schema import Schema
from pyiceberg.types import (
    BooleanType,
    DateType,
    ListType,
    LongType,
    MapType,
    NestedField,
    StringType,
    StructType,
    TimestampType,
)
import yaml

BUILD_LOG_TABLE = "curated.curated_build_log"

BUILD_LOG_SCHEMA = Schema(
    NestedField(1, "data_build_id", StringType(), required=True),
    NestedField(2, "finished_at", TimestampType(), required=True),
    NestedField(
        3,
        "snapshot_ids",
        MapType(
            key_id=6,
            key_type=StringType(),
            value_id=7,
            value_type=LongType(),
            value_required=True,
        ),
        required=True,
    ),
    NestedField(
        4,
        "ready_through",
        MapType(
            key_id=8,
            key_type=StringType(),
            value_id=9,
            value_type=DateType(),
            value_required=True,
        ),
        required=True,
    ),
    NestedField(
        5,
        "endpoint_watermark",
        MapType(
            key_id=10,
            key_type=StringType(),
            value_id=11,
            value_type=StructType(
                NestedField(12, "applied_at", TimestampType(), required=True),
                NestedField(13, "run_date", DateType(), required=True),
            ),
            value_required=True,
        ),
        required=True,
    ),
)


@dataclass(frozen=True)
class BuildRow:
    data_build_id: str
    finished_at: dt.datetime
    snapshot_ids: dict[str, int]
    ready_through: dict[str, dt.date]
    endpoint_watermark: dict[str, tuple[dt.datetime, dt.date]]


COLUMN_OP_LOG_TABLE = "curated.curated_column_op_log"

COLUMN_OP_LOG_SCHEMA = Schema(
    NestedField(1, "op_id", StringType(), required=True),
    NestedField(2, "op", StringType(), required=True),
    NestedField(3, "table_name", StringType(), required=True),
    NestedField(
        4,
        "columns",
        ListType(
            element_id=12,
            element_type=StringType(),
            element_required=True,
        ),
        required=True,
    ),
    NestedField(5, "reason", StringType(), required=True),
    NestedField(6, "operator", StringType(), required=True),
    NestedField(7, "started_at", TimestampType(), required=True),
    NestedField(8, "finished_at", TimestampType(), required=False),
    NestedField(9, "snapshot_before", LongType(), required=False),
    NestedField(10, "snapshot_after", LongType(), required=False),
    NestedField(11, "invariant_ok", BooleanType(), required=True),
)


@dataclass(frozen=True)
class ColumnOpRow:
    op_id: str
    op: str
    table_name: str
    columns: list[str]
    reason: str
    operator: str
    started_at: dt.datetime
    finished_at: dt.datetime | None
    snapshot_before: int | None
    snapshot_after: int | None
    invariant_ok: bool


def ensure_column_op_log_table(catalog: Any, table_name: str = COLUMN_OP_LOG_TABLE):
    try:
        return catalog.load_table(table_name)
    except (NoSuchTableError, KeyError):
        try:
            return catalog.create_table(table_name, schema=COLUMN_OP_LOG_SCHEMA)
        except Exception:
            return catalog.load_table(table_name)


def record_column_op(
    catalog: Any,
    row: ColumnOpRow,
    table_name: str = COLUMN_OP_LOG_TABLE,
) -> None:
    tbl = ensure_column_op_log_table(catalog, table_name)
    arrow_schema = tbl.schema().as_arrow()

    started_at = row.started_at
    if isinstance(started_at, dt.datetime) and started_at.tzinfo:
        started_at = started_at.astimezone(dt.timezone.utc).replace(tzinfo=None)

    finished_at = row.finished_at
    if isinstance(finished_at, dt.datetime) and finished_at.tzinfo:
        finished_at = finished_at.astimezone(dt.timezone.utc).replace(tzinfo=None)

    pydict = {
        "op_id": [str(row.op_id)],
        "op": [str(row.op)],
        "table_name": [str(row.table_name)],
        "columns": [list(row.columns)],
        "reason": [str(row.reason)],
        "operator": [str(row.operator)],
        "started_at": [started_at],
        "finished_at": [finished_at],
        "snapshot_before": [row.snapshot_before],
        "snapshot_after": [int(row.snapshot_after) if row.snapshot_after is not None else None],
        "invariant_ok": [bool(row.invariant_ok)],
    }
    arrow_tbl = pa.Table.from_pydict(pydict, schema=arrow_schema)
    tbl.append(arrow_tbl)


def latest_column_op(
    catalog: Any,
    table_name: str = COLUMN_OP_LOG_TABLE,
) -> ColumnOpRow | None:
    try:
        tbl = catalog.load_table(table_name)
    except (NoSuchTableError, KeyError):
        return None

    if not hasattr(tbl, "current_snapshot") or tbl.current_snapshot() is None:
        return None

    scan = tbl.scan().to_arrow()
    if len(scan) == 0:
        return None

    rows = scan.to_pylist()
    if not rows:
        return None

    latest_row = max(
        rows,
        key=lambda r: (str(r.get("op_id", "")), r.get("finished_at") or dt.datetime.min),
    )
    return ColumnOpRow(
        op_id=str(latest_row["op_id"]),
        op=str(latest_row["op"]),
        table_name=str(latest_row["table_name"]),
        columns=list(latest_row["columns"]),
        reason=str(latest_row["reason"]),
        operator=str(latest_row["operator"]),
        started_at=_to_utc_datetime(latest_row["started_at"]),
        finished_at=_to_utc_datetime(latest_row["finished_at"]) if latest_row.get("finished_at") is not None else None,
        snapshot_before=latest_row.get("snapshot_before"),
        snapshot_after=int(latest_row["snapshot_after"]) if latest_row.get("snapshot_after") is not None else None,
        invariant_ok=bool(latest_row["invariant_ok"]),
    )


def ensure_build_log_table(catalog: Any, table_name: str = BUILD_LOG_TABLE):
    try:
        return catalog.load_table(table_name)
    except NoSuchTableError:
        try:
            return catalog.create_table(table_name, schema=BUILD_LOG_SCHEMA)
        except Exception:
            return catalog.load_table(table_name)


def _to_utc_datetime(val: Any) -> dt.datetime:
    if isinstance(val, str):
        val = dt.datetime.fromisoformat(val)
    if isinstance(val, dt.datetime):
        return val if val.tzinfo else val.replace(tzinfo=dt.timezone.utc)
    return dt.datetime.now(dt.timezone.utc)


def _to_date(val: Any) -> dt.date:
    if isinstance(val, dt.date) and not isinstance(val, dt.datetime):
        return val
    if isinstance(val, dt.datetime):
        return val.date()
    if isinstance(val, str):
        return dt.date.fromisoformat(val)
    raise ValueError(f"Cannot convert {val!r} to date")


def _qualify(name: str) -> str:
    return name if "." in name else f"curated.{name}"


def _normalize_snapshot_ids(d: dict[str, int] | None) -> dict[str, int]:
    if not d:
        return {}
    out: dict[str, int] = {}
    has_qualified: set[str] = set()
    for k, v in d.items():
        qk = _qualify(k)
        is_qualified = "." in k
        if qk not in out:
            out[qk] = int(v)
            if is_qualified:
                has_qualified.add(qk)
        else:
            if is_qualified:
                out[qk] = int(v)
                has_qualified.add(qk)
            elif qk not in has_qualified:
                out[qk] = int(v)
    return out


def _normalize_ready_through(d: dict[str, dt.date] | None) -> dict[str, dt.date]:
    if not d:
        return {}
    out: dict[str, dt.date] = {}
    for k, v in d.items():
        qk = _qualify(k)
        date_val = _to_date(v) if not isinstance(v, dt.date) or isinstance(v, dt.datetime) else v
        if qk in out:
            out[qk] = max(out[qk], date_val)
        else:
            out[qk] = date_val
    return out


def _row_to_build(r: dict[str, Any]) -> BuildRow:
    data_build_id = str(r["data_build_id"])
    fin = _to_utc_datetime(r["finished_at"])

    snaps_raw = r.get("snapshot_ids") or []
    if isinstance(snaps_raw, dict):
        snaps = {str(k): int(v) for k, v in snaps_raw.items()}
    else:
        snaps = {str(k): int(v) for k, v in snaps_raw}

    ready_raw = r.get("ready_through") or []
    if isinstance(ready_raw, dict):
        ready_through = {str(k): _to_date(v) for k, v in ready_raw.items()}
    else:
        ready_through = {str(k): _to_date(v) for k, v in ready_raw}

    wm_raw = r.get("endpoint_watermark") or []
    endpoint_watermark: dict[str, tuple[dt.datetime, dt.date]] = {}
    if isinstance(wm_raw, dict):
        for k, v in wm_raw.items():
            if isinstance(v, dict):
                app_at = _to_utc_datetime(v.get("applied_at"))
                r_date = _to_date(v.get("run_date"))
            elif isinstance(v, (tuple, list)):
                app_at = _to_utc_datetime(v[0])
                r_date = _to_date(v[1])
            else:
                continue
            endpoint_watermark[str(k)] = (app_at, r_date)
    else:
        for item in wm_raw:
            if isinstance(item, (tuple, list)) and len(item) == 2:
                k, v = item
                if isinstance(v, dict):
                    app_at = _to_utc_datetime(v.get("applied_at"))
                    r_date = _to_date(v.get("run_date"))
                elif isinstance(v, (tuple, list)):
                    app_at = _to_utc_datetime(v[0])
                    r_date = _to_date(v[1])
                else:
                    continue
                endpoint_watermark[str(k)] = (app_at, r_date)

    return BuildRow(
        data_build_id=data_build_id,
        finished_at=fin,
        snapshot_ids=snaps,
        ready_through=ready_through,
        endpoint_watermark=endpoint_watermark,
    )


def latest_build(catalog: Any, table_name: str = BUILD_LOG_TABLE) -> BuildRow | None:
    try:
        tbl = catalog.load_table(table_name)
    except (NoSuchTableError, KeyError):
        return None

    if not hasattr(tbl, "current_snapshot") or tbl.current_snapshot() is None:
        return None

    scan = tbl.scan().to_arrow()
    if len(scan) == 0:
        return None

    rows = scan.to_pylist()
    if not rows:
        return None

    latest_row = max(rows, key=lambda r: (str(r.get("data_build_id", "")), r.get("finished_at") or dt.datetime.min))
    return _row_to_build(latest_row)


def latest_build_before(
    catalog: Any,
    cutoff_utc: dt.datetime,
    table_name: str = BUILD_LOG_TABLE,
) -> BuildRow | None:
    try:
        tbl = catalog.load_table(table_name)
    except (NoSuchTableError, KeyError):
        return None

    if not hasattr(tbl, "current_snapshot") or tbl.current_snapshot() is None:
        return None

    scan = tbl.scan().to_arrow()
    if len(scan) == 0:
        return None

    rows = scan.to_pylist()
    if not rows:
        return None

    cutoff = _to_utc_datetime(cutoff_utc)
    valid_rows = [
        r
        for r in rows
        if r.get("finished_at") is not None and _to_utc_datetime(r["finished_at"]) <= cutoff
    ]
    if not valid_rows:
        return None

    latest_row = max(
        valid_rows,
        key=lambda r: (str(r.get("data_build_id", "")), r.get("finished_at") or dt.datetime.min),
    )
    return _row_to_build(latest_row)


def build_by_id(catalog: Any, data_build_id: str, table_name: str = BUILD_LOG_TABLE) -> BuildRow:
    try:
        tbl = catalog.load_table(table_name)
    except (NoSuchTableError, KeyError):
        raise ValueError(f"Build log table '{table_name}' does not exist")

    scan = tbl.scan().to_arrow()
    for r in scan.to_pylist():
        if str(r.get("data_build_id")) == data_build_id:
            return _row_to_build(r)
    raise ValueError(f"Build '{data_build_id}' not found in {table_name}")


def record_build(
    catalog: Any,
    row: BuildRow,
    previous: BuildRow | None = None,
    table_name: str = BUILD_LOG_TABLE,
) -> None:
    tbl = ensure_build_log_table(catalog, table_name)
    if previous is None:
        previous = latest_build(catalog, table_name)

    prev_snapshot_ids = _normalize_snapshot_ids(previous.snapshot_ids) if previous else {}
    row_snapshot_ids = _normalize_snapshot_ids(row.snapshot_ids)

    prev_ready_through = _normalize_ready_through(previous.ready_through) if previous else {}
    row_ready_through = _normalize_ready_through(row.ready_through)

    snapshot_ids: dict[str, int] = dict(prev_snapshot_ids)
    snapshot_ids.update(row_snapshot_ids)

    ready_through: dict[str, dt.date] = dict(prev_ready_through)
    for tbl_name, new_date in row_ready_through.items():
        if tbl_name in ready_through:
            prev_date = ready_through[tbl_name]
            if new_date < prev_date:
                raise ValueError(
                    f"ready_through for table '{tbl_name}' cannot decrease: {new_date} < {prev_date}"
                )
        ready_through[tbl_name] = new_date

    endpoint_watermark: dict[str, tuple[dt.datetime, dt.date]] = dict(previous.endpoint_watermark) if previous else {}
    endpoint_watermark.update(row.endpoint_watermark)

    arrow_schema = tbl.schema().as_arrow()

    fin = row.finished_at
    if isinstance(fin, dt.datetime) and fin.tzinfo:
        fin = fin.astimezone(dt.timezone.utc).replace(tzinfo=None)

    watermark_records = []
    for k, v in endpoint_watermark.items():
        app_at, r_date = v
        if isinstance(app_at, dt.datetime) and app_at.tzinfo:
            app_at = app_at.astimezone(dt.timezone.utc).replace(tzinfo=None)
        watermark_records.append((k, {"applied_at": app_at, "run_date": r_date}))

    pydict = {
        "data_build_id": [str(row.data_build_id)],
        "finished_at": [fin],
        "snapshot_ids": [list(snapshot_ids.items())],
        "ready_through": [list(ready_through.items())],
        "endpoint_watermark": [watermark_records],
    }
    arrow_tbl = pa.Table.from_pydict(pydict, schema=arrow_schema)
    tbl.append(arrow_tbl)


def bootstrap(catalog: Any | None = None) -> BuildRow:
    from alpha_engine.iceberg_reader import ENGINE_TABLES
    from pipelines.modeling.stamp_build_id import (
        DATA_BUILD_ID_PROPERTY,
        RAW_APPLIED_THROUGH_PROPERTY,
        RAW_RUN_DATE_PROPERTY,
    )

    cat = catalog or load_catalog("default")

    snapshot_ids: dict[str, int] = {}
    ready_through: dict[str, dt.date] = {}
    build_ids: set[str] = set()
    applied_through_strs: set[str] = set()
    run_date_strs: set[str] = set()

    for tbl_id in ENGINE_TABLES:
        tbl = cat.load_table(tbl_id)
        snap = tbl.current_snapshot()
        if snap is None:
            raise RuntimeError(f"Table {tbl_id} has no current snapshot")
        snapshot_ids[tbl_id] = snap.snapshot_id

        props = snap.summary.additional_properties or {}
        bid = props.get(DATA_BUILD_ID_PROPERTY)
        if bid:
            build_ids.add(bid)
        app_at = props.get(RAW_APPLIED_THROUGH_PROPERTY)
        if app_at:
            applied_through_strs.add(app_at)
        rd = props.get(RAW_RUN_DATE_PROPERTY)
        if rd:
            run_date_strs.add(rd)

        scan = tbl.scan(snapshot_id=snap.snapshot_id, selected_fields=("date",))
        arr = scan.to_arrow()
        max_d = pc.max(arr["date"]).as_py()
        if max_d is not None:
            ready_through[tbl_id] = max_d

    if not build_ids:
        raise RuntimeError("No data_build_id found on current snapshots")
    build_id = max(build_ids)

    if applied_through_strs:
        applied_at = dt.datetime.fromisoformat(max(applied_through_strs))
    else:
        applied_at = dt.datetime.now(dt.timezone.utc)

    if run_date_strs:
        run_date = dt.date.fromisoformat(max(run_date_strs))
    else:
        run_date = dt.date.today()

    endpoint_watermark: dict[str, tuple[dt.datetime, dt.date]] = {}
    try:
        log_tbl = cat.load_table("raw.raw_load_log")
        log_rows = log_tbl.scan(selected_fields=("source", "endpoint")).to_arrow().to_pylist()
        endpoints = {(r["source"], r["endpoint"]) for r in log_rows if r.get("source") and r.get("endpoint")}
    except Exception:
        endpoints = set()

    if not endpoints:
        endpoints = {
            ("alpaca", "daily_bars"),
            ("fred", "series_observations"),
            ("sharadar", "actions"),
            ("sharadar", "daily"),
            ("sharadar", "events"),
            ("sharadar", "fundamentals"),
            ("sharadar", "holdings_ticker"),
            ("sharadar", "insiders"),
            ("sharadar", "sp500"),
            ("sharadar", "stocks"),
            ("sharadar", "tickers"),
        }

    for s, e in endpoints:
        endpoint_watermark[f"{s}.{e}"] = (applied_at, run_date)

    row = BuildRow(
        data_build_id=build_id,
        finished_at=applied_at,
        snapshot_ids=snapshot_ids,
        ready_through=ready_through,
        endpoint_watermark=endpoint_watermark,
    )
    record_build(cat, row)
    return row


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Quản lý sổ build curated_build_log.")
    parser.add_argument("--bootstrap", action="store_true", help="Ghi dòng sổ đầu tiên từ 8 bảng hiện có")
    args = parser.parse_args(argv)

    if args.bootstrap:
        cat = load_catalog("default")
        row = bootstrap(cat)
        print("Bootstrap completed successfully:")
        print(row)


if __name__ == "__main__":
    main()
