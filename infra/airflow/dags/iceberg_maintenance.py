from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import subprocess
from typing import Any

import pendulum
from airflow.decorators import dag, task
from alerting import default_args, transient_only
from lakehouse_power import wake_cmd

_WORKSPACE = Path("/workspace") if Path("/workspace").is_dir() else Path(__file__).resolve().parents[3]
DBT_PROJECT_DIR = "/workspace/analytics/dbt" if Path("/workspace").is_dir() else str(_WORKSPACE / "analytics/dbt")
UNIVERSE_VARS = f"$(cd {Path('/workspace') if Path('/workspace').is_dir() else _WORKSPACE} && python -m pipelines.modeling.universe_vars)"


def retention_cutoff(today: dt.date) -> dt.date:
    return dt.date(today.year - 1, 1, 1)


def discover_tables(
    catalog: Any,
    namespaces: tuple[str, ...] = ("raw", "standardize", "curated"),
) -> list[str]:
    tables: list[str] = []
    for ns in namespaces:
        try:
            items = catalog.list_tables(ns)
        except TypeError:
            items = [
                t for t in catalog.list_tables()
                if (isinstance(t, tuple) and len(t) >= 2 and t[-2] == ns)
                or (isinstance(t, str) and (t.startswith(f"{ns}.") or f".{ns}." in t))
            ]
        except Exception:
            continue

        for item in items:
            if isinstance(item, tuple):
                name = ".".join(item[-2:])
            elif isinstance(item, str):
                name = item if "." in item else f"{ns}.{item}"
            else:
                name = str(item)
            if name not in tables:
                tables.append(name)
    return sorted(tables)


def build_maintenance_command(tables: list[str], cutoff: dt.date) -> str:
    args_dict = {
        "tables": tables,
        "older_than": cutoff.isoformat(),
        "retain_last": 1,
    }
    args_json = json.dumps(args_dict)

    return (
        f"{wake_cmd('spark')}"
        f"cd {DBT_PROJECT_DIR} && "
        f'VARS="{UNIVERSE_VARS}" && '
        f"dbt run-operation maintain_iceberg_tables --args '{args_json}' --vars \"$VARS\" --no-partial-parse"
    )


@dag(
    dag_id="iceberg_maintenance",
    schedule="@weekly",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    default_args=default_args(timeout_minutes=180, retries=0),
    tags=["maintenance"],
)
def iceberg_maintenance():
    @task(task_id="maintain_iceberg_tables", pool="dbt_thrift", retries=2, retry_delay=dt.timedelta(minutes=2))
    @transient_only
    def maintain_iceberg_tables_task(**context) -> None:
        from pyiceberg.catalog import load_catalog

        catalog = load_catalog("default")
        tables = discover_tables(catalog)
        if not tables:
            return

        logical_date = context.get("logical_date")
        today = logical_date.date() if logical_date else dt.date.today()
        cutoff = retention_cutoff(today)

        cmd = build_maintenance_command(tables, cutoff)
        subprocess.run(cmd, shell=True, check=True, executable="/bin/bash")

    maintain_iceberg_tables_task()


iceberg_maintenance()
