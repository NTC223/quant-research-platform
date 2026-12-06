from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

import yaml

from pipelines.modeling.build_plan import LoadLogRun, Watermark, load_mart_endpoints, plan_build
from pipelines.modeling.stamp_build_id import DATA_BUILD_ID_PROPERTY, RAW_APPLIED_THROUGH_PROPERTY, RAW_RUN_DATE_PROPERTY

ROOT = Path(__file__).resolve().parents[2]
INCREMENTAL_CONFIG = ROOT / "configs" / "curated" / "incremental.yaml"
SOURCES_CONFIG = ROOT / "configs" / "sources" / "data_sources.yaml"


def _utc(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def read_load_log(catalog, table: str = "raw.raw_load_log") -> list[dict]:
    return catalog.load_table(table).scan().to_arrow().to_pylist()


def to_runs(rows: list[dict]) -> list[LoadLogRun]:
    return [LoadLogRun(r["source"], r["endpoint"], r["run_date"], r["mode"], _utc(r["applied_at"])) for r in rows]


def read_watermark(catalog, tables: list[str] | None = None) -> dict[str, tuple[dt.datetime, dt.date]] | None:
    from pipelines.modeling.build_log import latest_build

    row = latest_build(catalog)
    if row is None or not row.endpoint_watermark:
        return None
    return row.endpoint_watermark


def open_intent_tables(catalog, namespace: str = "raw") -> list[str]:
    from pyiceberg.exceptions import NoSuchTableError

    table_name = f"{namespace}.raw_apply_intent"
    try:
        tbl = catalog.load_table(table_name)
    except NoSuchTableError:
        return []

    arrow_table = tbl.scan().to_arrow()
    if arrow_table.num_rows == 0 or "target_table" not in arrow_table.column_names:
        return []
    target_tables = arrow_table["target_table"].to_pylist()
    return sorted(list(set(t for t in target_tables if t is not None)))


def tickers_unit_applied(catalog, run_date: dt.date, namespace: str = "raw") -> bool:
    open_intents = open_intent_tables(catalog, namespace=namespace)
    if any("tickers" in t for t in open_intents):
        return False

    log_table_name = f"{namespace}.raw_load_log"
    from pyiceberg.exceptions import NoSuchTableError

    try:
        log_tbl = catalog.load_table(log_table_name)
    except NoSuchTableError:
        return False

    arrow_table = log_tbl.scan().to_arrow()
    if arrow_table.num_rows == 0:
        return False
    rows = arrow_table.to_pylist()

    for r in rows:
        target = str(r.get("target_table") or "")
        endpoint = str(r.get("endpoint") or "")
        if "tickers" in target or endpoint == "tickers":
            r_d = r.get("run_date")
            if r_d is not None:
                row_date = r_d if isinstance(r_d, dt.date) else dt.date.fromisoformat(str(r_d))
                if row_date == run_date:
                    return True
    return False


def main(argv: list[str] | None = None, catalog=None) -> None:
    parser = argparse.ArgumentParser(description="In biến dbt của kế hoạch build (lệnh chạy tay; DAG tự tính).")
    parser.add_argument("--print-vars", action="store_true", required=True)
    parser.add_argument("--run-date", required=True)
    parser.add_argument("--raw-namespace", default="raw", help="Raw namespace (default: raw)")
    parser.add_argument("--standardize-namespace", default="standardize", help="Standardize namespace (default: standardize)")
    parser.add_argument("--curated-namespace", default="curated", help="Curated namespace (default: curated)")
    args = parser.parse_args(argv)

    from pyiceberg.catalog import load_catalog

    from pipelines.modeling.build_plan import UnbackfilledEndpointError
    from pipelines.modeling.universe_vars import build_window_vars

    cat = catalog or load_catalog("default")
    config = yaml.safe_load(INCREMENTAL_CONFIG.read_text(encoding="utf-8"))
    tables = [f"{args.curated_namespace}.{t}" for t in config["engine_tables"]]
    windows = build_window_vars(yaml.safe_load(SOURCES_CONFIG.read_text(encoding="utf-8")))
    watermark = read_watermark(cat, tables)
    try:
        plan = plan_build(
            to_runs(read_load_log(cat, table=f"{args.raw_namespace}.raw_load_log")),
            windows,
            load_mart_endpoints(INCREMENTAL_CONFIG),
            watermark,
            dt.date.fromisoformat(args.run_date),
        )
    except UnbackfilledEndpointError as err:
        sys.stderr.write(f"{err}\n")
        sys.exit(2)

    if plan.empty_warehouse:
        print(json.dumps({"empty_warehouse": True}))
        return

    print(json.dumps({
        "recompute_from": plan.recompute_from.isoformat() if plan.recompute_from else None,
        "rewrite_floors": plan.rewrite_floors,
    }))


if __name__ == "__main__":
    main()
