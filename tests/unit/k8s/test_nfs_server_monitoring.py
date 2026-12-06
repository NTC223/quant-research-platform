import base64
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
MANIFEST = K8S_DIR / "infra/monitoring/nfs-server.yaml"
NFS_NODES = {"192.168.145.100": "data-master-1", "192.168.145.101": "data-master-2", "192.168.145.102": "data-master-3"}
ALERTS = {"NfsServerDiskUsageHigh", "NfsServerDiskUsageCritical", "NfsServerExporterDown",
          "GlusterBrickOffline", "GlusterSplitBrain", "GlusterHealPending", "GaneshaDown", "NfsVipNotSingle",
          "GlusterMetricsStale"}
COLLECTOR = REPO_ROOT / "k8s/infra/storage-ha/gluster-textfile-exporter.py"


def _docs():
    return [d for d in yaml.safe_load_all(MANIFEST.read_text()) if d]


def _one(kind):
    (d,) = [d for d in _docs() if d["kind"] == kind]
    return d


def test_service_has_no_selector_and_endpoints_point_to_nfs_server():
    svc, ep = _one("Service"), _one("Endpoints")
    assert svc["metadata"]["namespace"] == ep["metadata"]["namespace"] == "monitoring"
    assert "selector" not in svc["spec"]
    assert ep["metadata"]["name"] == svc["metadata"]["name"]
    (subset,) = ep["subsets"]
    assert {a["ip"]: a.get("hostname") for a in subset["addresses"]} == NFS_NODES
    (sport,) = svc["spec"]["ports"]
    (eport,) = subset["ports"]
    assert sport["port"] == eport["port"] == 9100 and sport["name"] == eport["name"]


def test_servicemonitor_selected_by_prometheus():
    sm, svc = _one("ServiceMonitor"), _one("Service")
    assert sm["metadata"]["labels"]["release"] == "alpha-monitoring"
    for k, v in sm["spec"]["selector"]["matchLabels"].items():
        assert svc["metadata"]["labels"][k] == v
    (ep,) = sm["spec"]["endpoints"]
    assert ep["port"] == svc["spec"]["ports"][0]["name"]
    assert ep.get("interval") in (None, "60s")
    (rl,) = [r for r in ep["relabelings"] if r.get("targetLabel") == "instance"]
    assert rl["sourceLabels"] == ["__meta_kubernetes_endpoint_hostname"]


def test_prometheusrule_thresholds():
    pr = _one("PrometheusRule")
    assert pr["metadata"]["labels"]["release"] == "alpha-monitoring"
    rules = {r["alert"]: r for g in pr["spec"]["groups"] for r in g["rules"]}
    assert set(rules) == ALERTS
    assert "0.8" in rules["NfsServerDiskUsageHigh"]["expr"] and rules["NfsServerDiskUsageHigh"]["labels"]["severity"] == "warning"
    assert "0.9" in rules["NfsServerDiskUsageCritical"]["expr"] and rules["NfsServerDiskUsageCritical"]["labels"]["severity"] == "critical"
    for name in ("NfsServerDiskUsageHigh", "NfsServerDiskUsageCritical"):
        assert "/bricks/.+" in rules[name]["expr"] and "mountpoint" in rules[name]["annotations"]["summary"]
    assert "up{" in rules["NfsServerExporterDown"]["expr"] or "absent(" in rules["NfsServerExporterDown"]["expr"]


def _kps_grafana_rules():
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    chart = K8S_DIR / "charts/kube-prometheus-stack"
    res = subprocess.run(["helm", "template", "alpha-monitoring", str(chart), "-n", "monitoring",
                          "-f", str(chart / "values-override.yaml")],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    for d in yaml.safe_load_all(res.stdout):
        if not d or d["kind"] not in ("ConfigMap", "Secret") or not d["metadata"]["name"].startswith("alpha-monitoring-grafana"):
            continue
        for k, v in (d.get("data") or {}).items():
            if k == "rules.yaml":
                return yaml.safe_load(base64.b64decode(v).decode() if d["kind"] == "Secret" else v)
    raise AssertionError("không thấy rules.yaml của Grafana")


def test_grafana_forwards_exactly_the_nfs_alerts():
    rules = _kps_grafana_rules()
    (rule,) = [r for g in rules["groups"] for r in g["rules"] if r["uid"] == "infra-alerts-forward"]
    (q,) = [d for d in rule["data"] if d.get("datasourceUid") == "prometheus"]
    expr = q["model"]["expr"]
    assert 'alertstate="firing"' in expr
    for a in ALERTS:
        assert a in expr
    assert rule["noDataState"] == "OK"


def _make(target):
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target], capture_output=True, text=True, check=True)
    return res.stdout


@pytest.mark.parametrize("target", ["deploy-monitoring", "upgrade-monitoring"])
def test_make_targets_apply_manifest(target):
    assert "infra/monitoring/nfs-server.yaml" in _make(target)


def test_gluster_health_alerts_use_metrics_the_collector_writes():
    pr = _one("PrometheusRule")
    rules = {r["alert"]: r for g in pr["spec"]["groups"] for r in g["rules"]}
    src = COLLECTOR.read_text()
    for alert, metric in [("GlusterBrickOffline", "gluster_brick_online"), ("GlusterSplitBrain", "gluster_split_brain_entries"),
                          ("GlusterHealPending", "gluster_heal_pending_entries"), ("GaneshaDown", "ganesha_up"),
                          ("NfsVipNotSingle", "nfs_vip_holder"), ("GlusterMetricsStale", "gluster_collector_last_success_timestamp_seconds")]:
        assert metric in rules[alert]["expr"], alert
        assert metric in src, metric
    assert rules["GlusterSplitBrain"]["labels"]["severity"] == "critical"
    assert rules["NfsVipNotSingle"]["labels"]["severity"] == "critical"
    assert rules["GlusterHealPending"]["for"] == "30m"
