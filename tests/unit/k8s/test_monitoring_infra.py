from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
CHART_DIR = K8S_DIR / "charts" / "kube-prometheus-stack"
VALUES = CHART_DIR / "values-override.yaml"

PV_FILE = K8S_DIR / "infra" / "monitoring" / "pv.yaml"
ES_FILE = K8S_DIR / "infra" / "external-secrets" / "monitoring.yaml"
INGRESS_FILE = K8S_DIR / "infra" / "ingress" / "monitoring.yaml"
MS_VALUES = K8S_DIR / "infra" / "metrics-server" / "values.yaml"


def _render() -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = [
        "helm", "template", "alpha-monitoring", str(CHART_DIR),
        "-n", "monitoring", "-f", str(VALUES),
    ]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def _load(path: Path) -> dict:
    assert path.exists(), f"{path} does not exist"
    return yaml.safe_load(path.read_text())


def _qty_gi(s: str) -> int:
    assert s.endswith("Gi"), s
    return int(s[:-2])


def test_monitoring_pv():
    pv = _load(PV_FILE)
    assert pv["kind"] == "PersistentVolume"
    assert pv["metadata"]["name"] == "alpha-monitoring-prometheus-pv"
    spec = pv["spec"]
    assert spec["capacity"]["storage"] == "5Gi"
    assert spec["accessModes"] == ["ReadWriteOnce"]
    assert spec["persistentVolumeReclaimPolicy"] == "Retain"
    assert spec["storageClassName"] == "nfs-storage"
    assert spec["nfs"] == {"server": "192.168.145.103", "path": "/devops/monitoring"}


def test_monitoring_pv_matches_prometheus_claim():
    pv = _load(PV_FILE)
    prom = [d for d in _render() if d.get("kind") == "Prometheus"]
    assert len(prom) == 1
    claim = prom[0]["spec"]["storage"]["volumeClaimTemplate"]["spec"]
    assert claim["volumeName"] == pv["metadata"]["name"]
    assert claim["storageClassName"] == pv["spec"]["storageClassName"]
    assert claim["accessModes"] == pv["spec"]["accessModes"]
    assert _qty_gi(claim["resources"]["requests"]["storage"]) <= _qty_gi(pv["spec"]["capacity"]["storage"])


def test_monitoring_external_secret():
    (es,) = [d for d in yaml.safe_load_all(ES_FILE.read_text()) if d and d["metadata"]["name"] == "grafana-admin"]
    assert es["kind"] == "ExternalSecret"
    assert es["apiVersion"] == "external-secrets.io/v1"
    assert es["metadata"]["namespace"] == "monitoring"
    assert es["metadata"]["name"] == "grafana-admin"
    spec = es["spec"]
    assert spec["target"]["name"] == "grafana-admin"
    assert spec["target"]["creationPolicy"] == "Owner"
    assert spec["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}
    assert spec["dataFrom"] == [{"extract": {"key": "monitoring/grafana-admin"}}]


def test_monitoring_ingress_no_basic_auth():
    ing = _load(INGRESS_FILE)
    assert ing["kind"] == "Ingress"
    assert ing["metadata"]["namespace"] == "monitoring"
    annotations = ing["metadata"].get("annotations") or {}
    assert "nginx.ingress.kubernetes.io/auth-type" not in annotations


def test_monitoring_metrics_server_values():
    v = _load(MS_VALUES)
    assert v["containerPort"] == 4443
    assert v["args"] == ["--kubelet-insecure-tls"]
    assert v["resources"] == {
        "requests": {"memory": "64Mi", "cpu": "20m"},
        "limits": {"memory": "128Mi", "cpu": "200m"},
    }
