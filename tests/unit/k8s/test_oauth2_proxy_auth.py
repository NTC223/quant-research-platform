import re
from pathlib import Path
import shutil
import subprocess
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]


def _helm_template(
    release: str,
    chart_dir: str,
    ns: str,
    values_file: str = None,
    extra: list[str] = None,
) -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = ["helm", "template", release, str(REPO_ROOT / chart_dir), "-n", ns]
    if values_file:
        cmd.extend(["-f", str(REPO_ROOT / values_file)])
    if extra:
        cmd.extend(extra)
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def test_oauth2proxy_ingress_has_class():
    docs = _helm_template("alpha-auth", "k8s/charts/auth", "auth")
    oauth2_ingresses = [
        d for d in docs
        if d.get("kind") == "Ingress" and d.get("metadata", {}).get("name") == "alpha-auth-oauth2proxy"
    ]
    assert len(oauth2_ingresses) == 1, "Expected alpha-auth-oauth2proxy Ingress"
    ing = oauth2_ingresses[0]
    assert ing.get("spec", {}).get("ingressClassName") == "nginx"


def test_skip_auth_routes_do_not_match_auth_endpoint():
    docs = _helm_template("alpha-auth", "k8s/charts/auth", "auth")
    oauth2_cms = [
        d for d in docs
        if d.get("kind") == "ConfigMap" and "oauth2proxy" in d.get("metadata", {}).get("name", "")
    ]
    assert len(oauth2_cms) >= 1
    cfg_text = ""
    for cm in oauth2_cms:
        data = cm.get("data", {})
        if "oauth2_proxy.cfg" in data:
            cfg_text = data["oauth2_proxy.cfg"]
            break
    assert cfg_text, "oauth2_proxy.cfg not found in ConfigMap"

    match = re.search(r"skip_auth_routes\s*=\s*\[(.*?)\]", cfg_text, re.DOTALL)
    assert match, "skip_auth_routes line not found in config"
    routes_raw = match.group(1)
    patterns = re.findall(r'"(.*?)"', routes_raw)
    assert len(patterns) > 0, "No skip_auth_routes patterns found"

    test_paths = ["/oauth2/auth", "/", "/simulate", "/api/v1/alphas"]
    for p in patterns:
        compiled = re.compile(p)
        for path in test_paths:
            assert not compiled.search(path), f"skip_auth_route pattern {p} unexpectedly matched {path}"


def test_skip_auth_routes_still_match_health():
    docs = _helm_template("alpha-auth", "k8s/charts/auth", "auth")
    oauth2_cms = [
        d for d in docs
        if d.get("kind") == "ConfigMap" and "oauth2proxy" in d.get("metadata", {}).get("name", "")
    ]
    cfg_text = ""
    for cm in oauth2_cms:
        data = cm.get("data", {})
        if "oauth2_proxy.cfg" in data:
            cfg_text = data["oauth2_proxy.cfg"]
            break
    assert cfg_text

    match = re.search(r"skip_auth_routes\s*=\s*\[(.*?)\]", cfg_text, re.DOTALL)
    assert match
    routes_raw = match.group(1)
    patterns = [re.compile(p) for p in re.findall(r'"(.*?)"', routes_raw)]

    for path in ["/health", "/ready"]:
        matched = any(p.search(path) for p in patterns)
        assert matched, f"{path} did not match any pattern in skip_auth_routes"


def test_no_separate_api_ingress():
    docs = _helm_template("alpha-platform", "k8s/charts/platform", "platform")
    api_ingresses = [
        d for d in docs
        if d.get("kind") == "Ingress" and d.get("metadata", {}).get("name") == "api-serv-ingress"
    ]
    assert api_ingresses == []

def test_frontend_ingress_keeps_auth_annotations():
    docs = _helm_template("alpha-platform", "k8s/charts/platform", "platform")
    fe_ingresses = [
        d for d in docs
        if d.get("kind") == "Ingress" and d.get("metadata", {}).get("name") == "frontend-serv-ingress"
    ]
    assert len(fe_ingresses) == 1
    annotations = fe_ingresses[0].get("metadata", {}).get("annotations") or {}
    assert "nginx.ingress.kubernetes.io/auth-url" in annotations
    assert "nginx.ingress.kubernetes.io/auth-signin" in annotations


def _oauth2_cfg_and_env():
    docs = _helm_template("alpha-auth", "k8s/charts/auth", "auth")
    cfg = next(
        d["data"]["oauth2_proxy.cfg"] for d in docs
        if d.get("kind") == "ConfigMap" and "oauth2_proxy.cfg" in (d.get("data") or {})
    )
    dep = next(
        d for d in docs
        if d.get("kind") == "Deployment" and d["metadata"]["name"] == "alpha-auth-oauth2proxy"
    )
    env = {e["name"]: e.get("value") for e in dep["spec"]["template"]["spec"]["containers"][0].get("env", [])}
    kv = dict(re.findall(r'^\s*(\w+)\s*=\s*"?([^"\n]*)"?', cfg, re.M))
    return kv, env


INTERNAL_KC = "http://alpha-auth-keycloak.auth.svc.cluster.local/realms/data-platform"
PUBLIC_KC = "https://auth.sunstack.org/realms/data-platform"


def test_oauth2proxy_uses_keycloak_oidc_with_split_urls():
    kv, env = _oauth2_cfg_and_env()
    assert kv["provider"] == "keycloak-oidc"
    assert kv["skip_oidc_discovery"] == "true"
    assert kv["login_url"] == PUBLIC_KC + "/protocol/openid-connect/auth"
    assert kv["redeem_url"] == INTERNAL_KC + "/protocol/openid-connect/token"
    assert kv["oidc_jwks_url"] == INTERNAL_KC + "/protocol/openid-connect/certs"
    assert kv["oidc_issuer_url"] == PUBLIC_KC
    assert env.get("OAUTH2_PROXY_PROVIDER") == "keycloak-oidc"
    assert env.get("OAUTH2_PROXY_OIDC_ISSUER_URL") == PUBLIC_KC
    assert "//keycloak.auth.svc" not in str(env) + kv["oidc_issuer_url"]


@pytest.mark.parametrize("deploy_name", ["alpha-auth-oauth2proxy", "alpha-auth-oauth2proxyinternal"])
def test_oauth2proxy_waits_for_redis_before_start(deploy_name):
    docs = _helm_template("alpha-auth", "k8s/charts/auth", "auth")
    dep = next(
        d for d in docs
        if d.get("kind") == "Deployment" and d.get("metadata", {}).get("name") == deploy_name
    )
    inits = dep["spec"]["template"]["spec"].get("initContainers") or []
    wait = next((c for c in inits if c["name"] == "wait-for-redis"), None)
    assert wait is not None, f"{deploy_name} thiếu initContainer wait-for-redis"
    assert wait["image"] == "192.168.145.90:5000/docker.io/alpine/k8s:1.30.14"
    script = " ".join(wait["command"] + wait.get("args", []))
    assert "nc -z" in script and "redis.platform.svc.cluster.local" in script and "6379" in script
    sc = wait.get("securityContext", {})
    assert sc.get("runAsNonRoot") is True and sc.get("readOnlyRootFilesystem") is True
    assert wait.get("resources", {}).get("limits", {}).get("memory")
