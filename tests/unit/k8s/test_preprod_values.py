import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
CHARTS = {
    "platform": ("alpha-platform", "k8s/charts/platform", "platform"),
    "portal": ("portal", "k8s/charts/portal", "portal"),
}
PREPROD_HOSTS = {"alpha.preprod.local", "portal.preprod.local"}
JWKS = "https://auth.sunstack.org/realms/data-platform/protocol/openid-connect/certs"


@lru_cache(maxsize=None)
def _render(chart, preprod=True):
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    release, path, ns = CHARTS[chart]
    cmd = ["helm", "template", release, path, "-n", ns]
    if preprod:
        cmd += ["-f", f"{path}/values-preprod.yaml"]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout, tuple(d for d in yaml.safe_load_all(res.stdout) if d)


def _all_docs():
    return [d for c in CHARTS for d in _render(c)[1]]


def test_preprod_renders_no_eso_no_nfs():
    for chart in CHARTS:
        text, docs = _render(chart)
        kinds = {d["kind"] for d in docs}
        assert "ExternalSecret" not in kinds, chart
        assert "PersistentVolume" not in kinds, chart
        assert "nfs-storage" not in text, chart
    secrets = [d for d in _render("portal")[1] if d["kind"] == "Secret" and d["metadata"]["name"] == "iam-secret"]
    assert len(secrets) == 1
    data = secrets[0]["stringData"]
    assert data["IAM_DATABASE_URL"].startswith("postgresql://alpha:")
    assert "@postgres-service.platform.svc.cluster.local:5432/alpha_app" in data["IAM_DATABASE_URL"]
    assert data["IAM_KEYCLOAK_CLIENT_SECRET"]


def test_preprod_single_replica_no_hpa():
    docs = _all_docs()
    assert not [d for d in docs if d["kind"] == "HorizontalPodAutoscaler"]
    workloads = [d for d in docs if d["kind"] in ("Deployment", "StatefulSet")]
    assert workloads
    for d in workloads:
        assert d["spec"]["replicas"] == 1, d["metadata"]["name"]


def test_preprod_hosts_and_jwks():
    ingresses = [d for d in _all_docs() if d["kind"] == "Ingress"]
    assert ingresses
    hosts = {r["host"] for i in ingresses for r in i["spec"]["rules"]}
    assert hosts and hosts <= PREPROD_HOSTS
    for i in ingresses:
        ann = i["metadata"].get("annotations") or {}
        assert "nginx.ingress.kubernetes.io/auth-url" not in ann, i["metadata"]["name"]
        assert "nginx.ingress.kubernetes.io/auth-signin" not in ann, i["metadata"]["name"]
    api_secret = [d for d in _render("platform")[1] if d["kind"] == "Secret" and d["metadata"]["name"] == "api-secret"]
    assert len(api_secret) == 1
    assert api_secret[0]["stringData"]["API_KEYCLOAK_JWKS_URL"] == JWKS


def test_preprod_auth_gate_survives_reused_annotations(tmp_path):
    _, path, _ = CHARTS["platform"]
    auth = {f"nginx.ingress.kubernetes.io/{k}": "http://x" for k in ("auth-url", "auth-signin", "auth-response-headers")}
    merged = tmp_path / "merged.yaml"
    merged.write_text(yaml.safe_dump({
        "frontend": {"ingress": {"annotations": auth}},
        "api": {"frontendPathIngress": {"annotations": auth}},
    }))
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    res = subprocess.run(
        ["helm", "template", "alpha-platform", path, "-n", "platform", "-f", f"{path}/values-preprod.yaml", "-f", str(merged)],
        cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    )
    ingresses = {d["metadata"]["name"]: d for d in yaml.safe_load_all(res.stdout) if d and d["kind"] == "Ingress"}
    assert {"frontend-serv-ingress", "api-via-frontend-ingress"} <= set(ingresses)
    for name, ing in ingresses.items():
        ann = ing["metadata"].get("annotations") or {}
        assert not set(auth) & set(ann), name


def test_preprod_values_have_no_null_annotations():
    vals = yaml.safe_load((REPO_ROOT / "k8s/charts/platform/values-preprod.yaml").read_text())
    assert vals["ingress"]["oauth2ProxyGate"] is False
    assert "annotations" not in vals["frontend"]["ingress"]
    assert "frontendPathIngress" not in vals["api"]


def test_prod_platform_ingress_keeps_auth_annotations():
    ingresses = {d["metadata"]["name"]: d for d in _render("platform", preprod=False)[1] if d["kind"] == "Ingress"}
    for name in ("frontend-serv-ingress", "api-via-frontend-ingress"):
        ann = ingresses[name]["metadata"]["annotations"]
        assert "nginx.ingress.kubernetes.io/auth-url" in ann, name
        assert "nginx.ingress.kubernetes.io/auth-signin" in ann, name
    assert "nginx.ingress.kubernetes.io/auth-response-headers" in ingresses["api-via-frontend-ingress"]["metadata"]["annotations"]


def test_preprod_storage_local_path():
    pvcs = [d for d in _all_docs() if d["kind"] == "PersistentVolumeClaim"]
    templates = [
        t
        for d in _all_docs()
        if d["kind"] == "StatefulSet"
        for t in d["spec"].get("volumeClaimTemplates", [])
    ]
    claims = pvcs + templates
    assert claims
    for c in claims:
        assert c["spec"]["storageClassName"] == "local-path"


def test_prod_render_unchanged():
    docs = _render("portal", preprod=False)[1]
    es = [d for d in docs if d["kind"] == "ExternalSecret"]
    assert [d["metadata"]["name"] for d in es] == ["iam-secret"]
    assert not [d for d in docs if d["kind"] == "Secret" and d["metadata"]["name"] == "iam-secret"]


def test_prod_portal_ingress_keeps_auth_annotations():
    values = yaml.safe_load((REPO_ROOT / "k8s/charts/portal/values.yaml").read_text())["ingress"]
    ingresses = [d for d in _render("portal", preprod=False)[1] if d["kind"] == "Ingress"]
    assert {i["metadata"]["name"] for i in ingresses} == {"portal-web", "portal-iam-api"}
    for i in ingresses:
        ann = i["metadata"]["annotations"]
        assert ann["nginx.ingress.kubernetes.io/auth-url"] == values["authUrl"]
        assert ann["nginx.ingress.kubernetes.io/auth-signin"] == values["authSignin"]
        if i["metadata"]["name"] == "portal-iam-api":
            assert ann["nginx.ingress.kubernetes.io/auth-response-headers"] == values["authResponseHeaders"]


def _pod_specs(docs):
    for d in docs:
        if d["kind"] in ("Deployment", "StatefulSet", "DaemonSet", "Job"):
            yield d["metadata"]["name"], d["spec"]["template"]["spec"]


def test_preprod_no_priority_class():
    specs = [s for c in CHARTS for s in _pod_specs(_render(c)[1])]
    assert specs
    for name, spec in specs:
        assert "priorityClassName" not in spec, name
    assert "alpha-critical" not in "".join(_render(c)[0] for c in CHARTS)
    prod = {n for c in CHARTS for n, s in _pod_specs(_render(c, preprod=False)[1]) if s.get("priorityClassName") == "alpha-critical"}
    assert {"postgres", "redis", "iam"} <= prod


def test_preprod_no_prod_password():
    for c in CHARTS:
        for d in _render(c)[1]:
            if d["kind"] in ("Secret", "ConfigMap"):
                blob = yaml.safe_dump({k: d.get(k) for k in ("data", "stringData")})
                if d["kind"] == "ConfigMap" and "PGPASSWORD" in blob:
                    continue
                assert "alpha_password" not in blob, (c, d["metadata"]["name"])


def test_preprod_no_lookup_outside_namespaces():
    import re
    guarded = {
        "k8s/charts/platform/templates/api/secret.yaml": ("api", "kafkaSasl"),
        "k8s/charts/platform/templates/worker/secret.yaml": ("worker", "kafkaSasl"),
    }
    found = set()
    for chart in ("platform", "portal"):
        for f in (REPO_ROOT / "k8s/charts" / chart / "templates").rglob("*"):
            if f.is_file() and re.search(r"\blookup\s+\"", f.read_text()):
                found.add(str(f.relative_to(REPO_ROOT)))
    assert found == set(guarded), found
    vals = yaml.safe_load((REPO_ROOT / "k8s/charts/platform/values-preprod.yaml").read_text())
    for _, (section, flag) in guarded.items():
        assert vals[section][flag]["enabled"] is False
    rendered = _render("platform")
    for key in ("KAFKA_SECURITY_PROTOCOL", "KAFKA_SASL_MECHANISM", "KAFKA_SASL_USERNAME", "KAFKA_SASL_PASSWORD"):
        assert key not in rendered, key


def test_preprod_worker_disabled():
    def names(docs):
        return {d["metadata"]["name"] for d in docs if d["kind"] == "Deployment"}
    assert "alpha-worker" not in names(_render("platform")[1])
    assert "alpha-worker" in names(_render("platform", preprod=False)[1])
