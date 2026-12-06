import shutil
import subprocess
from pathlib import Path
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
CHART_FILE = REPO_ROOT / "k8s/charts/data/Chart.yaml"
VALUES_FILE = REPO_ROOT / "k8s/charts/data/values.yaml"
TRINO_SUBCHART_VALUES = REPO_ROOT / "k8s/charts/data/charts/trino/values.yaml"


def _render_chart(extra_args=None):
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    cmd = ["helm", "template", "alpha-data", "k8s/charts/data", "-n", "data"]
    if extra_args:
        cmd.extend(extra_args)
    res = subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def _find_workload(docs, kind, name):
    for d in docs:
        if d.get("kind") == kind and d.get("metadata", {}).get("name") == name:
            return d
    return None


def test_spark_replicas_default_zero():
    docs = _render_chart()
    master = _find_workload(docs, "StatefulSet", "spark-master")
    worker = _find_workload(docs, "StatefulSet", "spark-worker")
    thrift = _find_workload(docs, "Deployment", "spark-thriftserver")

    assert master is not None, "StatefulSet spark-master not found"
    assert master.get("spec", {}).get("replicas") == 0

    assert worker is not None, "StatefulSet spark-worker not found"
    assert worker.get("spec", {}).get("replicas") == 0

    assert thrift is not None, "Deployment spark-thriftserver not found"
    assert thrift.get("spec", {}).get("replicas") == 0


def test_spark_replicas_follow_values():
    docs = _render_chart([
        "--set", "sparkStandalone.master.replicas=1",
        "--set", "sparkStandalone.worker.replicas=1",
        "--set", "sparkStandalone.thriftserver.replicas=1",
    ])
    master = _find_workload(docs, "StatefulSet", "spark-master")
    worker = _find_workload(docs, "StatefulSet", "spark-worker")
    thrift = _find_workload(docs, "Deployment", "spark-thriftserver")

    assert master is not None, "StatefulSet spark-master not found"
    assert master.get("spec", {}).get("replicas") == 1

    assert worker is not None, "StatefulSet spark-worker not found"
    assert worker.get("spec", {}).get("replicas") == 1

    assert thrift is not None, "Deployment spark-thriftserver not found"
    assert thrift.get("spec", {}).get("replicas") == 1


def test_reaper_cronjob():
    docs = _render_chart()
    cronjob = _find_workload(docs, "CronJob", "power-reaper")
    assert cronjob is not None, "CronJob power-reaper not found"

    spec = cronjob.get("spec", {})
    assert spec.get("schedule") == "*/10 * * * *"
    assert spec.get("concurrencyPolicy") == "Forbid"
    assert spec.get("successfulJobsHistoryLimit") == 1
    assert spec.get("failedJobsHistoryLimit") == 3

    job_spec = spec.get("jobTemplate", {}).get("spec", {})
    assert job_spec.get("activeDeadlineSeconds") == 300

    pod_spec = job_spec.get("template", {}).get("spec", {})
    assert pod_spec.get("serviceAccountName") == "power-reaper"
    assert pod_spec.get("imagePullSecrets") == [{"name": "regcred"}]

    containers = pod_spec.get("containers", [])
    assert len(containers) >= 1, "No container in power-reaper CronJob"
    c = containers[0]

    assert c.get("command") == ["python", "-m", "lakehouse_power", "reap", "all"]
    assert "args" not in c or not c["args"]
    assert c.get("image") == "192.168.145.90:5000/alpha-lakehouse/airflow-k8s:3.3.1-python3.11-superset1"

    envs = {e["name"]: e["value"] for e in c.get("env", [])}
    assert envs.get("LAKEHOUSE_POWER_ENABLED") == "1"
    assert envs.get("IDLE_MINUTES") == "20"

    resources = c.get("resources", {})
    assert resources.get("requests") == {"memory": "32Mi", "cpu": "10m"}
    assert resources.get("limits", {}).get("memory") == "128Mi"


def test_reaper_image_pull_policy_always():
    docs = _render_chart()
    cronjob = _find_workload(docs, "CronJob", "power-reaper")
    assert cronjob is not None, "CronJob power-reaper not found"

    job_spec = cronjob.get("spec", {}).get("jobTemplate", {}).get("spec", {})
    pod_spec = job_spec.get("template", {}).get("spec", {})
    containers = pod_spec.get("containers", [])
    assert len(containers) >= 1, "No container in power-reaper CronJob"

    c = containers[0]
    assert c.get("imagePullPolicy") == "Always"


def test_reaper_disabled():
    docs = _render_chart(["--set", "power.enabled=false"])
    cronjob = _find_workload(docs, "CronJob", "power-reaper")
    role = _find_workload(docs, "Role", "power-reaper")
    sa = _find_workload(docs, "ServiceAccount", "power-reaper")
    rb = _find_workload(docs, "RoleBinding", "power-reaper")

    assert cronjob is None, "CronJob power-reaper rendered when power.enabled=false"
    assert role is None, "Role power-reaper rendered when power.enabled=false"
    assert sa is None, "ServiceAccount power-reaper rendered when power.enabled=false"
    assert rb is None, "RoleBinding power-reaper rendered when power.enabled=false"


def test_reaper_rbac_least_privilege():
    docs = _render_chart()
    role = _find_workload(docs, "Role", "power-reaper")
    assert role is not None, "Role power-reaper not found"

    rules = role.get("rules", [])
    assert len(rules) > 0, "Role power-reaper has no rules"

    all_resource_names = set()
    allowed_verbs = {"get", "patch", "update"}
    forbidden_resources = {"pods", "pods/exec", "secrets"}
    expected_resource_names = {
        "spark-master",
        "spark-worker",
        "spark-thriftserver",
        "alpha-data-trino-coordinator",
    }

    for r in rules:
        resource_names = r.get("resourceNames", [])
        assert len(resource_names) > 0, f"Rule {r} missing resourceNames"
        all_resource_names.update(resource_names)

        verbs = set(r.get("verbs", []))
        assert verbs.issubset(allowed_verbs), f"Rule has unexpected verbs: {verbs - allowed_verbs}"

        resources = set(r.get("resources", []))
        assert not resources.intersection(forbidden_resources), f"Rule accesses forbidden resources: {resources}"

    assert all_resource_names == expected_resource_names, (
        f"Resource names union mismatch: {all_resource_names} != {expected_resource_names}"
    )

    sa = _find_workload(docs, "ServiceAccount", "power-reaper")
    assert sa is not None, "ServiceAccount power-reaper not found"

    rb = _find_workload(docs, "RoleBinding", "power-reaper")
    assert rb is not None, "RoleBinding power-reaper not found"


def test_trino_coordinator_only():
    docs = _render_chart()
    cm = _find_workload(docs, "ConfigMap", "alpha-data-trino-coordinator")
    assert cm is not None, "ConfigMap alpha-data-trino-coordinator not found"

    cm_data = cm.get("data", {})
    jvm_config = cm_data.get("jvm.config", "")
    config_props = cm_data.get("config.properties", "")

    assert "-Xmx2867M" in jvm_config, f"Expected -Xmx2867M in jvm.config, got:\n{jvm_config}"
    assert "node-scheduler.include-coordinator=true" in config_props, (
        f"Expected node-scheduler.include-coordinator=true in config.properties, got:\n{config_props}"
    )
    assert "query.min-expire-age=30m" in config_props, (
        f"Expected query.min-expire-age=30m in config.properties, got:\n{config_props}"
    )
    assert "query.max-memory=1GB" in config_props, (
        f"Expected query.max-memory=1GB in config.properties, got:\n{config_props}"
    )
    assert "query.max-memory-per-node=1GB" in config_props, (
        f"Expected query.max-memory-per-node=1GB in config.properties, got:\n{config_props}"
    )

    trino_worker = _find_workload(docs, "Deployment", "alpha-data-trino-worker")
    assert trino_worker is None, "Deployment alpha-data-trino-worker should not exist"


def test_trino_values_keys_exist_in_subchart():
    chart_data = yaml.safe_load(CHART_FILE.read_text())
    exempt_keys = {
        dep["condition"].split("trino.", 1)[1]
        for dep in chart_data.get("dependencies", [])
        if dep.get("name") == "trino" and dep.get("condition", "").startswith("trino.")
    }

    top_values = yaml.safe_load(VALUES_FILE.read_text())
    subchart_values = yaml.safe_load(TRINO_SUBCHART_VALUES.read_text())

    trino_top = top_values.get("trino", {})
    assert trino_top, "No trino block in values.yaml"

    def _verify(top_dict, sub_dict, path="trino"):
        for k, v in top_dict.items():
            curr_path = f"{path}.{k}"
            if path == "trino" and k in exempt_keys:
                continue
            assert k in sub_dict, f"Key '{curr_path}' does not exist in Trino subchart values"
            sub_val = sub_dict[k]
            if k == "catalogs":
                continue
            if isinstance(v, dict) and isinstance(sub_val, dict) and len(sub_val) > 0:
                _verify(v, sub_val, curr_path)

    _verify(trino_top, subchart_values)


def test_trino_enabled_is_chart_condition():
    chart_data = yaml.safe_load(CHART_FILE.read_text())
    trino_dep = next(
        (dep for dep in chart_data.get("dependencies", []) if dep.get("name") == "trino"),
        None,
    )
    assert trino_dep is not None, "trino dependency not found in Chart.yaml"
    assert trino_dep.get("condition") == "trino.enabled"

    top_values = yaml.safe_load(VALUES_FILE.read_text())
    assert top_values.get("trino", {}).get("enabled") is True


def _cron_container(cronjob):
    return cronjob["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]


def test_reaper_env_keep_awake():
    docs = _render_chart()
    cronjob = _find_workload(docs, "CronJob", "power-reaper")
    assert cronjob is not None, "CronJob power-reaper not found"
    envs = {e["name"]: e["value"] for e in _cron_container(cronjob)["env"]}
    assert envs.get("KEEP_AWAKE") == "trino=Mon-Fri 08:00-20:00 Asia/Ho_Chi_Minh"


def test_power_waker_cronjob():
    docs = _render_chart()
    reaper = _find_workload(docs, "CronJob", "power-reaper")
    cronjob = _find_workload(docs, "CronJob", "power-waker")
    assert cronjob is not None, "CronJob power-waker not found"

    spec = cronjob["spec"]
    assert spec.get("schedule") == "0 8 * * 1-5"
    assert spec.get("timeZone") == "Asia/Ho_Chi_Minh"
    assert spec.get("concurrencyPolicy") == "Forbid"

    job_spec = spec["jobTemplate"]["spec"]
    assert job_spec.get("activeDeadlineSeconds") >= 300

    pod_spec = job_spec["template"]["spec"]
    assert pod_spec.get("serviceAccountName") == "power-reaper"
    assert pod_spec.get("imagePullSecrets") == [{"name": "regcred"}]

    c = _cron_container(cronjob)
    assert c.get("command") == ["python", "-m", "lakehouse_power", "wake", "trino"]
    assert c.get("image") == _cron_container(reaper).get("image")
    envs = {e["name"]: e["value"] for e in c.get("env", [])}
    assert envs.get("LAKEHOUSE_POWER_ENABLED") == "1"


def test_power_waker_disabled():
    docs = _render_chart(["--set", "power.waker.enabled=false"])
    assert _find_workload(docs, "CronJob", "power-waker") is None
    assert _find_workload(docs, "CronJob", "power-reaper") is not None
