from __future__ import annotations

import datetime as dt
from pathlib import Path
import pytest

from pipelines.modeling.build_log import (
    COLUMN_OP_LOG_SCHEMA,
    COLUMN_OP_LOG_TABLE,
    BuildRow,
    ColumnOpRow,
    ensure_column_op_log_table,
    latest_build,
    record_build,
    record_column_op,
)
from pipelines.modeling.column_op import (
    ColumnOrderMismatchError,
    ConcurrentWriteError,
    add_columns_sql,
    assert_column_order,
    assert_snapshot_unchanged,
    dbt_compile_command,
    merge_sql,
)

UTC = dt.timezone.utc


def test_merge_sql_never_inserts_or_deletes():
    select_sql = "WITH final AS (SELECT date, security_id, raw_close, new_c1 FROM source) SELECT * FROM final"
    sql = merge_sql(
        target="curated.curated_fields_price_daily",
        key_cols=["date", "security_id"],
        columns=["new_c1"],
        select_sql=select_sql,
    )
    upper_sql = sql.upper()
    assert "NOT MATCHED" not in upper_sql
    assert "DELETE" not in upper_sql
    assert "INSERT" not in upper_sql


def test_merge_sql_updates_only_given_columns():
    select_sql = "SELECT date, security_id, col_a, col_b, col_c FROM foo"
    sql = merge_sql(
        target="curated.my_table",
        key_cols=["date", "security_id"],
        columns=["col_a", "col_b"],
        select_sql=select_sql,
    )
    assert "t.col_a = s.col_a" in sql
    assert "t.col_b = s.col_b" in sql
    assert "col_c" not in sql.split("UPDATE SET")[1]
    assert "t.date = s.date" in sql
    assert "t.security_id = s.security_id" in sql


def test_merge_sql_uses_temp_view():
    select_sql = "SELECT date, security_id, val FROM bar"
    sql = merge_sql(
        target="curated.bar_table",
        key_cols=["date", "security_id"],
        columns=["val"],
        select_sql=select_sql,
    )
    stmts = [s.strip() for s in sql.strip().split(";") if s.strip()]
    assert len(stmts) == 3
    assert stmts[0].startswith("CREATE OR REPLACE TEMPORARY VIEW _column_op_source AS")
    assert "SELECT date, security_id, val FROM bar" in stmts[0]

    assert stmts[1].startswith("MERGE INTO curated.bar_table t")
    assert "USING _column_op_source s" in stmts[1]
    assert "WHEN MATCHED THEN UPDATE SET" in stmts[1]

    assert stmts[2] == "DROP VIEW IF EXISTS _column_op_source"


def test_add_columns_sql():
    sql = add_columns_sql(
        target="curated.curated_fields_price_daily",
        columns={"factor_a": "double", "note_b": "string"},
    )
    assert sql.strip() == "ALTER TABLE curated.curated_fields_price_daily ADD COLUMNS (factor_a double, note_b string);"


def test_concurrent_snapshot_aborts():
    assert_snapshot_unchanged(100, 100)
    assert_snapshot_unchanged(None, None)

    with pytest.raises(ConcurrentWriteError, match="Snapshot changed concurrently"):
        assert_snapshot_unchanged(100, 101)

    with pytest.raises(ConcurrentWriteError, match="Snapshot changed concurrently"):
        assert_snapshot_unchanged(100, None)

    with pytest.raises(ConcurrentWriteError, match="Snapshot changed concurrently"):
        assert_snapshot_unchanged(None, 100)


def test_cli_never_passes_full_refresh():
    cmd = dbt_compile_command("curated_fields_price_daily", {"recompute_from": "1900-01-01"})
    assert "--full-refresh" not in cmd
    for arg in cmd:
        assert "--full-refresh" not in arg
        assert "full_refresh" not in arg


def test_assert_column_order():
    table_cols = ["date", "security_id", "price", "new_col1", "new_col2"]
    select_cols = ["date", "security_id", "price", "new_col1", "new_col2"]
    assert_column_order(table_cols, select_cols)

    mismatched_order = ["date", "security_id", "price", "new_col2", "new_col1"]
    with pytest.raises(ColumnOrderMismatchError, match="Column order mismatch"):
        assert_column_order(table_cols, mismatched_order)

    missing_col = ["date", "security_id", "price", "new_col1"]
    with pytest.raises(ColumnOrderMismatchError, match="Column order mismatch"):
        assert_column_order(table_cols, missing_col)


def test_column_op_log_table_schema_and_record(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog

    cat = SqlCatalog("test_cat", uri=f"sqlite:///{tmp_path}/cat.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    tbl = ensure_column_op_log_table(cat)
    assert tbl is not None
    assert tbl.name() == ("curated", "curated_column_op_log")

    now = dt.datetime.now(UTC)
    row = ColumnOpRow(
        op_id="op_20261028_01",
        op="add_columns",
        table_name="curated.curated_fields_price_daily",
        columns=["factor_a", "note_b"],
        reason="Thêm hai trường mới",
        operator="developer",
        started_at=now,
        finished_at=now,
        snapshot_before=500,
        snapshot_after=501,
        invariant_ok=True,
    )
    record_column_op(cat, row)

    tbl.refresh()
    records = tbl.scan().to_arrow().to_pylist()
    assert len(records) == 1
    rec = records[0]
    assert rec["op_id"] == "op_20261028_01"
    assert rec["op"] == "add_columns"
    assert rec["table_name"] == "curated.curated_fields_price_daily"
    assert rec["columns"] == ["factor_a", "note_b"]
    assert rec["reason"] == "Thêm hai trường mới"
    assert rec["operator"] == "developer"
    assert rec["snapshot_before"] == 500
    assert rec["snapshot_after"] == 501
    assert rec["invariant_ok"] is True


def test_record_build_engine_table_update(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog

    cat = SqlCatalog("test_cat2", uri=f"sqlite:///{tmp_path}/cat2.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    now = dt.datetime.now(UTC)
    prev = BuildRow(
        data_build_id="build_001",
        finished_at=now,
        snapshot_ids={
            "curated.curated_fields_price_daily": 100,
            "curated.curated_fields_vwap_daily": 200,
        },
        ready_through={
            "curated.curated_fields_price_daily": dt.date(2026, 10, 20),
            "curated.curated_fields_vwap_daily": dt.date(2026, 10, 20),
        },
        endpoint_watermark={
            "sharadar.stocks": (now, dt.date(2026, 10, 20)),
        },
    )
    record_build(cat, prev)

    op_row = BuildRow(
        data_build_id="op_002",
        finished_at=now,
        snapshot_ids={"curated.curated_fields_price_daily": 105},
        ready_through={},
        endpoint_watermark={},
    )
    record_build(cat, op_row)

    latest = latest_build(cat)
    assert latest is not None
    assert latest.data_build_id == "op_002"
    assert latest.snapshot_ids["curated.curated_fields_price_daily"] == 105
    assert latest.snapshot_ids["curated.curated_fields_vwap_daily"] == 200
    assert latest.ready_through["curated.curated_fields_price_daily"] == dt.date(2026, 10, 20)


def test_extract_select_columns():
    from pipelines.modeling.column_op import extract_select_columns

    sql = """
    with final as (
        select
            s.date,
            s.security_id,
            sec.symbol,
            p.raw_close,
            p.returns,
            new_metric as my_alias
        from spine s
    )
    select * from final
    """
    cols = extract_select_columns(sql)
    assert cols == ["date", "security_id", "symbol", "raw_close", "returns", "my_alias"]


def test_run_column_op_add_columns_missing_types_raises(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat3", uri=f"sqlite:///{tmp_path}/cat3.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    with pytest.raises(ValueError, match="--types is required"):
        run_column_op(
            op="add_columns",
            model="curated_fields_price_daily",
            table="curated.curated_fields_price_daily",
            key_cols=["date", "security_id"],
            columns=["c1"],
            types=None,
            reason="test",
            operator="alice",
            catalog=cat,
        )


def test_run_column_op_new_table(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat4", uri=f"sqlite:///{tmp_path}/cat4.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    now = dt.datetime.now(UTC)
    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=now,
        snapshot_ids={"curated.curated_fields_price_daily": 100},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 9, 1)},
        endpoint_watermark={},
    )
    record_build(cat, init_build)

    schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
    )

    recorded_cmds = []

    def mock_runner(cmd):
        recorded_cmds.append(cmd)
        tbl = cat.create_table("curated.curated_fields_rolling_daily", schema=schema)
        tbl.append(pa.Table.from_pydict({
            "date": [dt.date(2026, 9, 1)],
            "security_id": ["S1"],
        }, schema=schema.as_arrow()))
        return "OK"

    res = run_column_op(
        op="new_table",
        model="curated_fields_rolling_daily",
        table="curated.curated_fields_rolling_daily",
        key_cols=["date", "security_id"],
        columns=["date", "security_id"],
        types=None,
        reason="Dựng họ mới curated_fields_rolling_daily",
        operator="alice",
        catalog=cat,
        cmd_runner=mock_runner,
    )

    assert res["snapshot_before"] is None
    assert res["snapshot_after"] is not None
    assert res["invariant_ok"] is True
    assert len(recorded_cmds) == 1
    assert "--full-refresh" not in recorded_cmds[0]
    assert "dbt" in recorded_cmds[0]
    assert "build" in recorded_cmds[0]

    log_tbl = cat.load_table("curated.curated_column_op_log")
    logs = log_tbl.scan().to_arrow().to_pylist()
    assert len(logs) == 1
    assert logs[0]["op"] == "new_table"
    assert logs[0]["snapshot_before"] is None
    assert logs[0]["table_name"] == "curated.curated_fields_rolling_daily"

    build_log = latest_build(cat)
    assert build_log is not None
    assert "curated.curated_fields_rolling_daily" in build_log.snapshot_ids


def test_extract_select_columns_nested_parentheses_and_unparseable():
    from pipelines.modeling.column_op import extract_select_columns

    sql = """
    with base as (
        select * from raw
    ),
    final as (
        select
            b.date,
            b.security_id,
            coalesce(b.raw_close, 0.0) as raw_close,
            round(b.returns, 4) as returns,
            case when b.vol > 0 then b.amount / b.vol else 0.0 end as vwap,
            new_metric as my_alias
        from base b
    )
    select * from final
    """
    cols = extract_select_columns(sql)
    assert cols == ["date", "security_id", "raw_close", "returns", "vwap", "my_alias"]

    unparseable_sql = "UPDATE foo SET col1 = 1"
    with pytest.raises(ValueError, match="Could not extract select columns"):
        extract_select_columns(unparseable_sql)


def test_run_column_op_add_columns_full_flow(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from alpha_engine.iceberg_reader import ENGINE_TABLES
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_add", uri=f"sqlite:///{tmp_path}/cat_add.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    now = dt.datetime.now(UTC)
    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=now,
        snapshot_ids={
            "curated.curated_fields_price_daily": 100,
            "curated.curated_fields_vwap_daily": 200,
        },
        ready_through={
            "curated.curated_fields_price_daily": dt.date(2026, 9, 1),
            "curated.curated_fields_vwap_daily": dt.date(2026, 9, 1),
        },
        endpoint_watermark={"sharadar.stocks": (now, dt.date(2026, 9, 1))},
    )
    record_build(cat, init_build)

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "col1", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.curated_fields_price_daily", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "col1": [10.0],
    }, schema=init_schema.as_arrow()))
    s_before = tbl.current_snapshot().snapshot_id

    recorded_cmds = []
    written_files = {}

    def mock_runner(cmd, input=None):
        recorded_cmds.append(cmd)
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "compile" in cmd_str:
            return "with final as (select date, security_id, col1, col2 from src) select * from final"
        if "ALTER TABLE" in cmd_str:
            with tbl.update_schema() as u:
                u.add_column("col2", DoubleType())
            return "ALTER OK"
        if "cat > /tmp/column_op.sql" in cmd_str:
            written_files["/tmp/column_op.sql"] = input
            return "WRITE OK"
        if "-f" in cmd and "/tmp/column_op.sql" in cmd:
            t_after = cat.load_table("curated.curated_fields_price_daily")
            t_after.overwrite(pa.Table.from_pydict({
                "date": [dt.date(2026, 9, 1)],
                "security_id": ["S1"],
                "col1": [10.0],
                "col2": [50.0],
            }, schema=t_after.schema().as_arrow()))
            return "MERGE OK"
        return "OK"

    res = run_column_op(
        op="add_columns",
        model="curated_fields_price_daily",
        table="curated.curated_fields_price_daily",
        key_cols=["date", "security_id"],
        columns=["col2"],
        types={"col2": "double"},
        reason="Thêm cột col2",
        operator="bob",
        catalog=cat,
        cmd_runner=mock_runner,
    )

    assert res["invariant_ok"] is True
    assert res["snapshot_before"] == s_before
    assert res["snapshot_after"] != s_before
    assert "/tmp/column_op.sql" in written_files
    assert "MERGE INTO curated.curated_fields_price_daily" in written_files["/tmp/column_op.sql"]

    assert len(recorded_cmds) == 4
    assert any("compile" in " ".join(c) for c in [recorded_cmds[0]])
    assert any("ALTER TABLE" in " ".join(c) for c in [recorded_cmds[1]])
    assert any("cat > /tmp/column_op.sql" in " ".join(c) for c in [recorded_cmds[2]])
    assert any("-f" in c and "/tmp/column_op.sql" in c for c in [recorded_cmds[3]])

    beeline_calls = [c for c in recorded_cmds if isinstance(c, list) and "-f" in c and "/tmp/column_op.sql" in c]
    assert len(beeline_calls) == 1
    assert "--silent=true" in beeline_calls[0]
    assert "--force=true" not in beeline_calls[0]

    log_tbl = cat.load_table("curated.curated_column_op_log")
    logs = log_tbl.scan().to_arrow().to_pylist()
    assert len(logs) == 1
    assert logs[0]["op"] == "add_columns"
    assert logs[0]["snapshot_before"] == s_before
    assert logs[0]["snapshot_after"] == res["snapshot_after"]
    assert logs[0]["invariant_ok"] is True

    b_log = latest_build(cat)
    assert b_log is not None
    assert b_log.snapshot_ids["curated.curated_fields_price_daily"] == res["snapshot_after"]
    assert b_log.snapshot_ids["curated.curated_fields_vwap_daily"] == 200


def test_run_column_op_fix_columns_full_flow(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from alpha_engine.iceberg_reader import ENGINE_TABLES
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_fix", uri=f"sqlite:///{tmp_path}/cat_fix.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    now = dt.datetime.now(UTC)
    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=now,
        snapshot_ids={
            "curated.curated_fields_price_daily": 100,
            "curated.curated_fields_vwap_daily": 200,
        },
        ready_through={
            "curated.curated_fields_price_daily": dt.date(2026, 9, 1),
            "curated.curated_fields_vwap_daily": dt.date(2026, 9, 1),
        },
        endpoint_watermark={"sharadar.stocks": (now, dt.date(2026, 9, 1))},
    )
    record_build(cat, init_build)

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "col1", DoubleType(), required=False),
        NestedField(4, "col2", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.curated_fields_price_daily", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "col1": [10.0],
        "col2": [20.0],
    }, schema=init_schema.as_arrow()))
    s_before = tbl.current_snapshot().snapshot_id

    recorded_cmds = []

    def mock_runner(cmd, input=None):
        recorded_cmds.append(cmd)
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "compile" in cmd_str:
            return "with final as (select date, security_id, col1, col2 from src) select * from final"
        if "-f" in cmd and "/tmp/column_op.sql" in cmd:
            t_after = cat.load_table("curated.curated_fields_price_daily")
            t_after.overwrite(pa.Table.from_pydict({
                "date": [dt.date(2026, 9, 1)],
                "security_id": ["S1"],
                "col1": [15.0],
                "col2": [20.0],
            }, schema=t_after.schema().as_arrow()))
            return "MERGE OK"
        return "OK"

    res = run_column_op(
        op="fix_columns",
        model="curated_fields_price_daily",
        table="curated.curated_fields_price_daily",
        key_cols=["date", "security_id"],
        columns=["col1"],
        types=None,
        reason="Sửa công thức col1",
        operator="bob",
        catalog=cat,
        cmd_runner=mock_runner,
    )

    assert res["invariant_ok"] is True
    assert res["snapshot_before"] == s_before
    assert res["snapshot_after"] != s_before

    assert len(recorded_cmds) == 3
    assert any("compile" in " ".join(c) for c in [recorded_cmds[0]])
    assert any("cat > /tmp/column_op.sql" in " ".join(c) for c in [recorded_cmds[1]])
    assert any("-f" in c and "/tmp/column_op.sql" in c for c in [recorded_cmds[2]])

    log_tbl = cat.load_table("curated.curated_column_op_log")
    logs = log_tbl.scan().to_arrow().to_pylist()
    assert len(logs) == 1
    assert logs[0]["op"] == "fix_columns"
    assert logs[0]["columns"] == ["col1"]
    assert logs[0]["invariant_ok"] is True

    b_log = latest_build(cat)
    assert b_log is not None
    assert b_log.snapshot_ids["curated.curated_fields_price_daily"] == res["snapshot_after"]
    assert b_log.snapshot_ids["curated.curated_fields_vwap_daily"] == 200


def test_run_column_op_concurrent_write_aborts_before_merge(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from alpha_engine.iceberg_reader import ENGINE_TABLES
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_conc", uri=f"sqlite:///{tmp_path}/cat_conc.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "col1", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.curated_fields_price_daily", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "col1": [10.0],
    }, schema=init_schema.as_arrow()))
    s_before = tbl.current_snapshot().snapshot_id

    merge_called = []

    def mock_runner(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "compile" in cmd_str:
            t = cat.load_table("curated.curated_fields_price_daily")
            t.append(pa.Table.from_pydict({
                "date": [dt.date(2026, 9, 2)],
                "security_id": ["S2"],
                "col1": [20.0],
            }, schema=t.schema().as_arrow()))
            return "with final as (select date, security_id, col1 from src) select * from final"
        if "/tmp/column_op.sql" in cmd_str:
            merge_called.append(cmd)
            return "MERGE OK"
        return "OK"

    with pytest.raises(ConcurrentWriteError, match="Snapshot changed concurrently"):
        run_column_op(
            op="fix_columns",
            model="curated_fields_price_daily",
            table="curated.curated_fields_price_daily",
            key_cols=["date", "security_id"],
            columns=["col1"],
            types=None,
            reason="Test concurrent abort",
            operator="carol",
            catalog=cat,
            cmd_runner=mock_runner,
        )

    assert len(merge_called) == 0

    log_tbl = cat.load_table("curated.curated_column_op_log")
    logs = log_tbl.scan().to_arrow().to_pylist()
    assert len(logs) == 1
    rec = logs[0]
    assert rec["op"] == "fix_columns"
    assert rec["snapshot_before"] == s_before
    assert rec["snapshot_after"] is None
    assert rec["invariant_ok"] is False
    assert rec["finished_at"] is not None


def test_run_column_op_new_table_endpoint_watermark_max_and_ready_through(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, NestedField, StringType, TimestampType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_wm", uri=f"sqlite:///{tmp_path}/cat_wm.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")
    cat.create_namespace("raw")

    now = dt.datetime.now(UTC)
    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=now,
        snapshot_ids={"curated.curated_fields_price_daily": 100},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 10, 1)},
        endpoint_watermark={"old.endpoint": (now, dt.date(2026, 10, 1))},
    )
    record_build(cat, init_build)

    raw_schema = Schema(
        NestedField(1, "source", StringType(), required=False),
        NestedField(2, "endpoint", StringType(), required=False),
        NestedField(3, "run_date", DateType(), required=False),
        NestedField(4, "finished_at", TimestampType(), required=False),
    )
    raw_tbl = cat.create_table("raw.raw_load_log", schema=raw_schema)
    raw_tbl.append(pa.Table.from_pydict({
        "source": ["sharadar", "sharadar"],
        "endpoint": ["funds", "funds"],
        "run_date": [dt.date(2026, 10, 1), dt.date(2026, 10, 15)],
        "finished_at": [dt.datetime(2026, 10, 1, 12, 0), dt.datetime(2026, 10, 15, 12, 0)],
    }, schema=raw_schema.as_arrow()))

    table_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
    )

    def mock_runner(cmd, input=None):
        t = cat.create_table("curated.std_fund_holdings", schema=table_schema)
        t.append(pa.Table.from_pydict({
            "date": [dt.date(2026, 10, 10), dt.date(2026, 10, 20)],
            "security_id": ["F1", "F2"],
        }, schema=table_schema.as_arrow()))
        return "BUILD OK"

    res = run_column_op(
        op="new_table",
        model="std_fund_holdings",
        table="curated.std_fund_holdings",
        key_cols=["date", "security_id"],
        columns=["date", "security_id"],
        types=None,
        reason="Nạp họ mới sharadar.funds",
        operator="dave",
        catalog=cat,
        cmd_runner=mock_runner,
    )

    assert res["invariant_ok"] is True
    b_log = latest_build(cat)
    assert b_log is not None
    assert "sharadar.funds" in b_log.endpoint_watermark
    assert b_log.endpoint_watermark["sharadar.funds"][1] == dt.date(2026, 10, 15)
    assert "old.endpoint" in b_log.endpoint_watermark


def test_run_column_op_invariant_failure_does_not_write_build_log_and_records_one_op_row(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from alpha_engine.iceberg_reader import ENGINE_TABLES
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_inv_fail", uri=f"sqlite:///{tmp_path}/cat_inv_fail.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "col1", DoubleType(), required=False),
        NestedField(4, "col2", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.curated_fields_price_daily", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "col1": [10.0],
        "col2": [20.0],
    }, schema=init_schema.as_arrow()))
    s_before = tbl.current_snapshot().snapshot_id

    now = dt.datetime.now(UTC)
    init_build = BuildRow(
        data_build_id="build_initial_safe",
        finished_at=now,
        snapshot_ids={"curated.curated_fields_price_daily": s_before},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 9, 1)},
        endpoint_watermark={},
    )
    record_build(cat, init_build)

    def mock_runner(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "compile" in cmd_str:
            return "with final as (select date, security_id, col1, col2 from src) select * from final"
        if "-f" in cmd and "/tmp/column_op.sql" in cmd:
            t_after = cat.load_table("curated.curated_fields_price_daily")
            t_after.overwrite(pa.Table.from_pydict({
                "date": [dt.date(2026, 9, 1)],
                "security_id": ["S1"],
                "col1": [15.0],
                "col2": [999.0],
            }, schema=t_after.schema().as_arrow()))
            return "MERGE OK"
        return "OK"

    with pytest.raises(RuntimeError, match="Invariant check failed"):
        run_column_op(
            op="fix_columns",
            model="curated_fields_price_daily",
            table="curated.curated_fields_price_daily",
            key_cols=["date", "security_id"],
            columns=["col1"],
            types=None,
            reason="Test invariant failure",
            operator="eve",
            catalog=cat,
            cmd_runner=mock_runner,
        )

    log_tbl = cat.load_table("curated.curated_column_op_log")
    logs = log_tbl.scan().to_arrow().to_pylist()
    assert len(logs) == 1
    rec = logs[0]
    assert rec["invariant_ok"] is False
    assert rec["snapshot_before"] == s_before
    curr_snap = cat.load_table("curated.curated_fields_price_daily").current_snapshot()
    assert rec["snapshot_after"] == curr_snap.snapshot_id
    assert rec["snapshot_after"] != s_before

    b_log = latest_build(cat)
    assert b_log is not None
    assert b_log.data_build_id == "build_initial_safe"
    assert b_log.snapshot_ids["curated.curated_fields_price_daily"] == s_before


def test_run_column_op_fix_columns_column_order_mismatch_aborts(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import ColumnOrderMismatchError, run_column_op

    cat = SqlCatalog("test_cat_order_fix", uri=f"sqlite:///{tmp_path}/cat_order.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "col1", DoubleType(), required=False),
        NestedField(4, "col2", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.curated_fields_price_daily", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "col1": [10.0],
        "col2": [20.0],
    }, schema=init_schema.as_arrow()))

    def mock_runner(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "compile" in cmd_str:
            return "with final as (select date, security_id, col2, col1 from src) select * from final"
        return "OK"

    with pytest.raises(ColumnOrderMismatchError, match="Column order mismatch"):
        run_column_op(
            op="fix_columns",
            model="curated_fields_price_daily",
            table="curated.curated_fields_price_daily",
            key_cols=["date", "security_id"],
            columns=["col1"],
            types=None,
            reason="Test column order check in fix_columns",
            operator="eve",
            catalog=cat,
            cmd_runner=mock_runner,
        )

    log_tbl = cat.load_table("curated.curated_column_op_log")
    logs = log_tbl.scan().to_arrow().to_pylist()
    assert len(logs) == 1
    assert logs[0]["invariant_ok"] is False
    assert logs[0]["snapshot_after"] is None


def test_run_column_op_maintains_all_9_engine_snapshots_and_ready_through(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from alpha_engine.iceberg_reader import ENGINE_TABLES
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_all9", uri=f"sqlite:///{tmp_path}/cat_all9.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "col1", DoubleType(), required=False),
        NestedField(4, "col2", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.curated_fields_price_daily", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "col1": [10.0],
        "col2": [20.0],
    }, schema=init_schema.as_arrow()))
    s_before = tbl.current_snapshot().snapshot_id

    now = dt.datetime.now(UTC)
    init_snapshots = {t: 5000 + i for i, t in enumerate(ENGINE_TABLES)}
    init_snapshots["curated.curated_fields_price_daily"] = s_before
    init_ready_through = {t: dt.date(2026, 9, 1) for t in ENGINE_TABLES}
    init_wm = {"sharadar.stocks": (now, dt.date(2026, 9, 1))}

    prev_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=now,
        snapshot_ids=init_snapshots,
        ready_through=init_ready_through,
        endpoint_watermark=init_wm,
    )
    record_build(cat, prev_build)

    def mock_runner(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "compile" in cmd_str:
            return "with final as (select date, security_id, col1, col2 from src) select * from final"
        if "-f" in cmd and "/tmp/column_op.sql" in cmd:
            t_after = cat.load_table("curated.curated_fields_price_daily")
            t_after.overwrite(pa.Table.from_pydict({
                "date": [dt.date(2026, 9, 1)],
                "security_id": ["S1"],
                "col1": [12.0],
                "col2": [20.0],
            }, schema=t_after.schema().as_arrow()))
            return "MERGE OK"
        return "OK"

    res = run_column_op(
        op="fix_columns",
        model="curated_fields_price_daily",
        table="curated.curated_fields_price_daily",
        key_cols=["date", "security_id"],
        columns=["col1"],
        types=None,
        reason="Test all 9 snapshots carry forward",
        operator="alice",
        catalog=cat,
        cmd_runner=mock_runner,
    )

    assert res["invariant_ok"] is True
    latest = latest_build(cat)
    assert latest is not None
    assert len(latest.snapshot_ids) == len(ENGINE_TABLES) == 9
    assert latest.snapshot_ids["curated.curated_fields_price_daily"] == res["snapshot_after"]
    for t in ENGINE_TABLES:
        if t != "curated.curated_fields_price_daily":
            assert latest.snapshot_ids[t] == init_snapshots[t], f"Snapshot of {t} was changed unexpectedly"
        assert latest.ready_through[t] == init_ready_through[t]
    assert latest.endpoint_watermark == init_wm


def test_run_column_op_fails_when_no_previous_build_exists(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from alpha_engine.iceberg_reader import ENGINE_TABLES
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_no_build", uri=f"sqlite:///{tmp_path}/cat_no_build.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "col1", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.curated_fields_price_daily", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "col1": [10.0],
    }, schema=init_schema.as_arrow()))

    def mock_runner(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "compile" in cmd_str:
            return "with final as (select date, security_id, col1 from src) select * from final"
        if "-f" in cmd and "/tmp/column_op.sql" in cmd:
            t = cat.load_table("curated.curated_fields_price_daily")
            t.overwrite(pa.Table.from_pydict({
                "date": [dt.date(2026, 9, 1)],
                "security_id": ["S1"],
                "col1": [11.0],
            }, schema=t.schema().as_arrow()))
            return "MERGE OK"
        return "OK"

    with pytest.raises(RuntimeError, match="No existing build found in curated.curated_build_log"):
        run_column_op(
            op="fix_columns",
            model="curated_fields_price_daily",
            table="curated.curated_fields_price_daily",
            key_cols=["date", "security_id"],
            columns=["col1"],
            types=None,
            reason="Test no previous build error",
            operator="alice",
            catalog=cat,
            cmd_runner=mock_runner,
        )

    assert latest_build(cat) is None


def test_column_op_build_log_data_build_id_format_and_ordering(tmp_path: Path):
    import re
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op
    from pipelines.modeling.stamp_build_id import new_build_id

    cat = SqlCatalog("test_cat_c1", uri=f"sqlite:///{tmp_path}/cat_c1.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "col1", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.curated_fields_price_daily", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "col1": [10.0],
    }, schema=init_schema.as_arrow()))

    dag_build_id = "2026-10-29T00-20-51Z"
    dag_time = dt.datetime(2026, 10, 29, 0, 20, 51, tzinfo=UTC)
    dag_build = BuildRow(
        data_build_id=dag_build_id,
        finished_at=dag_time,
        snapshot_ids={"curated.curated_fields_price_daily": tbl.current_snapshot().snapshot_id},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 9, 1)},
        endpoint_watermark={},
    )
    record_build(cat, dag_build)

    def mock_runner(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "compile" in cmd_str:
            return "with final as (select date, security_id, col1 from src) select * from final"
        if "-f" in cmd and "/tmp/column_op.sql" in cmd:
            t = cat.load_table("curated.curated_fields_price_daily")
            t.overwrite(pa.Table.from_pydict({
                "date": [dt.date(2026, 9, 1)],
                "security_id": ["S1"],
                "col1": [12.0],
            }, schema=t.schema().as_arrow()))
            return "MERGE OK"
        return "OK"

    res = run_column_op(
        op="fix_columns",
        model="curated_fields_price_daily",
        table="curated.curated_fields_price_daily",
        key_cols=["date", "security_id"],
        columns=["col1"],
        types=None,
        reason="Test C1 build id format and ordering",
        operator="alice",
        catalog=cat,
        cmd_runner=mock_runner,
    )
    assert res["invariant_ok"] is True

    latest_after_col_op = latest_build(cat)
    assert latest_after_col_op is not None
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}Z$", latest_after_col_op.data_build_id), (
        f"data_build_id {latest_after_col_op.data_build_id!r} does not match regex"
    )
    assert latest_after_col_op.data_build_id > dag_build_id
    assert latest_after_col_op.snapshot_ids["curated.curated_fields_price_daily"] == res["snapshot_after"]

    subsequent_dag_time = dt.datetime.now(UTC) + dt.timedelta(days=1)
    subsequent_dag_id = new_build_id(subsequent_dag_time)
    subsequent_dag_build = BuildRow(
        data_build_id=subsequent_dag_id,
        finished_at=subsequent_dag_time,
        snapshot_ids={"curated.curated_fields_price_daily": res["snapshot_after"]},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 9, 2)},
        endpoint_watermark={},
    )
    record_build(cat, subsequent_dag_build)

    latest_after_subsequent_dag = latest_build(cat)
    assert latest_after_subsequent_dag is not None
    assert latest_after_subsequent_dag.data_build_id == subsequent_dag_id


def test_resolve_data_build_id_empty_log(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pipelines.modeling.column_op import resolve_data_build_id
    from pipelines.modeling.stamp_build_id import new_build_id

    cat = SqlCatalog("test_cat_c", uri=f"sqlite:///{tmp_path}/cat_c.db", warehouse=f"file://{tmp_path}/wh_c")
    cat.create_namespace("curated")

    fin = dt.datetime(2026, 10, 29, 14, 0, 0, tzinfo=UTC)
    bid = resolve_data_build_id(cat, fin)
    assert bid == new_build_id(fin)
    assert bid == "2026-10-29T14-00-00Z"


def test_resolve_data_build_id_clock_skew(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pipelines.modeling.column_op import resolve_data_build_id

    cat = SqlCatalog("test_cat_b", uri=f"sqlite:///{tmp_path}/cat_b.db", warehouse=f"file://{tmp_path}/wh_b")
    cat.create_namespace("curated")

    future_id = "2026-10-29T15-30-00Z"
    future_time = dt.datetime(2026, 10, 29, 15, 30, 0, tzinfo=UTC)
    record_build(
        cat,
        BuildRow(
            data_build_id=future_id,
            finished_at=future_time,
            snapshot_ids={"curated.curated_fields_price_daily": 1},
            ready_through={"curated.curated_fields_price_daily": dt.date(2026, 9, 1)},
            endpoint_watermark={},
        ),
    )

    skewed_clock = dt.datetime(2026, 10, 29, 15, 20, 0, tzinfo=UTC)
    bid = resolve_data_build_id(cat, skewed_clock)
    assert bid == "2026-10-29T15-30-01Z"


def test_column_op_same_second_increments_and_latest_build(tmp_path: Path, monkeypatch):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import resolve_data_build_id, run_column_op
    from pipelines.modeling.stamp_build_id import new_build_id

    cat = SqlCatalog("test_cat_a", uri=f"sqlite:///{tmp_path}/cat_a.db", warehouse=f"file://{tmp_path}/wh_a")
    cat.create_namespace("curated")

    same_sec = dt.datetime(2026, 10, 29, 16, 0, 0, tzinfo=UTC)
    same_sec_id = new_build_id(same_sec)

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "col1", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.curated_fields_price_daily", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "col1": [10.0],
    }, schema=init_schema.as_arrow()))
    dag_snap = tbl.current_snapshot().snapshot_id

    dag_build = BuildRow(
        data_build_id=same_sec_id,
        finished_at=same_sec,
        snapshot_ids={"curated.curated_fields_price_daily": dag_snap},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 9, 1)},
        endpoint_watermark={},
    )
    record_build(cat, dag_build)

    expected_id = "2026-10-29T16-00-01Z"
    assert resolve_data_build_id(cat, same_sec) == expected_id

    class MockDateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return same_sec

    monkeypatch.setattr("pipelines.modeling.column_op.dt.datetime", MockDateTime)

    def mock_runner(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "compile" in cmd_str:
            return "with final as (select date, security_id, col1 from src) select * from final"
        if "-f" in cmd and "/tmp/column_op.sql" in cmd:
            t = cat.load_table("curated.curated_fields_price_daily")
            t.overwrite(pa.Table.from_pydict({
                "date": [dt.date(2026, 9, 1)],
                "security_id": ["S1"],
                "col1": [99.0],
            }, schema=t.schema().as_arrow()))
            return "MERGE OK"
        return "OK"

    res = run_column_op(
        op="fix_columns",
        model="curated_fields_price_daily",
        table="curated.curated_fields_price_daily",
        key_cols=["date", "security_id"],
        columns=["col1"],
        types=None,
        reason="Test collision in same second",
        operator="alice",
        catalog=cat,
        cmd_runner=mock_runner,
    )
    assert res["invariant_ok"] is True
    op_snap = res["snapshot_after"]
    assert op_snap != dag_snap

    latest = latest_build(cat)
    assert latest is not None
    assert latest.data_build_id == expected_id
    assert latest.snapshot_ids["curated.curated_fields_price_daily"] == op_snap


def test_extract_select_columns_nested_with_and_comments():
    from pipelines.modeling.column_op import extract_select_columns

    sql = """
    with final as (
        -- Hai chặng, as-of đặt ở chặng CÓ trục thời gian (chú thích có ngoặc):
        --   std_ar_listing (security_id, valid_from, valid_to)
        with listing_asof as (
            select a, b from x
        ),
        bridged as (
            select
                la.date,
                la.security_id,
                la.exchange_code,
                la.known_from as listing_known_from,
                sec.cik
            from listing_asof la
            join sec on sec.security_id = la.security_id
        ),
        entity_asof as (
            select cik, date, sector, industry, country_code, known_from, fama_industry
            from ent
        )
        select
            b.date,
            b.security_id,
            e.sector as vendor_sector,
            e.industry as vendor_industry,
            -- Mọi chứng khoán của nguồn hiện tại niêm yết ở Mỹ (spec 2026-10-05 §5.5).
            cast('US' as string) as market,
            b.exchange_code as exchange,
            e.country_code as country,
            -- known_from phải phủ CẢ HAI nhánh (giữ nguyên e.known_from thì exchange nằm ngoài)
            greatest(b.listing_known_from, e.known_from) as known_from,
            current_timestamp as loaded_at,
            e.fama_industry
        from bridged b
        left join entity_asof e on e.date = b.date and e.cik = b.cik
    )
    select * from final
    """
    cols = extract_select_columns(sql)
    assert cols == [
        "date",
        "security_id",
        "vendor_sector",
        "vendor_industry",
        "market",
        "exchange",
        "country",
        "known_from",
        "loaded_at",
        "fama_industry",
    ]
    assert cols[-1] == "fama_industry"


def test_run_column_op_add_columns_already_exists_skips_alter_and_merges(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_exists", uri=f"sqlite:///{tmp_path}/cat_exists.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    now = dt.datetime.now(UTC)
    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=now,
        snapshot_ids={"curated.curated_fields_price_daily": 100},
        ready_through={"curated.curated_fields_price_daily": dt.date(2026, 9, 1)},
        endpoint_watermark={"sharadar.stocks": (now, dt.date(2026, 9, 1))},
    )
    record_build(cat, init_build)

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "col1", DoubleType(), required=False),
        NestedField(4, "col2", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.curated_fields_price_daily", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "col1": [10.0],
        "col2": [0.0],
    }, schema=init_schema.as_arrow()))

    recorded_cmds = []

    def mock_runner(cmd, input=None):
        recorded_cmds.append(cmd)
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "compile" in cmd_str:
            return "with final as (select date, security_id, col1, col2 from src) select * from final"
        if "ALTER TABLE" in cmd_str:
            raise AssertionError("ALTER TABLE should not be called when columns already exist!")
        if "-f" in cmd and "/tmp/column_op.sql" in cmd:
            t_after = cat.load_table("curated.curated_fields_price_daily")
            t_after.overwrite(pa.Table.from_pydict({
                "date": [dt.date(2026, 9, 1)],
                "security_id": ["S1"],
                "col1": [10.0],
                "col2": [50.0],
            }, schema=t_after.schema().as_arrow()))
            return "MERGE OK"
        return "OK"

    res = run_column_op(
        op="add_columns",
        model="curated_fields_price_daily",
        table="curated.curated_fields_price_daily",
        key_cols=["date", "security_id"],
        columns=["col2"],
        types={"col2": "double"},
        reason="Rerun add_columns after failure",
        operator="alice",
        catalog=cat,
        cmd_runner=mock_runner,
    )

    assert res["invariant_ok"] is True
    assert not any("ALTER TABLE" in " ".join(c) if isinstance(c, list) else "ALTER TABLE" in str(c) for c in recorded_cmds)
    assert any("-f" in c and "/tmp/column_op.sql" in c for c in recorded_cmds if isinstance(c, list))


def test_run_column_op_add_columns_type_mismatch_raises_and_no_merge(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_mismatch", uri=f"sqlite:///{tmp_path}/cat_mismatch.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "col2", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.curated_fields_price_daily", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "col2": [10.0],
    }, schema=init_schema.as_arrow()))

    recorded_cmds = []

    def mock_runner(cmd, input=None):
        recorded_cmds.append(cmd)
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "compile" in cmd_str:
            return "with final as (select date, security_id, col2 from src) select * from final"
        return "OK"

    with pytest.raises(ValueError, match="already exists.*type"):
        run_column_op(
            op="add_columns",
            model="curated_fields_price_daily",
            table="curated.curated_fields_price_daily",
            key_cols=["date", "security_id"],
            columns=["col2"],
            types={"col2": "string"},
            reason="Type mismatch test",
            operator="alice",
            catalog=cat,
            cmd_runner=mock_runner,
        )

    assert not any("-f" in c and "/tmp/column_op.sql" in c for c in recorded_cmds if isinstance(c, list))
    assert not any("ALTER TABLE" in " ".join(c) if isinstance(c, list) else "ALTER TABLE" in str(c) for c in recorded_cmds)


def test_drop_columns_sql():
    from pipelines.modeling.column_op import drop_columns_sql
    assert drop_columns_sql("curated.t", ["a", "b"]) == "ALTER TABLE curated.t DROP COLUMNS (a, b)"


def test_run_column_op_drop_columns_refuses_when_model_still_selects_column(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_drop_refuse", uri=f"sqlite:///{tmp_path}/cat_drop_refuse.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "symbol", StringType(), required=False),
        NestedField(4, "x", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.t", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "symbol": ["AAPL"],
        "x": [10.0],
    }, schema=init_schema.as_arrow()))

    class MockRunner:
        def __init__(self):
            self.calls = []

        def __call__(self, cmd, input=None):
            self.calls.append(cmd)
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            if "compile" in cmd_str:
                return "with final as (select date, security_id, symbol, x from src) select * from final"
            return "OK"

    runner = MockRunner()

    with pytest.raises(ValueError, match="vẫn chọn cột bị bỏ"):
        run_column_op(
            op="drop_columns",
            model="m",
            table="curated.t",
            key_cols=[],
            columns=["symbol"],
            types=None,
            reason="r",
            operator="o",
            catalog=cat,
            cmd_runner=runner,
        )
    assert not any("DROP COLUMNS" in str(c) for c in runner.calls)


def test_run_column_op_drop_columns_order_mismatch_aborts(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_drop_order", uri=f"sqlite:///{tmp_path}/cat_drop_order.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "symbol", StringType(), required=False),
        NestedField(4, "x", DoubleType(), required=False),
        NestedField(5, "y", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.t", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "symbol": ["AAPL"],
        "x": [10.0],
        "y": [20.0],
    }, schema=init_schema.as_arrow()))

    class MockRunner:
        def __init__(self):
            self.calls = []

        def __call__(self, cmd, input=None):
            self.calls.append(cmd)
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            if "compile" in cmd_str:
                return "with final as (select date, security_id, y, x from src) select * from final"
            return "OK"

    runner = MockRunner()

    with pytest.raises(ColumnOrderMismatchError):
        run_column_op(
            op="drop_columns",
            model="m",
            table="curated.t",
            key_cols=[],
            columns=["symbol"],
            types=None,
            reason="r",
            operator="o",
            catalog=cat,
            cmd_runner=runner,
        )
    assert not any("DROP COLUMNS" in str(c) for c in runner.calls)


def test_run_column_op_drop_columns_full_flow(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_drop_flow", uri=f"sqlite:///{tmp_path}/cat_drop_flow.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    now = dt.datetime.now(UTC)
    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=now,
        snapshot_ids={"curated.t": 100},
        ready_through={"curated.t": dt.date(2026, 9, 1)},
        endpoint_watermark={"sharadar.stocks": (now, dt.date(2026, 9, 1))},
    )
    record_build(cat, init_build)

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "symbol", StringType(), required=False),
        NestedField(4, "x", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.t", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "symbol": ["AAPL"],
        "x": [10.0],
    }, schema=init_schema.as_arrow()))
    s_before = tbl.current_snapshot().snapshot_id

    class MockRunner:
        def __init__(self):
            self.calls = []

        def __call__(self, cmd, input=None):
            self.calls.append(cmd)
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            if "compile" in cmd_str:
                return "with final as (select date, security_id, x from src) select * from final"
            if "DROP COLUMNS" in cmd_str:
                with tbl.update_schema() as u:
                    u.delete_column("symbol")
                return "ALTER OK"
            return "OK"

    runner = MockRunner()

    res = run_column_op(
        op="drop_columns",
        model="m",
        table="curated.t",
        key_cols=[],
        columns=["symbol"],
        types=None,
        reason="Bỏ cột symbol",
        operator="bob",
        catalog=cat,
        cmd_runner=runner,
    )

    assert res["invariant_ok"] is True and res["snapshot_after"] == res["snapshot_before"]
    assert [f.name for f in cat.load_table("curated.t").schema().fields] == ["date", "security_id", "x"]

    log_tbl = cat.load_table("curated.curated_column_op_log")
    logs = log_tbl.scan().to_arrow().to_pylist()
    assert len(logs) == 1
    assert logs[0]["op"] == "drop_columns"
    assert logs[0]["columns"] == ["symbol"]
    assert logs[0]["invariant_ok"] is True
    assert logs[0]["snapshot_before"] == s_before
    assert logs[0]["snapshot_after"] == s_before

    b_tbl = cat.load_table("curated.curated_build_log")
    b_logs = b_tbl.scan().to_arrow().to_pylist()
    assert len(b_logs) == 1
    assert b_logs[0]["data_build_id"] == "2026-09-01T00-00-00Z"


def test_run_column_op_drop_columns_rerun_skips_already_dropped(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_drop_rerun", uri=f"sqlite:///{tmp_path}/cat_drop_rerun.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "x", DoubleType(), required=False),
    )
    tbl = cat.create_table("curated.t", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "x": [10.0],
    }, schema=init_schema.as_arrow()))
    s_before = tbl.current_snapshot().snapshot_id

    class MockRunner:
        def __init__(self):
            self.calls = []

        def __call__(self, cmd, input=None):
            self.calls.append(cmd)
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            if "compile" in cmd_str:
                return "with final as (select date, security_id, x from src) select * from final"
            return "OK"

    runner = MockRunner()

    res = run_column_op(
        op="drop_columns",
        model="m",
        table="curated.t",
        key_cols=[],
        columns=["symbol"],
        types=None,
        reason="Rerun drop symbol",
        operator="bob",
        catalog=cat,
        cmd_runner=runner,
    )

    assert not any("DROP COLUMNS" in str(c) for c in runner.calls)
    assert res["invariant_ok"] is True
    assert res["snapshot_after"] == res["snapshot_before"]

    log_tbl = cat.load_table("curated.curated_column_op_log")
    logs = log_tbl.scan().to_arrow().to_pylist()
    assert len(logs) == 1
    assert logs[0]["op"] == "drop_columns"
    assert logs[0]["invariant_ok"] is True


def test_rename_columns_sql():
    from pipelines.modeling.column_op import rename_columns_sql
    assert rename_columns_sql("curated.t", {"a": "b"}) == ["ALTER TABLE curated.t RENAME COLUMN a TO b"]
    assert rename_columns_sql("standardize.t", {"vendor_market_cap": "market_cap", "foo": "bar"}) == [
        "ALTER TABLE standardize.t RENAME COLUMN vendor_market_cap TO market_cap",
        "ALTER TABLE standardize.t RENAME COLUMN foo TO bar",
    ]
    assert rename_columns_sql("curated.t", "a", "b") == "ALTER TABLE curated.t RENAME COLUMN a TO b"


def test_rename_refuses_when_model_still_selects_old_name(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_rename_refuse", uri=f"sqlite:///{tmp_path}/cat_rename_refuse.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("standardize")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "vendor_market_cap", DoubleType(), required=False),
    )
    tbl = cat.create_table("standardize.std_ac_valuation_metric", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "vendor_market_cap": [100.0],
    }, schema=init_schema.as_arrow()))

    class MockRunner:
        def __init__(self):
            self.calls = []

        def __call__(self, cmd, input=None):
            self.calls.append(cmd)
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            if "compile" in cmd_str:
                return "with final as (select date, security_id, vendor_market_cap from src) select * from final"
            return "OK"

    runner = MockRunner()

    with pytest.raises(ValueError, match="vẫn chọn cột cũ|cột cũ"):
        run_column_op(
            op="rename_columns",
            model="std_ac_valuation_metric",
            table="standardize.std_ac_valuation_metric",
            key_cols=[],
            columns=[],
            types=None,
            reason="rename",
            operator="tester",
            catalog=cat,
            cmd_runner=runner,
            renames={"vendor_market_cap": "market_cap"},
        )
    assert not any("RENAME COLUMN" in str(c) for c in runner.calls)


def test_rename_refuses_when_new_name_exists(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_rename_exists", uri=f"sqlite:///{tmp_path}/cat_rename_exists.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("standardize")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "vendor_market_cap", DoubleType(), required=False),
        NestedField(4, "market_cap", DoubleType(), required=False),
    )
    tbl = cat.create_table("standardize.std_ac_valuation_metric", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "vendor_market_cap": [100.0],
        "market_cap": [100.0],
    }, schema=init_schema.as_arrow()))

    class MockRunner:
        def __init__(self):
            self.calls = []

        def __call__(self, cmd, input=None):
            self.calls.append(cmd)
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            if "compile" in cmd_str:
                return "with final as (select date, security_id, market_cap from src) select * from final"
            return "OK"

    runner = MockRunner()

    with pytest.raises(ValueError, match="đã tồn tại|already exists"):
        run_column_op(
            op="rename_columns",
            model="std_ac_valuation_metric",
            table="standardize.std_ac_valuation_metric",
            key_cols=[],
            columns=[],
            types=None,
            reason="rename",
            operator="tester",
            catalog=cat,
            cmd_runner=runner,
            renames={"vendor_market_cap": "market_cap"},
        )
    assert not any("RENAME COLUMN" in str(c) for c in runner.calls)


def test_standardize_namespace_resolves_model_path():
    from pipelines.modeling.column_op import resolve_model_path
    path = resolve_model_path("standardize.std_ac_valuation_metric")
    assert path.is_file()
    assert path.name == "std_ac_valuation_metric.sql"
    assert "analytics/dbt/models/standardize" in str(path)


def test_raw_namespace_refused():
    from pipelines.modeling.column_op import resolve_model_path, run_column_op
    with pytest.raises(ValueError, match="raw"):
        resolve_model_path("raw.raw_sharadar_sep")

    with pytest.raises(ValueError, match="raw"):
        run_column_op(
            op="drop_columns",
            model="raw_sharadar_sep",
            table="raw.raw_sharadar_sep",
            key_cols=[],
            columns=["pit_basis"],
            types=None,
            reason="test",
            operator="tester",
        )


def test_run_column_op_rename_columns_order_mismatch_aborts(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import ColumnOrderMismatchError, run_column_op

    cat = SqlCatalog("test_cat_rename_order", uri=f"sqlite:///{tmp_path}/cat_rename_order.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("standardize")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "vendor_market_cap", DoubleType(), required=False),
        NestedField(4, "x", DoubleType(), required=False),
    )
    tbl = cat.create_table("standardize.std_ac_valuation_metric", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "vendor_market_cap": [100.0],
        "x": [1.0],
    }, schema=init_schema.as_arrow()))

    class MockRunner:
        def __init__(self):
            self.calls = []

        def __call__(self, cmd, input=None):
            self.calls.append(cmd)
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            if "compile" in cmd_str:
                return "with final as (select date, security_id, x, market_cap from src) select * from final"
            return "OK"

    runner = MockRunner()

    with pytest.raises(ColumnOrderMismatchError):
        run_column_op(
            op="rename_columns",
            model="std_ac_valuation_metric",
            table="standardize.std_ac_valuation_metric",
            key_cols=[],
            columns=[],
            types=None,
            reason="rename",
            operator="tester",
            catalog=cat,
            cmd_runner=runner,
            renames={"vendor_market_cap": "market_cap"},
        )
    assert not any("RENAME COLUMN" in str(c) for c in runner.calls)


def test_run_column_op_rename_columns_full_flow(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_rename_flow", uri=f"sqlite:///{tmp_path}/cat_rename_flow.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("standardize")
    cat.create_namespace("curated")

    now = dt.datetime.now(UTC)
    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=now,
        snapshot_ids={"standardize.std_ac_valuation_metric": 100},
        ready_through={"standardize.std_ac_valuation_metric": dt.date(2026, 9, 1)},
        endpoint_watermark={"sharadar.sf1": (now, dt.date(2026, 9, 1))},
    )
    record_build(cat, init_build)

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "vendor_market_cap", DoubleType(), required=False),
    )
    tbl = cat.create_table("standardize.std_ac_valuation_metric", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "vendor_market_cap": [100.0],
    }, schema=init_schema.as_arrow()))
    s_before = tbl.current_snapshot().snapshot_id

    class MockRunner:
        def __init__(self):
            self.calls = []

        def __call__(self, cmd, input=None):
            self.calls.append(cmd)
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            if "compile" in cmd_str:
                return "with final as (select date, security_id, market_cap from src) select * from final"
            if "RENAME COLUMN" in cmd_str:
                with tbl.update_schema() as u:
                    u.rename_column("vendor_market_cap", "market_cap")
                return "ALTER OK"
            return "OK"

    runner = MockRunner()

    res = run_column_op(
        op="rename_columns",
        model="std_ac_valuation_metric",
        table="standardize.std_ac_valuation_metric",
        key_cols=[],
        columns=[],
        types=None,
        reason="Đổi tên vendor_market_cap thành market_cap",
        operator="tester",
        catalog=cat,
        cmd_runner=runner,
        renames={"vendor_market_cap": "market_cap"},
    )

    assert res["invariant_ok"] is True and res["snapshot_after"] == res["snapshot_before"]
    assert [f.name for f in cat.load_table("standardize.std_ac_valuation_metric").schema().fields] == ["date", "security_id", "market_cap"]

    log_tbl = cat.load_table("curated.curated_column_op_log")
    logs = log_tbl.scan().to_arrow().to_pylist()
    assert len(logs) == 1
    assert logs[0]["op"] == "rename_columns"
    assert logs[0]["table_name"] == "standardize.std_ac_valuation_metric"
    assert logs[0]["columns"] == ["vendor_market_cap:market_cap"]
    assert logs[0]["invariant_ok"] is True
    assert logs[0]["snapshot_before"] == s_before
    assert logs[0]["snapshot_after"] == s_before

    b_tbl = cat.load_table("curated.curated_build_log")
    b_logs = b_tbl.scan().to_arrow().to_pylist()
    assert len(b_logs) == 1
    assert b_logs[0]["data_build_id"] == "2026-09-01T00-00-00Z"


def test_cli_rename_columns_flags(monkeypatch):
    from pipelines.modeling.column_op import main

    captured = {}

    def mock_run_column_op(**kwargs):
        captured.update(kwargs)
        return {"invariant_ok": True}

    monkeypatch.setattr("pipelines.modeling.column_op.run_column_op", mock_run_column_op)
    monkeypatch.setattr("pipelines.modeling.column_op.load_catalog", lambda cat: None)

    code = main([
        "--op", "rename_columns",
        "--table", "standardize.std_ac_valuation_metric",
        "--rename", "vendor_market_cap:market_cap",
        "--reason", "Test CLI rename",
        "--operator", "tester",
    ])
    assert code == 0
    assert captured["op"] == "rename_columns"
    assert captured["table"] == "standardize.std_ac_valuation_metric"
    assert captured["model"] == "std_ac_valuation_metric"
    assert captured["renames"] == {"vendor_market_cap": "market_cap"}

    with pytest.raises(SystemExit):
        main([
            "--op", "rename_columns",
            "--table", "standardize.std_ac_valuation_metric",
            "--reason", "Missing rename",
            "--operator", "tester",
        ])


def test_resolve_model_path_with_namespace_prefix():
    from pipelines.modeling.column_op import resolve_model_path

    p1 = resolve_model_path("curated.curated_fields_vwap_daily", namespace_prefix="rpa")
    assert p1.name == "curated_fields_vwap_daily.sql"
    assert "curated" in str(p1)

    p2 = resolve_model_path("rpa_cur.curated_fields_vwap_daily", namespace_prefix="rpa")
    assert p2.name == "curated_fields_vwap_daily.sql"

    p3 = resolve_model_path("standardize.std_ac_valuation_metric", namespace_prefix="rpa")
    assert p3.name == "std_ac_valuation_metric.sql"
    assert "standardize" in str(p3)

    p4 = resolve_model_path("rpa_std.std_ac_valuation_metric", namespace_prefix="rpa")
    assert p4.name == "std_ac_valuation_metric.sql"

    with pytest.raises(ValueError, match="Namespace 'raw' is not supported"):
        resolve_model_path("raw.raw_sharadar_stocks", namespace_prefix="rpa")

    with pytest.raises(ValueError, match="Namespace 'rpa_raw' is not supported"):
        resolve_model_path("rpa_raw.raw_sharadar_stocks", namespace_prefix="rpa")


def test_run_column_op_namespace_prefix_rpa_never_mentions_bare_curated_or_standardize(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, LongType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import run_column_op

    cat = SqlCatalog("test_cat_rpa", uri=f"sqlite:///{tmp_path}/cat_rpa.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("rpa_std")
    cat.create_namespace("rpa_cur")

    schema_val = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "vendor_market_cap", DoubleType(), required=False),
    )
    tbl_val = cat.create_table("rpa_std.std_ac_valuation_metric", schema=schema_val)
    tbl_val.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "vendor_market_cap": [100.0],
    }, schema=schema_val.as_arrow()))

    recorded_cmds: list[str] = []
    recorded_inputs: list[str] = []

    class MockRunner:
        def __call__(self, cmd, input=None):
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            recorded_cmds.append(cmd_str)
            if input:
                recorded_inputs.append(str(input))

            if "compile" in cmd_str:
                if "std_ac_valuation_metric" in cmd_str:
                    return "with final as (select date, security_id, market_cap from src) select * from final"
                if "__fam_vwap" in cmd_str:
                    return "with final as (select date, security_id, raw_vwap, trade_count from src) select * from final"
                if "std_tx_daily_price_bar" in cmd_str:
                    return "with final as (select date, security_id, raw_close from src) select * from final"
                return "select * from final"

            if "RENAME COLUMN" in cmd_str:
                with tbl_val.update_schema() as u:
                    u.rename_column("vendor_market_cap", "market_cap")
                return "ALTER OK"

            if "ADD COLUMNS" in cmd_str:
                with tbl_vwap.update_schema() as u:
                    u.add_column("trade_count", LongType())
                return "ALTER OK"

            if "DROP COLUMNS" in cmd_str:
                with tbl_price.update_schema() as u:
                    u.delete_column("pit_basis")
                return "ALTER OK"

            return "OK"

    runner = MockRunner()

    res_rename = run_column_op(
        op="rename_columns",
        model="std_ac_valuation_metric",
        table="standardize.std_ac_valuation_metric",
        key_cols=[],
        columns=[],
        types=None,
        reason="Rename vendor_market_cap",
        operator="tester",
        catalog=cat,
        cmd_runner=runner,
        renames={"vendor_market_cap": "market_cap"},
        namespace_prefix="rpa",
    )
    assert res_rename["invariant_ok"] is True

    schema_price = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "raw_close", DoubleType(), required=False),
        NestedField(4, "pit_basis", StringType(), required=False),
    )
    tbl_price = cat.create_table("rpa_std.std_tx_daily_price_bar", schema=schema_price)
    tbl_price.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "raw_close": [50.0],
        "pit_basis": ["observation"],
    }, schema=schema_price.as_arrow()))

    res_drop = run_column_op(
        op="drop_columns",
        model="std_tx_daily_price_bar",
        table="standardize.std_tx_daily_price_bar",
        key_cols=[],
        columns=["pit_basis"],
        types=None,
        reason="Drop pit_basis",
        operator="tester",
        catalog=cat,
        cmd_runner=runner,
        namespace_prefix="rpa",
    )
    assert res_drop["invariant_ok"] is True

    schema_vwap = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "raw_vwap", DoubleType(), required=False),
    )
    tbl_vwap = cat.create_table("rpa_cur.__fam_vwap", schema=schema_vwap)
    tbl_vwap.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "raw_vwap": [10.0],
    }, schema=schema_vwap.as_arrow()))

    res_add = run_column_op(
        op="add_columns",
        model="__fam_vwap",
        table="curated.__fam_vwap",
        key_cols=["date", "security_id"],
        columns=["trade_count"],
        types={"trade_count": "bigint"},
        reason="Add trade_count",
        operator="tester",
        catalog=cat,
        cmd_runner=runner,
        namespace_prefix="rpa",
    )
    assert res_add["invariant_ok"] is True

    all_executed = recorded_cmds + recorded_inputs
    for item in all_executed:
        assert "curated." not in item, f"Lệnh chứa 'curated.' trần: {item}"
        assert "standardize." not in item, f"Lệnh chứa 'standardize.' trần: {item}"

    log_tbl = cat.load_table("rpa_cur.curated_column_op_log")
    logs = log_tbl.scan().to_arrow().to_pylist()
    assert len(logs) == 3
    tables_logged = {l["table_name"] for l in logs}
    assert tables_logged == {
        "rpa_std.std_ac_valuation_metric",
        "rpa_std.std_tx_daily_price_bar",
        "rpa_cur.__fam_vwap",
    }


def test_cli_namespace_prefix_flags(monkeypatch):
    from pipelines.modeling.column_op import main

    captured = {}

    def mock_run_column_op(**kwargs):
        captured.update(kwargs)
        return {"invariant_ok": True}

    monkeypatch.setattr("pipelines.modeling.column_op.run_column_op", mock_run_column_op)
    monkeypatch.setattr("pipelines.modeling.column_op.load_catalog", lambda cat: None)

    code = main([
        "--op", "rename_columns",
        "--table", "standardize.std_ac_valuation_metric",
        "--rename", "vendor_market_cap:market_cap",
        "--reason", "Test prefix",
        "--operator", "tester",
        "--namespace-prefix", "rpa",
    ])
    assert code == 0
    assert captured["namespace_prefix"] == "rpa"


def test_run_column_op_drop_columns_with_pending_renames_passes_assert_and_without_pending_fails(tmp_path: Path):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType
    import pyarrow as pa
    from pipelines.modeling.column_op import ColumnOrderMismatchError, run_column_op

    cat = SqlCatalog("test_cat_pending_renames", uri=f"sqlite:///{tmp_path}/cat_pending.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("curated")
    cat.create_namespace("standardize")

    init_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "vendor_market_cap", DoubleType(), required=False),
        NestedField(4, "pit_basis", StringType(), required=False),
    )
    tbl = cat.create_table("standardize.std_ac_valuation_metric", schema=init_schema)
    tbl.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "vendor_market_cap": [100.0],
        "pit_basis": ["observation"],
    }, schema=init_schema.as_arrow()))

    class MockRunner:
        def __init__(self):
            self.calls = []

        def __call__(self, cmd, input=None):
            self.calls.append(cmd)
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            if "compile" in cmd_str:
                return "with final as (select date, security_id, market_cap from src) select * from final"
            if "DROP COLUMNS (pit_basis)" in cmd_str:
                with tbl.update_schema() as u:
                    u.delete_column("pit_basis")
                return "ALTER OK"
            return "OK"

    runner1 = MockRunner()
    with pytest.raises(ColumnOrderMismatchError) as exc_info:
        run_column_op(
            op="drop_columns",
            model="std_ac_valuation_metric",
            table="standardize.std_ac_valuation_metric",
            key_cols=[],
            columns=["pit_basis"],
            types=None,
            reason="test drop without pending_renames",
            operator="tester",
            catalog=cat,
            cmd_runner=runner1,
        )
    assert "vendor_market_cap" in str(exc_info.value)
    assert not any("DROP COLUMNS" in str(c) for c in runner1.calls)

    runner2 = MockRunner()
    res = run_column_op(
        op="drop_columns",
        model="std_ac_valuation_metric",
        table="standardize.std_ac_valuation_metric",
        key_cols=[],
        columns=["pit_basis"],
        types=None,
        reason="test drop with pending_renames",
        operator="tester",
        catalog=cat,
        cmd_runner=runner2,
        pending_renames={"vendor_market_cap": "market_cap"},
    )
    assert res["invariant_ok"] is True
    assert any("DROP COLUMNS" in str(c) for c in runner2.calls)
    fields_after = {f.name.lower() for f in tbl.schema().fields}
    assert "pit_basis" not in fields_after
    assert "vendor_market_cap" in fields_after


