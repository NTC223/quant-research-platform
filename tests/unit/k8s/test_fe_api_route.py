import json
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
REALM = REPO_ROOT / "infra/keycloak/realm-data-platform.json"


@lru_cache(maxsize=None)
def _render(rel, chart, ns):
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    res = subprocess.run(
        ["helm", "template", rel, chart, "-n", ns], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    )
    return tuple(d for d in yaml.safe_load_all(res.stdout) if d)


def _platform():
    return _render("alpha-platform", "k8s/charts/platform", "platform")


def _ingresses():
    return [d for d in _platform() if d["kind"] == "Ingress"]


def _route(host, path):
    for ing in _ingresses():
        for rule in ing["spec"]["rules"]:
            if rule.get("host") != host:
                continue
            for p in rule["http"]["paths"]:
                if p["path"] == path:
                    return ing, p
    return None, None


def _oauth2_cfg():
    vals = yaml.safe_load((REPO_ROOT / "k8s/charts/auth/values.yaml").read_text())
    cfg = vals["oauth2proxy"]["config"]["configFile"]
    return dict(re.findall(r'^\s*([a-z_]+)\s*=\s*"?([^"\n]*)"?\s*$', cfg, re.M))


def _api_env():
    sec = next(d for d in _platform() if d["kind"] == "Secret" and d["metadata"]["name"] == "api-secret")
    return sec.get("stringData") or {}


FE_HOST = "alpha.sunstack.org"
ANN = "nginx.ingress.kubernetes.io/"


def test_api_path_on_frontend_host_routes_to_api_service():
    ing, path = _route(FE_HOST, "/api")
    assert ing is not None, "không có route /api trên alpha.fe.com.vn -> FE gọi API rơi vào Next.js (404)"
    assert path["backend"]["service"] == {"name": "api-service", "port": {"number": 8000}}


def test_api_path_uses_same_auth_gate_as_frontend():
    fe, _ = _route(FE_HOST, "/")
    api, _ = _route(FE_HOST, "/api")
    for k in ("auth-url", "auth-signin"):
        assert api["metadata"]["annotations"][ANN + k] == fe["metadata"]["annotations"][ANN + k]


def test_api_path_forwards_oauth2_proxy_access_token():
    api, _ = _route(FE_HOST, "/api")
    hdrs = [h.strip() for h in api["metadata"]["annotations"][ANN + "auth-response-headers"].split(",")]
    assert "X-Auth-Request-Access-Token" in hdrs


def _kib(v):
    m = re.fullmatch(r"(\d+)k", v)
    return int(m.group(1)) if m else 0


@pytest.mark.parametrize("path", ["/", "/api"])
def test_auth_gated_ingress_buffers_fit_token_headers(path):
    ing, _ = _route(FE_HOST, path)
    assert _kib(ing["metadata"]["annotations"].get(ANN + "proxy-buffer-size", "")) >= 16


def test_oauth2_proxy_emits_access_token():
    cfg = _oauth2_cfg()
    assert cfg.get("set_xauthrequest") == "true"
    assert cfg.get("pass_access_token") == "true"


def _dur_s(v):
    m = re.fullmatch(r"(\d+)([smh])", v)
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600}[m.group(2)]


def test_oauth2_proxy_refreshes_before_access_token_expires():
    lifespan = json.loads(REALM.read_text())["accessTokenLifespan"]
    assert _dur_s(_oauth2_cfg()["cookie_refresh"]) < lifespan


def test_api_issuer_matches_oauth2_proxy_issuer():
    assert _api_env()["API_KEYCLOAK_ISSUER"] == _oauth2_cfg()["oidc_issuer_url"]


def test_api_jwks_matches_oauth2_proxy_jwks():
    assert _api_env()["API_KEYCLOAK_JWKS_URL"] == _oauth2_cfg()["oidc_jwks_url"]


def test_api_admin_base_matches_keycloak_service():
    env = _api_env()
    root = env["API_KEYCLOAK_INTERNAL_BASE_URL"] + env["API_KEYCLOAK_HTTP_RELATIVE_PATH"]
    assert _oauth2_cfg()["redeem_url"].startswith(root + "/realms/data-platform/")


def test_alpha_web_tokens_carry_sub_on_keycloak_25_plus():
    realm = json.loads(REALM.read_text())
    web = next(c for c in realm["clients"] if c["clientId"] == "alpha-web")
    assert "basic" in web["defaultClientScopes"]


def test_keycloak_hostname_fixed_so_refresh_works():
    sts = next(
        d
        for d in _render("alpha-auth", "k8s/charts/auth", "auth")
        if d["kind"] == "StatefulSet" and d["metadata"]["name"] == "alpha-auth-keycloak"
    )
    env = {e["name"]: e.get("value") for e in sts["spec"]["template"]["spec"]["containers"][0]["env"]}
    issuer = _oauth2_cfg()["oidc_issuer_url"]
    assert issuer == env.get("KC_HOSTNAME", "") + "/realms/data-platform"
    assert env.get("KC_HOSTNAME_BACKCHANNEL_DYNAMIC") == "true"


def test_oauth2_proxy_sessions_live_in_redis():
    cfg = _oauth2_cfg()
    assert cfg.get("session_store_type") == "redis"
    assert cfg.get("redis_connection_url") == "redis://redis.platform.svc.cluster.local:6379/2"
