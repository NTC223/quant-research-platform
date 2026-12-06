import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
CHART = K8S_DIR / "charts" / "kube-prometheus-stack"
MIRROR = "192.168.145.90:5000/"


def _make(target, *extra):
    res = subprocess.run(
        ["make", "-n", "-C", str(K8S_DIR), target, *extra],
        capture_output=True, text=True, check=True,
    )
    return res.stdout


def _index(out, needle, start=0):
    i = out.find(needle, start)
    assert i >= 0, f"thiếu {needle!r} sau vị trí {start}"
    return i


def test_monitoring_make_deploy():
    out = _make("deploy-monitoring")
    i = _index(out, "helm lint")
    assert "charts/kube-prometheus-stack" in out[i:i + 300]
    i = _index(out, "external-secrets/monitoring.yaml", i)
    i = _index(out, "externalsecret grafana-admin -n monitoring", i)
    i = _index(out, "infra/monitoring/pv.yaml", i)
    i = _index(out, "upgrade --install alpha-monitoring", i)
    rest = out[i:]
    assert "charts/kube-prometheus-stack" in rest
    assert "--namespace monitoring" in rest
    assert "-f " in rest and "kube-prometheus-stack/values-override.yaml" in rest
    assert "--wait" in rest
    assert "rollout status statefulset/prometheus-alpha-monitoring-kube-prom-prometheus" in rest


def test_monitoring_make_upgrade():
    out = _make("upgrade-monitoring")
    assert "upgrade --install alpha-monitoring" in out
    assert "monitoring/pv.yaml" not in out
    assert "rollout status statefulset/prometheus-alpha-monitoring-kube-prom-prometheus" in out


def test_monitoring_make_metrics_server():
    out = _make("upgrade-metrics-server")
    assert "upgrade metric-server metric-server/metrics-server" in out
    assert "--version 3.14.0" in out
    assert "--namespace kube-system" in out
    assert "-f " in out and "infra/metrics-server/values.yaml" in out
    assert "--force-conflicts" in out


def _rendered_images():
    res = subprocess.run(
        ["helm", "template", "alpha-monitoring", str(CHART), "-n", "monitoring",
         "-f", str(CHART / "values-override.yaml")],
        capture_output=True, text=True, check=True,
    )
    found = set(re.findall(re.escape(MIRROR) + r"([\w.\-/]+:[\w.\-]+)", res.stdout))
    assert found, "helm template không render image nào qua mirror"
    return found


def test_monitoring_make_mirror():
    out = _make("mirror-monitoring-images", "DOCKER=echo")
    assert "Mirroring monitoring images \u2192 " + MIRROR.rstrip("/") in out
    pulled = set(re.findall(r"^echo pull (\S+) \|\|", out, re.M))
    tagged = set(re.findall(r"^echo tag \S+ \$\{REGISTRY\}/(\S+)$", out, re.M))
    rendered = _rendered_images()
    assert tagged == rendered
    assert {p for p in pulled} == rendered
    for tag in ("prometheus/prometheus:", "prometheus-operator/prometheus-operator:",
                "prometheus-operator/prometheus-config-reloader:", "kube-state-metrics:",
                "prometheus/node-exporter:", "grafana/grafana:", "kiwigrid/k8s-sidecar:"):
        assert any(tag in r for r in rendered), tag


def test_monitoring_make_regcred_ns():
    for target in ("setup-infra", "setup-registry-secret"):
        out = _make(target)
        assert re.search(r"for ns in [^;]*\bmonitoring\b", out), target


def test_monitoring_make_ingress():
    out = _make("deploy-ingress")
    assert "ingress/monitoring.yaml" in out


def test_monitoring_make_ingress_no_echoed_comment():
    out = _make("deploy-ingress")
    assert not re.search(r"^\s*# Grafana", out, re.M), out
