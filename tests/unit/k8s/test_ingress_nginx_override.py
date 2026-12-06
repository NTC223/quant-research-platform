from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
CHART_DIR = K8S_DIR / "charts" / "ingress-nginx"


def _render() -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = ["helm", "template", "ingress-nginx", str(CHART_DIR), "-n", "ingress-nginx",
           "-f", str(CHART_DIR / "values.yaml"), "-f", str(CHART_DIR / "values-override.yaml")]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def _one(kind: str, name: str = "ingress-nginx-controller") -> dict:
    (doc,) = [d for d in _render() if d.get("kind") == kind and d["metadata"]["name"] == name]
    return doc


def _controller_containers() -> list[dict]:
    return _one("Deployment")["spec"]["template"]["spec"]["containers"]


def _controller_configmap() -> dict:
    return _one("ConfigMap")


def _controller_service() -> dict:
    return _one("Service")


def _make_n(target: str, *extra: str) -> str:
    if shutil.which("make") is None:
        pytest.skip("make binary not found")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target, *extra],
                         capture_output=True, text=True, check=True)
    return res.stdout


def test_override_sets_wildcard_as_default_certificate():
    (c,) = _controller_containers()
    assert "--default-ssl-certificate=ingress-nginx/sunstack-wildcard-tls" in c["args"]


def test_override_real_ip_from_cloudflared_and_buffer():
    data = _controller_configmap()["data"]
    assert data["enable-real-ip"] == "true"
    assert "use-forwarded-headers" not in data
    assert data["forwarded-for-header"] == "CF-Connecting-IP"
    assert data["proxy-real-ip-cidr"] == "172.17.0.0/16"
    assert data["proxy-buffer-size"] == "16k"
    assert "force-ssl-redirect" not in data


def test_service_nodeports_unchanged():
    svc = _controller_service()
    assert svc["spec"]["type"] == "NodePort"
    assert {p["name"]: p["nodePort"] for p in svc["spec"]["ports"]} == {"http": 30080, "https": 30443}


def test_upgrade_ingress_nginx_uses_both_values_files():
    out = _make_n("upgrade-ingress-nginx")
    assert "helm upgrade --install ingress-nginx" in out and "--create-namespace" in out
    assert out.index("ingress-nginx/values.yaml") < out.index("values-override.yaml")
