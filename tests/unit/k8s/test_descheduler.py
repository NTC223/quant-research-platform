from pathlib import Path
import shutil
import re
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
CHARTS = REPO_ROOT / "k8s/charts"
CHART_DIR = CHARTS / "descheduler"
VALUES = CHART_DIR / "values-override.yaml"

IMAGE = "192.168.145.90:5000/registry.k8s.io/descheduler/descheduler:v0.30.2"
NAMESPACES = ["airflow", "auth", "data", "cert-manager", "external-secrets", "monitoring"]


def _helm(release: str, chart: Path, ns: str, *args: str) -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    res = subprocess.run(["helm", "template", release, str(chart), "-n", ns, *args],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def _render() -> list[dict]:
    return _helm("descheduler", CHART_DIR, "kube-system", "-f", str(VALUES))


def _one(docs: list[dict], kind: str, name: str) -> dict:
    (d,) = [d for d in docs if d.get("kind") == kind and d["metadata"]["name"] == name]
    return d


def _policy() -> dict:
    return yaml.safe_load(_one(_render(), "ConfigMap", "descheduler")["data"]["policy.yaml"])


def _plugin_args(name: str) -> dict:
    (profile,) = _policy()["profiles"]
    (cfg,) = [c for c in profile["pluginConfig"] if c["name"] == name]
    return cfg.get("args", {})


def _matches(selector: dict, labels: dict) -> bool:
    for e in selector.get("matchExpressions", []):
        op = e["operator"]
        if op in ("In", "NotIn"):
            has = e["key"] in labels and labels[e["key"]] in e["values"]
            if (op == "In") != has:
                return False
        elif op in ("Exists", "DoesNotExist"):
            if (op == "Exists") != (e["key"] in labels):
                return False
        else:
            raise ValueError(f"toán tử labelSelector không hỗ trợ: {op}")
    return all(labels.get(k) == v for k, v in (selector.get("matchLabels") or {}).items())


def _template_labels(docs: list[dict], kind: str, name: str) -> dict:
    return _one(docs, kind, name)["spec"]["template"]["metadata"]["labels"]


def test_cronjob_schedule_image_resources():
    cj = _one(_render(), "CronJob", "descheduler")
    assert cj["spec"]["schedule"] == "*/30 * * * *"
    pod = cj["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    (c,) = pod["containers"]
    assert c["image"] == IMAGE
    assert pod["imagePullSecrets"] == [{"name": "regcred"}]
    assert pod["priorityClassName"] == "system-cluster-critical"
    assert c["resources"] == {"requests": {"cpu": "20m", "memory": "64Mi"}, "limits": {"memory": "256Mi"}}
    assert "--dry-run=false" in c["args"]


def test_policy_single_profile_single_plugin():
    policy = _policy()
    assert len(policy["profiles"]) == 1
    (profile,) = policy["profiles"]
    assert profile["plugins"] == {"deschedule": {"enabled": ["RemovePodsViolatingNodeAffinity"]}}
    assert sorted(c["name"] for c in profile["pluginConfig"]) == ["DefaultEvictor", "RemovePodsViolatingNodeAffinity"]


def test_node_affinity_args():
    args = _plugin_args("RemovePodsViolatingNodeAffinity")
    assert args["nodeAffinityType"] == ["preferredDuringSchedulingIgnoredDuringExecution"]
    assert args["namespaces"] == {"include": NAMESPACES}


def test_default_evictor_safety_flags():
    args = _plugin_args("DefaultEvictor")
    assert args["nodeFit"] is True
    assert args["evictLocalStoragePods"] is True
    assert args["evictSystemCriticalPods"] is False
    assert args["ignorePvcPods"] is True
    assert args["evictDaemonSetPods"] is False
    assert _policy()["maxNoOfPodsToEvictPerNamespace"] == 1


def test_label_selector_excludes_real_job_pods():
    sel = _plugin_args("DefaultEvictor")["labelSelector"]
    airflow = _helm("alpha-airflow", CHARTS / "airflow", "airflow", "-f", str(CHARTS / "airflow/values-override.yaml"))
    data = _helm("alpha-data", CHARTS / "data", "data")
    for docs, kind, name in [
        (airflow, "Deployment", "alpha-airflow-worker"),
        (data, "StatefulSet", "spark-master"),
        (data, "StatefulSet", "spark-worker"),
        (data, "Deployment", "spark-thriftserver"),
        (data, "Deployment", "alpha-data-trino-coordinator"),
    ]:
        assert not _matches(sel, _template_labels(docs, kind, name)), f"{name} phải bị loại khỏi evict"


def test_label_selector_keeps_offload_pods_evictable():
    sel = _plugin_args("DefaultEvictor")["labelSelector"]
    auth = _helm("alpha-auth", CHARTS / "auth", "auth")
    data = _helm("alpha-data", CHARTS / "data", "data")
    mon = _helm("alpha-monitoring", CHARTS / "kube-prometheus-stack", "monitoring",
                "-f", str(CHARTS / "kube-prometheus-stack/values-override.yaml"))
    for docs, kind, name in [
        (auth, "StatefulSet", "alpha-auth-keycloak"),
        (data, "Deployment", "strimzi-cluster-operator"),
        (mon, "Deployment", "alpha-monitoring-grafana"),
    ]:
        assert _matches(sel, _template_labels(docs, kind, name)), f"{name} phải còn evict được"


def test_mirror_descheduler_image():
    try:
        res = subprocess.run(
            ["make", "-n", "-C", "k8s", "mirror-descheduler-image"],
            cwd=REPO_ROOT, capture_output=True, text=True, check=True,
        )
    except subprocess.CalledProcessError as e:
        if "Container CLI" in e.stderr or "Container CLI" in e.stdout:
            pytest.skip("docker binary not found on host (DOCKER_OK guard triggered)")
        raise
    out = res.stdout
    assert "registry.k8s.io/descheduler/descheduler:v0.30.2" in out
    assert "push" in out
    assert ("push ${REGISTRY_PUSH}/registry.k8s.io/descheduler/descheduler:v0.30.2" in out
            or "push 192.168.145.90:5001/registry.k8s.io/descheduler/descheduler:v0.30.2" in out)
    assert re.search(r"^docker tag \S+ \$\{REGISTRY\}/registry\.k8s\.io/descheduler/descheduler:v0\.30\.2$", out, re.M)


def test_deploy_descheduler_copies_regcred_first():
    res = subprocess.run(
        ["make", "-n", "-C", "k8s", "deploy-descheduler"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    )
    out = res.stdout
    assert "apply -n kube-system" in out
    assert "helm upgrade --install descheduler" in out
    regcred_idx = out.index("apply -n kube-system")
    helm_idx = out.index("helm upgrade --install descheduler")
    assert regcred_idx < helm_idx, "copy-regcred phải đứng TRƯỚC helm upgrade"
    assert "--namespace kube-system" in out or "-n kube-system" in out
    assert "charts/descheduler/values-override.yaml" in out


def test_deploy_descheduler_dry_run_flag():
    res_default = subprocess.run(
        ["make", "-n", "-C", "k8s", "deploy-descheduler"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    )
    assert "--set cmdOptions.dry-run=false" in res_default.stdout

    res_dry = subprocess.run(
        ["make", "-n", "-C", "k8s", "deploy-descheduler", "DESCHEDULER_DRY_RUN=true"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    )
    assert "--set cmdOptions.dry-run=true" in res_dry.stdout


def test_matches_helper_follows_apiserver_operators():
    labels = {"component": "worker"}
    assert _matches({"matchExpressions": [{"key": "component", "operator": "Exists"}]}, labels)
    assert not _matches({"matchExpressions": [{"key": "tier", "operator": "Exists"}]}, labels)
    assert _matches({"matchExpressions": [{"key": "tier", "operator": "DoesNotExist"}]}, labels)
    assert not _matches({"matchExpressions": [{"key": "component", "operator": "DoesNotExist"}]}, labels)
    with pytest.raises(ValueError):
        _matches({"matchExpressions": [{"key": "component", "operator": "Gt", "values": ["1"]}]}, labels)


def test_deploy_descheduler_no_helm_wait():
    res = subprocess.run(["make", "-n", "-C", "k8s", "deploy-descheduler"],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    assert "--wait" not in res.stdout
