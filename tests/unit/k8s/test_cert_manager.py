import os
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
CHART_DIR = K8S_DIR / "charts" / "cert-manager"
VALUES = CHART_DIR / "values-override.yaml"


def _render() -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = ["helm", "template", "cert-manager", str(CHART_DIR), "-n", "cert-manager", "-f", str(VALUES)]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def _pod_containers(doc: dict) -> list[dict]:
    if doc.get("kind") not in ("Deployment", "Job"):
        return []
    spec = doc["spec"]["template"]["spec"]
    return spec.get("containers", []) + spec.get("initContainers", [])


def _load(relpath: str) -> list[dict]:
    return [d for d in yaml.safe_load_all((REPO_ROOT / relpath).read_text()) if d is not None]


def _make_n(target: str, *extra: str) -> str:
    if shutil.which("make") is None:
        pytest.skip("make binary not found")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target, *extra],
                         capture_output=True, text=True, check=True)
    return res.stdout


def _make(target: str, env_without: str) -> subprocess.CompletedProcess:
    if shutil.which("make") is None:
        pytest.skip("make binary not found")
    env = {k: v for k, v in os.environ.items() if k != env_without}
    return subprocess.run(["make", "-C", str(K8S_DIR), target], capture_output=True, text=True, env=env)


def test_cert_manager_images_pinned_in_local_registry():
    imgs = {c["image"] for d in _render() for c in _pod_containers(d)}
    assert len(imgs) == 4, imgs
    assert all(i.startswith("192.168.145.90:5000/quay.io/jetstack/cert-manager-") for i in imgs)
    tags = {i.rsplit(":", 1)[1] for i in imgs}
    assert len(tags) == 1 and "latest" not in tags


def test_cluster_issuers_use_cloudflare_dns01():
    issuers = {d["metadata"]["name"]: d["spec"]["acme"] for d in _load("k8s/infra/cert-manager/cluster-issuers.yaml")}
    assert issuers["letsencrypt-staging"]["server"] == "https://acme-staging-v02.api.letsencrypt.org/directory"
    assert issuers["letsencrypt-prod"]["server"] == "https://acme-v02.api.letsencrypt.org/directory"
    assert set(issuers) == {"letsencrypt-staging", "letsencrypt-prod"}
    for acme in issuers.values():
        assert "email" not in acme
        (solver,) = acme["solvers"]
        assert solver["dns01"]["cloudflare"]["apiTokenSecretRef"] == {"name": "cloudflare-api-token", "key": "api-token"}
        assert solver["selector"]["dnsZones"] == ["sunstack.org"]


def test_wildcard_certificate_is_ingress_default_secret():
    (cert,) = _load("k8s/infra/cert-manager/certificate.yaml")
    assert (cert["metadata"]["name"], cert["metadata"]["namespace"]) == ("sunstack-wildcard", "ingress-nginx")
    assert cert["spec"]["dnsNames"] == ["*.sunstack.org"]
    assert cert["spec"]["secretName"] == "sunstack-wildcard-tls"
    assert cert["spec"]["issuerRef"] == {"name": "letsencrypt-prod", "kind": "ClusterIssuer"}


def test_cloudflare_token_externalsecret():
    (es,) = _load("k8s/infra/external-secrets/cert-manager.yaml")
    assert es["metadata"]["namespace"] == "cert-manager"
    assert es["spec"]["target"]["name"] == "cloudflare-api-token"
    assert es["spec"]["dataFrom"] == [{"extract": {"key": "cert-manager/cloudflare-api-token"}}]


def test_deploy_cert_manager_installs_chart_before_issuers_and_switches_issuer():
    out = _make_n("deploy-cert-manager", "CERT_ISSUER=letsencrypt-staging")
    assert "letsencrypt-staging" in out and "regcred" in out
    assert out.index("helm upgrade --install") < out.index("cluster-issuers.yaml") < out.index("certificate.yaml")


def test_cloudflare_token_secret_requires_env():
    res = _make("cloudflare-token-secret", env_without="CLOUDFLARE_API_TOKEN")
    assert res.returncode != 0 and "CLOUDFLARE_API_TOKEN" in res.stdout + res.stderr


def test_deploy_cert_manager_waits_for_secret_from_requested_issuer():
    out = _make_n("deploy-cert-manager", "CERT_ISSUER=letsencrypt-staging")
    wait = "--for=jsonpath='{.metadata.annotations.cert-manager\\.io/issuer-name}'=letsencrypt-staging"
    assert wait in out and "secret/sunstack-wildcard-tls" in out
    assert out.index("certificate.yaml") < out.index(wait)
