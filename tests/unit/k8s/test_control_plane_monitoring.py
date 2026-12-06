import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
RULE_FILE = K8S_DIR / "infra" / "monitoring" / "control-plane.yaml"
CHART_DIR = K8S_DIR / "charts" / "kube-prometheus-stack"
ALERTS = ["KubeApiserverDown", "EtcdRequestLatencyHigh", "KubeApiserverLatencyHigh", "KubeApiserverErrorsHigh",
          "EtcdDbSizeHigh"]


def _rule() -> dict:
    (pr,) = [d for d in yaml.safe_load_all(RULE_FILE.read_text()) if d]
    return pr


def _rules() -> dict:
    return {r["alert"]: r for g in _rule()["spec"]["groups"] for r in g["rules"]}


def _render() -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    out = subprocess.run(["helm", "template", "alpha-monitoring", str(CHART_DIR), "-n", "monitoring",
                          "-f", str(CHART_DIR / "values-override.yaml")],
                         capture_output=True, text=True, check=True).stdout
    return [d for d in yaml.safe_load_all(out) if d]


def test_rule_selected_by_prometheus():
    pr = _rule()
    assert pr["kind"] == "PrometheusRule" and pr["metadata"]["namespace"] == "monitoring"
    assert pr["metadata"]["labels"]["release"] == "alpha-monitoring"
    assert sorted(_rules()) == sorted(ALERTS)


def test_alerts_have_for_and_severity():
    for name, r in _rules().items():
        assert r.get("for"), name
        assert r["labels"]["severity"] in ("warning", "critical"), name
    assert _rules()["KubeApiserverDown"]["labels"]["severity"] == "critical"
    assert "absent(" in _rules()["KubeApiserverDown"]["expr"]


def test_rule_metrics_survive_apiserver_keep_list():
    (sm,) = [d for d in _render() if d["kind"] == "ServiceMonitor" and "apiserver" in d["metadata"]["name"]]
    (ep,) = sm["spec"]["endpoints"]
    keeps = [r for r in ep["metricRelabelings"] if r.get("action") == "keep"]
    assert len(keeps) == 1, keeps
    keep = re.compile(keeps[0]["regex"])
    for name, r in _rules().items():
        for metric in re.findall(r"\b([a-z_]+)\{", r["expr"]):
            if metric == "up":
                continue
            assert keep.fullmatch(metric), (name, metric)
    assert not keep.fullmatch("apiserver_request_duration_seconds_bucket")
    assert not keep.fullmatch("etcd_request_duration_seconds_bucket")


def test_grafana_forwards_control_plane_alerts():
    text = (CHART_DIR / "values-override.yaml").read_text()
    (line,) = [l for l in text.splitlines() if "infra_alert" in l and "ALERTS{" in l]
    for a in ALERTS:
        assert a in line, a


@pytest.mark.parametrize("target", ["deploy-monitoring", "upgrade-monitoring"])
def test_make_targets_apply_rule(target):
    out = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target], capture_output=True, text=True, check=True).stdout
    assert "infra/monitoring/control-plane.yaml" in out
