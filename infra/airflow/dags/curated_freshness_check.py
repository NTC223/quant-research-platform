from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

from airflow.decorators import dag, task
from airflow.timetables.trigger import CronTriggerTimetable
import pendulum

from alerting import default_args, transient_only

MAX_TRADING_DAYS_BEHIND = int(os.environ.get("CURATED_MAX_TRADING_DAYS_BEHIND", "0"))

CATALOG_DIR = "/workspace/configs/fields"


@dag(
    dag_id="curated_freshness_check",
    schedule=CronTriggerTimetable("0 9 * * 1-5", timezone="America/New_York"),
    start_date=pendulum.datetime(2026, 1, 1, tz="America/New_York"),
    catchup=False,
    max_active_runs=1,
    is_paused_upon_creation=False,
    default_args=default_args(timeout_minutes=15, retries=0),
    tags=["monitoring", "curated"],
)
def curated_freshness_check():
    @task(task_id="assert_marts_are_fresh", retries=2, retry_delay=dt.timedelta(minutes=2))
    @transient_only
    def assert_marts_are_fresh():
        from pathlib import Path

        from pyiceberg.catalog import load_catalog

        from alpha_dsl.fields import Grain
        from alpha_dsl.yaml_catalog import load_catalog_dir
        from alpha_engine.iceberg_reader import ENGINE_TABLES
        from common.publication_calendar import ET_ZONE, SessionCalendar
        from pipelines.landing.slots import build_slots
        from pipelines.modeling.build_log import latest_build
        from pipelines.modeling.curated_freshness import (
            family_deadlines,
            macro_latest_value_dates,
            overdue,
            stale_series,
        )
        from pipelines.modeling.readiness import (
            DEFAULT_CALENDAR_SEED_PATH,
            family_endpoints,
            load_rules,
        )

        catalog = load_catalog("default")
        build_row = latest_build(catalog)
        if build_row is None:
            raise ValueError("curated_build_log rỗng: chưa có lượt build nào thành công")

        build_id = build_row.data_build_id
        pinned = dict(build_row.snapshot_ids)


        macro_columns = sorted(
            (spec.name if spec.expression else spec.mart_column)
            for spec in load_catalog_dir(Path(CATALOG_DIR)).specs().values()
            if spec.grain is Grain.MACRO_DAILY
        )
        macro_table = "curated.curated_macro_daily"
        macro_snap = pinned.get(macro_table) or pinned.get("curated_macro_daily")
        latest_value_dates = macro_latest_value_dates(
            catalog.load_table(macro_table), macro_snap, macro_columns
        )

        cal = SessionCalendar.from_seed(DEFAULT_CALENDAR_SEED_PATH)
        rules = load_rules()
        slots = build_slots()
        now_et = dt.datetime.now(ET_ZONE)
        session_d = cal.prev_session(now_et.date())

        manifest_path = Path("/tmp/dbt-target/manifest.json")
        if not manifest_path.exists():
            manifest_path = Path("/workspace/analytics/dbt/target/manifest.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
        fam_endpoints = family_endpoints(manifest, rules=rules)
        if not fam_endpoints:
            equity_eps = frozenset({"sharadar.stocks", "sharadar.daily", "sharadar.sp500", "sharadar.actions", "sharadar.fundamentals"})
            fam_endpoints = {
                "curated_fields_price_daily": equity_eps,
                "curated_fields_vwap_daily": equity_eps | frozenset({"alpaca.daily_bars"}),
                "curated_fields_fundamental_daily": equity_eps,
                "curated_fields_group_daily": equity_eps,
                "curated_fields_ratios_daily": equity_eps,
                "curated_fields_rolling_daily": equity_eps | frozenset({"sharadar.funds"}),
                "curated_universe_membership": equity_eps,
                "curated_macro_daily": frozenset({"sharadar.stocks", "fred.SOFR"}),
            }

        deadlines = family_deadlines(slots, fam_endpoints, session=session_d, rules=rules, cal=cal)
        overdue_alerts = overdue(build_row, deadlines, now=now_et, expected_session=session_d, cal=cal)
        stale_alerts = stale_series(latest_value_dates, today=now_et.date())

        all_alerts = overdue_alerts + stale_alerts
        if all_alerts:
            high = [a for a in all_alerts if a.level == "high"]
            normal = [a for a in all_alerts if a.level == "normal"]
            lines = []
            if high:
                lines.append(f"MỨC CAO ({len(high)} bảng):")
                for a in high:
                    lines.append(f"  - {a.table}: ready_through={a.ready_through}, expected={a.expected_session} ({a.message})")
            if normal:
                lines.append(f"CẢNH BÁO ({len(normal)} mục):")
                for a in normal:
                    lines.append(f"  - {a.table}: {a.message or a.ready_through}")
            msg = "\n".join(lines)
            print(msg)
            raise ValueError(f"Freshness check failed:\n{msg}")

        print(
            f"mart tươi: phiên={session_d.isoformat()}, build_id={build_id}, hôm nay={now_et.date().isoformat()}"
        )

    assert_marts_are_fresh()


curated_freshness_check()
