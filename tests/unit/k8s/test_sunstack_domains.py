from functools import lru_cache
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
LB_DIR = REPO_ROOT / "k8s/infra/lb"
NODES = ["192.168.145.95", "192.168.145.96", "192.168.145.97"]


def _directives(path: Path) -> str:
    lines = (line.split("#", 1)[0].strip() for line in path.read_text().splitlines())
    return "\n".join(line for line in lines if line)


def test_lb_stream_passes_tls_through_to_every_node():
    text = _directives(LB_DIR / "stream-443.conf")
    assert re.findall(r"server\s+(\S+);", text) == [f"{n}:30443" for n in NODES]
    assert "listen 443;" in text and "proxy_pass k8s_ingress_https;" in text
    assert "ssl_certificate" not in text


def test_lb_port80_only_redirects_to_https():
    text = _directives(LB_DIR / "alpha.vn.conf")
    assert "return 301 https://$host$request_uri;" in text
    assert "proxy_pass" not in text and "upstream" not in text


def test_lb_pre_sunstack_is_the_old_http_proxy():
    raw = (LB_DIR / "alpha.vn.conf.pre-sunstack").read_text()
    for s in ("proxy_buffer_size 16k;", "client_max_body_size 0;",
              "server 192.168.145.95:30080;"):
        assert s in raw


ISSUER = "https://auth.sunstack.org/realms/data-platform"
SIGNIN = "https://alpha.sunstack.org/oauth2/start?rd=$escaped_request_uri"
REALM = REPO_ROOT / "infra/keycloak/realm-data-platform.json"
AUTH_VALUES = REPO_ROOT / "k8s/charts/auth/values.yaml"


@lru_cache(maxsize=None)
def _render(release: str, chart: str, ns: str) -> tuple:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    res = subprocess.run(["helm", "template", release, chart, "-n", ns],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return tuple(d for d in yaml.safe_load_all(res.stdout) if d)


def _auth_values() -> dict:
    return yaml.safe_load(AUTH_VALUES.read_text())


def _oauth2_cfg_and_env():
    docs = _render("alpha-auth", "k8s/charts/auth", "auth")
    cfg = next(d["data"]["oauth2_proxy.cfg"] for d in docs
               if d.get("kind") == "ConfigMap" and "oauth2_proxy.cfg" in (d.get("data") or {}))
    dep = next(d for d in docs if d.get("kind") == "Deployment" and d["metadata"]["name"] == "alpha-auth-oauth2proxy")
    env = {e["name"]: e.get("value") for e in dep["spec"]["template"]["spec"]["containers"][0].get("env", [])}
    kv = dict(re.findall(r'^\s*(\w+)\s*=\s*"?([^"\n]*)"?', cfg, re.M))
    return kv, env, cfg


def _keycloak_env() -> dict:
    return {e["name"]: e.get("value") for e in _auth_values()["keycloak"]["extraEnvVars"]}


def _alpha_web() -> dict:
    return next(c for c in json.loads(REALM.read_text())["clients"] if c["clientId"] == "alpha-web")


def _platform() -> tuple:
    return _render("alpha-platform", "k8s/charts/platform", "platform")


def _api_env() -> dict:
    sec = next(d for d in _platform() if d["kind"] == "Secret" and d["metadata"]["name"] == "api-secret")
    return sec.get("stringData") or {}


def _platform_ingress(name: str) -> dict:
    return next(d for d in _platform() if d["kind"] == "Ingress" and d["metadata"]["name"] == name)


def _auth_ingress(name: str) -> dict:
    return next(d for d in _render("alpha-auth", "k8s/charts/auth", "auth")
                if d["kind"] == "Ingress" and d["metadata"]["name"] == name)


def _platform_api_configmap() -> dict:
    return next(d for d in _platform() if d["kind"] == "ConfigMap" and "CORS_ORIGINS" in (d.get("data") or {}))


def test_login_chain_consistent():
    kv, env, cfg = _oauth2_cfg_and_env()
    kc = _keycloak_env()
    assert kc["KC_HOSTNAME"] + "/realms/data-platform" == ISSUER
    assert kc["KC_HOSTNAME_ADMIN"] == "https://keycloak.sunstack.org"
    assert kc["KC_HOSTNAME_BACKCHANNEL_DYNAMIC"] == "true"
    assert kv["oidc_issuer_url"] == env["OAUTH2_PROXY_OIDC_ISSUER_URL"] == _auth_values()["oauth2proxy"]["config"]["oidcIssuerUrl"] == ISSUER
    assert kv["login_url"] == ISSUER + "/protocol/openid-connect/auth"
    assert kv["redirect_url"] == "https://alpha.sunstack.org/oauth2/callback"
    assert kv["redirect_url"] in _alpha_web()["redirectUris"]
    assert re.search(r'^\s*cookie_domains\s*=\s*\["alpha\.sunstack\.org"\]\s*$', cfg, re.M), cfg
    assert kv["cookie_secure"] == "true"
    assert _api_env()["API_KEYCLOAK_ISSUER"] == ISSUER and _api_env()["API_KEYCLOAK_URL"] == "https://auth.sunstack.org"


def test_alpha_web_client_points_to_new_host():
    c = _alpha_web()
    assert c["baseUrl"] == "https://alpha.sunstack.org/"
    assert "https://alpha.sunstack.org" in c["webOrigins"]
    assert "https://alpha.sunstack.org/*" in c["attributes"]["post.logout.redirect.uris"].split("##")
    assert not any("com.vn" in u for u in c["redirectUris"] + c["webOrigins"])


def test_post_logout_redirect_uris_use_keycloak_separator():
    for realm in sorted((REPO_ROOT / "infra/keycloak").glob("realm-*.json")):
        for c in json.loads(realm.read_text()).get("clients", []):
            uris = c.get("attributes", {}).get("post.logout.redirect.uris")
            if uris is not None:
                assert "," not in uris, f"{realm.name} client {c['clientId']}: {uris!r}"


def test_frontend_and_api_paths_sign_in_on_https_frontend():
    for name in ("frontend-serv-ingress", "api-via-frontend-ingress"):
        ing = _platform_ingress(name)
        assert ing["spec"]["rules"][0]["host"] == "alpha.sunstack.org"
        assert ing["metadata"]["annotations"]["nginx.ingress.kubernetes.io/auth-signin"] == SIGNIN
    assert _auth_ingress("alpha-auth-oauth2proxy")["spec"]["rules"][0]["host"] == "alpha.sunstack.org"


def test_cors_allows_only_https_frontend():
    assert _platform_api_configmap()["data"]["CORS_ORIGINS"] == "https://alpha.sunstack.org,http://frontend.platform.svc.cluster.local"


INGRESS_DIR = REPO_ROOT / "k8s/infra/ingress"


def _ingress_docs(docs) -> list[dict]:
    return [d for d in docs if d and d.get("kind") == "Ingress"]


def _raw_ingresses() -> list[dict]:
    return [d for f in sorted(INGRESS_DIR.glob("*.yaml")) for d in _ingress_docs(yaml.safe_load_all(f.read_text()))]


def _all_ingress_hosts() -> set[str]:
    docs = (_raw_ingresses() + _ingress_docs(_platform()) + _ingress_docs(_render("alpha-auth", "k8s/charts/auth", "auth"))
            + _ingress_docs(_render("portal", "k8s/charts/portal", "portal")))
    return {r["host"] for d in docs for r in d["spec"].get("rules", []) if r.get("host")}


def _raw_ingress(ns: str, name: str) -> dict:
    (ing,) = [d for d in _raw_ingresses() if d["metadata"]["namespace"] == ns and d["metadata"]["name"] == name]
    return ing


def _airflow_override() -> dict:
    return yaml.safe_load((REPO_ROOT / "k8s/charts/airflow/values-override.yaml").read_text())


_HASH_COMMENT = re.compile(r"(^|\s)#.*$")


def _code_part(path: Path, line: str) -> str:
    if path.suffix in (".ts", ".tsx"):
        stripped = line.lstrip()
        return "" if stripped.startswith(("//", "*", "/*")) else line
    if path.suffix == ".json":
        return line
    return _HASH_COMMENT.sub("", line)


def _grep_com_vn(roots, exts, names, skip, skip_dirs) -> list[str]:
    hits = []
    for root in roots:
        for f in sorted((REPO_ROOT / root).rglob("*")):
            rel = f.relative_to(REPO_ROOT)
            if not f.is_file() or str(rel) in skip or set(rel.parts) & skip_dirs:
                continue
            if f.suffix not in exts and f.name not in names:
                continue
            in_tpl_comment = False
            for i, line in enumerate(f.read_text(errors="ignore").splitlines(), 1):
                if in_tpl_comment or "{{/*" in line or "{{- /*" in line:
                    in_tpl_comment = "*/" not in line
                    continue
                if "com.vn" in _code_part(f, line):
                    hits.append(f"{rel}:{i}")
    return hits


def test_every_ingress_host_is_first_level_sunstack():
    hosts = _all_ingress_hosts()
    assert hosts and all(re.fullmatch(r"[a-z0-9-]+\.sunstack\.org", h) for h in hosts), sorted(hosts)
    assert "api.sunstack.org" not in hosts


def test_public_keycloak_exposes_only_realm_and_resources():
    ing = _raw_ingress("auth", "keycloak-public-ingress")
    (rule,) = ing["spec"]["rules"]
    assert rule["host"] == "auth.sunstack.org"
    assert {(p["path"], p["pathType"]) for p in rule["http"]["paths"]} == {
        ("/realms/data-platform/", "Prefix"), ("/resources/", "Prefix")}
    assert all(p["backend"]["service"] == {"name": "alpha-auth-keycloak", "port": {"number": 80}}
               for p in rule["http"]["paths"])


def test_admin_paths_denied_on_public_frontend():
    assert not (INGRESS_DIR / "platform.yaml").exists()
    ing = _platform_ingress("admin-deny-ingress")
    assert ing["spec"]["ingressClassName"] == "nginx"
    (rule,) = ing["spec"]["rules"]
    assert rule["host"] == "alpha.sunstack.org"
    assert {p["path"] for p in rule["http"]["paths"]} == {"/admin", "/api/v1/admin"}
    assert all(p["pathType"] == "Prefix" for p in rule["http"]["paths"])
    assert ing["metadata"]["annotations"]["nginx.ingress.kubernetes.io/denylist-source-range"] == "0.0.0.0/0"


def test_airflow_base_url():
    assert _airflow_override()["config"]["api"]["base_url"] == "https://airflow.sunstack.org"


def test_no_old_domain_left():
    hits = _grep_com_vn(roots=["k8s", "infra/keycloak", "apps"],
                        exts={".yaml", ".yml", ".json", ".py", ".ts", ".tsx", ".sh", ".tpl", ".conf", ".cfg"},
                        names={"Makefile", "hosts"},
                        skip={"k8s/infra/lb/alpha.vn.conf.pre-sunstack"},
                        skip_dirs={"node_modules", ".next", "__pycache__", "tests"})
    assert not hits, hits


def _make_n(target: str) -> str:
    if shutil.which("make") is None:
        pytest.skip("make binary not found")
    return subprocess.run(["make", "-n", "-C", str(REPO_ROOT / "k8s"), target],
                          capture_output=True, text=True, check=True).stdout


@pytest.mark.parametrize("target", ["deploy-auth", "upgrade-auth"])
def test_auth_targets_pin_master_realm_frontend_to_admin_host(target):
    out = _make_n(target)
    admin = _keycloak_env()["KC_HOSTNAME_ADMIN"]
    setter = f"attributes.frontendUrl={admin}"
    assert setter in out, out
    assert out.index("helm upgrade") < out.index(setter)
    assert "update realms/master" in out


REALM_SECURITY = {
    "bruteForceProtected": True,
    "permanentLockout": False,
    "failureFactor": 5,
    "maxFailureWaitSeconds": 900,
    "minimumQuickLoginWaitSeconds": 60,
    "waitIncrementSeconds": 60,
    "passwordPolicy": "length(8)",
}


def test_public_realm_has_brute_force_protection():
    realm = json.loads(REALM.read_text())
    for key, value in REALM_SECURITY.items():
        assert realm.get(key) == value, f"{key}: {realm.get(key)!r} != {value!r}"


def test_keycloak_admin_frontend_checks_bootstrap_admin_first():
    out = _make_n("keycloak-admin-frontend")
    guard = '[ -n "$KC_BOOTSTRAP_ADMIN_USERNAME" ] && [ -r "$KC_BOOTSTRAP_ADMIN_PASSWORD_FILE" ]'
    assert guard in out
    assert out.index(guard) < out.index("config credentials")
    assert "attributes.frontendUrl=" in out


VERIFY = REPO_ROOT / "k8s/infra/cloudflared/verify-access.sh"
STUB_CURL = r'''#!/usr/bin/env bash
url="${@: -1}"
for kv in $OVERRIDES; do k=${kv%%=*}; v=${kv#*=}; case "$url" in *"$k"*) printf '%s' "$v"; exit 0;; esac; done
case "$url" in
  *.well-known*) if [[ "$*" == *"%{http_code}"* ]]; then printf 200; else printf '{"issuer":"https://auth.sunstack.org/realms/data-platform"}'; fi;;
  http://*) printf 301;;
  https://alpha.sunstack.org/) printf 302;;
  https://alpha.sunstack.org/admins) printf 302;;
  https://alpha.sunstack.org/*) printf 403;;
  https://auth.sunstack.org/*) printf 404;;
  *) printf 403;;
esac
'''


def _run_verify(tmp_path, overrides: str = "") -> subprocess.CompletedProcess:
    stub = tmp_path / "curl"
    stub.write_text(STUB_CURL)
    stub.chmod(0o755)
    import os
    env = {**os.environ, "CURL": str(stub), "OVERRIDES": overrides}
    return subprocess.run(["bash", str(VERIFY)], capture_output=True, text=True, env=env)


def test_verify_access_passes_when_every_check_matches(tmp_path):
    res = _run_verify(tmp_path)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "FAIL" not in res.stdout
    for s in ("airflow", "keycloak", "M1 portal.sunstack.org", "M1 login.sunstack.org", "/realms/data-platform/..;/master/", "/resources/..;/realms/master/",
              "%2F..%2F", "/api/v1/admin", "issuer", "http -> https"):
        assert s in res.stdout, s


def test_verify_access_fails_when_one_check_differs(tmp_path):
    res = _run_verify(tmp_path, "/realms;foo/master/=200")
    assert res.returncode == 1 and "FAIL" in res.stdout


def test_verify_access_target_runs_script():
    assert "verify-access.sh" in _make_n("verify-access")
