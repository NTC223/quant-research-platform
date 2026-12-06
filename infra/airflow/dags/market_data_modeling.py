from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

import pendulum
from airflow.decorators import dag, task
from airflow.operators.bash import BashOperator
from airflow.operators.empty import EmptyOperator
try:
    from airflow.sdk import get_current_context
except ImportError:
    from airflow.operators.python import get_current_context
from airflow.sdk import Asset, Param
from alerting import default_args, transient_only
from lakehouse_power import wake_cmd

RAW_COMPLETE_DATASET = Asset("dataset://ingestion/raw_complete")
CURATED_BUILD_DATASET = Asset("dataset://curated/build")
CURATED_COMPLETE_DATASET = Asset("dataset://modeling/curated_complete")

DBT_PROJECT_DIR = "/workspace/analytics/dbt"

UNIVERSE_VARS = "$(cd /workspace && python -m pipelines.modeling.universe_vars)"
DBT = f'cd {DBT_PROJECT_DIR} && VARS="{UNIVERSE_VARS}" && dbt() {{{{ python -m pipelines.modeling.dbt_retry -- "$@"; }}}} && dbt {{cmd}} --vars "$VARS" --no-partial-parse'

_WORKSPACE = Path("/workspace") if Path("/workspace").is_dir() else Path(__file__).resolve().parents[3]
INCREMENTAL_CONFIG = "/workspace/configs/curated/incremental.yaml" if Path("/workspace").is_dir() else str(_WORKSPACE / "configs/curated/incremental.yaml")
SOURCES_CONFIG = "/workspace/configs/sources/data_sources.yaml" if Path("/workspace").is_dir() else str(_WORKSPACE / "configs/sources/data_sources.yaml")
PLAN = "ti.xcom_pull(task_ids='check_sources_and_plan_build', key='plan')"
GATE = "ti.xcom_pull(task_ids='branch_on_selection', key='gate')"

PLAN_SELECTION_CURATED = "selection_curated"

PLANNED_UNIVERSE_VARS = "$(cd /workspace && python -m pipelines.modeling.universe_vars --extra-vars '{extra}')"
DBT_PLANNED = (
    f"cd {DBT_PROJECT_DIR} && VARS=\"{PLANNED_UNIVERSE_VARS}\" && dbt() {{{{ python -m pipelines.modeling.dbt_retry -- \"$@\"; }}}} && dbt {{cmd}} --vars \"$VARS\" --no-partial-parse"
)
NO_UNIT = " --exclude-resource-type unit_test"

STEP_RESULTS_DIR = "/tmp/dbt-step-results"
KEEP_RUN_RESULTS = (
    '; rc=$?; mkdir -p {dir} && cp "${{DBT_TARGET_PATH:-target}}/run_results.json" {dir}/{step}.json; exit $rc'
)
GUARD_TARGET_PATH = "/tmp/dbt-target-guard"

STANDARDIZE_BUILD = (
    "build --select standardize resource_type:seed source:raw path:tests"
    " --exclude path:seeds/curated_pit curated+"
)

CURATED_SELECT = "--select curated --exclude curated_pit_test+"

CURATED_ENABLED = True
SKIP_CURATED = 'echo "curated dang tat cho toi spec 3 (sharadar-curated-catalog); bo qua"; exit 99'

AIRFLOW_API_BASE_URL = "http://airflow-apiserver:8080"

ALL_ENGINE_CURATED_TABLES = [
    "curated.curated_fields_price_daily",
    "curated.curated_fields_vwap_daily",
    "curated.curated_fields_fundamental_daily",
    "curated.curated_fields_group_daily",
    "curated.curated_fields_ratios_daily",
    "curated.curated_fields_rolling_daily",
    "curated.curated_macro_daily",
    "curated.curated_universe_membership",
    "curated.curated_dim_date",
]

GUARD_CURATED_TABLES = [
    "curated_fields_price_daily",
    "curated_fields_vwap_daily",
    "curated_fields_fundamental_daily",
    "curated_fields_group_daily",
    "curated_fields_ratios_daily",
    "curated_fields_rolling_daily",
    "curated_macro_daily",
]

CATALOG_DIR = "/workspace/configs/fields" if Path("/workspace").is_dir() else str(_WORKSPACE / "configs/fields")


@dag(
    dag_id="market_data_modeling",
    schedule=[RAW_COMPLETE_DATASET],
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    is_paused_upon_creation=False,
    default_args=default_args(timeout_minutes=240, retries=0),
    params={
        "run_date": Param(None, type=["null", "string"]),
    },
    tags=["modeling"],
)
def market_data_modeling():
    @task.branch(
        task_id="check_sources_and_plan_build",
        retries=2,
        retry_delay=dt.timedelta(minutes=2),
    )
    @transient_only
    def check_sources_and_plan_build(triggering_asset_events=None, params=None):
        import datetime as dt
        import json
        from pathlib import Path

        import yaml
        from pyiceberg.catalog import load_catalog

        from alpha_engine.iceberg_reader import ENGINE_TABLES
        from pipelines.modeling.build_inputs import open_intent_tables, read_load_log, read_watermark, to_runs
        from pipelines.modeling.build_plan import (
            enabled_endpoints,
            load_log_summary,
            load_mart_endpoints,
            plan_build as make_plan,
            selection_for,
        )
        from pipelines.modeling.stamp_build_id import new_build_id
        from pipelines.modeling.readiness import ENGINE_TABLE_NAMES
        from pipelines.modeling.universe_vars import build_window_vars

        context = get_current_context()
        ti = context["ti"]
        params = params or context.get("params") or {}

        if params.get("run_date"):
            run_date = dt.date.fromisoformat(params["run_date"])
        elif triggering_asset_events:
            events = next(iter(triggering_asset_events.values()), None)
            if events and events[0].extra and events[0].extra.get("run_date"):
                run_date = dt.date.fromisoformat(events[0].extra["run_date"])
            else:
                dag_run = context["dag_run"]
                run_date = dag_run.run_after.date()
        else:
            dag_run = context["dag_run"]
            run_date = dag_run.run_after.date()

        sources = yaml.safe_load(Path(SOURCES_CONFIG).read_text(encoding="utf-8"))
        catalog = load_catalog("default")
        intents = open_intent_tables(catalog)
        if intents:
            import logging
            logging.getLogger(__name__).info(
                "market_data_modeling: raw còn ý định mở ở các bảng %s -> chuyển nhánh nothing_to_build", intents
            )
            ti.xcom_push(key="plan", value={
                "nothing_to_build": True,
                "run_date": run_date.isoformat(),
                "changed_endpoints": [],
                "reasons": [f"raw còn ý định mở: {', '.join(intents)}"],
                "empty_warehouse": False,
            })
            return "nothing_to_build"

        rows = read_load_log(catalog)
        runs = to_runs(rows)
        watermark = read_watermark(catalog)

        def _utc(value: dt.datetime) -> dt.datetime:
            return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)

        def _is_new(r) -> bool:
            if watermark is None:
                return True
            ep_key = f"{r.source}.{r.endpoint}"
            if ep_key not in watermark:
                return True
            wm = watermark[ep_key]
            wm_applied = wm[0] if isinstance(wm, (tuple, list)) else wm.get("applied_at")
            return _utc(r.applied_at) > _utc(wm_applied)

        new_runs = [r for r in runs if _is_new(r)]
        changed_endpoints = sorted({f"{r.source}.{r.endpoint}" for r in new_runs})

        if not changed_endpoints:
            ti.xcom_push(key="plan", value={
                "nothing_to_build": True,
                "run_date": run_date.isoformat(),
                "changed_endpoints": [],
                "reasons": ["không có endpoint raw nào thay đổi"],
                "empty_warehouse": False,
            })
            return "nothing_to_build"

        manifest_path = Path(GUARD_TARGET_PATH) / "manifest.json"
        if not manifest_path.exists():
            manifest_path = Path(DBT_PROJECT_DIR) / "target" / "manifest.json"
        if not manifest_path.exists() and Path("/tmp/claude-1000/manifest.json").exists():
            manifest_path = Path("/tmp/claude-1000/manifest.json")
        if not manifest_path.exists():
            import subprocess

            parse_cmd = (
                f"cd {DBT_PROJECT_DIR} && VARS=\"{UNIVERSE_VARS}\" && "
                f"dbt parse --target-path {GUARD_TARGET_PATH} --vars \"$VARS\" --no-partial-parse"
            )
            subprocess.run(parse_cmd, shell=True, check=True)
            manifest_path = Path(GUARD_TARGET_PATH) / "manifest.json"

        if not manifest_path.exists():
            raise FileNotFoundError(
                f"check_sources_and_plan_build: manifest.json không tồn tại ở {manifest_path} sau dbt parse"
            )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        effective_endpoints = set(changed_endpoints) if changed_endpoints else {f"{s}.{e}" for s, e in load_mart_endpoints(Path(INCREMENTAL_CONFIG))}
        selection = selection_for(effective_endpoints, manifest, cold_start=watermark is None)
        selected_marts = {m for m in selection.curated if m in ENGINE_TABLE_NAMES or f"curated.{m}" in ENGINE_TABLES}

        plan = make_plan(
            runs,
            build_window_vars(sources),
            load_mart_endpoints(Path(INCREMENTAL_CONFIG)),
            watermark,
            run_date,
            selected_marts=selected_marts,
            manifest=manifest,
        )

        build_id = new_build_id()
        standardize_vars = {} if plan.empty_warehouse else {"rewrite_floors": plan.rewrite_floors}
        raw_summary = load_log_summary(rows, run_date)
        json_load_log = {
            k: {
                c: v.isoformat() if hasattr(v, "isoformat") else (str(v) if v is not None and not isinstance(v, (int, float, str, bool)) else v)
                for c, v in cols.items()
            }
            for k, cols in raw_summary.items()
        }

        endpoint_watermarks = {}
        for r in new_runs:
            ep = f"{r.source}.{r.endpoint}"
            r_applied = _utc(r.applied_at)
            if ep not in endpoint_watermarks or r_applied > dt.datetime.fromisoformat(endpoint_watermarks[ep]["applied_at"]):
                endpoint_watermarks[ep] = {
                    "applied_at": r_applied.isoformat(),
                    "run_date": r.run_date.isoformat(),
                }

        std_select = " ".join(selection.standardize) if selection.standardize else "standardize"
        cur_select = " ".join(selection.curated) if selection.curated else ""
        all_select = sorted(set(selection.standardize) | set(selection.curated))

        plan_dict = {
            "nothing_to_build": False,
            "build_id": build_id,
            "run_date": run_date.isoformat(),
            "changed_endpoints": changed_endpoints,
            "endpoint_watermarks": endpoint_watermarks,
            "selection_standardize": selection.standardize,
            PLAN_SELECTION_CURATED: selection.curated,
            "selection_curated": selection.curated,
            "selection_all": all_select,
            "std_select": std_select,
            "cur_select": cur_select,
            "recompute_from": plan.recompute_from.isoformat() if plan.recompute_from else None,
            "applied_through": plan.applied_through.isoformat() if plan.applied_through else None,
            "empty_warehouse": plan.empty_warehouse,
            "standardize_vars": json.dumps(standardize_vars),
            "load_log": json_load_log,
        }
        ti.xcom_push(key="plan", value=plan_dict)
        return "dbt_incremental_standardize"

    nothing_to_build = EmptyOperator(task_id="nothing_to_build")

    dbt_incremental_standardize = BashOperator(
        task_id="dbt_incremental_standardize",
        pool="dbt_thrift",
        bash_command=f"rm -rf {STEP_RESULTS_DIR}; "
        + wake_cmd("spark")
        + DBT_PLANNED.format(
            cmd="build --select {{ ti.xcom_pull(task_ids='check_sources_and_plan_build', key='plan')['std_select'] }} resource_type:seed source:raw path:tests --exclude path:seeds/curated_pit curated+"
            + NO_UNIT,
            extra="{{ ti.xcom_pull(task_ids='check_sources_and_plan_build', key='plan')['standardize_vars'] }}",
        )
        + KEEP_RUN_RESULTS.format(dir=STEP_RESULTS_DIR, step="dbt_build_standardize"),
    )

    @task.branch(
        task_id="branch_on_selection",
        retries=2,
        retry_delay=dt.timedelta(minutes=2),
    )
    @transient_only
    def branch_on_selection():
        import json

        ti = get_current_context()["ti"]
        plan = ti.xcom_pull(task_ids="check_sources_and_plan_build", key="plan")

        cur_models = plan.get(PLAN_SELECTION_CURATED)
        if isinstance(cur_models, str):
            cur_models = [m for m in cur_models.split() if m]
        elif not cur_models and plan.get("cur_select"):
            cur_sel = plan["cur_select"]
            cur_models = [m for m in cur_sel.split() if m] if isinstance(cur_sel, str) else list(cur_sel)

        if not cur_models:
            ti.xcom_push(key="gate", value={
                "reasons": ["curated selection rỗng"],
                "curated_vars": "{}",
            })
            return "skip_curated"

        if plan.get("empty_warehouse"):
            curated_vars = "{}"
        else:
            curated_vars = json.dumps({"recompute_from": plan["recompute_from"]}) if plan.get("recompute_from") else "{}"

        ti.xcom_push(key="gate", value={
            "reasons": [],
            "curated_vars": curated_vars,
        })
        return "dbt_build_curated"

    dbt_build_curated = BashOperator(
        task_id="dbt_build_curated",
        pool="dbt_thrift",
        trigger_rule="none_failed_min_one_success",
        bash_command=(
            wake_cmd("spark")
            + DBT_PLANNED.format(
                cmd="build --select {{ ti.xcom_pull(task_ids='check_sources_and_plan_build', key='plan')['cur_select'] }} --exclude curated_pit_test+"
                + NO_UNIT,
                extra="{{ ti.xcom_pull(task_ids='branch_on_selection', key='gate')['curated_vars'] }}",
            )
            + KEEP_RUN_RESULTS.format(dir=STEP_RESULTS_DIR, step="dbt_build_curated")
        )
        if CURATED_ENABLED
        else SKIP_CURATED,
    )

    skip_curated = EmptyOperator(task_id="skip_curated")

    dbt_test = BashOperator(
        task_id="dbt_test",
        pool="dbt_thrift",
        trigger_rule="none_failed_min_one_success",
        bash_command=wake_cmd("spark")
        + DBT.format(
            cmd="test --select {{ ti.xcom_pull(task_ids='check_sources_and_plan_build', key='plan')['selection_all'] | join(' ') }} --exclude curated_pit_test+"
            + NO_UNIT
        ),
    )

    dbt_test_coverage_guard = BashOperator(
        task_id="dbt_test_coverage_guard",
        pool="dbt_thrift",
        bash_command=wake_cmd("spark")
        + DBT.format(cmd=f"parse --target-path {GUARD_TARGET_PATH}")
        + " && cd /workspace && python -m pipelines.modeling.test_coverage_guard"
        + f" --manifest {GUARD_TARGET_PATH}/manifest.json"
        + f" --run-results {STEP_RESULTS_DIR}/dbt_build_standardize.json {STEP_RESULTS_DIR}/dbt_build_curated.json"
        + " --selection {{ ti.xcom_pull(task_ids='check_sources_and_plan_build', key='plan')['selection_all'] | join(' ') }}",
    )

    @task(
        task_id="stamp_readiness",
        trigger_rule="all_success",
        retries=2,
        retry_delay=dt.timedelta(minutes=2),
    )
    @transient_only
    def stamp_readiness() -> str:
        from pyiceberg.catalog import load_catalog
        from pipelines.modeling.stamp_build_id import stamp_readiness as do_stamp_readiness

        ti = get_current_context()["ti"]
        plan = ti.xcom_pull(task_ids="check_sources_and_plan_build", key="plan")
        build_id = plan["build_id"]

        catalog = load_catalog("default")
        cur_models = plan.get(PLAN_SELECTION_CURATED)
        if isinstance(cur_models, str):
            cur_models = [m for m in cur_models.split() if m]
        elif not cur_models and plan.get("cur_select"):
            cur_sel = plan["cur_select"]
            cur_models = [m for m in cur_sel.split() if m] if isinstance(cur_sel, str) else list(cur_sel)
        cur_models = set(cur_models or [])
        tables_to_stamp = [
            t for t in ALL_ENGINE_CURATED_TABLES
            if t.split(".")[-1] in cur_models
        ]
        if tables_to_stamp:
            do_stamp_readiness(tables_to_stamp, build_id, catalog=catalog)
        return build_id

    @task(
        task_id="catalog_curated_guard",
        trigger_rule="all_success",
        retries=2,
        retry_delay=dt.timedelta(minutes=2),
    )
    @transient_only
    def catalog_curated_guard():
        from alpha_dsl.yaml_catalog import load_catalog_dir
        from packages.common.catalog_curated_guard import check
        from pipelines.modeling.curated_columns import read_curated_columns

        catalog = load_catalog_dir(Path(CATALOG_DIR))
        violations = check(catalog, read_curated_columns(GUARD_CURATED_TABLES))
        if violations:
            raise ValueError("catalog<->curated guard failed:\n" + "\n".join(violations))

    @task(
        task_id="record_build",
        trigger_rule="none_failed_min_one_success",
        outlets=[CURATED_BUILD_DATASET],
        retries=2,
        retry_delay=dt.timedelta(minutes=2),
    )
    @transient_only
    def record_build():
        import datetime as dt
        import json
        from pathlib import Path

        from pyiceberg.catalog import load_catalog
        from common.publication_calendar import SessionCalendar
        from pipelines.modeling.build_inputs import read_load_log
        from pipelines.modeling.build_log import BuildRow, record_build as do_record_build, latest_build
        from pipelines.modeling.readiness import (
            DEFAULT_CALENDAR_SEED_PATH,
            endpoint_ready_through,
            family_endpoints,
            family_ready_through,
            load_rules,
            read_endpoint_inputs,
        )

        context = get_current_context()
        ti = context["ti"]
        plan = ti.xcom_pull(task_ids="check_sources_and_plan_build", key="plan")
        build_id = plan["build_id"]

        catalog = load_catalog("default")
        prev = latest_build(catalog)

        cur_models = plan.get(PLAN_SELECTION_CURATED)
        if isinstance(cur_models, str):
            cur_models = [m for m in cur_models.split() if m]
        elif not cur_models and plan.get("cur_select"):
            cur_sel = plan["cur_select"]
            cur_models = [m for m in cur_sel.split() if m] if isinstance(cur_sel, str) else list(cur_sel)
        cur_models = set(cur_models or [])
        snapshot_ids = {}
        for tbl_id in ALL_ENGINE_CURATED_TABLES:
            if tbl_id.split(".")[-1] in cur_models or prev is None:
                tbl = catalog.load_table(tbl_id)
                snap = tbl.current_snapshot()
                if snap:
                    snapshot_ids[tbl_id] = snap.snapshot_id

        rules = load_rules()
        manifest_path = Path(GUARD_TARGET_PATH) / "manifest.json"
        if not manifest_path.exists():
            manifest_path = Path(DBT_PROJECT_DIR) / "target" / "manifest.json"
        if not manifest_path.exists():
            raise FileNotFoundError(
                f"record_build: manifest.json không tồn tại ở {manifest_path}"
            )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        cal_path = Path(DBT_PROJECT_DIR) / "seeds" / "seed_market_calendar.csv"
        if not cal_path.exists():
            cal_path = DEFAULT_CALENDAR_SEED_PATH
        cal = SessionCalendar.from_seed(cal_path)

        ep_inputs = read_endpoint_inputs(catalog, rules=rules)
        endpoint_ready = {}
        for ep_key, (pulled_at, max_b) in ep_inputs.items():
            if ep_key not in rules:
                continue
            if pulled_at:
                endpoint_ready[ep_key] = endpoint_ready_through(
                    rules[ep_key], pulled_at, max_b, cal=cal
                )

        fam_eps = family_endpoints(manifest, rules=rules)
        ready_map = family_ready_through(fam_eps, endpoint_ready, rules=rules)
        ready_through = {}
        for tbl, r_date in ready_map.items():
            key = tbl if tbl.startswith("curated.") else f"curated.{tbl}"
            ready_through[key] = r_date

        endpoint_watermark: dict[str, tuple[dt.datetime, dt.date]] = {}
        plan_wms = plan.get("endpoint_watermarks") or {}
        now_utc = dt.datetime.now(dt.timezone.utc)
        run_date = dt.date.fromisoformat(plan["run_date"])
        for ep in plan.get("changed_endpoints", []):
            if ep in plan_wms:
                ep_applied = dt.datetime.fromisoformat(plan_wms[ep]["applied_at"])
                ep_run_date = dt.date.fromisoformat(plan_wms[ep]["run_date"])
                endpoint_watermark[ep] = (ep_applied, ep_run_date)
            else:
                src, endpoint = ep.split(".", 1)
                matching = [
                    r for r in read_load_log(catalog)
                    if r.get("source") == src and r.get("endpoint") == endpoint
                ]
                if matching:
                    latest = max(
                        matching,
                        key=lambda x: (
                            x.get("applied_at")
                            if x.get("applied_at") is not None
                            else dt.datetime.min.replace(tzinfo=dt.timezone.utc)
                        ),
                    )
                    latest_applied = latest["applied_at"]
                    if not latest_applied.tzinfo:
                        latest_applied = latest_applied.replace(tzinfo=dt.timezone.utc)
                    endpoint_watermark[ep] = (latest_applied, latest["run_date"])
                else:
                    endpoint_watermark[ep] = (now_utc, run_date)

        row = BuildRow(
            data_build_id=build_id,
            finished_at=now_utc,
            snapshot_ids=snapshot_ids,
            ready_through=ready_through,
            endpoint_watermark=endpoint_watermark,
        )
        do_record_build(catalog, row, previous=prev)

        context["outlet_events"][CURATED_BUILD_DATASET].extra = {"data_build_id": build_id}
        return build_id

    @task(
        task_id="write_run_manifest",
        trigger_rule="all_done",
        outlets=[CURATED_COMPLETE_DATASET],
        retries=2,
        retry_delay=dt.timedelta(minutes=2),
    )
    @transient_only
    def write_run_manifest():
        import os

        from packages.common.run_manifest import RunManifest, resolve_manifest_path
        from pipelines.modeling.run_manifest_summary import (
            api_token_request,
            build_plan_metrics,
            fetch_task_instances,
            summarize_task_instances,
        )

        context = get_current_context()
        dag_run = context["dag_run"]
        ti = context["task_instance"]
        current_task_id = ti.task_id

        task_instances = fetch_task_instances(
            base_url=AIRFLOW_API_BASE_URL,
            dag_id=dag_run.dag_id,
            run_id=dag_run.run_id,
            token_request=api_token_request(os.environ),
        )

        outputs, failures = summarize_task_instances(task_instances, current_task_id)

        plan = ti.xcom_pull(task_ids="check_sources_and_plan_build", key="plan")
        gate = ti.xcom_pull(task_ids="branch_on_selection", key="gate")
        params = context.get("params") or {}

        run_date = (plan.get("run_date") if plan else None) or dag_run.run_after.date().isoformat()

        manifest = RunManifest(
            run_type="modeling",
            run_date=run_date,
            inputs={
                "curated_tables": ALL_ENGINE_CURATED_TABLES,
                "guard_curated_tables": GUARD_CURATED_TABLES,
                "build_plan_params": {
                    "run_date": params.get("run_date"),
                },
            },
        )
        manifest.metrics.update(build_plan_metrics(plan, gate))

        build_id = ti.xcom_pull(task_ids="record_build")
        if build_id:
            from pipelines.modeling.build_log import latest_build
            from pyiceberg.catalog import load_catalog

            manifest.metrics["data_build_id"] = build_id
            row = latest_build(load_catalog("default"))
            if row:
                for qualified, snapshot_id in row.snapshot_ids.items():
                    manifest.metrics[f"snapshot_id:{qualified}"] = str(snapshot_id)

        for output in outputs:
            manifest.add_output(**output)
        for failure in failures:
            manifest.add_failure(**failure)

        manifest.finish()
        manifest_root = os.environ.get("RUN_MANIFEST_ROOT", "/workspace/artifacts/run-manifests")
        written_path = manifest.write(resolve_manifest_path(manifest, None, manifest_root))
        print(f"manifest: {written_path}")

        if failures:
            failed_ids = ", ".join(sorted(failure["task_id"] for failure in failures))
            raise RuntimeError(
                f"modeling run failed upstream ({failed_ids}) -- manifest written to {written_path}"
            )

    check = check_sources_and_plan_build()
    nothing = nothing_to_build
    branch = branch_on_selection()
    skip = skip_curated
    stamp = stamp_readiness()
    guard = catalog_curated_guard()
    record = record_build()
    manifest = write_run_manifest()

    check >> nothing >> manifest
    check >> dbt_incremental_standardize >> branch

    branch >> dbt_build_curated
    branch >> skip

    dbt_build_curated >> dbt_test
    skip >> dbt_test

    dbt_test >> dbt_test_coverage_guard

    [dbt_build_curated, dbt_test_coverage_guard] >> stamp >> guard >> record
    dbt_test_coverage_guard >> record

    record >> manifest


market_data_modeling()
