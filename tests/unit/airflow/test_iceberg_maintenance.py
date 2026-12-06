from __future__ import annotations

import datetime as dt
import inspect
import json
from pathlib import Path
import re
from typing import Any
from unittest.mock import MagicMock

import pendulum
import pytest
from airflow.models import DagBag


def test_retention_cutoff():
    from infra.airflow.dags.iceberg_maintenance import retention_cutoff

    assert retention_cutoff(dt.date(2027, 1, 1)) == dt.date(2026, 1, 1)
    assert retention_cutoff(dt.date(2026, 12, 31)) == dt.date(2025, 1, 1)


def test_discover_tables():
    from infra.airflow.dags.iceberg_maintenance import discover_tables

    class FakeCatalogWithViews:
        def __init__(
            self,
            tables_by_ns: dict[str, list[tuple[str, ...]]],
            views_by_ns: dict[str, list[tuple[str, ...]]],
        ):
            self._tables = tables_by_ns
            self._views = views_by_ns

        def list_tables(self, ns: str) -> list[tuple[str, ...]]:
            return self._tables.get(ns, [])

        def list_views(self, ns: str) -> list[tuple[str, ...]]:
            return self._views.get(ns, [])

    catalog = FakeCatalogWithViews(
        tables_by_ns={
            "raw": [("raw", "raw_sharadar_actions"), ("raw", "raw_sharadar_stocks")],
            "standardize": [("standardize", "std_tx_daily_price_bar")],
            "curated": [("curated", "curated_dim_date"), ("curated", "curated_macro_daily")],
            "pit_restatement_test": [("pit_restatement_test", "fixture_table")],
        },
        views_by_ns={
            "standardize": [
                ("standardize", "std_cm_rewrite_floor_probe"),
                ("standardize", "std_cm_security_symbol_probe"),
            ],
            "curated": [("curated", "curated_reporting_view")],
        },
    )

    tables = discover_tables(catalog)
    assert tables == [
        "curated.curated_dim_date",
        "curated.curated_macro_daily",
        "raw.raw_sharadar_actions",
        "raw.raw_sharadar_stocks",
        "standardize.std_tx_daily_price_bar",
    ]
    assert not any("pit_restatement_test" in t for t in tables)
    assert not any("probe" in t or "view" in t for t in tables)
    assert "standardize.std_cm_rewrite_floor_probe" not in tables
    assert "curated.curated_reporting_view" not in tables


def test_dag_source_has_no_trino_or_retention_days():
    dag_path = Path("infra/airflow/dags/iceberg_maintenance.py")
    content = dag_path.read_text(encoding="utf-8")
    assert "trino" not in content.lower(), "DAG file must not reference Trino"
    assert "RETENTION_DAYS" not in content, "DAG file must not contain RETENTION_DAYS"


def test_dag_has_single_task_calling_maintain_iceberg_tables():
    dag_folder = Path("infra/airflow/dags")
    dags = DagBag(dag_folder=str(dag_folder))
    assert not dags.import_errors, dags.import_errors
    dag = dags.get_dag("iceberg_maintenance")
    assert dag is not None

    assert len(dag.tasks) == 1, f"Expected 1 task, found {len(dag.tasks)}"
    task = dag.tasks[0]

    callable_obj = getattr(task, "python_callable", None) or getattr(task, "op_func", None)
    if callable_obj:
        src = inspect.getsource(callable_obj)
        assert "run-operation maintain_iceberg_tables" in src or "build_maintenance_command" in src
    else:
        assert "run-operation maintain_iceberg_tables" in getattr(task, "bash_command", "")


def test_dbt_tasks_use_dbt_thrift_pool():
    dag_folder = Path("infra/airflow/dags")
    dags = DagBag(dag_folder=str(dag_folder))
    dag = dags.get_dag("iceberg_maintenance")
    assert dag is not None
    task = dag.get_task("maintain_iceberg_tables")
    assert task.pool == "dbt_thrift", f"Task maintain_iceberg_tables có pool={task.pool}, kỳ vọng 'dbt_thrift'"


def test_build_maintenance_command_renders_valid_json_and_wake():
    from infra.airflow.dags.iceberg_maintenance import build_maintenance_command
    from lakehouse_power import wake_cmd

    tables = ["curated.curated_dim_date", "raw.raw_sharadar_stocks"]
    cutoff = dt.date(2026, 1, 1)

    cmd = build_maintenance_command(tables, cutoff)

    assert wake_cmd("spark") in cmd

    assert "cd /workspace/analytics/dbt" in cmd or "analytics/dbt" in cmd
    assert 'VARS="' in cmd
    assert '--vars "$VARS"' in cmd
    assert "--no-partial-parse" in cmd

    match = re.search(r"--args '([^']+)'", cmd)
    assert match is not None, f"Lệnh bash không chứa --args '<json>': {cmd}"
    args_json_str = match.group(1)
    args = json.loads(args_json_str)

    assert args["tables"] == tables
    assert args["older_than"] == "2026-01-01"
    assert args["retain_last"] == 1


def test_maintain_iceberg_tables_task_callable(monkeypatch):
    from infra.airflow.dags.iceberg_maintenance import iceberg_maintenance

    dag = iceberg_maintenance()
    task = dag.get_task("maintain_iceberg_tables")

    captured_cmds = []

    def mock_subprocess_run(cmd, *args, **kwargs):
        captured_cmds.append((cmd, kwargs))
        return MagicMock(returncode=0)

    class FakeCatalog:
        def list_tables(self, ns: str):
            if ns == "curated":
                return [("curated", "curated_dim_date")]
            return []

    monkeypatch.setattr("subprocess.run", mock_subprocess_run)
    monkeypatch.setattr("pyiceberg.catalog.load_catalog", lambda name: FakeCatalog())

    callable_fn = getattr(task, "python_callable", None) or getattr(task, "op_func", None)
    context = {"logical_date": pendulum.datetime(2027, 6, 15, tz="UTC")}
    callable_fn(**context)

    assert len(captured_cmds) == 1
    cmd, kwargs = captured_cmds[0]
    assert kwargs.get("shell") is True
    assert kwargs.get("check") is True
    assert kwargs.get("executable") == "/bin/bash"

    match = re.search(r"--args '([^']+)'", cmd)
    assert match is not None
    args = json.loads(match.group(1))
    assert args["tables"] == ["curated.curated_dim_date"]
    assert args["older_than"] == "2026-01-01"
    assert args["retain_last"] == 1


def test_macro_source_structure():
    macro_path = Path("analytics/dbt/macros/iceberg_maintenance.sql")
    assert macro_path.is_file(), "Macro file analytics/dbt/macros/iceberg_maintenance.sql must exist"
    macro_content = macro_path.read_text(encoding="utf-8")

    assert "run_query" in macro_content, "Macro must use run_query"
    assert "retain_last" in macro_content, "Macro must parameterize retain_last"
    assert not re.search(r"[a-zA-Z0-9_]+\.system\.", macro_content), (
        "Catalog must not precede .system. in Spark procedure calls"
    )
    assert "system.rewrite_data_files" in macro_content
    assert "system.expire_snapshots" in macro_content
    assert "failed_tables" not in macro_content, "Macro must not contain dead code failed_tables"
