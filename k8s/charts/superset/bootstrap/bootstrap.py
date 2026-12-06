from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from dashboard_spec import DashboardSpec, chart_params, dashboard_layout, load_dashboards  # noqa: E402
from dataset_spec import DatasetSpec, load_specs, plan_changes  # noqa: E402

log = logging.getLogger("superset-bootstrap")

DATABASE_NAME = "trino_lakehouse"
DATABASE_URI = (
    "trino://superset@alpha-data-trino.data.svc.cluster.local:8080/lakehouse_ro/curated"
)
DATASET_SCHEMA = "curated"
ROLE_NAME = "bi_reader"

_DEFAULT_COUNT_METRIC = {
    "metric_name": "count",
    "verbose_name": "COUNT(*)",
    "metric_type": "count",
    "expression": "COUNT(*)",
}


def wait_for_trino(engine: Any, timeout_s: int = 300) -> None:
    deadline = time.monotonic() + timeout_s
    attempt = 0
    while True:
        attempt += 1
        try:
            with engine.connect() as conn:
                conn.exec_driver_sql("SELECT 1")
            if attempt > 1:
                log.info("Trino đã phản hồi sau %d lần thử", attempt)
            return
        except Exception as exc:  # noqa: BLE001 - lỗi nào cũng là "chưa thức", lỗi cuối được báo kèm
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(
                    f"Trino không phản hồi sau {timeout_s}s ({attempt} lần thử, lỗi cuối: {exc}); "
                    "chạy make -C k8s wake-trino rồi chạy lại Job bootstrap"
                ) from exc
            log.info("Trino chưa phản hồi (%s), thử lại", exc)
            time.sleep(min(10.0, remaining))


def _snapshot(table: Any) -> dict[str, Any]:
    return {
        "description": table.description,
        "sql": table.sql,
        "main_dttm_col": table.main_dttm_col,
        "metrics": {
            m.metric_name: {"expression": m.expression, "verbose_name": m.verbose_name}
            for m in table.metrics
        },
    }


def _apply_spec(table: Any, spec: DatasetSpec, metric_cls: Any) -> None:
    table.sql = spec.sql
    table.description = spec.description
    table.main_dttm_col = spec.main_dttm_col
    by_name = {m.metric_name: m for m in table.metrics}
    for m in spec.metrics:
        cur = by_name.get(m.name)
        if cur is None:
            table.metrics.append(
                metric_cls(metric_name=m.name, expression=m.expression, verbose_name=m.verbose_name)
            )
        else:
            cur.expression = m.expression
            cur.verbose_name = m.verbose_name
    if "count" not in by_name:
        table.metrics.append(metric_cls(**_DEFAULT_COUNT_METRIC))


def _upsert_database(db: Any, database_cls: Any) -> tuple[Any, str]:
    database = db.session.query(database_cls).filter_by(database_name=DATABASE_NAME).one_or_none()
    action = "keep"
    if database is None:
        database = database_cls(database_name=DATABASE_NAME)
        db.session.add(database)
        action = "create"
    elif (
        database.sqlalchemy_uri != DATABASE_URI
        or database.allow_dml
        or database.allow_file_upload
        or not database.expose_in_sqllab
    ):
        action = "update"
    database.set_sqlalchemy_uri(DATABASE_URI)
    database.allow_dml = False
    database.allow_file_upload = False
    database.expose_in_sqllab = True
    db.session.commit()
    return database, action


def _grant(security_manager: Any, role: Any, permission: str, view_menu: str) -> bool:
    pv = security_manager.find_permission_view_menu(permission, view_menu)
    if pv is None:
        pv = security_manager.add_permission_view_menu(permission, view_menu)
    if pv is None:
        raise RuntimeError(f"không tạo được quyền {permission} on {view_menu}")
    if pv in role.permissions:
        return False
    security_manager.add_permission_role(role, pv)
    return True


def _upsert_dashboards(
    db: Any,
    dashboards: list[DashboardSpec],
    tables: dict[str, Any],
    specs: dict[str, DatasetSpec],
    slice_cls: Any,
    dashboard_cls: Any,
) -> list[str]:
    import json

    failures: list[str] = []
    for dash in dashboards:
        try:
            slices: list[Any] = []
            chart_ids: dict[str, int] = {}
            for chart in dash.charts:
                table = tables.get(chart.dataset)
                if table is None:
                    raise RuntimeError(f"dataset {chart.dataset} chưa có (bước dataset lỗi)")
                params = chart_params(chart, table.id, specs[chart.dataset].main_dttm_col)
                sl = (
                    db.session.query(slice_cls)
                    .filter_by(slice_name=chart.name, datasource_id=table.id, datasource_type="table")
                    .one_or_none()
                )
                if sl is None:
                    sl = slice_cls(
                        slice_name=chart.name, datasource_id=table.id, datasource_type="table"
                    )
                    db.session.add(sl)
                sl.datasource_name = table.table_name
                sl.viz_type = chart.viz_type
                sl.description = chart.description
                sl.params = json.dumps(params, ensure_ascii=False, sort_keys=True)
                sl.query_context = None
                db.session.flush()
                slices.append(sl)
                chart_ids[chart.name] = sl.id

            dashboard = db.session.query(dashboard_cls).filter_by(slug=dash.slug).one_or_none()
            action = "update"
            if dashboard is None:
                dashboard = dashboard_cls(slug=dash.slug)
                db.session.add(dashboard)
                action = "create"
            dashboard.dashboard_title = dash.title
            dashboard.description = dash.description
            dashboard.published = True
            dashboard.slices = slices
            dashboard.position_json = json.dumps(dashboard_layout(dash, chart_ids), ensure_ascii=False)
            dashboard.json_metadata = json.dumps(
                {"refresh_frequency": 0, "color_scheme": "", "label_colors": {}, "expanded_slices": {}},
                ensure_ascii=False,
            )
            db.session.commit()
            print(f"dashboard {dash.slug}: {action}, {len(slices)} chart")
        except Exception as exc:  # noqa: BLE001 - nạp tiếp dashboard khác, cuối cùng exit 1
            db.session.rollback()
            failures.append(dash.slug)
            print(f"dashboard {dash.slug}: LỖI {exc}")
    return failures


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    skip_trino = os.environ.get("BOOTSTRAP_SKIP_TRINO") == "1"
    timeout_s = int(os.environ.get("BOOTSTRAP_TRINO_TIMEOUT_S", "300"))
    specs = load_specs(HERE)
    dashboards = load_dashboards(HERE, {s.name for s in specs})

    from superset.app import create_app

    app = create_app()
    with app.app_context():
        from superset import db, security_manager
        from superset.connectors.sqla.models import SqlaTable, SqlMetric
        from superset.models.core import Database
        from superset.models.dashboard import Dashboard
        from superset.models.slice import Slice

        database, db_action = _upsert_database(db, Database)
        print(f"database {DATABASE_NAME}: {db_action}")

        if skip_trino:
            print("BOOTSTRAP_SKIP_TRINO=1: bỏ qua chờ Trino và làm mới cột")
        else:
            with database.get_sqla_engine() as engine:
                wait_for_trino(engine, timeout_s=timeout_s)

        catalog = database.get_default_catalog()
        names = [s.name for s in specs]
        tables = {
            t.table_name: t
            for t in db.session.query(SqlaTable)
            .filter(
                SqlaTable.database_id == database.id,
                SqlaTable.schema == DATASET_SCHEMA,
                SqlaTable.table_name.in_(names),
            )
            .all()
        }
        plan = plan_changes(specs, {name: _snapshot(t) for name, t in tables.items()})
        by_name = {s.name: s for s in specs}

        failures: list[str] = []
        for action, name in plan:
            spec = by_name[name]
            try:
                if action == "create":
                    table = SqlaTable(
                        table_name=name,
                        database=database,
                        catalog=catalog,
                        schema=DATASET_SCHEMA,
                    )
                    _apply_spec(table, spec, SqlMetric)
                    db.session.add(table)
                    db.session.flush()
                    tables[name] = table
                elif action == "update":
                    table = tables[name]
                    _apply_spec(table, spec, SqlMetric)
                else:
                    table = tables[name]
                columns = ""
                if not skip_trino:
                    result = table.fetch_metadata()
                    columns = (
                        f" (cột +{len(result.added)} -{len(result.removed)} ~{len(result.modified)},"
                        f" tổng {len(table.columns)})"
                    )
                db.session.commit()
                print(f"dataset {name}: {action}{columns}")
            except Exception as exc:  # noqa: BLE001 - nạp tiếp dataset khác, cuối cùng exit 1
                db.session.rollback()
                if action == "create":
                    tables.pop(name, None)
                failures.append(name)
                print(f"dataset {name}: LỖI {action}: {exc}")

        role = security_manager.find_role(ROLE_NAME) or security_manager.add_role(ROLE_NAME)
        if role is None:
            raise RuntimeError(f"không tạo được role {ROLE_NAME}")
        granted = int(_grant(security_manager, role, "database_access", database.perm))
        for name in names:
            table = tables.get(name)
            if table is None:
                continue
            granted += int(_grant(security_manager, role, "datasource_access", table.perm))
        print(
            f"role {ROLE_NAME}: thêm {granted} quyền, "
            f"đang có {len(role.permissions)} quyền (database_access + datasource_access cho {len(tables)} dataset)"
        )

        dash_failures = _upsert_dashboards(db, dashboards, tables, by_name, Slice, Dashboard)

        counts: dict[str, int] = {}
        for action, _ in plan:
            counts[action] = counts.get(action, 0) + 1
        print(
            "tổng: "
            + ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
            + f", lỗi={len(failures)}, dataset khai báo đang có={len(tables)}/{len(specs)}"
        )
        print(f"dashboard khai báo={len(dashboards)}, lỗi={len(dash_failures)}")
        if failures:
            print(f"dataset lỗi: {', '.join(failures)}")
        if dash_failures:
            print(f"dashboard lỗi: {', '.join(dash_failures)}")
        if failures or dash_failures:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
