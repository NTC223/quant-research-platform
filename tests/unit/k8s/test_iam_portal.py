import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
REALM = REPO_ROOT / "infra/keycloak/realm-internal.json"


def _realm():
    return json.loads(REALM.read_text())


def _client(cid):
    (c,) = [c for c in _realm()["clients"] if c["clientId"] == cid]
    return c


def test_internal_realm_locked_down():
    r = _realm()
    assert r["realm"] == "internal"
    assert r["registrationAllowed"] is False
    assert r["bruteForceProtected"] is True
    assert r["failureFactor"] == 5
    assert r["permanentLockout"] is False
    assert r["maxFailureWaitSeconds"] == 900
    assert r["minimumQuickLoginWaitSeconds"] == 60
    assert r["waitIncrementSeconds"] == 60
    assert r["passwordPolicy"] == "length(10)"
    assert r["attributes"]["frontendUrl"] == "https://login.sunstack.org"
    assert r["sslRequired"] == "external"


def test_portal_client_groups_mapper_and_redirect():
    c = _client("portal")
    assert c["publicClient"] is False
    assert c["standardFlowEnabled"] is True
    assert c["directAccessGrantsEnabled"] is False
    assert c["redirectUris"] == ["https://portal.sunstack.org/oauth2/callback"]
    assert c["webOrigins"] == ["https://portal.sunstack.org"]
    assert c["secret"] == "$(env:PORTAL_CLIENT_SECRET)"
    assert {"basic", "profile", "email"} <= set(c["defaultClientScopes"])
    assert c["attributes"]["post.logout.redirect.uris"] == "https://portal.sunstack.org/*"
    (m,) = [m for m in c["protocolMappers"] if m["name"] == "groups"]
    assert m["protocolMapper"] == "oidc-group-membership-mapper"
    cfg = m["config"]
    assert cfg["claim.name"] == "groups"
    assert cfg["full.path"] == "false"
    for k in ("id.token.claim", "access.token.claim", "userinfo.token.claim"):
        assert cfg[k] == "true"


def test_iam_admin_least_privilege():
    c = _client("iam-admin")
    assert c["serviceAccountsEnabled"] is True
    assert c["standardFlowEnabled"] is False
    assert c["publicClient"] is False
    assert c["secret"] == "$(env:IAM_ADMIN_CLIENT_SECRET)"
    (u,) = [u for u in _realm()["users"] if u["username"] == "service-account-iam-admin"]
    roles = u["clientRoles"]["realm-management"]
    assert sorted(roles) == ["manage-users", "query-groups", "view-users"]
    assert "realm-admin" not in roles


def test_secrets_not_in_git():
    for c in _realm()["clients"]:
        if "secret" in c:
            assert c["secret"].startswith("$(env:") and c["secret"].endswith(")"), c["clientId"]


def test_keycloak_config_ships_internal_realm():
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), "keycloak-config"],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    assert "internal.json=" in res.stdout
    assert "realm-internal.json" in res.stdout


def test_config_cli_gets_internal_client_secrets():
    values = yaml.safe_load((K8S_DIR / "charts/auth/values.yaml").read_text())
    env = values["keycloak"]["keycloakConfigCli"]["extraEnvVars"]
    by_name = {e["name"]: e for e in env}
    for name in ("PORTAL_CLIENT_SECRET", "IAM_ADMIN_CLIENT_SECRET"):
        ref = by_name[name]["valueFrom"]["secretKeyRef"]
        assert ref == {"name": "keycloak-internal-clients", "key": name}
    assert by_name["IMPORT_VARSUBSTITUTION_ENABLED"]["value"] == "true"


def test_external_secret_keycloak_internal_clients():
    docs = [d for d in yaml.safe_load_all((K8S_DIR / "infra/external-secrets/auth.yaml").read_text()) if d]
    (d,) = [d for d in docs if d["metadata"]["name"] == "keycloak-internal-clients"]
    assert d["metadata"]["namespace"] == "auth"
    assert d["spec"]["target"] == {"name": "keycloak-internal-clients", "creationPolicy": "Owner"}
    assert d["spec"]["dataFrom"][0]["extract"]["key"] == "auth/keycloak-internal-clients"


def test_internal_secrets_target_generates_without_printing():
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), "keycloak-internal-secrets"],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    out = res.stdout
    assert "openssl rand -hex 24" in out
    assert "kv-put.sh auth/keycloak-internal-clients" in out
    assert "kv get" in out


import re
import sys

sys.path.insert(0, str(Path(__file__).parent))
from netpol_eval import allowed


def _render_auth():
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    res = subprocess.run(["helm", "template", "alpha-auth", str(K8S_DIR / "charts/auth"), "-n", "auth"],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def _render_chart(release, chart, ns):
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    res = subprocess.run(["helm", "template", release, str(REPO_ROOT / chart), "-n", ns],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def _cfg(docs, name):
    (cm,) = [d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"] == name]
    return cm["data"]["oauth2_proxy.cfg"]


def _val(cfg, key):
    m = re.search(rf"^{key}\s*=\s*(.+)$", cfg, re.MULTILINE)
    assert m, f"{key} không có trong config"
    return m.group(1).strip()


def test_internal_proxy_deployment_and_config():
    docs = _render_auth()
    (dep,) = [d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "alpha-auth-oauth2proxyinternal"]
    assert dep["spec"]["replicas"] == 2
    cfg = _cfg(docs, "alpha-auth-oauth2proxyinternal")
    expect = {
        "provider": '"keycloak-oidc"',
        "oidc_issuer_url": '"https://login.sunstack.org/realms/internal"',
        "skip_oidc_discovery": "true",
        "login_url": '"https://login.sunstack.org/realms/internal/protocol/openid-connect/auth"',
        "redeem_url": '"http://alpha-auth-keycloak.auth.svc.cluster.local/realms/internal/protocol/openid-connect/token"',
        "oidc_jwks_url": '"http://alpha-auth-keycloak.auth.svc.cluster.local/realms/internal/protocol/openid-connect/certs"',
        "redirect_url": '"https://portal.sunstack.org/oauth2/callback"',
        "cookie_name": '"_sunstack_internal"',
        "cookie_domains": '[".sunstack.org"]',
        "whitelist_domains": '[".sunstack.org"]',
        "cookie_secure": "true",
        "cookie_refresh": '"1m"',
        "cookie_expire": '"12h"',
        "set_xauthrequest": "true",
        "pass_access_token": "false",
        "email_domains": '["*"]',
        "upstreams": '["static://202"]',
        "oidc_email_claim": '"email"',
        "session_store_type": '"redis"',
        "redis_connection_url": '"redis://redis.platform.svc.cluster.local:6379/3"',
    }
    for k, v in expect.items():
        assert _val(cfg, k) == v, k
    assert not re.search(r"^user_id_claim\s*=", cfg, re.MULTILINE)
    routes = re.findall(r'"(.*?)"', re.search(r"skip_auth_routes\s*=\s*\[(.*?)\]", cfg, re.DOTALL).group(1))
    assert routes == _val_routes(_cfg(docs, "alpha-auth-oauth2proxy"))
    assert not any(re.search(p, "/oauth2/auth") for p in routes)
    env = {e["name"]: e.get("value") for e in dep["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert env["OAUTH2_PROXY_OIDC_ISSUER_URL"] == "https://login.sunstack.org/realms/internal"
    assert env["OAUTH2_PROXY_PROVIDER"] == "keycloak-oidc"
    secrets = {e["name"]: e["valueFrom"]["secretKeyRef"]["name"]
               for e in dep["spec"]["template"]["spec"]["containers"][0]["env"] if "valueFrom" in e}
    assert secrets["OAUTH2_PROXY_CLIENT_SECRET"] == "oauth2-proxy-internal"
    assert secrets["OAUTH2_PROXY_COOKIE_SECRET"] == "oauth2-proxy-internal"


def _val_routes(cfg):
    return re.findall(r'"(.*?)"', re.search(r"skip_auth_routes\s*=\s*\[(.*?)\]", cfg, re.DOTALL).group(1))


def test_internal_proxy_ingress():
    docs = _render_auth()
    (ing,) = [d for d in docs if d["kind"] == "Ingress" and d["metadata"]["name"] == "alpha-auth-oauth2proxyinternal"]
    assert ing["spec"]["ingressClassName"] == "nginx"
    (rule,) = ing["spec"]["rules"]
    assert rule["host"] == "portal.sunstack.org"
    (p,) = rule["http"]["paths"]
    assert p["path"] == "/oauth2"


def test_existing_proxy_unchanged():
    docs = _render_auth()
    cfg = _cfg(docs, "alpha-auth-oauth2proxy")
    assert _val(cfg, "cookie_domains") == '["alpha.sunstack.org"]'
    assert _val(cfg, "cookie_refresh") == '"2m"'
    assert _val(cfg, "pass_access_token") == "true"
    assert "cookie_name" not in cfg
    (dep,) = [d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "alpha-auth-oauth2proxy"]
    secrets = {e["name"]: e["valueFrom"]["secretKeyRef"]["name"]
               for e in dep["spec"]["template"]["spec"]["containers"][0]["env"] if "valueFrom" in e}
    assert secrets["OAUTH2_PROXY_CLIENT_SECRET"] == "oauth2-proxy-client-secret"


def test_external_secret_oauth2_proxy_internal():
    docs = [d for d in yaml.safe_load_all((K8S_DIR / "infra/external-secrets/auth.yaml").read_text()) if d]
    (d,) = [d for d in docs if d["metadata"]["name"] == "oauth2-proxy-internal"]
    assert d["metadata"]["namespace"] == "auth"
    assert d["spec"]["target"] == {"name": "oauth2-proxy-internal", "creationPolicy": "Owner"}
    assert d["spec"]["dataFrom"][0]["extract"]["key"] == "auth/oauth2-proxy-internal"


def test_oauth2_proxy_internal_secret_target():
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), "oauth2-proxy-internal-secret"],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    out = res.stdout
    assert "openssl rand -base64 32 | head -c 32" in out
    assert "kv-put.sh auth/oauth2-proxy-internal" in out
    assert "secret/auth/keycloak-internal-clients" in out
    assert "secret/auth/oauth2-proxy-internal" in out
    assert "client-id" in out and "portal" in out


def _auth_netpol_world():
    policies = [d for d in yaml.safe_load_all((K8S_DIR / "infra/network-policies/auth.yaml").read_text()) if d]
    pods = {
        "internal-proxy": ("auth", {"app.kubernetes.io/name": "oauth2proxyinternal"}),
        "proxy": ("auth", {"app.kubernetes.io/name": "oauth2proxy"}),
        "keycloak": ("auth", {"app.kubernetes.io/name": "keycloak", "app.kubernetes.io/component": "keycloak"}),
        "iam": ("portal", {"app.kubernetes.io/name": "iam"}),
        "portal-web": ("portal", {"app.kubernetes.io/name": "portal"}),
        "ingress-nginx": ("ingress-nginx", {"app.kubernetes.io/name": "ingress-nginx", "app.kubernetes.io/component": "controller"}),
    }
    return policies, pods


@pytest.mark.parametrize("src,dst,port,expected", [
    ("iam", "internal-proxy", 4180, True),
    ("ingress-nginx", "internal-proxy", 4180, True),
    ("iam", "keycloak", 8080, True),
    ("iam", "internal-proxy", 9999, False),
    ("portal-web", "internal-proxy", 4180, False),
    ("portal-web", "keycloak", 8080, False),
    ("iam", "proxy", 4180, False),
    ("iam", "keycloak", 7800, False),
])
def test_auth_netpol_portal_flows(src, dst, port, expected):
    policies, pods = _auth_netpol_world()
    assert allowed(policies, pods, "Ingress", dst, src, port) is expected


def test_platform_redis_netpol_admits_internal_proxy():
    docs = _render_chart("platform", "k8s/charts/platform", "platform")
    policies = [d for d in docs if d["kind"] == "NetworkPolicy"]
    (rendered,) = [p for p in policies if p["metadata"]["name"] == "allow-api-redis"]
    pods = {
        "redis": ("platform", {"app.kubernetes.io/name": "redis"}),
        "internal-proxy": ("auth", {"app.kubernetes.io/name": "oauth2proxyinternal"}),
        "proxy": ("auth", {"app.kubernetes.io/name": "oauth2proxy"}),
        "portal-web": ("portal", {"app.kubernetes.io/name": "portal"}),
        "iam": ("portal", {"app.kubernetes.io/name": "iam"}),
    }
    pols = [rendered]
    assert allowed(pols, pods, "Ingress", "redis", "internal-proxy", 6379)
    assert allowed(pols, pods, "Ingress", "redis", "proxy", 6379)
    assert not allowed(pols, pods, "Ingress", "redis", "portal-web", 6379)
    assert not allowed(pols, pods, "Ingress", "redis", "iam", 6379)
    assert not allowed(pols, pods, "Ingress", "redis", "internal-proxy", 5432)


def test_internal_proxy_pod_label_is_alias():
    docs = _render_auth()
    (dep,) = [d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "alpha-auth-oauth2proxyinternal"]
    assert dep["spec"]["template"]["metadata"]["labels"]["app.kubernetes.io/name"] == "oauth2proxyinternal"


def _portal_docs():
    return _render_chart("portal", "k8s/charts/portal", "portal")


def _by(docs, kind, name):
    (d,) = [d for d in docs if d["kind"] == kind and d["metadata"]["name"] == name]
    return d


def _make_n_args(target, *args):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target, *args],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout


def test_portal_namespace_declared():
    names = {d["metadata"]["name"] for d in yaml.safe_load_all((K8S_DIR / "infra/namespaces.yaml").read_text()) if d}
    assert "portal" in names
    assert "$(NS_PORTAL)" in (K8S_DIR / "Makefile").read_text().split("setup-infra:")[1].split("setup-registry-secret:")[0]
    assert "regcred" in _make_n_args("setup-registry-secret") and "portal" in _make_n_args("setup-registry-secret")


def test_portal_chart_workloads():
    docs = _portal_docs()
    iam = _by(docs, "Deployment", "iam")
    web = _by(docs, "Deployment", "portal")
    assert iam["metadata"]["namespace"] == web["metadata"]["namespace"] == "portal"
    assert iam["spec"]["replicas"] == 2 and web["spec"]["replicas"] == 1
    assert iam["spec"]["template"]["metadata"]["labels"]["app.kubernetes.io/name"] == "iam"
    assert web["spec"]["template"]["metadata"]["labels"]["app.kubernetes.io/name"] == "portal"
    c = iam["spec"]["template"]["spec"]["containers"][0]
    assert c["image"].startswith("192.168.145.90:5000/alpha-platform/iam:")
    assert c["ports"][0]["containerPort"] == 8000
    assert c["readinessProbe"]["httpGet"]["path"] == "/healthz"
    assert c["livenessProbe"]["httpGet"]["path"] == "/healthz"
    assert c["resources"]["requests"] and c["resources"]["limits"]
    w = web["spec"]["template"]["spec"]["containers"][0]
    assert w["image"].startswith("192.168.145.90:5000/alpha-platform/portal:")
    assert w["ports"][0]["containerPort"] == 3000
    for dep in (iam, web):
        assert dep["spec"]["template"]["spec"]["imagePullSecrets"] == [{"name": "regcred"}]
    assert _by(docs, "Service", "iam")["spec"]["ports"][0]["port"] == 8000
    assert _by(docs, "Service", "portal")["spec"]["ports"][0]["port"] == 3000


def test_portal_chart_has_no_rbac_ci_cannot_create():
    docs = _portal_docs()
    assert not [d for d in docs if d["kind"] in {"Role", "RoleBinding", "ClusterRole", "ClusterRoleBinding"}]
    assert _by(docs, "ServiceAccount", "iam")["metadata"]["namespace"] == "portal"
    assert _by(docs, "Deployment", "iam")["spec"]["template"]["spec"]["serviceAccountName"] == "iam"


def test_portal_health_rbac_in_infra_read_only():
    docs = [d for d in yaml.safe_load_all((K8S_DIR / "infra/portal/iam-health-rbac.yaml").read_text()) if d]
    roles = [d for d in docs if d["kind"] == "Role"]
    bindings = [d for d in docs if d["kind"] == "RoleBinding"]
    expected = {"airflow", "data", "monitoring", "superset", "vault", "auth"}
    assert {r["metadata"]["namespace"] for r in roles} == expected
    assert {b["metadata"]["namespace"] for b in bindings} == expected
    for r in roles:
        assert r["rules"] == [
            {"apiGroups": ["apps"], "resources": ["deployments", "statefulsets"], "verbs": ["get", "list"]}
        ]
    for b in bindings:
        assert b["subjects"] == [{"kind": "ServiceAccount", "name": "iam", "namespace": "portal"}]
    assert not [d for d in docs if d["kind"] not in {"Role", "RoleBinding"}]


def test_portal_iam_env_and_secret():
    docs = _portal_docs()
    c = _by(docs, "Deployment", "iam")["spec"]["template"]["spec"]["containers"][0]
    assert "command" not in c and "args" not in c
    df = (REPO_ROOT / "apps/iam/Dockerfile").read_text()
    assert 'CMD ["uvicorn", "--factory", "iam.main:app_factory", "--host", "0.0.0.0", "--port", "8000"]' in df
    refs = {list(e)[0]: e[list(e)[0]]["name"] for e in c["envFrom"]}
    assert refs == {"secretRef": "iam-secret", "configMapRef": "iam-config"}
    cm = _by(docs, "ConfigMap", "iam-config")["data"]
    assert cm["IAM_KEYCLOAK_BASE_URL"] == "http://alpha-auth-keycloak.auth.svc.cluster.local"
    assert cm["IAM_OAUTH2_AUTH_URL"] == "http://alpha-auth-oauth2proxyinternal.auth.svc.cluster.local:4180/oauth2/auth"
    assert not any("SECRET" in k or "DATABASE" in k for k in cm)
    es = _by(docs, "ExternalSecret", "iam-secret")
    assert es["metadata"]["namespace"] == "portal"
    assert es["spec"]["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}
    assert es["spec"]["target"] == {"name": "iam-secret", "creationPolicy": "Owner"}
    assert es["spec"]["dataFrom"][0]["extract"]["key"] == "portal/iam-secret"


AUTH_HEADERS = "X-Auth-Request-User,X-Auth-Request-Email,X-Auth-Request-Preferred-Username,X-Auth-Request-Groups"
AUTH_URL = "http://iam.portal.svc.cluster.local:8000/authn"
SIGNIN = "https://portal.sunstack.org/oauth2/start?rd=$scheme://$host$escaped_request_uri"


def _portal_ingress_by_path():
    docs = _portal_docs()
    out = {}
    for d in docs:
        if d["kind"] != "Ingress":
            continue
        (rule,) = d["spec"]["rules"]
        assert rule["host"] == "portal.sunstack.org"
        for p in rule["http"]["paths"]:
            assert p["path"] not in out, "ingress-nginx webhook từ chối trùng host+path"
            out[p["path"]] = (d, p)
    return out


def test_portal_ingress_paths_and_authz():
    by_path = _portal_ingress_by_path()
    assert set(by_path) == {"/", "/api/iam"}
    for path, (d, p) in by_path.items():
        assert d["spec"]["ingressClassName"] == "nginx"
        a = d["metadata"]["annotations"]
        assert a["nginx.ingress.kubernetes.io/auth-url"] == AUTH_URL
        assert a["nginx.ingress.kubernetes.io/auth-signin"] == SIGNIN
        assert not [k for k in a if "auth-cache" in k]
    d, p = by_path["/api/iam"]
    assert d["metadata"]["annotations"]["nginx.ingress.kubernetes.io/auth-response-headers"] == AUTH_HEADERS
    assert p["backend"]["service"] == {"name": "iam", "port": {"number": 8000}}
    assert by_path["/"][1]["backend"]["service"] == {"name": "portal", "port": {"number": 3000}}
    assert by_path["/"][1]["pathType"] == "Prefix" and p["pathType"] == "Prefix"


def test_portal_netpol_only_ingress_nginx():
    docs = _portal_docs()
    policies = [d for d in docs if d["kind"] == "NetworkPolicy"]
    (deny,) = [p for p in policies if p["metadata"]["name"] == "default-deny"]
    assert deny["spec"]["podSelector"] == {} and deny["spec"]["policyTypes"] == ["Ingress"]
    assert all(p["spec"]["policyTypes"] == ["Ingress"] for p in policies)
    pods = {
        "ingress-nginx": ("ingress-nginx", {"app.kubernetes.io/name": "ingress-nginx", "app.kubernetes.io/component": "controller"}),
        "iam": ("portal", {"app.kubernetes.io/name": "iam"}),
        "portal-web": ("portal", {"app.kubernetes.io/name": "portal"}),
        "other-portal-pod": ("portal", {"app.kubernetes.io/name": "portal"}),
        "api": ("platform", {"app.kubernetes.io/name": "api"}),
        "internal-proxy": ("auth", {"app.kubernetes.io/name": "oauth2proxyinternal"}),
    }
    assert allowed(policies, pods, "Ingress", "iam", "ingress-nginx", 8000)
    assert allowed(policies, pods, "Ingress", "portal-web", "ingress-nginx", 3000)
    assert not allowed(policies, pods, "Ingress", "iam", "ingress-nginx", 3000)
    assert not allowed(policies, pods, "Ingress", "portal-web", "ingress-nginx", 8000)
    for src in ("api", "internal-proxy", "portal-web"):
        assert not allowed(policies, pods, "Ingress", "iam", src, 8000), src
    assert not allowed(policies, pods, "Ingress", "portal-web", "api", 3000)


def test_platform_db_netpol_admits_iam_pods_only():
    docs = _render_chart("platform", "k8s/charts/platform", "platform")
    (rendered,) = [d for d in docs if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] == "allow-api-db"]
    pods = {
        "postgres": ("platform", {"app.kubernetes.io/name": "postgres"}),
        "iam": ("portal", {"app.kubernetes.io/name": "iam"}),
        "portal-web": ("portal", {"app.kubernetes.io/name": "portal"}),
    }
    assert allowed([rendered], pods, "Ingress", "postgres", "iam", 5432)
    assert not allowed([rendered], pods, "Ingress", "postgres", "portal-web", 5432)
    assert not allowed([rendered], pods, "Ingress", "postgres", "iam", 5433)


def test_login_ingress_whitelist():
    docs = [d for d in yaml.safe_load_all((K8S_DIR / "infra/ingress/auth.yaml").read_text()) if d]
    (ing,) = [d for d in docs if d["metadata"]["name"] == "keycloak-login-ingress"]
    assert ing["metadata"]["namespace"] == "auth" and ing["spec"]["ingressClassName"] == "nginx"
    (rule,) = ing["spec"]["rules"]
    assert rule["host"] == "login.sunstack.org"
    assert {(p["path"], p["pathType"]) for p in rule["http"]["paths"]} == {
        ("/realms/internal/", "Prefix"), ("/resources/", "Prefix")}
    assert all(p["backend"]["service"] == {"name": "alpha-auth-keycloak", "port": {"number": 80}}
               for p in rule["http"]["paths"])
    assert "nginx.ingress.kubernetes.io/auth-url" not in (ing["metadata"].get("annotations") or {})


def test_hosts_has_portal_and_login():
    names = {line.split("#", 1)[0].split()[1] for line in (K8S_DIR / "hosts").read_text().splitlines()
             if line.split("#", 1)[0].strip()}
    assert {"portal.sunstack.org", "login.sunstack.org"} <= names


def test_portal_makefile_targets():
    out = _make_n_args("docker-build-portal", "TAG=t1")
    assert "alpha-platform/iam:t1" in out and "apps/iam/Dockerfile" in out
    assert "alpha-platform/portal:t1" in out
    out = _make_n_args("docker-push-portal", "TAG=t1")
    assert "alpha-platform/iam:t1" in out and "alpha-platform/portal:t1" in out
    assert "helm lint" in _make_n_args("lint-portal")
    for t in ("deploy-portal", "upgrade-portal"):
        out = _make_n_args(t, "TAG=t1")
        assert "--set iam.image.tag=t1" in out and "--set portal.image.tag=t1" in out, t
        assert "--namespace portal" in out
    out = _make_n_args("iam-bootstrap", "ADMIN_USERNAME=x", "ADMIN_EMAIL=y")
    assert "python -m iam.bootstrap" in out and "deploy/iam" in out
    assert "--username 'x'" in out and "--email 'y'" in out
    res = subprocess.run(["make", "-C", str(K8S_DIR), "iam-bootstrap"], capture_output=True, text=True)
    assert res.returncode != 0


def test_iam_secret_target_never_prints_and_distinguishes_missing():
    out = _make_n_args("iam-secret")
    assert "kv-put.sh portal/iam-secret" in out
    assert "postgres-secret" in out and "POSTGRES_PASSWORD" in out
    assert "secret/auth/keycloak-internal-clients" in out and "IAM_ADMIN_CLIENT_SECRET" in out
    assert "No value found" in out
    assert "alpha_app" in out and "postgres-service.platform.svc.cluster.local" in out
    assert "IAM_DATABASE_URL" in out and "IAM_KEYCLOAK_CLIENT_SECRET" in out


INGRESS_DIR = K8S_DIR / "infra" / "ingress"
_AUTH = "nginx.ingress.kubernetes.io/"
GATED = {
    "airflow.sunstack.org": "airflow:Access",
    "flower.sunstack.org": "flower:Access",
    "minio.sunstack.org": "minio:Access",
    "spark.sunstack.org": "spark:Access",
    "trino.sunstack.org": "trino:Access",
    "grafana.sunstack.org": "grafana:Access",
    "vault.sunstack.org": "vault:Access",
    "keycloak.sunstack.org": "keycloak:Admin",
    "rancher.sunstack.org": "rancher:Access",
}


def _all_ingresses():
    out = {}
    for f in sorted(INGRESS_DIR.glob("*.yaml")):
        for d in yaml.safe_load_all(f.read_text()):
            if d and d.get("kind") == "Ingress":
                for rule in d["spec"]["rules"]:
                    out.setdefault(rule["host"], []).append((f.name, d))
    return out


def test_internal_ingresses_ask_authz_with_matching_action():
    ings = _all_ingresses()
    for host, action in GATED.items():
        ((_, d),) = ings[host]
        a = d["metadata"].get("annotations") or {}
        assert a[_AUTH + "auth-url"] == f"http://iam.portal.svc.cluster.local:8000/authz?action={action}", host
        assert a[_AUTH + "auth-signin"] == (
            "https://portal.sunstack.org/gate?rd=$scheme://$host$escaped_request_uri"), host
        assert a[_AUTH + "auth-cache-key"] == "$http_cookie$host", host
        assert a[_AUTH + "auth-cache-duration"] == "200 202 30s", host
        assert a[_AUTH + "auth-response-headers"] == "X-Auth-Request-User,X-Auth-Request-Email", host


def test_login_and_public_signin_unchanged():
    ings = _all_ingresses()
    for host in ("login.sunstack.org", "auth.sunstack.org"):
        for _, d in ings[host]:
            assert _AUTH + "auth-signin" not in (d["metadata"].get("annotations") or {}), host


def test_auth_cache_key_never_single_cookie_variable():
    for f in sorted(INGRESS_DIR.glob("*.yaml")):
        for d in yaml.safe_load_all(f.read_text()):
            if d and d.get("kind") == "Ingress":
                key = (d["metadata"].get("annotations") or {}).get(_AUTH + "auth-cache-key")
                assert key in (None, "$http_cookie$host"), (f.name, key)


def test_no_basic_auth_left():
    for host, entries in _all_ingresses().items():
        for fname, d in entries:
            a = d["metadata"].get("annotations") or {}
            for k in ("auth-type", "auth-secret", "auth-realm"):
                assert _AUTH + k not in a, (fname, host, k)


def test_public_and_login_not_gated():
    ings = _all_ingresses()
    for host in ("auth.sunstack.org", "login.sunstack.org"):
        for _, d in ings[host]:
            a = d["metadata"].get("annotations") or {}
            assert not [k for k in a if "auth-" in k], (host, a)


def test_basic_auth_rollback_path_kept():
    mk = (K8S_DIR / "Makefile").read_text()
    assert "ingress-auth-secret" in mk
    assert "alpha-ui-basic-auth" in "".join(p.read_text() for p in (K8S_DIR / "infra").rglob("*.yaml"))


def test_admin_service_client_removed():
    realm = json.loads((REPO_ROOT / "infra/keycloak/realm-data-platform.json").read_text())
    assert "alpha-admin-service" not in [c["clientId"] for c in realm["clients"]]


def test_internal_realm_no_self_service_reset():
    assert _realm()["resetPasswordAllowed"] is False


def test_internal_proxy_cookie_samesite_lax():
    cfg = _cfg(_render_auth(), "alpha-auth-oauth2proxyinternal")
    assert _val(cfg, "cookie_samesite") == '"lax"'


def test_internal_proxy_claim_citation_not_in_gitignored_file():
    text = (K8S_DIR / "charts/auth/values.yaml").read_text()
    assert ".superpowers/" not in text


def test_keycloak_internal_secrets_only_missing_means_generate():
    out = _make_n_args("keycloak-internal-secrets")
    assert "No value found" in out
    assert "EXISTS" in out and "MISSING" in out
    assert ">/dev/null 2>&1' </dev/null; then" not in out


def _fake_bin(tmp_path, name, script):
    p = tmp_path / name
    p.write_text("#!/bin/sh\n" + script)
    p.chmod(0o755)
    return p


@pytest.mark.parametrize(
    "vault_out,rc,generated",
    [("EXISTS", 0, False), ("MISSING", 0, True), ("", 1, False)],
)
def test_keycloak_internal_secrets_behaviour(tmp_path, vault_out, rc, generated):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    infra = tmp_path / "infra"
    (infra / "vault").mkdir(parents=True)
    _fake_bin(infra / "vault", "vault-exec.sh",
              f'[ "{rc}" = "0" ] || {{ echo "permission denied" >&2; exit 1; }}\necho {vault_out}\n')
    _fake_bin(infra / "vault", "kv-put.sh", f'cat > "{tmp_path}/put.json"\necho "$1" > "{tmp_path}/put.path"\n')
    res = subprocess.run(["make", "-C", str(K8S_DIR), "keycloak-internal-secrets", f"INFRA_DIR={infra}"],
                         capture_output=True, text=True)
    assert (res.returncode == 0) is (rc == 0), res.stderr
    assert (tmp_path / "put.json").exists() is generated
    if generated:
        assert set(json.loads((tmp_path / "put.json").read_text())) == {"PORTAL_CLIENT_SECRET", "IAM_ADMIN_CLIENT_SECRET"}
        assert (tmp_path / "put.path").read_text().strip() == "auth/keycloak-internal-clients"


def test_apply_external_secrets_auth_waits_for_internal_secrets():
    out = _make_n_args("apply-external-secrets-auth")
    assert "wait --for=condition=Ready externalsecret keycloak-smtp -n auth --timeout=120s" in out
    for name in ("keycloak-internal-clients", "oauth2-proxy-internal"):
        assert f"wait --for=condition=Ready externalsecret {name} -n auth --timeout=120s" in out


def test_deploy_ingress_runs_iam_preflight_first():
    out = _make_n_args("deploy-ingress")
    pre = out.index("rollout status deploy/iam")
    assert pre < out.index("ingress/airflow.yaml")
    assert "/authz?action=portal:Access" in out
    assert "/authn" in out
    assert "401" in out


def _run_preflight(tmp_path, kubectl_script, ingress_annotation=True):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    infra = tmp_path / "infra"
    (infra / "ingress").mkdir(parents=True)
    ann = "    nginx.ingress.kubernetes.io/auth-url: http://iam.portal.svc.cluster.local:8000/authz\n" if ingress_annotation else ""
    (infra / "ingress" / "x.yaml").write_text("metadata:\n  annotations:\n" + ann)
    kubectl = _fake_bin(tmp_path, "kubectl", kubectl_script)
    return subprocess.run(["make", "-C", str(K8S_DIR), "iam-preflight", f"INFRA_DIR={infra}", f"KUBECTL={kubectl}"],
                          capture_output=True, text=True)


def test_iam_preflight_ok_on_401(tmp_path):
    res = _run_preflight(tmp_path, 'case "$*" in *rollout*) exit 0;; *exec*) echo 401;; esac\n')
    assert res.returncode == 0, res.stderr


def test_iam_preflight_fails_when_authn_missing(tmp_path):
    script = 'case "$*" in *rollout*) exit 0;; *authn*) echo 404;; *exec*) echo 401;; esac\n'
    res = _run_preflight(tmp_path, script)
    assert res.returncode != 0
    assert "/authn" in res.stderr


@pytest.mark.parametrize(
    "script",
    [
        'case "$*" in *rollout*) exit 1;; *exec*) echo 401;; esac\n',
        'case "$*" in *rollout*) exit 0;; *exec*) echo 500;; esac\n',
        'case "$*" in *rollout*) exit 0;; *exec*) echo 202;; esac\n',
        'case "$*" in *rollout*) exit 0;; *exec*) exit 1;; esac\n',
    ],
)
def test_iam_preflight_fails_when_iam_unhealthy(tmp_path, script):
    res = _run_preflight(tmp_path, script)
    assert res.returncode != 0
    assert "iam-preflight" in res.stderr


def _run_preflight_with_action(tmp_path, kubectl_script, action):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    infra = tmp_path / "infra"
    (infra / "ingress").mkdir(parents=True)
    (infra / "ingress" / "x.yaml").write_text(
        "metadata:\n  annotations:\n"
        f'    nginx.ingress.kubernetes.io/auth-url: "http://iam.portal.svc.cluster.local:8000/authz?action={action}"\n')
    kubectl = _fake_bin(tmp_path, "kubectl", kubectl_script)
    return subprocess.run(["make", "-C", str(K8S_DIR), "iam-preflight", f"INFRA_DIR={infra}", f"KUBECTL={kubectl}"],
                          capture_output=True, text=True)


def test_iam_preflight_fails_when_ingress_action_unknown_to_iam(tmp_path):
    script = 'case "$*" in *rollout*) exit 0;; *rancher:Access*) echo 500;; *exec*) echo 401;; esac\n'
    res = _run_preflight_with_action(tmp_path, script, "rancher:Access")
    assert res.returncode != 0
    assert "rancher:Access" in res.stderr


def test_iam_preflight_ok_when_ingress_actions_known(tmp_path):
    script = 'case "$*" in *rollout*) exit 0;; *exec*) echo 401;; esac\n'
    res = _run_preflight_with_action(tmp_path, script, "rancher:Access")
    assert res.returncode == 0, res.stderr


def test_iam_preflight_skipped_after_rollback(tmp_path):
    res = _run_preflight(tmp_path, "exit 1\n", ingress_annotation=False)
    assert res.returncode == 0, res.stderr


def test_portal_client_has_audience_mapper():
    mappers = _client("portal")["protocolMappers"]
    (aud,) = [m for m in mappers if m["protocolMapper"] == "oidc-audience-mapper"]
    assert aud["config"]["included.client.audience"] == "portal"
    assert aud["config"]["access.token.claim"] == "true"
