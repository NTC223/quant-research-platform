import datetime as dt

import pytest

from pipelines.modeling.build_inputs import to_runs

MARTS = ["curated.curated_fields_price_daily", "curated.curated_macro_daily", "curated.curated_universe_membership"]


def test_to_runs_converts_rows():
    rows = [{"source": "sharadar", "endpoint": "stocks", "run_date": dt.date(2026, 10, 21), "mode": "incremental",
             "applied_at": dt.datetime(2026, 10, 21, 9, 30)}]
    run = to_runs(rows)[0]
    assert run.run_date == dt.date(2026, 10, 21)
    assert run.applied_at.tzinfo == dt.timezone.utc


def test_watermark_from_the_latest_common_build(catalog):
    from pipelines.modeling.build_inputs import read_watermark
    from pipelines.modeling.build_log import BuildRow, record_build

    row1 = BuildRow(
        data_build_id="2026-10-20T10-00-00Z",
        finished_at=dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.timezone.utc),
        snapshot_ids={MARTS[0]: 1},
        ready_through={MARTS[0]: dt.date(2026, 10, 20)},
        endpoint_watermark={
            "sharadar.stocks": (dt.datetime(2026, 10, 20, 9, 0, tzinfo=dt.timezone.utc), dt.date(2026, 10, 20)),
        },
    )
    record_build(catalog, row1)
    row2 = BuildRow(
        data_build_id="2026-10-21T10-00-00Z",
        finished_at=dt.datetime(2026, 10, 21, 10, 0, tzinfo=dt.timezone.utc),
        snapshot_ids={MARTS[0]: 2},
        ready_through={MARTS[0]: dt.date(2026, 10, 21)},
        endpoint_watermark={
            "sharadar.stocks": (dt.datetime(2026, 10, 21, 9, 0, tzinfo=dt.timezone.utc), dt.date(2026, 10, 21)),
            "fred.SOFR": (dt.datetime(2026, 10, 21, 8, 15, tzinfo=dt.timezone.utc), dt.date(2026, 10, 21)),
        },
    )
    record_build(catalog, row2)
    wm = read_watermark(catalog, MARTS)
    assert wm is not None
    assert wm["sharadar.stocks"] == (dt.datetime(2026, 10, 21, 9, 0, tzinfo=dt.timezone.utc), dt.date(2026, 10, 21))
    assert wm["fred.SOFR"] == (dt.datetime(2026, 10, 21, 8, 15, tzinfo=dt.timezone.utc), dt.date(2026, 10, 21))


def test_watermark_none_when_never_stamped(catalog):
    from pipelines.modeling.build_inputs import read_watermark

    assert read_watermark(catalog, MARTS) is None


def test_watermark_none_when_table_does_not_exist(tmp_path):
    from pipelines.modeling.build_inputs import read_watermark
    try:
        from tests.unit.modeling.conftest import _LocalCatalog
    except ModuleNotFoundError:
        from conftest import _LocalCatalog

    cat = _LocalCatalog(tmp_path / "warehouse")
    assert read_watermark(cat, MARTS) is None


def test_watermark_none_when_build_predates_the_watermark_keys(catalog):
    from pipelines.modeling.build_inputs import read_watermark
    from pipelines.modeling.build_log import BuildRow, record_build

    row = BuildRow(
        data_build_id="2026-10-20T10-00-00Z",
        finished_at=dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.timezone.utc),
        snapshot_ids={MARTS[0]: 1},
        ready_through={MARTS[0]: dt.date(2026, 10, 20)},
        endpoint_watermark={},
    )
    record_build(catalog, row)
    assert read_watermark(catalog, MARTS) is None


def test_read_load_log(catalog):
    import pyarrow as pa
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, NestedField, StringType, TimestampType

    from pipelines.modeling.build_inputs import read_load_log

    schema = Schema(
        NestedField(1, "source", StringType(), required=False),
        NestedField(2, "endpoint", StringType(), required=False),
        NestedField(3, "run_date", DateType(), required=False),
        NestedField(4, "mode", StringType(), required=False),
        NestedField(5, "applied_at", TimestampType(), required=False),
    )
    tbl = catalog.create_table("raw.raw_load_log", schema=schema)
    tbl.append(
        pa.Table.from_pydict({
            "source": ["sharadar"],
            "endpoint": ["stocks"],
            "run_date": [dt.date(2026, 10, 21)],
            "mode": ["incremental"],
            "applied_at": [dt.datetime(2026, 10, 21, 9, 30)],
        })
    )
    rows = read_load_log(catalog, "raw.raw_load_log")
    assert len(rows) == 1
    assert rows[0]["source"] == "sharadar"
    assert rows[0]["endpoint"] == "stocks"
    runs = to_runs(rows)
    assert runs[0].applied_at.tzinfo == dt.timezone.utc


def test_main_print_vars_empty_warehouse(tmp_path, capsys):
    import json
    import pyarrow as pa
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, NestedField, StringType, TimestampType

    from pipelines.modeling import build_inputs
    try:
        from tests.unit.modeling.conftest import _LocalCatalog
    except ModuleNotFoundError:
        from conftest import _LocalCatalog

    cat = _LocalCatalog(tmp_path / "warehouse")
    log_schema = Schema(
        NestedField(1, "source", StringType(), required=False),
        NestedField(2, "endpoint", StringType(), required=False),
        NestedField(3, "run_date", DateType(), required=False),
        NestedField(4, "mode", StringType(), required=False),
        NestedField(5, "applied_at", TimestampType(), required=False),
    )
    log_tbl = cat.create_table("raw.raw_load_log", schema=log_schema)
    log_tbl.append(
        pa.Table.from_pydict({
            "source": ["sharadar"],
            "endpoint": ["stocks"],
            "run_date": [dt.date(2026, 10, 21)],
            "mode": ["incremental"],
            "applied_at": [dt.datetime(2026, 10, 21, 9, 30)],
        })
    )

    build_inputs.main(["--print-vars", "--run-date", "2026-10-21"], catalog=cat)
    out = capsys.readouterr().out.strip()
    data = json.loads(out)
    assert data == {"empty_warehouse": True}


def test_print_vars_with_dict_watermark(catalog, capsys):
    import json
    import pyarrow as pa
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, NestedField, StringType, TimestampType

    from pipelines.modeling import build_inputs
    from pipelines.modeling.build_log import BuildRow, record_build

    log_schema = Schema(
        NestedField(1, "source", StringType(), required=False),
        NestedField(2, "endpoint", StringType(), required=False),
        NestedField(3, "run_date", DateType(), required=False),
        NestedField(4, "mode", StringType(), required=False),
        NestedField(5, "applied_at", TimestampType(), required=False),
    )
    log_tbl = catalog.create_table("raw.raw_load_log", schema=log_schema)
    eps = [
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
            "source": [s for s, e in eps] + [s for s, e in eps],
            "endpoint": [e for s, e in eps] + [e for s, e in eps],
            "run_date": [dt.date(2026, 10, 20)] * len(eps) + [dt.date(2026, 10, 21)] * len(eps),
            "mode": ["incremental"] * (2 * len(eps)),
            "applied_at": [dt.datetime(2026, 10, 20, 10, 0)] * len(eps) + [dt.datetime(2026, 10, 21, 10, 0)] * len(eps),
        })
    )

    row = BuildRow(
        data_build_id="2026-10-20T10-00-00Z",
        finished_at=dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.timezone.utc),
        snapshot_ids={MARTS[0]: 1},
        ready_through={MARTS[0]: dt.date(2026, 10, 20)},
        endpoint_watermark={
            f"{s}.{e}": (dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.timezone.utc), dt.date(2026, 10, 20))
            for s, e in eps
        },
    )
    record_build(catalog, row)

    build_inputs.main(["--print-vars", "--run-date", "2026-10-21"], catalog=catalog)
    out = capsys.readouterr().out.strip()
    data = json.loads(out)
    assert "recompute_from" in data
    assert "rewrite_floors" in data
    assert data["recompute_from"] == "2026-09-01"


def test_print_vars_unbackfilled_endpoint_exits_code_2(catalog, capsys):
    import pyarrow as pa
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, NestedField, StringType, TimestampType

    from pipelines.modeling import build_inputs
    from pipelines.modeling.build_log import BuildRow, record_build

    log_schema = Schema(
        NestedField(1, "source", StringType(), required=False),
        NestedField(2, "endpoint", StringType(), required=False),
        NestedField(3, "run_date", DateType(), required=False),
        NestedField(4, "mode", StringType(), required=False),
        NestedField(5, "applied_at", TimestampType(), required=False),
    )
    log_tbl = catalog.create_table("raw.raw_load_log", schema=log_schema)
    eps = [
        ("sharadar", "stocks"),
        ("sharadar", "daily"),
        ("sharadar", "fundamentals"),
        ("sharadar", "actions"),
        ("sharadar", "tickers"),
        ("sharadar", "sp500"),
        ("alpaca", "daily_bars"),
        ("fred", "series_observations"),
    ]
    log_tbl.append(
        pa.Table.from_pydict({
            "source": [s for s, e in eps],
            "endpoint": [e for s, e in eps],
            "run_date": [dt.date(2026, 10, 20)] * len(eps),
            "mode": ["incremental"] * len(eps),
            "applied_at": [dt.datetime(2026, 10, 20, 10, 0)] * len(eps),
        })
    )

    row = BuildRow(
        data_build_id="2026-10-20T10-00-00Z",
        finished_at=dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.timezone.utc),
        snapshot_ids={MARTS[0]: 1},
        ready_through={MARTS[0]: dt.date(2026, 10, 20)},
        endpoint_watermark={
            f"{s}.{e}": (dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.timezone.utc), dt.date(2026, 10, 20))
            for s, e in eps
        },
    )
    record_build(catalog, row)

    with pytest.raises(SystemExit) as exc_info:
        build_inputs.main(["--print-vars", "--run-date", "2026-10-21"], catalog=catalog)
    assert exc_info.value.code == 2
    captured = capsys.readouterr()
    err_text = captured.err or captured.out
    assert "endpoint chưa được ghi bù (column_op), DAG hằng ngày không tự dựng: sharadar.funds" in err_text
    assert "sharadar.funds" in err_text


def test_open_intent_tables(catalog):
    import pyarrow as pa
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, LongType, NestedField, StringType, TimestampType

    from pipelines.modeling.build_inputs import open_intent_tables

    assert open_intent_tables(catalog, namespace="raw") == []

    schema = Schema(
        NestedField(1, "target_table", StringType(), required=False),
        NestedField(2, "from_date", DateType(), required=False),
        NestedField(3, "snap_target", LongType(), required=False),
        NestedField(4, "snap_unresolved", LongType(), required=False),
        NestedField(5, "opened_at", TimestampType(), required=False),
        NestedField(6, "reason", StringType(), required=False),
    )
    tbl = catalog.create_table("raw.raw_apply_intent", schema=schema)
    tbl.append(
        pa.Table.from_pydict({
            "target_table": ["raw_sharadar_stocks", "raw_sharadar_daily"],
            "from_date": [dt.date(2026, 10, 20), dt.date(2026, 10, 21)],
            "snap_target": [100, 200],
            "snap_unresolved": pa.array([None, None], type=pa.int64()),
            "opened_at": [dt.datetime(2026, 10, 20, 10, 0), dt.datetime(2026, 10, 21, 10, 0)],
            "reason": ["replay", "slot"],
        })
    )
    intents = open_intent_tables(catalog, namespace="raw")
    assert sorted(intents) == ["raw_sharadar_daily", "raw_sharadar_stocks"]


def test_tickers_unit_applied(catalog):
    import pyarrow as pa
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, LongType, NestedField, StringType, TimestampType

    from pipelines.modeling.build_inputs import tickers_unit_applied

    run_d = dt.date(2026, 10, 21)

    assert tickers_unit_applied(catalog, run_d, namespace="raw") is False

    log_schema = Schema(
        NestedField(1, "target_table", StringType(), required=False),
        NestedField(2, "source", StringType(), required=False),
        NestedField(3, "endpoint", StringType(), required=False),
        NestedField(4, "run_date", DateType(), required=False),
        NestedField(5, "mode", StringType(), required=False),
        NestedField(6, "applied_at", TimestampType(), required=False),
    )
    log_tbl = catalog.create_table("raw.raw_load_log", schema=log_schema)
    log_tbl.append(
        pa.Table.from_pydict({
            "target_table": ["raw_sharadar_tickers"],
            "source": ["sharadar"],
            "endpoint": ["tickers"],
            "run_date": [run_d],
            "mode": ["incremental"],
            "applied_at": [dt.datetime(2026, 10, 21, 18, 0)],
        })
    )

    assert tickers_unit_applied(catalog, run_d, namespace="raw") is True

    assert tickers_unit_applied(catalog, dt.date(2026, 10, 22), namespace="raw") is False

    intent_schema = Schema(
        NestedField(1, "target_table", StringType(), required=False),
        NestedField(2, "from_date", DateType(), required=False),
        NestedField(3, "snap_target", LongType(), required=False),
        NestedField(4, "snap_unresolved", LongType(), required=False),
        NestedField(5, "opened_at", TimestampType(), required=False),
        NestedField(6, "reason", StringType(), required=False),
    )
    intent_tbl = catalog.create_table("raw.raw_apply_intent", schema=intent_schema)
    intent_tbl.append(
        pa.Table.from_pydict({
            "target_table": ["raw_sharadar_tickers"],
            "from_date": [run_d],
            "snap_target": [10],
            "snap_unresolved": pa.array([None], type=pa.int64()),
            "opened_at": [dt.datetime(2026, 10, 21, 19, 0)],
            "reason": ["re-running tickers"],
        })
    )
    assert tickers_unit_applied(catalog, run_d, namespace="raw") is False


