from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import pytest

from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import DateType, DoubleType, LongType, NestedField, StringType
import pyarrow as pa

from pipelines.modeling.build_log import BuildRow, record_build
from scripts.dev.erd_b_cutover import (
    _default_runner,
    build_raw_rebuild_command,
    get_incremental_standardize_models,
    run_cutover,
)

UTC = dt.timezone.utc


def test_plan_mode_never_calls_runner(tmp_path: Path):
    calls = []

    def mock_runner(cmd, input=None):
        calls.append(cmd)
        return "OK"

    res = run_cutover(
        prefix="rpa",
        mode="plan",
        runner=mock_runner,
        repo_root=tmp_path,
        snapshots_dir=tmp_path,
    )
    assert res["prefix"] == "rpa"
    assert len(calls) == 0
    assert not (tmp_path / "snapshots-before-rpa.json").exists()

    cur_step = next(s for s in res["steps"] if s["layer"] == "curated")
    drop_act = next(a for a in cur_step["actions"] if "drop_columns" in a and "curated_universe_membership" in a)
    dbt_act = next(a for a in cur_step["actions"] if "dbt build curated" in a)
    assert "rpa_cur.curated_universe_membership" in drop_act
    assert "symbol" in drop_act
    assert cur_step["actions"].index(drop_act) < cur_step["actions"].index(dbt_act)
    assert dbt_act == "dbt build curated, recompute_from 1990-01-01"

    res_real = run_cutover(
        prefix="real",
        mode="plan",
        runner=mock_runner,
        repo_root=tmp_path,
        snapshots_dir=tmp_path,
    )
    cur_step_real = next(s for s in res_real["steps"] if s["layer"] == "curated")
    drop_act_real = next(a for a in cur_step_real["actions"] if "drop_columns" in a and "curated_universe_membership" in a)
    assert "curated.curated_universe_membership" in drop_act_real
    assert "symbol" in drop_act_real


def test_order_of_commands_and_rpa_prefix_isolation(tmp_path: Path):
    cat = SqlCatalog("test_cat_cutover_rpa", uri=f"sqlite:///{tmp_path}/cat_cutover_rpa.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("rpa_raw")
    cat.create_namespace("rpa_std")
    cat.create_namespace("rpa_cur")

    raw_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "ticker", StringType(), required=False),
        NestedField(3, "volume", DoubleType(), required=False),
    )
    raw_tables = [
        "rpa_raw.raw_sharadar_stocks",
        "rpa_raw.raw_sharadar_stocks__unresolved",
        "rpa_raw.raw_sharadar_funds",
        "rpa_raw.raw_sharadar_funds__unresolved",
    ]
    for rt in raw_tables:
        t = cat.create_table(rt, schema=raw_schema)
        t.append(pa.Table.from_pydict({
            "date": [dt.date(2026, 9, 1)],
            "ticker": ["AAPL"],
            "volume": [1000.0],
        }, schema=raw_schema.as_arrow()))

    log_schema = Schema(
        NestedField(1, "source", StringType(), required=False),
        NestedField(2, "endpoint", StringType(), required=False),
        NestedField(3, "run_date", StringType(), required=False),
    )
    log_tbl = cat.create_table("rpa_raw.raw_load_log", schema=log_schema)
    log_tbl.append(pa.Table.from_pydict({
        "source": ["sharadar", "sharadar", "sharadar", "alpaca"],
        "endpoint": ["stocks", "funds", "actions", "daily_bars"],
        "run_date": ["2016-01-05", "2016-01-05", "2016-01-05", "2016-01-05"],
    }, schema=log_schema.as_arrow()))

    std_val_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "vendor_market_cap", DoubleType(), required=False),
        NestedField(4, "pit_basis", StringType(), required=False),
    )
    tbl_val = cat.create_table("rpa_std.std_ac_valuation_metric", schema=std_val_schema)
    tbl_val.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "vendor_market_cap": [100.0],
        "pit_basis": ["observation"],
    }, schema=std_val_schema.as_arrow()))

    std_price_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "raw_close", DoubleType(), required=False),
        NestedField(4, "pit_basis", StringType(), required=False),
    )
    tbl_price = cat.create_table("rpa_std.std_tx_daily_price_bar", schema=std_price_schema)
    tbl_price.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "raw_close": [50.0],
        "pit_basis": ["observation"],
    }, schema=std_price_schema.as_arrow()))

    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=dt.datetime.now(UTC),
        snapshot_ids={},
        ready_through={},
        endpoint_watermark={},
    )
    record_build(cat, init_build, table_name="rpa_cur.curated_build_log")

    cur_vwap_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "raw_vwap", DoubleType(), required=False),
    )
    tbl_fam_vwap = cat.create_table("rpa_cur.__fam_vwap", schema=cur_vwap_schema)
    tbl_fam_vwap.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "raw_vwap": [10.0],
    }, schema=cur_vwap_schema.as_arrow()))

    tbl_fields_vwap = cat.create_table("rpa_cur.curated_fields_vwap_daily", schema=cur_vwap_schema)
    tbl_fields_vwap.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "raw_vwap": [10.0],
    }, schema=cur_vwap_schema.as_arrow()))

    cur_ratios_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "pe", DoubleType(), required=False),
    )
    tbl_fam_ratios = cat.create_table("rpa_cur.__fam_ratios", schema=cur_ratios_schema)
    tbl_fam_ratios.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "pe": [15.0],
    }, schema=cur_ratios_schema.as_arrow()))

    tbl_fields_ratios = cat.create_table("rpa_cur.curated_fields_ratios_daily", schema=cur_ratios_schema)
    tbl_fields_ratios.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "pe": [15.0],
    }, schema=cur_ratios_schema.as_arrow()))

    cur_univ_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "symbol", StringType(), required=False),
        NestedField(4, "in_universe", LongType(), required=False),
    )
    tbl_univ = cat.create_table("rpa_cur.curated_universe_membership", schema=cur_univ_schema)
    tbl_univ.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "symbol": ["AAPL"],
        "in_universe": [1],
    }, schema=cur_univ_schema.as_arrow()))

    recorded_cmds: list[str] = []

    class MockRunner:
        def __init__(self):
            self.val_compile_count = 0

        def __call__(self, cmd, input=None):
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            recorded_cmds.append(cmd_str)

            if "compile" in cmd_str:
                if "std_ac_valuation_metric" in cmd_str:
                    return "with final as (select date, security_id, market_cap from src) select * from final"
                if "std_tx_daily_price_bar" in cmd_str:
                    return "with final as (select date, security_id, raw_close from src) select * from final"
                if "__fam_vwap" in cmd_str:
                    return "with final as (select date, security_id, raw_vwap, num_trades from src) select * from final"
                if "curated_fields_vwap_daily" in cmd_str:
                    return "with final as (select date, security_id, raw_vwap, num_trades from src) select * from final"
                if "__fam_ratios" in cmd_str or "curated_fields_ratios_daily" in cmd_str:
                    return "with final as (select date, security_id, pe, net_income_common_ttm, operating_income_ttm from src) select * from final"
                if "curated_universe_membership" in cmd_str:
                    return "with final as (select date, security_id, in_universe from src) select * from final"
                return "select * from final"

            if "ALTER TABLE" in cmd_str and "RENAME COLUMN volume TO split_adj_volume" in cmd_str:
                for rt in raw_tables:
                    if f"ALTER TABLE {rt} " in cmd_str:
                        t = cat.load_table(rt)
                        with t.update_schema() as u:
                            u.rename_column("volume", "split_adj_volume")
                return "ALTER OK"

            if "RENAME COLUMN vendor_market_cap TO market_cap" in cmd_str:
                with tbl_val.update_schema() as u:
                    u.rename_column("vendor_market_cap", "market_cap")
                return "ALTER OK"

            if "DROP COLUMNS (pit_basis)" in cmd_str:
                if "std_ac_valuation_metric" in cmd_str:
                    with tbl_val.update_schema() as u:
                        u.delete_column("pit_basis")
                if "std_tx_daily_price_bar" in cmd_str:
                    with tbl_price.update_schema() as u:
                        u.delete_column("pit_basis")
                return "ALTER OK"

            if "ADD COLUMNS (num_trades bigint)" in cmd_str:
                if "__fam_vwap" in cmd_str:
                    with tbl_fam_vwap.update_schema() as u:
                        u.add_column("num_trades", LongType())
                if "curated_fields_vwap_daily" in cmd_str:
                    with tbl_fields_vwap.update_schema() as u:
                        u.add_column("num_trades", LongType())
                return "ALTER OK"

            if "ADD COLUMNS (net_income_common_ttm double, operating_income_ttm double)" in cmd_str:
                if "__fam_ratios" in cmd_str:
                    with tbl_fam_ratios.update_schema() as u:
                        u.add_column("net_income_common_ttm", DoubleType())
                        u.add_column("operating_income_ttm", DoubleType())
                if "curated_fields_ratios_daily" in cmd_str:
                    with tbl_fields_ratios.update_schema() as u:
                        u.add_column("net_income_common_ttm", DoubleType())
                        u.add_column("operating_income_ttm", DoubleType())
                return "ALTER OK"

            if "DROP COLUMNS (symbol)" in cmd_str:
                if "curated_universe_membership" in cmd_str:
                    with tbl_univ.update_schema() as u:
                        u.delete_column("symbol")
                return "ALTER OK"

            return "OK"

    runner = MockRunner()

    ops_data = {
        "standardize": {
            "rename_columns": [
                {
                    "table": "standardize.std_ac_valuation_metric",
                    "renames": {"vendor_market_cap": "market_cap"}
                }
            ],
            "drop_columns": [
                {
                    "table": "standardize.std_ac_valuation_metric",
                    "columns": ["pit_basis"]
                },
                {
                    "table": "standardize.std_tx_daily_price_bar",
                    "columns": ["pit_basis"]
                }
            ]
        },
        "curated": {
            "add_columns": [
                {
                    "table": "curated.__fam_vwap",
                    "columns": ["num_trades"],
                    "types": {"num_trades": "bigint"}
                },
                {
                    "table": "curated.curated_fields_vwap_daily",
                    "columns": ["num_trades"],
                    "types": {"num_trades": "bigint"}
                },
                {
                    "table": "curated.__fam_ratios",
                    "columns": ["net_income_common_ttm", "operating_income_ttm"],
                    "types": {"net_income_common_ttm": "double", "operating_income_ttm": "double"}
                },
                {
                    "table": "curated.curated_fields_ratios_daily",
                    "columns": ["net_income_common_ttm", "operating_income_ttm"],
                    "types": {"net_income_common_ttm": "double", "operating_income_ttm": "double"}
                }
            ],
            "drop_columns": [
                {
                    "table": "curated.curated_universe_membership",
                    "columns": ["symbol"],
                    "reason": "C1: drop symbol"
                }
            ]
        }
    }
    ops_file = tmp_path / "test_ops.json"
    ops_file.write_text(json.dumps(ops_data, indent=2), encoding="utf-8")

    manifest_data = {
        "nodes": {
            "model.alpha_lakehouse_dbt.std_ac_valuation_metric": {
                "resource_type": "model",
                "fqn": ["alpha_lakehouse_dbt", "standardize", "accounting", "std_ac_valuation_metric"],
                "config": {"materialized": "incremental"},
                "alias": "std_ac_valuation_metric"
            },
            "model.alpha_lakehouse_dbt.std_tx_daily_price_bar": {
                "resource_type": "model",
                "fqn": ["alpha_lakehouse_dbt", "standardize", "transaction", "std_tx_daily_price_bar"],
                "config": {"materialized": "incremental"},
                "alias": "std_tx_daily_price_bar"
            }
        }
    }
    manifest_file = tmp_path / "manifest.json"
    manifest_file.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

    res = run_cutover(
        prefix="rpa",
        mode="execute",
        runner=runner,
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
    )
    assert res["status"] == "success"

    snap_file = tmp_path / "snapshots-before-rpa.json"
    assert snap_file.exists()
    snap_content = json.loads(snap_file.read_text(encoding="utf-8"))
    assert snap_content["prefix"] == "rpa"

    import re
    for cmd_str in recorded_cmds:
        assert not re.search(r"\braw\.raw_sharadar", cmd_str), f"Chứa raw trần: {cmd_str}"
        assert not re.search(r"\bstandardize\.std_", cmd_str), f"Chứa standardize trần: {cmd_str}"
        assert not re.search(r"\bcurated\.curated_", cmd_str), f"Chứa curated trần: {cmd_str}"
        assert not re.search(r"\bcurated\.__fam_", cmd_str), f"Chứa curated trần: {cmd_str}"

    raw_alter_idx = next(i for i, c in enumerate(recorded_cmds) if "ALTER TABLE rpa_raw." in c)
    spark_submit_idx = next(i for i, c in enumerate(recorded_cmds) if "spark-submit" in c and "--rebuild-endpoint" in c)
    std_val_drop_idx = next(i for i, c in enumerate(recorded_cmds) if "DROP COLUMNS (pit_basis)" in c and "rpa_std.std_ac_valuation_metric" in c)
    std_val_rename_idx = next(i for i, c in enumerate(recorded_cmds) if "RENAME COLUMN vendor_market_cap TO market_cap" in c and "rpa_std.std_ac_valuation_metric" in c)
    std_dbt_idx = next(i for i, c in enumerate(recorded_cmds) if "dbt build" in c and "--select standardize" in c)
    cur_drop_idx = next(i for i, c in enumerate(recorded_cmds) if "DROP COLUMNS (symbol)" in c and "rpa_cur.curated_universe_membership" in c)
    cur_dbt_idx = next(i for i, c in enumerate(recorded_cmds) if "dbt build" in c and "--select curated" in c)

    assert raw_alter_idx < spark_submit_idx
    assert spark_submit_idx < std_val_drop_idx
    assert std_val_drop_idx < std_val_rename_idx
    assert std_val_rename_idx < std_dbt_idx
    assert std_dbt_idx < cur_drop_idx
    assert cur_drop_idx < cur_dbt_idx
    assert '"recompute_from": "1990-01-01"' in recorded_cmds[cur_dbt_idx]

    second_cmds = []

    class SecondMockRunner:
        def __call__(self, cmd, input=None):
            second_cmds.append(" ".join(cmd) if isinstance(cmd, list) else str(cmd))
            return "OK"

    second_runner = SecondMockRunner()
    res2 = run_cutover(
        prefix="rpa",
        mode="execute",
        runner=second_runner,
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
    )
    assert res2["status"] == "success"
    assert len(second_cmds) == 0, f"Lần chạy thứ hai vẫn gọi lệnh: {second_cmds}"


def test_missing_column_op_for_incremental_table_raises(tmp_path: Path):
    cat = SqlCatalog("test_cat_missing_op", uri=f"sqlite:///{tmp_path}/cat_missing_op.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("standardize")
    cat.create_namespace("curated")
    cat.create_namespace("raw")

    schema_inc = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "pit_basis", StringType(), required=False),
    )
    cat.create_table("standardize.std_tx_benchmark_price_bar", schema=schema_inc)

    manifest_data = {
        "nodes": {
            "model.alpha_lakehouse_dbt.std_tx_benchmark_price_bar": {
                "resource_type": "model",
                "fqn": ["alpha_lakehouse_dbt", "standardize", "transaction", "std_tx_benchmark_price_bar"],
                "config": {"materialized": "incremental"},
                "alias": "std_tx_benchmark_price_bar"
            }
        }
    }
    manifest_file = tmp_path / "manifest.json"
    manifest_file.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

    ops_data = {
        "standardize": {
            "rename_columns": [],
            "drop_columns": [
                {
                    "table": "standardize.std_ac_valuation_metric",
                    "columns": ["pit_basis"]
                }
            ]
        },
        "curated": {"add_columns": []}
    }
    ops_file = tmp_path / "ops_missing.json"
    ops_file.write_text(json.dumps(ops_data, indent=2), encoding="utf-8")

    def mock_runner(cmd, input=None):
        return "OK"

    with pytest.raises(RuntimeError, match="Thiếu thao tác column_op cho bảng incremental"):
        run_cutover(
            prefix="real",
            mode="execute",
            runner=mock_runner,
            catalog=cat,
            repo_root=tmp_path,
            manifest_path=manifest_file,
            ops_config_path=ops_file,
            snapshots_dir=tmp_path,
        )


def test_cutover_real_prefix(tmp_path: Path):
    cat = SqlCatalog("test_cat_cutover_real", uri=f"sqlite:///{tmp_path}/cat_cutover_real.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("raw")
    cat.create_namespace("standardize")
    cat.create_namespace("curated")

    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=dt.datetime.now(UTC),
        snapshot_ids={},
        ready_through={},
        endpoint_watermark={},
    )
    record_build(cat, init_build, table_name="curated.curated_build_log")

    raw_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "ticker", StringType(), required=False),
        NestedField(3, "split_adj_volume", DoubleType(), required=False),
    )
    for rt in [
        "raw.raw_sharadar_stocks",
        "raw.raw_sharadar_stocks__unresolved",
        "raw.raw_sharadar_funds",
        "raw.raw_sharadar_funds__unresolved",
    ]:
        cat.create_table(rt, schema=raw_schema)

    cur_univ_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "symbol", StringType(), required=False),
    )
    tbl_univ = cat.create_table("curated.curated_universe_membership", schema=cur_univ_schema)
    tbl_univ.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "symbol": ["AAPL"],
    }, schema=cur_univ_schema.as_arrow()))

    ops_data = {
        "standardize": {"rename_columns": [], "drop_columns": []},
        "curated": {
            "add_columns": [],
            "drop_columns": [
                {
                    "table": "curated.curated_universe_membership",
                    "columns": ["symbol"],
                    "reason": "C1 drop symbol"
                }
            ]
        }
    }
    ops_file = tmp_path / "real_ops.json"
    ops_file.write_text(json.dumps(ops_data, indent=2), encoding="utf-8")

    manifest_data = {"nodes": {}}
    manifest_file = tmp_path / "real_manifest.json"
    manifest_file.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

    calls = []

    def mock_runner(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        calls.append(cmd_str)
        if "compile" in cmd_str:
            if "curated_universe_membership" in cmd_str:
                return "with final as (select date, security_id from src) select * from final"
            return "select * from final"
        if "DROP COLUMNS (symbol)" in cmd_str:
            if "curated.curated_universe_membership" in cmd_str:
                with tbl_univ.update_schema() as u:
                    u.delete_column("symbol")
            return "ALTER OK"
        return "OK"

    res = run_cutover(
        prefix="real",
        mode="execute",
        runner=mock_runner,
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
    )
    assert res["status"] == "success"
    assert (tmp_path / "snapshots-before-real.json").exists()

    for c in calls:
        if "spark-submit" in c:
            assert "--target-namespace raw" in c
        if "dbt build" in c:
            assert '"env_raw": "raw"' in c
            assert '"env_standardize": "standardize"' in c
            assert '"env_curated": "curated"' in c

    cur_drop_cmd = next(c for c in calls if "DROP COLUMNS (symbol)" in c and "curated.curated_universe_membership" in c)
    cur_dbt_cmd = next(c for c in calls if "dbt build" in c and "--select curated" in c)
    assert calls.index(cur_drop_cmd) < calls.index(cur_dbt_cmd)
    assert '"recompute_from": "1990-01-01"' in cur_dbt_cmd

    calls_run2 = []
    res2 = run_cutover(
        prefix="real",
        mode="execute",
        runner=lambda cmd, input=None: calls_run2.append(" ".join(cmd) if isinstance(cmd, list) else str(cmd)) or "OK",
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
    )
    assert res2["status"] == "success"
    assert not any("DROP COLUMNS" in c for c in calls_run2)


def test_curated_drop_columns_symbol_plan_and_execution_idempotency(tmp_path: Path):
    cat = SqlCatalog("test_cat_cur_drop", uri=f"sqlite:///{tmp_path}/cat_cur_drop.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("rpa_cur")
    cat.create_namespace("rpa_raw")
    cat.create_namespace("rpa_std")
    cat.create_namespace("curated")
    cat.create_namespace("raw")
    cat.create_namespace("standardize")

    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=dt.datetime.now(UTC),
        snapshot_ids={},
        ready_through={},
        endpoint_watermark={},
    )
    record_build(cat, init_build, table_name="rpa_cur.curated_build_log")
    record_build(cat, init_build, table_name="curated.curated_build_log")

    cur_univ_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "symbol", StringType(), required=False),
        NestedField(4, "in_universe", LongType(), required=False),
    )
    tbl_rpa = cat.create_table("rpa_cur.curated_universe_membership", schema=cur_univ_schema)
    tbl_rpa.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "symbol": ["AAPL"],
        "in_universe": [1],
    }, schema=cur_univ_schema.as_arrow()))

    tbl_real = cat.create_table("curated.curated_universe_membership", schema=cur_univ_schema)
    tbl_real.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "symbol": ["AAPL"],
        "in_universe": [1],
    }, schema=cur_univ_schema.as_arrow()))

    ops_data = {
        "standardize": {"rename_columns": [], "drop_columns": []},
        "curated": {
            "add_columns": [],
            "drop_columns": [
                {
                    "table": "curated.curated_universe_membership",
                    "columns": ["symbol"],
                    "reason": "C1 drop symbol"
                }
            ]
        }
    }
    ops_file = tmp_path / "ops_drop_test.json"
    ops_file.write_text(json.dumps(ops_data, indent=2), encoding="utf-8")
    manifest_file = tmp_path / "empty_manifest.json"
    manifest_file.write_text(json.dumps({"nodes": {}}), encoding="utf-8")

    plan_rpa = run_cutover(prefix="rpa", mode="plan", ops_config_path=ops_file, repo_root=tmp_path, snapshots_dir=tmp_path)
    cur_step_rpa = next(s for s in plan_rpa["steps"] if s["layer"] == "curated")
    drop_act_rpa = next(a for a in cur_step_rpa["actions"] if "drop_columns" in a and "curated_universe_membership" in a)
    dbt_act_rpa = next(a for a in cur_step_rpa["actions"] if "dbt build curated" in a)
    assert "rpa_cur.curated_universe_membership" in drop_act_rpa
    assert "symbol" in drop_act_rpa
    assert cur_step_rpa["actions"].index(drop_act_rpa) < cur_step_rpa["actions"].index(dbt_act_rpa)

    plan_real = run_cutover(prefix="real", mode="plan", ops_config_path=ops_file, repo_root=tmp_path, snapshots_dir=tmp_path)
    cur_step_real = next(s for s in plan_real["steps"] if s["layer"] == "curated")
    drop_act_real = next(a for a in cur_step_real["actions"] if "drop_columns" in a and "curated_universe_membership" in a)
    dbt_act_real = next(a for a in cur_step_real["actions"] if "dbt build curated" in a)
    assert "curated.curated_universe_membership" in drop_act_real
    assert "symbol" in drop_act_real
    assert cur_step_real["actions"].index(drop_act_real) < cur_step_real["actions"].index(dbt_act_real)

    rpa_calls = []

    def rpa_runner(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        rpa_calls.append(cmd_str)
        if "compile" in cmd_str and "curated_universe_membership" in cmd_str:
            return "with final as (select date, security_id, in_universe from src) select * from final"
        if "DROP COLUMNS (symbol)" in cmd_str and "rpa_cur.curated_universe_membership" in cmd_str:
            with tbl_rpa.update_schema() as u:
                u.delete_column("symbol")
            return "ALTER OK"
        return "OK"

    run_cutover(
        prefix="rpa",
        mode="execute",
        runner=rpa_runner,
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
    )
    rpa_drop_cmd = next(c for c in rpa_calls if "DROP COLUMNS (symbol)" in c and "rpa_cur.curated_universe_membership" in c)
    rpa_dbt_cmd = next(c for c in rpa_calls if "dbt build" in c and "--select curated" in c)
    assert rpa_calls.index(rpa_drop_cmd) < rpa_calls.index(rpa_dbt_cmd)
    assert not any("curated.curated_universe_membership" in c for c in rpa_calls)

    rpa_calls_2 = []
    run_cutover(
        prefix="rpa",
        mode="execute",
        runner=lambda cmd, input=None: rpa_calls_2.append(" ".join(cmd) if isinstance(cmd, list) else str(cmd)) or "OK",
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
    )
    assert not any("DROP COLUMNS (symbol)" in c for c in rpa_calls_2)

    real_calls = []

    def real_runner(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        real_calls.append(cmd_str)
        if "compile" in cmd_str and "curated_universe_membership" in cmd_str:
            return "with final as (select date, security_id, in_universe from src) select * from final"
        if "DROP COLUMNS (symbol)" in cmd_str and "curated.curated_universe_membership" in cmd_str:
            with tbl_real.update_schema() as u:
                u.delete_column("symbol")
            return "ALTER OK"
        return "OK"

    run_cutover(
        prefix="real",
        mode="execute",
        runner=real_runner,
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
    )
    real_drop_cmd = next(c for c in real_calls if "DROP COLUMNS (symbol)" in c and "curated.curated_universe_membership" in c)
    real_dbt_cmd = next(c for c in real_calls if "dbt build" in c and "--select curated" in c)
    assert real_calls.index(real_drop_cmd) < real_calls.index(real_dbt_cmd)
    assert not any("rpa_cur" in c for c in real_calls)

    real_calls_2 = []
    run_cutover(
        prefix="real",
        mode="execute",
        runner=lambda cmd, input=None: real_calls_2.append(" ".join(cmd) if isinstance(cmd, list) else str(cmd)) or "OK",
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
    )
    assert not any("DROP COLUMNS (symbol)" in c for c in real_calls_2)


def test_plan_mode_generates_actions_from_ops_config_without_net_income_common_ttm(tmp_path: Path):
    plan_default = run_cutover(prefix="rpa", mode="plan", repo_root=tmp_path, snapshots_dir=tmp_path)
    cur_step_default = next(s for s in plan_default["steps"] if s["layer"] == "curated")
    for action in cur_step_default["actions"]:
        assert "net_income_common_ttm" not in action
        assert "operating_income_ttm" not in action

    custom_ops = {
        "standardize": {
            "rename_columns": [
                {"table": "standardize.custom_std_table", "renames": {"old_c": "new_c"}}
            ],
            "drop_columns": [
                {"table": "standardize.custom_std_table", "columns": ["col_x", "col_y"]}
            ],
        },
        "curated": {
            "add_columns": [
                {"table": "curated.custom_cur_tbl", "columns": ["alpha_col", "beta_col"]}
            ],
            "drop_columns": [
                {"table": "curated.custom_cur_tbl", "columns": ["gamma_col"]}
            ],
        },
    }
    custom_ops_path = tmp_path / "custom_ops.json"
    custom_ops_path.write_text(json.dumps(custom_ops, indent=2), encoding="utf-8")

    plan_custom = run_cutover(
        prefix="rpa",
        mode="plan",
        ops_config_path=custom_ops_path,
        repo_root=tmp_path,
        snapshots_dir=tmp_path,
    )

    std_actions = next(s for s in plan_custom["steps"] if s["layer"] == "standardize")["actions"]
    assert std_actions == [
        "column_op drop_columns trên rpa_std.custom_std_table (col_x, col_y)",
        "column_op rename_columns trên rpa_std.custom_std_table (old_c:new_c)",
        "dbt build standardize (như replay/DAG, không unit test) với rewrite_floors",
    ]

    cur_actions = next(s for s in plan_custom["steps"] if s["layer"] == "curated")["actions"]
    assert cur_actions == [
        "column_op add_columns trên rpa_cur.custom_cur_tbl (alpha_col, beta_col)",
        "column_op drop_columns trên rpa_cur.custom_cur_tbl (gamma_col)",
        "dbt build curated, recompute_from 1990-01-01",
    ]
    for act in cur_actions + std_actions:
        assert "net_income_common_ttm" not in act


def test_curated_dbt_build_includes_recompute_from_1990_01_01(tmp_path: Path):
    cat = SqlCatalog("test_cat_recompute", uri=f"sqlite:///{tmp_path}/cat_recompute.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("rpa_cur")
    cat.create_namespace("rpa_raw")
    cat.create_namespace("rpa_std")

    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=dt.datetime.now(UTC),
        snapshot_ids={},
        ready_through={},
        endpoint_watermark={},
    )
    record_build(cat, init_build, table_name="rpa_cur.curated_build_log")

    log_schema = Schema(
        NestedField(1, "source", StringType(), required=False),
        NestedField(2, "endpoint", StringType(), required=False),
        NestedField(3, "run_date", StringType(), required=False),
    )
    log_tbl = cat.create_table("rpa_raw.raw_load_log", schema=log_schema)
    log_tbl.append(pa.Table.from_pydict({
        "source": ["sharadar"],
        "endpoint": ["stocks"],
        "run_date": ["2026-11-10"],
    }, schema=log_schema.as_arrow()))

    ops_data = {
        "standardize": {"rename_columns": [], "drop_columns": []},
        "curated": {"add_columns": [], "drop_columns": []},
    }
    ops_file = tmp_path / "ops_empty.json"
    ops_file.write_text(json.dumps(ops_data, indent=2), encoding="utf-8")
    manifest_file = tmp_path / "manifest_empty.json"
    manifest_file.write_text(json.dumps({"nodes": {}}), encoding="utf-8")

    calls = []

    def mock_runner(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        calls.append(cmd_str)
        return "OK"

    run_cutover(
        prefix="rpa",
        mode="execute",
        runner=mock_runner,
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
    )

    cur_dbt_cmd = next(c for c in calls if "dbt build" in c and "--select curated" in c)
    assert '"recompute_from": "1990-01-01"' in cur_dbt_cmd
    std_dbt_cmd = next(c for c in calls if "dbt build" in c and "--select standardize" in c)
    assert "--exclude-resource-type unit_test" in std_dbt_cmd
    assert "recompute_from" not in std_dbt_cmd
    assert "--exclude path:seeds/curated_pit curated+" in std_dbt_cmd
    floors = json.loads(std_dbt_cmd.split("--vars ", 1)[1].split(" --no-partial-parse")[0])["rewrite_floors"]
    assert set(floors["sharadar"]) >= {"funds", "stocks", "actions", "daily"}
    assert set(floors["sharadar"].values()) == {"1900-01-01"}
    assert floors["alpaca"] == {"daily_bars": "1900-01-01"}
    for cmd in (std_dbt_cmd, cur_dbt_cmd):
        assert '"publication": {' in cmd and '"day_offset"' in cmd and '"universe_top_n"' in cmd

    state_file = tmp_path / "snapshots-before-rpa.json"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    state["completed_steps"] = {k: v for k, v in state["completed_steps"].items() if k != "curated_dbt_build"}
    state["completed_steps"]["standardize_dbt_build"] = True
    state_file.write_text(json.dumps(state), encoding="utf-8")
    calls.clear()
    run_cutover(
        prefix="rpa",
        mode="execute",
        runner=mock_runner,
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
    )
    assert not any("--select standardize" in c for c in calls)
    resumed_cur = next(c for c in calls if "dbt build" in c and "--select curated" in c)
    assert '"publication": {' in resumed_cur and '"universe_top_n"' in resumed_cur


def test_build_raw_rebuild_command_options(tmp_path: Path):
    cmd = build_raw_rebuild_command(
        endpoint="stocks",
        raw_ns="rpa_raw",
        run_date="2026-11-10",
    )
    cmd_str = " ".join(cmd)
    assert "--run-date 2026-11-10" in cmd_str
    assert "--target-namespace rpa_raw" in cmd_str
    assert "--rebuild-endpoint" in cmd_str
    assert "--deliveries-file" not in cmd_str

    cmd_deliv = build_raw_rebuild_command(
        endpoint="stocks",
        raw_ns="rpa_raw",
        run_date="2026-11-10",
        deliveries_file_name="deliveries_rpa.json",
    )
    cmd_deliv_str = " ".join(cmd_deliv)
    assert "--run-date 2026-11-10" in cmd_deliv_str
    assert "--deliveries-file /tmp/dag-gates/deliveries_rpa.json" in cmd_deliv_str

    cmd_deliv_path = build_raw_rebuild_command(
        endpoint="funds",
        raw_ns="raw",
        run_date="2026-11-05",
        deliveries_file_name="/home/user/artifacts/batch_deliv.json",
    )
    cmd_deliv_path_str = " ".join(cmd_deliv_path)
    assert "--target-namespace raw" in cmd_deliv_path_str
    assert "--run-date 2026-11-05" in cmd_deliv_path_str
    assert "--deliveries-file /tmp/dag-gates/batch_deliv.json" in cmd_deliv_path_str


def test_default_runner_raises_with_stderr_and_stdout():
    with pytest.raises(Exception) as exc_info:
        _default_runner(["bash", "-c", "echo 'sample output line' && echo 'sample error line' >&2 && exit 5"])
    err_msg = str(exc_info.value)
    assert "exit code 5" in err_msg
    assert "sample error line" in err_msg
    assert "sample output line" in err_msg
    assert "--- Last 40 lines of stderr ---" in err_msg
    assert "--- Last 40 lines of stdout ---" in err_msg

    with pytest.raises(Exception) as exc_info_many:
        _default_runner(["bash", "-c", "for i in {1..50}; do echo err_$i >&2; done && exit 1"])
    err_many_msg = str(exc_info_many.value)
    assert "err_50" in err_many_msg
    assert "err_11" in err_many_msg
    assert "err_1\n" not in err_many_msg


def test_raw_rebuild_calls_copy_worktree_code_once_and_copies_deliveries(tmp_path: Path):
    cat = SqlCatalog("test_cat_rebuild_copy", uri=f"sqlite:///{tmp_path}/cat_rebuild_copy.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("rpa_raw")
    cat.create_namespace("rpa_std")
    cat.create_namespace("rpa_cur")

    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=dt.datetime.now(UTC),
        snapshot_ids={},
        ready_through={},
        endpoint_watermark={},
    )
    record_build(cat, init_build, table_name="rpa_cur.curated_build_log")

    ops_data = {
        "standardize": {"rename_columns": [], "drop_columns": []},
        "curated": {"add_columns": [], "drop_columns": []},
    }
    ops_file = tmp_path / "ops_rebuild.json"
    ops_file.write_text(json.dumps(ops_data, indent=2), encoding="utf-8")
    manifest_file = tmp_path / "manifest_rebuild.json"
    manifest_file.write_text(json.dumps({"nodes": {}}), encoding="utf-8")

    calls: list[str] = []

    def mock_runner(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        calls.append(cmd_str)
        return "OK"

    deliv_file = tmp_path / "custom_deliveries.json"
    deliv_file.write_text("{}", encoding="utf-8")

    res = run_cutover(
        prefix="rpa",
        mode="execute",
        runner=mock_runner,
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
        run_date="2026-11-10",
        deliveries_file=deliv_file,
    )
    assert res["status"] == "success"

    mkdir_idx = next(i for i, c in enumerate(calls) if "spark-master mkdir -p /tmp/dag-gates" in c)
    docker_cp_deliv_idx = next(i for i, c in enumerate(calls) if f"docker cp {deliv_file} spark-master:/tmp/dag-gates/{deliv_file.name}" in c)
    first_rebuild_idx = next(i for i, c in enumerate(calls) if "spark-submit" in c and "--rebuild-endpoint" in c)

    assert mkdir_idx < first_rebuild_idx
    assert docker_cp_deliv_idx < first_rebuild_idx

    mkdir_count = sum(1 for c in calls if "spark-master mkdir -p /tmp/dag-gates" in c)
    deliv_cp_count = sum(1 for c in calls if f"docker cp {deliv_file} spark-master:/tmp/dag-gates/{deliv_file.name}" in c)
    assert mkdir_count == 1
    assert deliv_cp_count == 1

    rebuild_cmds = [c for c in calls if "spark-submit" in c and "--rebuild-endpoint" in c]
    assert len(rebuild_cmds) == 7
    for c in rebuild_cmds:
        assert "--run-date 2026-11-10" in c
        assert f"--deliveries-file /tmp/dag-gates/{deliv_file.name}" in c

    calls_run2: list[str] = []
    res2 = run_cutover(
        prefix="rpa",
        mode="execute",
        runner=lambda cmd, input=None: calls_run2.append(" ".join(cmd) if isinstance(cmd, list) else str(cmd)) or "OK",
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
        run_date="2026-11-10",
        deliveries_file=deliv_file,
    )
    assert res2["status"] == "success"
    assert not any("spark-master mkdir -p /tmp/dag-gates" in c for c in calls_run2)
    assert not any(f"docker cp {deliv_file}" in c for c in calls_run2)
    assert not any("--rebuild-endpoint" in c for c in calls_run2)


def test_plan_mode_reports_run_date_and_deliveries_file(tmp_path: Path):
    res_rpa = run_cutover(
        prefix="rpa",
        mode="plan",
        repo_root=tmp_path,
        snapshots_dir=tmp_path,
    )
    assert res_rpa["run_date"] == "latest run_date của rpa_raw"
    assert res_rpa["deliveries_file"] is None

    res_real = run_cutover(
        prefix="real",
        mode="plan",
        repo_root=tmp_path,
        snapshots_dir=tmp_path,
    )
    assert res_real["run_date"] == "latest run_date của raw"
    assert res_real["deliveries_file"] is None

    res_custom = run_cutover(
        prefix="rpa",
        mode="plan",
        run_date="2026-11-10",
        deliveries_file=".tmp_deliveries_rpa.json",
        repo_root=tmp_path,
        snapshots_dir=tmp_path,
    )
    assert res_custom["run_date"] == "2026-11-10"
    assert res_custom["deliveries_file"] == ".tmp_deliveries_rpa.json"


def test_parallel_argument_validation(tmp_path: Path):
    from scripts.dev.erd_b_cutover import main

    res_plan = run_cutover(
        prefix="rpa",
        mode="plan",
        repo_root=tmp_path,
        snapshots_dir=tmp_path,
    )
    assert res_plan["parallel"] == 3
    raw_step = next(s for s in res_plan["steps"] if s["layer"] == "raw")
    rebuild_act = next(a for a in raw_step["actions"] if "run_batch --rebuild-endpoint" in a)
    assert "(parallel 3)" in rebuild_act

    res_plan_5 = run_cutover(
        prefix="rpa",
        mode="plan",
        parallel=5,
        repo_root=tmp_path,
        snapshots_dir=tmp_path,
    )
    assert res_plan_5["parallel"] == 5
    raw_step_5 = next(s for s in res_plan_5["steps"] if s["layer"] == "raw")
    rebuild_act_5 = next(a for a in raw_step_5["actions"] if "run_batch --rebuild-endpoint" in a)
    assert "(parallel 5)" in rebuild_act_5

    with pytest.raises(ValueError, match="parallel must be >= 1"):
        run_cutover(
            prefix="rpa",
            mode="plan",
            parallel=0,
            repo_root=tmp_path,
            snapshots_dir=tmp_path,
        )

    with pytest.raises(SystemExit):
        main(["--prefix", "rpa", "--plan", "--parallel", "0"])

    with pytest.raises(SystemExit):
        main(["--prefix", "rpa", "--plan", "--parallel", "-2"])


def test_raw_rebuild_parallel_execution_and_concurrency(tmp_path: Path):
    import time
    import threading

    cat = SqlCatalog("test_cat_parallel", uri=f"sqlite:///{tmp_path}/cat_par.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("rpa_raw")
    cat.create_namespace("rpa_std")
    cat.create_namespace("rpa_cur")

    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=dt.datetime.now(UTC),
        snapshot_ids={},
        ready_through={},
        endpoint_watermark={},
    )
    record_build(cat, init_build, table_name="rpa_cur.curated_build_log")

    ops_data = {
        "standardize": {"rename_columns": [], "drop_columns": []},
        "curated": {"add_columns": [], "drop_columns": []},
    }
    ops_file = tmp_path / "ops_par.json"
    ops_file.write_text(json.dumps(ops_data, indent=2), encoding="utf-8")
    manifest_file = tmp_path / "manifest_par.json"
    manifest_file.write_text(json.dumps({"nodes": {}}), encoding="utf-8")

    deliv_file = tmp_path / "deliv_par.json"
    deliv_file.write_text("{}", encoding="utf-8")

    parallel_n = 3
    barrier = threading.Barrier(parallel_n)
    active_lock = threading.Lock()
    active_rebuilds = 0
    max_active_rebuilds = 0
    rebuild_start_times: dict[str, float] = {}
    calls: list[str] = []
    copy_code_called_time: float | None = None
    started_rebuilds = 0

    def mock_runner(cmd, input=None):
        nonlocal active_rebuilds, max_active_rebuilds, copy_code_called_time, started_rebuilds
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        calls.append(cmd_str)

        if "mkdir -p /tmp/dag-gates" in cmd_str:
            copy_code_called_time = time.time()
            return "OK"

        if "--rebuild-endpoint" in cmd_str:
            with active_lock:
                active_rebuilds += 1
                if active_rebuilds > max_active_rebuilds:
                    max_active_rebuilds = active_rebuilds
                rebuild_start_times[cmd_str] = time.time()
                started_rebuilds += 1
                wait_barrier = (started_rebuilds <= parallel_n)

            if wait_barrier:
                barrier.wait(timeout=5.0)

            with active_lock:
                active_rebuilds -= 1

        return "OK"

    res = run_cutover(
        prefix="rpa",
        mode="execute",
        runner=mock_runner,
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
        run_date="2026-11-10",
        deliveries_file=deliv_file,
        parallel=parallel_n,
    )
    assert res["status"] == "success"

    assert 1 < max_active_rebuilds <= parallel_n

    assert copy_code_called_time is not None
    for start_t in rebuild_start_times.values():
        assert copy_code_called_time <= start_t

    snap_file = tmp_path / "snapshots-before-rpa.json"
    assert snap_file.exists()
    snap_data = json.loads(snap_file.read_text(encoding="utf-8"))
    completed = snap_data.get("completed_steps", {})
    for ep in ["stocks", "funds", "events", "holdings_ticker", "insiders", "sp500", "actions"]:
        assert completed.get(f"raw_rebuild_{ep}") is True


def test_raw_rebuild_error_saves_completed_and_resume_skips_them(tmp_path: Path):
    import time
    import threading

    cat = SqlCatalog("test_cat_err", uri=f"sqlite:///{tmp_path}/cat_err.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("rpa_raw")
    cat.create_namespace("rpa_std")
    cat.create_namespace("rpa_cur")

    init_build = BuildRow(
        data_build_id="2026-09-01T00-00-00Z",
        finished_at=dt.datetime.now(UTC),
        snapshot_ids={},
        ready_through={},
        endpoint_watermark={},
    )
    record_build(cat, init_build, table_name="rpa_cur.curated_build_log")

    ops_data = {
        "standardize": {"rename_columns": [], "drop_columns": []},
        "curated": {"add_columns": [], "drop_columns": []},
    }
    ops_file = tmp_path / "ops_err.json"
    ops_file.write_text(json.dumps(ops_data, indent=2), encoding="utf-8")
    manifest_file = tmp_path / "manifest_err.json"
    manifest_file.write_text(json.dumps({"nodes": {}}), encoding="utf-8")

    run1_executed_endpoints = []
    exec_lock = threading.Lock()
    others_done = threading.Event()
    other_completed_count = 0
    other_lock = threading.Lock()

    def runner_run1(cmd, input=None):
        nonlocal other_completed_count
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "--rebuild-endpoint" in cmd_str:
            ep = None
            for candidate in ["stocks", "funds", "events", "holdings_ticker", "insiders", "sp500", "actions"]:
                if f"raw_sharadar_{candidate}.schema.yaml" in cmd_str:
                    ep = candidate
                    break
            with exec_lock:
                if ep:
                    run1_executed_endpoints.append(ep)

            if ep == "funds":
                assert others_done.wait(timeout=5.0), "Timeout chờ các endpoint khác cùng lô hoàn thành"
                raise RuntimeError("Simulated failure on raw_sharadar_funds")
            else:
                with other_lock:
                    other_completed_count += 1
                    if other_completed_count >= 2:
                        others_done.set()
        return "OK"

    with pytest.raises(RuntimeError, match="Simulated failure on raw_sharadar_funds"):
        run_cutover(
            prefix="rpa",
            mode="execute",
            runner=runner_run1,
            catalog=cat,
            repo_root=tmp_path,
            manifest_path=manifest_file,
            ops_config_path=ops_file,
            snapshots_dir=tmp_path,
            parallel=3,
        )

    snap_file = tmp_path / "snapshots-before-rpa.json"
    assert snap_file.exists()
    snap_data1 = json.loads(snap_file.read_text(encoding="utf-8"))
    completed1 = snap_data1.get("completed_steps", {})

    assert not completed1.get("raw_rebuild_funds")

    successful_run1 = [ep for ep in run1_executed_endpoints if ep != "funds" and completed1.get(f"raw_rebuild_{ep}")]
    assert len(successful_run1) > 0, "Các job đang chạy cùng lô phải lưu state khi xong"

    for ep in successful_run1:
        assert completed1.get(f"raw_rebuild_{ep}") is True

    run2_executed_endpoints = []

    def runner_run2(cmd, input=None):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "--rebuild-endpoint" in cmd_str:
            for candidate in ["stocks", "funds", "events", "holdings_ticker", "insiders", "sp500", "actions"]:
                if f"raw_sharadar_{candidate}.schema.yaml" in cmd_str:
                    with exec_lock:
                        run2_executed_endpoints.append(candidate)
                    break
        return "OK"

    res2 = run_cutover(
        prefix="rpa",
        mode="execute",
        runner=runner_run2,
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
        parallel=3,
    )
    assert res2["status"] == "success"

    for ep in successful_run1:
        assert ep not in run2_executed_endpoints, f"Endpoint {ep} đã xong ở lượt 1 nhưng bị chạy lại ở lượt 2!"

    assert "funds" in run2_executed_endpoints

    snap_data2 = json.loads(snap_file.read_text(encoding="utf-8"))
    completed2 = snap_data2.get("completed_steps", {})
    for ep in ["stocks", "funds", "events", "holdings_ticker", "insiders", "sp500", "actions"]:
        assert completed2.get(f"raw_rebuild_{ep}") is True


def test_standardize_drop_before_rename_order_and_pending_renames_and_resume(tmp_path: Path, monkeypatch):
    cat = SqlCatalog("test_cat_val_metric", uri=f"sqlite:///{tmp_path}/cat_val_metric.db", warehouse=f"file://{tmp_path}/wh")
    cat.create_namespace("rpa_raw")
    cat.create_namespace("rpa_std")
    cat.create_namespace("rpa_cur")

    log_schema = Schema(
        NestedField(1, "source", StringType(), required=False),
        NestedField(2, "endpoint", StringType(), required=False),
        NestedField(3, "run_date", StringType(), required=False),
    )
    log_tbl = cat.create_table("rpa_raw.raw_load_log", schema=log_schema)
    log_tbl.append(pa.Table.from_pydict({
        "source": ["sharadar"],
        "endpoint": ["stocks"],
        "run_date": ["2016-01-05"],
    }, schema=log_schema.as_arrow()))

    std_val_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "vendor_market_cap", DoubleType(), required=False),
        NestedField(4, "pit_basis", StringType(), required=False),
    )
    tbl_val = cat.create_table("rpa_std.std_ac_valuation_metric", schema=std_val_schema)
    tbl_val.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "vendor_market_cap": [100.0],
        "pit_basis": ["observation"],
    }, schema=std_val_schema.as_arrow()))

    manifest_data = {
        "nodes": {
            "model.alpha_lakehouse_dbt.std_ac_valuation_metric": {
                "resource_type": "model",
                "fqn": ["alpha_lakehouse_dbt", "standardize", "accounting", "std_ac_valuation_metric"],
                "config": {"materialized": "incremental"},
                "alias": "std_ac_valuation_metric"
            }
        }
    }
    manifest_file = tmp_path / "manifest.json"
    manifest_file.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

    ops_data = {
        "standardize": {
            "rename_columns": [
                {
                    "table": "standardize.std_ac_valuation_metric",
                    "renames": {"vendor_market_cap": "market_cap"}
                }
            ],
            "drop_columns": [
                {
                    "table": "standardize.std_ac_valuation_metric",
                    "columns": ["pit_basis"]
                }
            ]
        },
        "curated": {
            "add_columns": [],
            "drop_columns": []
        }
    }
    ops_file = tmp_path / "test_ops.json"
    ops_file.write_text(json.dumps(ops_data, indent=2), encoding="utf-8")

    snapshots_path = tmp_path / "snapshots-before-rpa.json"
    snapshots_path.write_text(json.dumps({
        "prefix": "rpa",
        "snapshots": {},
        "completed_steps": {
            "raw_alter_split_adj_volume": True,
            "raw_rebuild_stocks": True,
            "raw_rebuild_funds": True,
            "raw_rebuild_events": True,
            "raw_rebuild_holdings_ticker": True,
            "raw_rebuild_insiders": True,
            "raw_rebuild_sp500": True,
            "raw_rebuild_actions": True,
            "standardize_dbt_build": True,
            "curated_dbt_build": True,
        }
    }, indent=2), encoding="utf-8")

    from pipelines.modeling.column_op import run_column_op as orig_run_column_op
    captured_calls = []

    def spy_run_column_op(**kwargs):
        captured_calls.append(kwargs)
        return orig_run_column_op(**kwargs)

    monkeypatch.setattr("scripts.dev.erd_b_cutover.run_column_op", spy_run_column_op)

    class MockRunner:
        def __init__(self):
            self.cmds = []

        def __call__(self, cmd, input=None):
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            self.cmds.append(cmd_str)
            if "compile" in cmd_str:
                return "with final as (select date, security_id, market_cap from src) select * from final"
            if "DROP COLUMNS (pit_basis)" in cmd_str:
                with tbl_val.update_schema() as u:
                    u.delete_column("pit_basis")
                return "ALTER OK"
            if "RENAME COLUMN vendor_market_cap TO market_cap" in cmd_str:
                with tbl_val.update_schema() as u:
                    u.rename_column("vendor_market_cap", "market_cap")
                return "ALTER OK"
            return "OK"

    runner = MockRunner()

    res1 = run_cutover(
        prefix="rpa",
        mode="execute",
        runner=runner,
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
    )
    assert res1["status"] == "success"

    assert len(captured_calls) == 2
    drop_call = captured_calls[0]
    rename_call = captured_calls[1]

    assert drop_call["op"] == "drop_columns"
    assert drop_call["table"] == "rpa_std.std_ac_valuation_metric"
    assert drop_call["columns"] == ["pit_basis"]
    assert drop_call["pending_renames"] == {"vendor_market_cap": "market_cap"}

    assert rename_call["op"] == "rename_columns"
    assert rename_call["table"] == "rpa_std.std_ac_valuation_metric"
    assert rename_call["renames"] == {"vendor_market_cap": "market_cap"}

    final_fields = {f.name.lower() for f in tbl_val.schema().fields}
    assert "market_cap" in final_fields
    assert "vendor_market_cap" not in final_fields
    assert "pit_basis" not in final_fields

    cat.drop_table("rpa_std.std_ac_valuation_metric")
    resumed_schema = Schema(
        NestedField(1, "date", DateType(), required=False),
        NestedField(2, "security_id", StringType(), required=False),
        NestedField(3, "vendor_market_cap", DoubleType(), required=False),
    )
    tbl_resumed = cat.create_table("rpa_std.std_ac_valuation_metric", schema=resumed_schema)
    tbl_resumed.append(pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["S1"],
        "vendor_market_cap": [100.0],
    }, schema=resumed_schema.as_arrow()))

    class ResumeRunner:
        def __init__(self):
            self.cmds = []

        def __call__(self, cmd, input=None):
            cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            self.cmds.append(cmd_str)
            if "compile" in cmd_str:
                return "with final as (select date, security_id, market_cap from src) select * from final"
            if "RENAME COLUMN vendor_market_cap TO market_cap" in cmd_str:
                with tbl_resumed.update_schema() as u:
                    u.rename_column("vendor_market_cap", "market_cap")
                return "ALTER OK"
            return "OK"

    resume_runner = ResumeRunner()
    captured_calls.clear()

    res2 = run_cutover(
        prefix="rpa",
        mode="execute",
        runner=resume_runner,
        catalog=cat,
        repo_root=tmp_path,
        manifest_path=manifest_file,
        ops_config_path=ops_file,
        snapshots_dir=tmp_path,
    )
    assert res2["status"] == "success"

    assert len(captured_calls) == 1
    resume_call = captured_calls[0]
    assert resume_call["op"] == "rename_columns"
    assert resume_call["table"] == "rpa_std.std_ac_valuation_metric"
    assert resume_call["renames"] == {"vendor_market_cap": "market_cap"}

    resumed_fields = {f.name.lower() for f in tbl_resumed.schema().fields}
    assert "market_cap" in resumed_fields
    assert "vendor_market_cap" not in resumed_fields


