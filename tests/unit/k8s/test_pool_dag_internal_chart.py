import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]


def _render(values_file: str | None = None) -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = ["helm", "template", "alpha-platform", str(REPO_ROOT / "k8s/charts/platform"), "-n", "platform"]
    if values_file:
        cmd.extend(["-f", str(REPO_ROOT / values_file)])
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def _one(docs: list[dict], kind: str, name: str) -> dict:
    found = [d for d in docs if d["kind"] == kind and d["metadata"]["name"] == name]
    assert len(found) == 1, f"{kind}/{name}: {len(found)}"
    return found[0]


@pytest.fixture(scope="module")
def docs() -> list[dict]:
    return _render()


def test_deployment_enables_pool_dag_only_with_api_image(docs):
    dep = _one(docs, "Deployment", "api-internal-deployment")
    public = _one(docs, "Deployment", "api-deployment")
    container = dep["spec"]["template"]["spec"]["containers"][0]
    assert container["image"] == public["spec"]["template"]["spec"]["containers"][0]["image"]
    env = {e["name"]: e.get("value") for e in container["env"]}
    assert env["API_POOL_DAG_ONLY"] == "true"
    assert env["FIELDS_CONFIG_DIR"] == "/configs/fields"


def test_public_service_does_not_select_internal_pods(docs):
    dep = _one(docs, "Deployment", "api-internal-deployment")
    pod_labels = dep["spec"]["template"]["metadata"]["labels"]
    public_selector = _one(docs, "Service", "api-service")["spec"]["selector"]
    assert not all(pod_labels.get(k) == v for k, v in public_selector.items())
    internal_selector = _one(docs, "Service", "api-internal-service")["spec"]["selector"]
    assert all(pod_labels.get(k) == v for k, v in internal_selector.items())


def test_ingress_is_portal_host_behind_internal_login(docs):
    ing = _one(docs, "Ingress", "api-internal-pool-dag")
    ann = ing["metadata"]["annotations"]
    assert ann["nginx.ingress.kubernetes.io/auth-url"] == "http://iam.portal.svc.cluster.local:8000/authn"
    assert ann["nginx.ingress.kubernetes.io/auth-response-headers"] == (
        "X-Auth-Request-User,X-Auth-Request-Email,X-Auth-Request-Preferred-Username,X-Auth-Request-Groups"
    )
    assert "portal.sunstack.org" in ann["nginx.ingress.kubernetes.io/auth-signin"]
    rules = ing["spec"]["rules"]
    assert [r["host"] for r in rules] == ["portal.sunstack.org"]
    paths = rules[0]["http"]["paths"]
    assert [p["path"] for p in paths] == ["/api/v1/pool-dag"]
    assert paths[0]["backend"]["service"]["name"] == "api-internal-service"


def test_only_ingress_nginx_reaches_internal_pods(docs):
    pod_labels = _one(docs, "Deployment", "api-internal-deployment")["spec"]["template"]["metadata"]["labels"]
    selecting = [
        d for d in docs
        if d["kind"] == "NetworkPolicy"
        and d["spec"]["podSelector"].get("matchLabels")
        and all(pod_labels.get(k) == v for k, v in d["spec"]["podSelector"]["matchLabels"].items())
    ]
    assert [d["metadata"]["name"] for d in selecting] == ["allow-ingress-to-api-internal"]
    peers = selecting[0]["spec"]["ingress"][0]["from"]
    assert len(peers) == 1
    assert peers[0]["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"] == "ingress-nginx"


def test_postgres_allows_internal_pods(docs):
    rule = _one(docs, "NetworkPolicy", "allow-api-db")["spec"]["ingress"][0]["from"][0]
    assert "api-internal" in rule["podSelector"]["matchExpressions"][0]["values"]


def test_preprod_has_no_internal_api():
    names = {d["metadata"]["name"] for d in _render("k8s/charts/platform/values-preprod.yaml")}
    assert "api-internal-deployment" not in names
    assert "api-internal-pool-dag" not in names
