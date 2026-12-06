from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest

from pipelines.raw.scd2.units import Delivery
from scripts.dev.replay_lakehouse import (
    assert_safe_cleanup_location,
    clean_beeline_output,
    cleanup,
    copy_worktree_code,
    get_dbt_command,
    parse_describe_location,
    read_source_log_rows,
    run_compare_stage,
    run_raw_stage,
    select_deliveries,
)


def test_select_deliveries_from_new_log() -> None:
    source_rows = [
        {
            "target_table": "raw.raw_sharadar_sep",
            "run_date": "2026-10-30",
            "deliveries": json.dumps({"sharadar_1745|incremental": "2026-10-30T17:45:00+00:00"}),
            "mode": "incremental",
            "slot_id": "sharadar_1745",
        },
        {
            "target_table": "raw.raw_sharadar_sep",
            "run_date": "2026-10-31",
            "deliveries": {
                "manual|backfill": "2026-10-31T10:00:00+00:00",
                "sharadar_1745|incremental": "2026-10-31T17:45:00+00:00",
            },
        },
    ]

    selected = select_deliveries(source_rows)
    assert "raw_sharadar_sep" in selected
    assert "raw.raw_sharadar_sep" in selected
    assert selected["raw_sharadar_sep"]["2026-10-30"] == ["sharadar_1745|incremental"]
    assert selected["raw_sharadar_sep"]["2026-10-31"] == ["manual|backfill", "sharadar_1745|incremental"]


def test_select_deliveries_legacy_combined_mode() -> None:
    source_rows = [
        {
            "target_table": "raw.raw_sharadar_daily",
            "run_date": "2026-10-30",
            "mode": "backfill+incremental",
            "slot_id": None,
            "deliveries": None,
        }
    ]

    selected = select_deliveries(source_rows)
    assert "raw_sharadar_daily" in selected
    assert "raw.raw_sharadar_daily" in selected
    assert selected["raw_sharadar_daily"]["2026-10-30"] == ["manual|backfill", "manual|incremental"]


def test_select_deliveries_matches_load_to_raw_filter(tmp_path: Path) -> None:
    source_rows = [
        {
            "target_table": "raw.raw_sharadar_stocks",
            "run_date": "2026-10-30",
            "mode": "backfill",
            "slot_id": "manual",
            "deliveries": None,
        },
        {
            "target_table": "raw.raw_sharadar_stocks",
            "run_date": "2026-10-31",
            "mode": "incremental",
            "slot_id": "sharadar_1745",
            "deliveries": json.dumps({"sharadar_1745|incremental": "2026-10-31T17:45:00+00:00"}),
        },
    ]

    selected = select_deliveries(source_rows)
    deliveries_file = tmp_path / "deliveries.json"
    deliveries_file.write_text(json.dumps(selected), encoding="utf-8")

    contract = {"target_table": "lakehouse.raw.raw_sharadar_stocks"}
    target_namespace = "rp_raw"
    target_table = contract["target_table"]
    table_short = target_table.split(".")[-1]
    resolved_target_table = f"{target_namespace}.{table_short}"

    with deliveries_file.open("r", encoding="utf-8") as f:
        deliveries_filter = json.load(f)

    allowed_dates_map = (
        deliveries_filter.get(target_table)
        or deliveries_filter.get(table_short)
        or deliveries_filter.get(resolved_target_table)
    )

    assert allowed_dates_map is not None
    assert "2026-10-30" in allowed_dates_map
    assert "2026-10-31" in allowed_dates_map
    assert "manual|backfill" in allowed_dates_map["2026-10-30"]
    assert "sharadar_1745|incremental" in allowed_dates_map["2026-10-31"]

    all_deliveries = [
        Delivery(
            run_date=dt.date(2026, 10, 30), slot_id="manual", mode="backfill",
            scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p1"
        ),
        Delivery(
            run_date=dt.date(2026, 10, 31), slot_id="sharadar_1745", mode="incremental",
            scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p2"
        ),
        Delivery(
            run_date=dt.date(2026, 11, 1), slot_id="manual", mode="incremental",
            scope_keys=(), finished_at=None, pulled_at=None, window_floor=None, path="p3"
        ),
    ]

    filtered_deliveries = []
    for d in all_deliveries:
        d_date_str = str(d.run_date)
        d_key = f"{d.slot_id}|{d.mode}"
        if d_date_str in allowed_dates_map and d_key in allowed_dates_map[d_date_str]:
            filtered_deliveries.append(d)

    assert len(filtered_deliveries) == 2
    assert [d.run_date for d in filtered_deliveries] == [dt.date(2026, 10, 30), dt.date(2026, 10, 31)]


def test_cleanup_refuses_foreign_location() -> None:
    foreign_locations = [
        "s3a://lakehouse/warehouse/raw.db/raw_sharadar_tickers",
        "s3://lakehouse/warehouse/standardize.db/std_ac_income",
        "s3a://lakehouse/warehouse/curated.db/curated_fields_price_daily",
        "s3a://lakehouse/warehouse/rp.db/some_table",
        "s3a://lakehouse/warehouse/other_db/rp_raw.db",
        "hdfs://cluster/data/raw/tickers",
    ]

    for loc in foreign_locations:
        with pytest.raises(ValueError, match="outside '/rp_\\*\\.db/'|refusing foreign location"):
            assert_safe_cleanup_location(loc, prefix="rp")


def test_cleanup_accepts_valid_location() -> None:
    valid_locations = [
        "s3a://lakehouse/warehouse/rp_raw.db/raw_sharadar_tickers",
        "s3://lakehouse/warehouse/rp_std.db/std_ac_income",
        "s3a://lakehouse/warehouse/rp_cur.db/curated_fields_price_daily",
        "s3a://lakehouse/warehouse/rp_custom_123.db/my_table",
    ]
    for loc in valid_locations:
        assert_safe_cleanup_location(loc, prefix="rp")


def test_parse_describe_location_skips_column_named_location() -> None:
    lines = [
        "location\tstring",
        "# Detailed Table Information",
        "Location\ts3://lakehouse/warehouse/rp_raw.db/raw_sharadar_tickers",
    ]
    assert parse_describe_location(lines) == "s3://lakehouse/warehouse/rp_raw.db/raw_sharadar_tickers"


def test_parse_describe_location_missing_returns_none() -> None:
    assert parse_describe_location(["location\tstring\tNULL"]) is None
    assert parse_describe_location([]) is None

    lines_without_loc = [
        "# Detailed Table Information",
        "Name\tlakehouse.rp_raw.raw_sharadar_tickers",
        "Type\tMANAGED",
    ]
    assert parse_describe_location(lines_without_loc) is None

    lines_only_col_before_detailed = [
        "location\tstring\tNULL",
        "# Detailed Table Information",
        "Name\tlakehouse.rp_raw.raw_sharadar_tickers",
    ]
    assert parse_describe_location(lines_only_col_before_detailed) is None


def test_cleanup_raises_value_error_if_location_missing() -> None:
    mock_runner = MagicMock()
    mock_runner.return_value = subprocess.CompletedProcess(
        args=[],
        returncode=0,
        stdout="rp_raw\traw_sharadar_tickers\tfalse\n",
        stderr="",
    )

    with pytest.raises(ValueError, match="Location"):
        cleanup(
            target_prefix="rp",
            runner=mock_runner,
        )

    cmd_strings = [" ".join(call.args[0]) for call in mock_runner.call_args_list]
    assert not any("DROP TABLE" in s for s in cmd_strings)
    assert not any("DROP DATABASE" in s for s in cmd_strings)
    assert not any("mc rm" in s for s in cmd_strings)


def test_cleanup_runner_calls() -> None:
    mock_runner = MagicMock()
    mock_runner.return_value = subprocess.CompletedProcess(
        args=[],
        returncode=0,
        stdout="# Detailed Table Information\nLocation\ts3a://lakehouse/warehouse/rp_raw.db/raw_sharadar_tickers\n",
        stderr="",
    )

    cleanup(
        target_prefix="rp",
        runner=mock_runner,
        table_locations={
            "rp_raw.raw_sharadar_tickers": "s3a://lakehouse/warehouse/rp_raw.db/raw_sharadar_tickers",
        },
    )

    cmd_strings = [" ".join(call.args[0]) for call in mock_runner.call_args_list]
    assert any("DROP TABLE" in s and "rp_raw.raw_sharadar_tickers" in s for s in cmd_strings)
    assert any("mc rm" in s and "rp_raw.db" in s for s in cmd_strings)
    assert any("spark-master" in s and "rm -rf /tmp/dag-gates" in s for s in cmd_strings)


def test_copy_worktree_code() -> None:
    mock_runner = MagicMock()
    mock_runner.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")

    repo_root = Path("/tmp/fake_repo")
    copy_worktree_code(runner=mock_runner, repo_root=repo_root)

    cmd_strings = [" ".join(call.args[0]) for call in mock_runner.call_args_list]
    assert any("docker cp" in s and "pipelines" in s for s in cmd_strings)
    assert any("docker cp" in s and "contracts" in s for s in cmd_strings)
    assert any("docker cp" in s and "configs" in s for s in cmd_strings)
    assert any("docker cp" in s and "packages" in s for s in cmd_strings)
    assert any("! -d /tmp/dag-gates/pylib/psycopg2" in s and "psycopg2-binary==2.9.12" in s for s in cmd_strings)


def test_run_raw_stage_tickers_first() -> None:
    calls: list[list[str]] = []

    def fake_runner(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        calls.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    contracts = [
        "contracts/raw/sharadar/raw_sharadar_stocks.schema.yaml",
        "contracts/raw/sharadar/raw_sharadar_tickers.schema.yaml",
        "contracts/raw/alpaca/raw_alpaca_daily_bars.schema.yaml",
    ]

    run_raw_stage(
        target_prefix="rp",
        contracts=contracts,
        deliveries_file_path=Path("/tmp/deliveries.json"),
        runner=fake_runner,
        run_date="2026-11-03",
        parallel=2,
    )

    spark_submits = [cmd for cmd in calls if "spark-submit" in " ".join(cmd)]
    assert len(spark_submits) == 3
    first_cmd_str = " ".join(spark_submits[0])
    assert "raw_sharadar_tickers" in first_cmd_str
    assert "spark.executor.cores=2" in first_cmd_str
    assert "spark.cores.max=2" in first_cmd_str
    assert "spark.executor.memory=4g" in first_cmd_str
    assert "--driver-memory 512m" in first_cmd_str
    assert "--target-namespace rp_raw" in first_cmd_str


def test_dbt_stage_commands() -> None:
    repo_root = Path("/tmp/test_repo")
    cmd_std = get_dbt_command(stage="standardize", target_prefix="rp", universe_vars={"universe_top_n": 3000}, repo_root=repo_root)
    cmd_cur = get_dbt_command(stage="curated", target_prefix="rp", universe_vars={"universe_top_n": 3000}, repo_root=repo_root)

    s_std = " ".join(cmd_std)
    s_cur = " ".join(cmd_cur)

    assert "standardize" in s_std
    assert "--exclude-resource-type unit_test" in s_std
    assert "env_raw: rp_raw" in s_std or '"env_raw": "rp_raw"' in s_std or "env_raw=rp_raw" in s_std
    assert "env_standardize" in s_std
    assert "env_curated" in s_std
    assert f"--env-file {repo_root}/.env" in s_std
    assert f"-f {repo_root}/infra/docker-compose.yml" in s_std

    assert "curated" in s_cur
    assert "--exclude-resource-type unit_test" in s_cur


def test_main_cleanup_flag_triggers_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.dev.replay_lakehouse import main

    mock_runner = MagicMock()
    mock_runner.return_value = subprocess.CompletedProcess(
        args=[],
        returncode=0,
        stdout="# Detailed Table Information\nLocation\ts3a://lakehouse/warehouse/rp_raw.db/raw_sharadar_tickers\n",
        stderr="",
    )

    exit_code = main(
        argv=["--target-prefix", "rp", "--cleanup"],
        runner=mock_runner,
    )
    assert exit_code == 0
    cmd_strings = [" ".join(call.args[0]) for call in mock_runner.call_args_list]
    assert any("mc rm" in s for s in cmd_strings)
    assert not any("spark-submit" in s for s in cmd_strings)
    assert not any("dbt build" in s for s in cmd_strings)


def test_cli_help() -> None:
    res = subprocess.run(
        [sys.executable, "scripts/dev/replay_lakehouse.py", "--help"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0
    assert "usage: replay_lakehouse.py" in res.stdout


def test_clean_beeline_output_tsv2() -> None:
    raw_output = """SLF4J: Class path contains multiple SLF4J bindings.
WARN: Some driver warning
0: jdbc:hive2://localhost:10000> col1\tcol2
val1\tval2
1 row selected (0.123 seconds)
"""
    cleaned = clean_beeline_output(raw_output)
    assert cleaned == ["col1\tcol2", "val1\tval2"]


def test_read_source_log_rows_legacy() -> None:
    def fake_runner(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        sql = cmd[-1]
        if "DESCRIBE" in sql:
            stdout = """0: jdbc:hive2://localhost:10000> target_table\tstring\tNULL
run_date\tdate\tNULL
mode\tstring\tNULL
slot_id\tstring\tNULL
"""
        elif "SELECT" in sql:
            assert "deliveries" not in sql
            stdout = """0: jdbc:hive2://localhost:10000> raw.raw_sharadar_stocks\t2026-10-30\tbackfill\tmanual
raw.raw_sharadar_stocks\t2026-10-31\tincremental\tsharadar_1745
"""
        else:
            stdout = ""
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=stdout, stderr="")

    rows = read_source_log_rows("raw", runner=fake_runner)
    assert len(rows) == 2
    assert rows[0]["target_table"] == "raw.raw_sharadar_stocks"
    assert rows[0]["run_date"] == "2026-10-30"
    assert rows[0]["deliveries"] is None
    assert rows[1]["slot_id"] == "sharadar_1745"


def test_read_source_log_rows_new() -> None:
    def fake_runner(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        sql = cmd[-1]
        if "DESCRIBE" in sql:
            stdout = """0: jdbc:hive2://localhost:10000> target_table\tstring\tNULL
run_date\tdate\tNULL
mode\tstring\tNULL
slot_id\tstring\tNULL
deliveries\tstring\tNULL
"""
        elif "SELECT" in sql:
            assert "deliveries" in sql
            stdout = """0: jdbc:hive2://localhost:10000> raw.raw_sharadar_sep\t2026-10-30\tincremental\tsharadar_1745\t{"sharadar_1745|incremental": "2026-10-30T17:45:00+00:00"}
"""
        else:
            stdout = ""
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=stdout, stderr="")

    rows = read_source_log_rows("raw", runner=fake_runner)
    assert len(rows) == 1
    assert rows[0]["deliveries"] == '{"sharadar_1745|incremental": "2026-10-30T17:45:00+00:00"}'


def test_run_compare_stage_fake_runner(tmp_path: Path) -> None:
    def fake_runner(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        sql = cmd[-1]
        if "SHOW TABLES IN lakehouse.raw" in sql:
            stdout = "raw\traw_sharadar_stocks\tfalse\nraw\traw_load_log\tfalse\n"
        elif "SHOW TABLES IN lakehouse.rp_raw" in sql:
            stdout = "rp_raw\traw_sharadar_stocks\tfalse\nrp_raw\traw_load_log\tfalse\n"
        elif "SHOW TABLES" in sql:
            stdout = ""
        elif "DESCRIBE" in sql and "raw_sharadar_stocks" in sql:
            stdout = """0: jdbc:hive2://localhost:10000> ticker\tstring\tNULL
date\tdate\tNULL
close\tdouble\tNULL
applied_at\ttimestamp\tNULL
\t\t
# Partitioning\t\t
"""
        elif "SELECT DISTINCT year(date)" in sql:
            stdout = "0: jdbc:hive2://localhost:10000> 2026\n"
        elif "SELECT count(*)" in sql:
            stdout = "0: jdbc:hive2://localhost:10000> 0\n"
        else:
            stdout = ""
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=stdout, stderr="")

    results = run_compare_stage(
        target_prefix="rp",
        source_namespace="raw",
        runner=fake_runner,
        repo_root=tmp_path,
    )
    assert len(results) >= 2
    stocks_res = next(r for r in results if r["table"] == "raw_sharadar_stocks")
    assert stocks_res["only_source"] == 0
    assert stocks_res["only_target"] == 0
    log_res = next(r for r in results if r["table"] == "raw_load_log")
    assert log_res["type"] == "unit_set"
    assert log_res["only_source"] == 0
    assert log_res["only_target"] == 0


def test_compare_to_prefix_builds_pairs() -> None:
    calls: list[str] = []

    def fake_runner(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        sql = cmd[-1]
        calls.append(sql)
        if "SHOW TABLES IN lakehouse.rpb_std" in sql:
            stdout = "rpb_std\tstd_tx_daily_price_bar\tfalse\n"
        elif "SHOW TABLES IN lakehouse.rpa_std" in sql:
            stdout = "rpa_std\tstd_tx_daily_price_bar\tfalse\n"
        elif "DESCRIBE" in sql and "std_tx_daily_price_bar" in sql:
            stdout = "trade_date\tdate\tNULL\nclose\tdouble\tNULL\n"
        elif "SELECT DISTINCT year" in sql:
            stdout = "2026\n"
        elif "SELECT count(*)" in sql:
            stdout = "0\n"
        else:
            stdout = ""
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=stdout, stderr="")

    results = run_compare_stage(
        target_prefix="rpa",
        source_namespace="raw",
        runner=fake_runner,
        repo_root=Path("/tmp"),
        layers=("standardize",),
        compare_to_prefix="rpb",
    )

    assert len(results) == 1
    assert results[0]["table"] == "std_tx_daily_price_bar"
    assert results[0]["only_source"] == 0
    assert results[0]["only_target"] == 0

    sql_joined = "\n".join(calls)
    assert "lakehouse.rpb_std.std_tx_daily_price_bar" in sql_joined
    assert "lakehouse.rpa_std.std_tx_daily_price_bar" in sql_joined


def test_run_compare_stage_curated_uses_compare_frames() -> None:
    calls: list[str] = []

    def fake_runner(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        sql = cmd[-1]
        calls.append(sql)
        if "SHOW TABLES IN lakehouse.curated" in sql:
            stdout = "curated\tcurated_fields_price_daily\tfalse\n"
        elif "SHOW TABLES IN lakehouse.rp_cur" in sql:
            stdout = "rp_cur\tcurated_fields_price_daily\tfalse\n"
        elif "DESCRIBE" in sql:
            stdout = "date\tdate\tNULL\nsecurity_id\tbigint\tNULL\nraw_close\tdouble\tNULL\n"
        else:
            stdout = ""
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=stdout, stderr="")

    mock_catalog = MagicMock()
    mock_tbl_a = MagicMock()
    mock_tbl_b = MagicMock()
    mock_catalog.load_table.side_effect = lambda name: mock_tbl_a if "curated." in name else mock_tbl_b

    with patch("scripts.dev.compare_snapshots.compare_snapshot") as mock_comp:
        mock_comp.return_value = {
            "rows_a": 5,
            "rows_b": 5,
            "missing_keys": 0,
            "dup_keys": 0,
            "mismatches": {},
            "cols_only_a": [],
            "cols_only_b": [],
        }
        results = run_compare_stage(
            target_prefix="rp",
            source_namespace="raw",
            runner=fake_runner,
            repo_root=Path("/tmp"),
            layers=("curated",),
            catalog=mock_catalog,
        )

    assert len(results) == 1
    assert results[0]["table"] == "curated_fields_price_daily"
    assert results[0]["type"] == "compare_frames"
    assert results[0]["only_source"] == 0
    assert results[0]["only_target"] == 0
    mock_comp.assert_called_once()
    assert mock_comp.call_args[1]["rel_tol"] == 1e-12


def test_run_compare_stage_curated_reports_missing_keys(capsys: pytest.CaptureFixture[str]) -> None:
    def fake_runner(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        sql = cmd[-1]
        if "SHOW TABLES IN lakehouse.curated" in sql:
            stdout = "curated\tcurated_fields_price_daily\tfalse\n"
        elif "SHOW TABLES IN lakehouse.rp_cur" in sql:
            stdout = "rp_cur\tcurated_fields_price_daily\tfalse\n"
        elif "DESCRIBE" in sql:
            stdout = "date\tdate\tNULL\nsecurity_id\tbigint\tNULL\n"
        else:
            stdout = ""
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=stdout, stderr="")

    mock_catalog = MagicMock()
    with patch("scripts.dev.compare_snapshots.compare_snapshot") as mock_comp:
        mock_comp.return_value = {
            "rows_a": 10,
            "rows_b": 7,
            "missing_keys": 3,
            "dup_keys": 0,
            "mismatches": {},
            "cols_only_a": [],
            "cols_only_b": [],
        }
        results = run_compare_stage(
            target_prefix="rp",
            source_namespace="raw",
            runner=fake_runner,
            repo_root=Path("/tmp"),
            layers=("curated",),
            catalog=mock_catalog,
        )

    assert len(results) == 1
    res = results[0]
    assert res["table"] == "curated_fields_price_daily"
    assert res["type"] == "compare_frames"
    assert res["missing_keys"] == 3
    assert res["only_source"] == 3
    assert res["only_target"] == 3
    assert res["only_source"] > 0
    captured = capsys.readouterr()
    assert "curated_fields_price_daily" in captured.out
    assert "3            | 3" in captured.out


def test_run_compare_stage_curated_reports_dup_keys(capsys: pytest.CaptureFixture[str]) -> None:
    def fake_runner(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        sql = cmd[-1]
        if "SHOW TABLES IN lakehouse.curated" in sql:
            stdout = "curated\tcurated_fields_price_daily\tfalse\n"
        elif "SHOW TABLES IN lakehouse.rp_cur" in sql:
            stdout = "rp_cur\tcurated_fields_price_daily\tfalse\n"
        elif "DESCRIBE" in sql:
            stdout = "date\tdate\tNULL\nsecurity_id\tbigint\tNULL\n"
        else:
            stdout = ""
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=stdout, stderr="")

    mock_catalog = MagicMock()
    with patch("scripts.dev.compare_snapshots.compare_snapshot") as mock_comp:
        mock_comp.return_value = {
            "rows_a": 10,
            "rows_b": 10,
            "missing_keys": 0,
            "dup_keys": 2,
            "mismatches": {},
            "cols_only_a": [],
            "cols_only_b": [],
        }
        results = run_compare_stage(
            target_prefix="rp",
            source_namespace="raw",
            runner=fake_runner,
            repo_root=Path("/tmp"),
            layers=("curated",),
            catalog=mock_catalog,
        )

    assert len(results) == 1
    res = results[0]
    assert res["table"] == "curated_fields_price_daily"
    assert res["type"] == "compare_frames"
    assert res["dup_keys"] == 2
    assert res["only_source"] == 2
    assert res["only_target"] == 2
    assert res["only_source"] > 0
    captured = capsys.readouterr()
    assert "curated_fields_price_daily" in captured.out
    assert "2            | 2" in captured.out


