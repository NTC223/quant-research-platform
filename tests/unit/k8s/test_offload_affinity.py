from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
CHARTS = REPO_ROOT / "k8s/charts"

LAN_FIRST = {
    ("cert-manager", "cert-manager", "cert-manager"): {
        "cert-manager",
        "cert-manager-webhook",
    },
    ("external-secrets", "external-secrets", "external-secrets"): {
        "external-secrets",
        "external-secrets-webhook",
        "external-secrets-cert-controller",
    },
    ("alpha-monitoring", "kube-prometheus-stack", "monitoring"): {
        "alpha-monitoring-grafana",
        "alpha-monitoring-kube-prom-operator",
    },
}

TOLERATION = {
    "key": "alpha.sunstack.org/site",
    "operator": "Equal",
    "value": "remote",
    "effect": "NoSchedule",
}


def _render(release: str, chart: str, ns: str) -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = [
        "helm", "template", release, str(CHARTS / chart),
        "-n", ns, "-f", str(CHARTS / chart / "values-override.yaml"),
    ]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


OFFLOAD_PREF = [{"key": "alpha.sunstack.org/offload", "operator": "In", "values": ["true"]}]
LAN_PREF = [{"key": "alpha.sunstack.org/site", "operator": "In", "values": ["lan"]}]


def _assert_pattern(name: str, pod: dict, preferred: list[dict]) -> None:
    assert TOLERATION in (pod.get("tolerations") or []), f"{name}: thiếu toleration site=remote"
    na = (pod.get("affinity") or {}).get("nodeAffinity") or {}
    terms = na.get("requiredDuringSchedulingIgnoredDuringExecution", {}).get("nodeSelectorTerms", [])
    exprs = [t["matchExpressions"] for t in terms]
    assert [{"key": "alpha.sunstack.org/site", "operator": "NotIn", "values": ["remote"]}] in exprs, name
    assert [{"key": "alpha.sunstack.org/offload", "operator": "In", "values": ["true"]}] in exprs, name
    assert len(exprs) == 2, f"{name}: required phải đúng hai term OR"
    prefs = [p["preference"]["matchExpressions"]
             for p in na.get("preferredDuringSchedulingIgnoredDuringExecution", [])]
    assert prefs == [preferred], f"{name}: preferred phải đúng {preferred}"


@pytest.mark.parametrize("key", list(LAN_FIRST), ids=lambda k: k[1])
def test_control_deployments_prefer_lan(key):
    docs = _render(*key)
    deps = {d["metadata"]["name"]: d for d in docs if d.get("kind") == "Deployment"}
    for name in sorted(LAN_FIRST[key]):
        assert name in deps, f"không render ra Deployment {name}"
        _assert_pattern(name, deps[name]["spec"]["template"]["spec"], LAN_PREF)


def test_prometheus_stays_on_lan():
    docs = _render("alpha-monitoring", "kube-prometheus-stack", "monitoring")
    prom = next(d for d in docs if d.get("kind") == "Prometheus")
    tols = prom["spec"].get("tolerations") or []
    assert TOLERATION not in tols


def _has_offload(pod: dict) -> bool:
    if TOLERATION in (pod.get("tolerations") or []):
        return True
    na = (pod.get("affinity") or {}).get("nodeAffinity") or {}
    prefs = na.get("preferredDuringSchedulingIgnoredDuringExecution") or []
    return any(e["key"] == "alpha.sunstack.org/offload" for p in prefs for e in p["preference"]["matchExpressions"])


@pytest.mark.parametrize("key,kind,name", [
    (("cert-manager", "cert-manager", "cert-manager"), "Deployment", "cert-manager-cainjector"),
    (("alpha-monitoring", "kube-prometheus-stack", "monitoring"), "Deployment", "alpha-monitoring-kube-state-metrics"),
], ids=["cainjector", "kube-state-metrics"])
def test_apiserver_heavy_pods_stay_on_lan(key, kind, name):
    (d,) = [d for d in _render(*key) if d.get("kind") == kind and d["metadata"]["name"] == name]
    assert not _has_offload(d["spec"]["template"]["spec"]), f"{name} phải ở LAN"


def _render_data() -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    res = subprocess.run(["helm", "template", "alpha-data", str(CHARTS / "data"), "-n", "data"],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def test_strimzi_operator_on_lan_entity_operator_prefers_lan():
    docs = _render_data()
    (op,) = [d for d in docs if d.get("kind") == "Deployment" and d["metadata"]["name"] == "strimzi-cluster-operator"]
    assert not _has_offload(op["spec"]["template"]["spec"])
    (kafka,) = [d for d in docs if d.get("kind") == "Kafka" and d["metadata"]["name"] == "my-cluster"]
    _assert_pattern("entity-operator", kafka["spec"]["entityOperator"]["template"]["pod"], LAN_PREF)


def test_compute_stays_offloaded():
    values = yaml.safe_load((CHARTS / "data/values.yaml").read_text())
    for name, pod in [("trino.coordinator", values["trino"]["coordinator"]),
                      ("sparkStandalone.master", values["sparkStandalone"]["master"]),
                      ("sparkStandalone.thriftserver", values["sparkStandalone"]["thriftserver"])]:
        _assert_pattern(name, pod, OFFLOAD_PREF)
