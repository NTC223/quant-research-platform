from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
RANCHER = K8S_DIR / "infra" / "ingress" / "rancher.yaml"
_A = "nginx.ingress.kubernetes.io/"
RANCHER_IP = "192.168.145.94"


def _docs():
    return {d["kind"]: d for d in yaml.safe_load_all(RANCHER.read_text()) if d}


def test_service_has_no_selector_and_matches_endpointslice():
    d = _docs()
    svc, eps = d["Service"], d["EndpointSlice"]
    assert "selector" not in svc["spec"]
    assert svc["metadata"]["namespace"] == eps["metadata"]["namespace"] == d["Ingress"]["metadata"]["namespace"]
    assert eps["metadata"]["labels"]["kubernetes.io/service-name"] == svc["metadata"]["name"]
    assert eps["metadata"]["labels"].get("endpointslice.kubernetes.io/managed-by") != "endpointslice-controller.k8s.io"
    assert eps["addressType"] == "IPv4"
    assert [a for e in eps["endpoints"] for a in e["addresses"]] == [RANCHER_IP]
    (svc_port,) = svc["spec"]["ports"]
    (ep_port,) = eps["ports"]
    assert ep_port["name"] == svc_port["name"] and ep_port["port"] == 443


def test_ingress_routes_host_to_external_service_over_https():
    d = _docs()
    ing = d["Ingress"]
    assert ing["spec"]["ingressClassName"] == "nginx"
    (rule,) = ing["spec"]["rules"]
    assert rule["host"] == "rancher.sunstack.org"
    (path,) = rule["http"]["paths"]
    assert path["path"] == "/" and path["pathType"] == "Prefix"
    assert path["backend"]["service"]["name"] == d["Service"]["metadata"]["name"]
    assert path["backend"]["service"]["port"]["number"] == d["Service"]["spec"]["ports"][0]["port"]
    a = ing["metadata"]["annotations"]
    assert a[_A + "backend-protocol"] == "HTTPS"
    assert a[_A + "proxy-ssl-verify"] == "off"
    assert int(a[_A + "proxy-read-timeout"]) >= 3600
    assert int(a[_A + "proxy-send-timeout"]) >= 3600


def test_deploy_ingress_applies_rancher():
    if not shutil.which("make"):
        pytest.skip("make binary not found")
    out = subprocess.run(
        ["make", "-n", "-C", str(K8S_DIR), "deploy-ingress", "UI_BASIC_AUTH_PASSWORD=x"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert "ingress/rancher.yaml" in out
