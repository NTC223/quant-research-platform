from __future__ import annotations

import ast
import json
from pathlib import Path
import re
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
DAGS_DIR = REPO_ROOT / "infra" / "airflow" / "dags"

try:
    import airflow
    from airflow.models import DagBag
    HAS_AIRFLOW = True
except ImportError:
    HAS_AIRFLOW = False


def _read_source(filename: str) -> str:
    candidates = [
        Path("/opt/airflow/dags") / filename,
        DAGS_DIR / filename,
    ]
    for p in candidates:
        if p.exists():
            return p.read_text(encoding="utf-8")
    raise FileNotFoundError(f"Không tìm thấy file DAG: {filename}")


def _dags():
    folder = "/opt/airflow/dags" if Path("/opt/airflow/dags").exists() else str(DAGS_DIR)
    bag = DagBag(dag_folder=folder)
    assert not bag.import_errors, f"Lỗi nạp DagBag: {bag.import_errors}"
    return bag.dags


def test_partial_dag_parses_ast():
    src = _read_source("pool_night_partial.py")
    tree = ast.parse(src)
    assert isinstance(tree, ast.Module)


def test_finalize_dag_parses_ast():
    src = _read_source("pool_finalize.py")
    tree = ast.parse(src)
    assert isinstance(tree, ast.Module)


def test_runner_cmd_defined_in_both_dags():
    for filename in ("pool_night_partial.py", "pool_finalize.py"):
        src = _read_source(filename)
        tree = ast.parse(src)
        fn_defs = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "runner_cmd"]
        assert len(fn_defs) == 1, f"{filename} phải định nghĩa duy nhất một hàm runner_cmd(module, args)"
        fn = fn_defs[0]
        arg_names = [a.arg for a in fn.args.args]
        assert arg_names == ["module", "args"], f"{filename}: runner_cmd nhận đúng (module, args)"
        assert "docker exec pool-runner python -m" in ast.unparse(fn), f"{filename}: runner_cmd phải gọi pool-runner"


def test_all_compute_commands_use_runner_cmd():
    for filename in ("pool_night_partial.py", "pool_finalize.py"):
        src = _read_source(filename)
        tree = ast.parse(src)
        bash_cmds = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "bash_command":
                        bash_cmds.append(ast.unparse(kw.value))
        assert len(bash_cmds) >= 3, f"{filename} phải có ít nhất 3 lệnh bash"
        for cmd in bash_cmds:
            assert "runner_cmd(" in cmd, f"{filename}: bash_command '{cmd}' không dùng runner_cmd"


def test_batch_dynamic_task_mapping_uses_expand_batch_no():
    for filename in ("pool_night_partial.py", "pool_finalize.py"):
        src = _read_source(filename)
        assert ".expand(batch_no=" in src, f"{filename} phải có .expand(batch_no=...)"
        assert 'pool="pool_batch"' in src or "pool='pool_batch'" in src, (
            f"{filename}: task batch phải gán vào pool pool_batch"
        )
        assert '.output["' not in src, (
            f"{filename}: không được dùng .output['...'] trong expand vì Airflow 3 cấm mapping trên XCom custom key"
        )
        assert ".output['" not in src, (
            f"{filename}: không được dùng .output['...'] trong expand"
        )


def test_batch_list_helper_extracts_safe_ints():
    for filename, fn_name in (
        ("pool_night_partial.py", "batch_list_partial"),
        ("pool_finalize.py", "batch_list_finalize"),
    ):
        fn = _extract_func_from_dag(filename, fn_name)
        assert fn(None) == []
        assert fn({}) == []
        assert fn({"skip": True, "batches": [1, 2]}) == []
        assert fn({"skip": False, "batches": [0, 1, 2]}) == [0, 1, 2]
        assert fn({"skip": False, "batches": ["3", "4"]}) == [3, 4]
        assert fn({"skip": False}) == []


def test_plan_and_gather_use_pool_night():
    for filename in ("pool_night_partial.py", "pool_finalize.py"):
        src = _read_source(filename)
        assert 'pool="pool_night"' in src or "pool='pool_night'" in src, (
            f"{filename}: plan/gather phải gán vào pool pool_night"
        )


def test_finalize_timetable_and_timezone_ast():
    src = _read_source("pool_finalize.py")
    assert "CronTriggerTimetable" in src
    assert "5 9 * * *" in src
    assert 'timezone="America/New_York"' in src or "timezone='America/New_York'" in src


def test_partial_schedule_asset_ast():
    src = _read_source("pool_night_partial.py")
    assert 'dataset://curated/build' in src


def test_held_branch_does_not_emit_pool_day_done_ast():
    src = _read_source("pool_finalize.py")
    assert "check_held" in src
    assert "held_end" in src
    assert "publish_pool_day" in src
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "held_end":
                    unparsed = ast.unparse(node.value)
                    assert "outlets" not in unparsed, "held_end không được khai báo outlets"


def test_alerting_called_on_held_or_late_ast():
    src = _read_source("pool_finalize.py")
    assert "_alert_if_held_or_late" in src
    assert "failure_callback" in src


def test_max_active_runs_is_one_ast():
    for filename in ("pool_night_partial.py", "pool_finalize.py"):
        src = _read_source(filename)
        assert "max_active_runs=1" in src, f"{filename} phải có max_active_runs=1"
        assert "catchup=False" in src, f"{filename} phải có catchup=False"


def test_leaf_tasks_do_not_use_all_done():
    for filename in ("pool_night_partial.py", "pool_finalize.py"):
        src = _read_source(filename)
        assert 'trigger_rule="all_done"' not in src
        assert "trigger_rule='all_done'" not in src


def _extract_func_from_dag(filename: str, func_name: str, extra_globals: dict[str, Any] | None = None) -> Any:
    src = _read_source(filename)
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == func_name:
            node.decorator_list = []
            mod = ast.Module(body=[node], type_ignores=[])
            code = compile(mod, filename=filename, mode="exec")
            ns: dict[str, Any] = {"Any": Any, "json": json}
            if extra_globals:
                ns.update(extra_globals)
            exec(code, ns)
            return ns[func_name]
    raise ValueError(f"Không tìm thấy hàm {func_name} trong {filename}")


def test_parse_runner_json_robustness():
    parse_fn = _extract_func_from_dag("pool_night_partial.py", "parse_runner_json")
    required = ("skip", "session_d", "run_no", "batches", "build_id")

    raw_mixed = (
        "[2026-10-20 02:00:00] [INFO] Runner starting up...\n"
        "[2026-10-20 02:00:01] [WARNING] Cache miss on node\n"
        '{"skip": false, "session_d": "2026-10-20", "run_no": 1, "batches": [1, 2], "build_id": "b_123"}\n'
        "[2026-10-20 02:00:02] [INFO] Runner process exiting 0\n"
    )
    parsed = parse_fn(raw_mixed, required)
    assert parsed["skip"] is False
    assert parsed["run_no"] == 1
    assert parsed["batches"] == [1, 2]
    assert parsed["build_id"] == "b_123"

    raw_no_json = (
        "[INFO] Initializing\n"
        "Error: database connection timeout\n"
        "[INFO] Exiting with error\n"
    )
    with pytest.raises(ValueError, match="Không tìm thấy dòng JSON hợp lệ"):
        parse_fn(raw_no_json, required)

    raw_missing_keys = (
        "[INFO] Starting\n"
        '{"skip": true, "reason": "holiday"}\n'
    )
    with pytest.raises(ValueError, match="JSON thiếu các khoá bắt buộc"):
        parse_fn(raw_missing_keys, required)

    with pytest.raises(ValueError, match="không trả stdout"):
        parse_fn("   \n   ", required)


def test_branch_check_skip_logic_three_cases():
    partial_check = _extract_func_from_dag("pool_night_partial.py", "check_skip")
    assert partial_check(None) == "skip_end"
    assert partial_check({"skip": True, "batches": []}) == "skip_end"
    assert partial_check({"skip": False, "batches": []}) == "gather_partial"
    assert partial_check({"skip": False, "batches": [0, 1]}) == "batch_list_partial"

    fin_check = _extract_func_from_dag(
        "pool_finalize.py",
        "check_skip",
        {"_alert_if_held_or_late": lambda *a, **k: None},
    )
    assert fin_check(None) == "skip_end"
    assert fin_check({"skip": True, "batches": []}) == "skip_end"
    assert fin_check({"skip": False, "batches": []}) == "gather_finalize"
    assert fin_check({"skip": False, "batches": [1]}) == "batch_list_finalize"


def test_gather_trigger_rule_none_failed_min_one_success():
    for filename in ("pool_night_partial.py", "pool_finalize.py"):
        src = _read_source(filename)
        assert 'trigger_rule="none_failed_min_one_success"' in src, (
            f"{filename} gather task phải dùng trigger_rule='none_failed_min_one_success'"
        )
        assert 'trigger_rule="none_failed"' not in src, (
            f"{filename} cấm dùng none_failed thuần cho gather"
        )


def test_pools_defined_in_compose_and_k8s():
    compose_path = REPO_ROOT / "infra" / "docker-compose.yml"
    k8s_path = REPO_ROOT / "k8s" / "infra" / "airflow" / "bootstrap-job.yaml"
    if not compose_path.exists() or not k8s_path.exists():
        pytest.skip(
            f"compose hoặc k8s config không có trong môi trường (compose_exists={compose_path.exists()}, k8s_exists={k8s_path.exists()})"
        )
    compose_src = compose_path.read_text(encoding="utf-8")
    assert "airflow pools set pool_night 1" in compose_src
    assert 'airflow pools set pool_batch "${POOL_BATCH_PARALLELISM:-1}"' in compose_src

    k8s_src = k8s_path.read_text(encoding="utf-8")
    assert 'airflow pools set pool_night 1' in k8s_src
    assert 'airflow pools set pool_batch "${POOL_BATCH_PARALLELISM:-1}"' in k8s_src


def test_safe_xcom_get_in_jinja_templates():
    for filename in ("pool_night_partial.py", "pool_finalize.py"):
        src = _read_source(filename)
        assert ".get('session_d'" in src or '.get("session_d"' in src, (
            f"{filename} phải đọc session_d an toàn bằng .get"
        )
        assert ".get('run_no'" in src or '.get("run_no"' in src, (
            f"{filename} phải đọc run_no an toàn bằng .get"
        )


def test_gather_finalize_emits_trade_date_and_mega_uses_trade_date_ast():
    src = _read_source("pool_finalize.py")
    assert '"trade_date"' in src or "'trade_date'" in src, (
        "pool_finalize.py: GATHER_FINALIZE_REQUIRED_KEYS phải chứa 'trade_date'"
    )
    assert "--trade-date" in src, (
        "pool_finalize.py: task pool_mega phải nhận tham số --trade-date"
    )


@pytest.mark.skipif(not HAS_AIRFLOW, reason="Airflow không được cài đặt trong môi trường này")
def test_partial_dag_object():
    dags = _dags()
    dag = dags.get("pool_night_partial")
    assert dag is not None, "Không tìm thấy DAG pool_night_partial"

    assert dag.max_active_runs == 1
    assert dag.catchup is False

    task_ids = set(dag.task_dict.keys())
    assert {"plan_partial", "check_skip", "skip_end", "batch_list_partial", "batch", "gather_partial"} <= task_ids

    assert dag.task_dict["plan_partial"].pool == "pool_night"
    assert dag.task_dict["batch_list_partial"].pool == "pool_night"
    assert dag.task_dict["batch"].pool == "pool_batch"
    assert dag.task_dict["gather_partial"].pool == "pool_night"

    assert "check_skip" in dag.task_dict["plan_partial"].downstream_task_ids
    assert "batch_list_partial" in dag.task_dict["check_skip"].downstream_task_ids
    assert "gather_partial" in dag.task_dict["check_skip"].downstream_task_ids
    assert "skip_end" in dag.task_dict["check_skip"].downstream_task_ids
    assert "batch" in dag.task_dict["batch_list_partial"].downstream_task_ids
    assert "gather_partial" in dag.task_dict["batch"].downstream_task_ids
    assert dag.task_dict["gather_partial"].trigger_rule == "none_failed_min_one_success"


@pytest.mark.skipif(not HAS_AIRFLOW, reason="Airflow không được cài đặt trong môi trường này")
def test_finalize_dag_object():
    dags = _dags()
    dag = dags.get("pool_finalize")
    assert dag is not None, "Không tìm thấy DAG pool_finalize"

    assert dag.max_active_runs == 1
    assert dag.catchup is False

    expected_tasks = {
        "plan_finalize",
        "check_skip",
        "skip_end",
        "batch_list_finalize",
        "batch",
        "gather_finalize",
        "pool_mega_pnl",
        "pool_stop",
        "check_held",
        "held_end",
        "pool_mega",
        "publish_pool_day",
    }
    assert expected_tasks <= set(dag.task_dict.keys())

    assert dag.task_dict["plan_finalize"].pool == "pool_night"
    assert dag.task_dict["batch_list_finalize"].pool == "pool_night"
    assert dag.task_dict["batch"].pool == "pool_batch"
    assert dag.task_dict["gather_finalize"].pool == "pool_night"
    assert dag.task_dict["pool_mega_pnl"].pool == "pool_night"
    assert dag.task_dict["pool_stop"].pool == "pool_night"
    assert dag.task_dict["pool_mega"].pool == "pool_night"

    assert "check_skip" in dag.task_dict["plan_finalize"].downstream_task_ids
    assert "batch_list_finalize" in dag.task_dict["check_skip"].downstream_task_ids
    assert "gather_finalize" in dag.task_dict["check_skip"].downstream_task_ids
    assert "skip_end" in dag.task_dict["check_skip"].downstream_task_ids
    assert "batch" in dag.task_dict["batch_list_finalize"].downstream_task_ids
    assert "gather_finalize" in dag.task_dict["batch"].downstream_task_ids
    assert dag.task_dict["gather_finalize"].trigger_rule == "none_failed_min_one_success"
    assert "pool_mega_pnl" in dag.task_dict["gather_finalize"].downstream_task_ids
    assert "pool_stop" in dag.task_dict["pool_mega_pnl"].downstream_task_ids
    assert "check_held" in dag.task_dict["pool_stop"].downstream_task_ids
    assert "publish_pool_day" in dag.task_dict["pool_mega"].downstream_task_ids

    held_task = dag.task_dict["held_end"]
    assert held_task.downstream_task_ids == set()
    assert getattr(held_task, "outlets", None) in (None, [])

    pub_task = dag.task_dict["publish_pool_day"]
    assert pub_task.downstream_task_ids == set()
    assert {d.uri for d in pub_task.outlets} == {"dataset://pool/day_complete"}
    assert pub_task.trigger_rule == "all_success"
