import json
from pathlib import Path
import shutil
import subprocess
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
RBAC_FILE = REPO_ROOT / "k8s/infra/airflow/rbac-power-scale.yaml"
AIRFLOW_VALUES = REPO_ROOT / "k8s/charts/airflow/values-override.yaml"

SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


def _make_n(target: str, *args: str) -> str:
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    cmd = ["make", "-n", "-C", str(K8S_DIR), target, *args]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout


def _render_data_chart():
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    cmd = ["helm", "template", "alpha-data", "k8s/charts/data", "-n", "data"]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def test_power_targets():
    wake_spark = _make_n("wake-spark")
    assert "exec deploy/alpha-airflow-worker -- python -m lakehouse_power wake spark" in wake_spark

    sleep_trino = _make_n("sleep-trino")
    assert "exec deploy/alpha-airflow-worker -- python -m lakehouse_power reap --force trino" in sleep_trino

    power_status = _make_n("power-status")
    assert "exec deploy/alpha-airflow-worker -- python -m lakehouse_power status all" in power_status


def test_dbt_wakes_spark_first():
    out = _make_n("dbt", "CMD=ls")
    wake_pos = out.find("lakehouse_power wake spark")
    job_pos = out.find("dbt-job.yaml")
    assert wake_pos != -1, "make -n dbt thiếu lệnh lakehouse_power wake spark"
    assert job_pos != -1, "make -n dbt thiếu dbt-job.yaml"
    assert wake_pos < job_pos, "lakehouse_power wake spark phải đứng trước dbt-job.yaml"


def test_airflow_targets_apply_power_rbac():
    deploy_out = _make_n("deploy-airflow")
    assert "rbac-power-scale.yaml" in deploy_out

    upgrade_out = _make_n("upgrade-airflow")
    assert "rbac-power-scale.yaml" in upgrade_out


def test_power_rbac_file():
    assert RBAC_FILE.exists(), f"{RBAC_FILE} không tồn tại"
    docs = [d for d in yaml.safe_load_all(RBAC_FILE.read_text()) if d is not None]

    role = next((d for d in docs if d.get("kind") == "Role" and d.get("metadata", {}).get("name") == "airflow-power-scale"), None)
    rb = next((d for d in docs if d.get("kind") == "RoleBinding" and d.get("metadata", {}).get("name") == "airflow-power-scale"), None)

    assert role is not None, "Role airflow-power-scale không tồn tại trong rbac-power-scale.yaml"
    assert rb is not None, "RoleBinding airflow-power-scale không tồn tại trong rbac-power-scale.yaml"

    assert role.get("metadata", {}).get("namespace") == "data"
    assert rb.get("metadata", {}).get("namespace") == "data"

    subjects = rb.get("subjects", [])
    assert len(subjects) == 1
    subj = subjects[0]
    assert subj.get("kind") == "ServiceAccount"
    assert subj.get("name") == "alpha-airflow-worker"
    assert subj.get("namespace") == "airflow"

    rules = role.get("rules", [])
    assert len(rules) > 0
    all_resource_names = set()
    for r in rules:
        rnames = r.get("resourceNames", [])
        assert len(rnames) > 0, f"Rule {r} thiếu resourceNames"
        all_resource_names.update(rnames)

    expected_resource_names = {
        "spark-master",
        "spark-worker",
        "spark-thriftserver",
        "alpha-data-trino-coordinator",
    }
    assert all_resource_names == expected_resource_names

    data_docs = _render_data_chart()
    reaper_role = next((d for d in data_docs if d.get("kind") == "Role" and d.get("metadata", {}).get("name") == "power-reaper"), None)
    assert reaper_role is not None, "Role power-reaper không tìm thấy khi render chart data"
    assert role.get("rules") == reaper_role.get("rules"), "rules của airflow-power-scale khác rules của power-reaper"


def test_airflow_env_enables_power():
    values = yaml.safe_load(AIRFLOW_VALUES.read_text())
    extra_env_str = values.get("extraEnv", "")
    parsed_env = yaml.safe_load(extra_env_str)
    assert isinstance(parsed_env, list), "extraEnv phải parse ra list"
    assert {"name": "LAKEHOUSE_POWER_ENABLED", "value": "1"} in parsed_env


def _run_make_upgrade_data(tmp_path: Path, kubectl_script: str) -> tuple[subprocess.CompletedProcess, str]:
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")

    mock_kubectl = tmp_path / "mock_kubectl.sh"
    mock_kubectl.write_text(kubectl_script)
    mock_kubectl.chmod(0o755)

    log = tmp_path / "helm.log"
    mock_helm = tmp_path / "mock_helm.py"
    mock_helm.write_text(
        f"""#!/usr/bin/env python3
import sys
args = sys.argv[1:]
with open({str(log)!r}, "a") as f:
    f.write("ARGV " + " ".join(args) + "\\n")
"""
    )
    mock_helm.chmod(0o755)

    env = {
        "PATH": SAFE_PATH,
        "HOME": str(tmp_path),
        "MINIO_ACCESS_KEY": "test_access",
        "MINIO_SECRET_KEY": "test_secret",
    }
    cmd = [
        "make", "-C", str(K8S_DIR), "upgrade-data",
        f"KUBECTL={mock_kubectl}",
        f"HELM={mock_helm}",
    ]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, env=env)
    return res, (log.read_text() if log.exists() else "")


def test_upgrade_data_passes_live_spark_replicas(tmp_path):
    kubectl_script = """#!/bin/sh
for arg in "$@"; do
    case "$arg" in
        *{.spec.replicas}*)
            printf "1"
            exit 0
            ;;
    esac
done
exit 0
"""
    res, helm_log = _run_make_upgrade_data(tmp_path, kubectl_script)
    assert res.returncode == 0, res.stderr
    argv_line = next((ln for ln in helm_log.splitlines() if ln.startswith("ARGV ")), "")
    assert argv_line, "helm không được gọi"
    assert "--set sparkStandalone.master.replicas=1" in argv_line
    assert "--set sparkStandalone.worker.replicas=1" in argv_line
    assert "--set sparkStandalone.thriftserver.replicas=1" in argv_line


def test_upgrade_data_missing_objects_default_zero(tmp_path):
    kubectl_script = """#!/bin/sh
for arg in "$@"; do
    case "$arg" in
        *{.spec.replicas}*)
            exit 1
            ;;
    esac
done
exit 0
"""
    res, helm_log = _run_make_upgrade_data(tmp_path, kubectl_script)
    assert res.returncode == 0, res.stderr
    argv_line = next((ln for ln in helm_log.splitlines() if ln.startswith("ARGV ")), "")
    assert argv_line, "helm không được gọi"
    assert "--set sparkStandalone.master.replicas=0" in argv_line
    assert "--set sparkStandalone.worker.replicas=0" in argv_line
    assert "--set sparkStandalone.thriftserver.replicas=0" in argv_line
