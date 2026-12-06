import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
VAULT_PATH = "auth/keycloak-service-clients"
SECRET_KEYS = ("GRAFANA_CLIENT_SECRET", "MINIO_CLIENT_SECRET", "VAULT_CLIENT_SECRET",
               "SUPERSET_CLIENT_SECRET")


def _docs(rel):
    return [d for d in yaml.safe_load_all((K8S_DIR / rel).read_text()) if d]


def _make_n(target):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout


def test_external_secret_keycloak_service_clients_auth():
    (d,) = [d for d in _docs("infra/external-secrets/auth.yaml") if d["metadata"]["name"] == "keycloak-service-clients"]
    assert d["metadata"]["namespace"] == "auth"
    assert d["spec"]["target"] == {"name": "keycloak-service-clients", "creationPolicy": "Owner"}
    assert d["spec"]["dataFrom"][0]["extract"]["key"] == VAULT_PATH


def test_external_secret_grafana_oidc():
    (d,) = [d for d in _docs("infra/external-secrets/service-oidc.yaml") if d["metadata"]["name"] == "grafana-oidc"]
    assert d["metadata"]["namespace"] == "monitoring"
    assert d["spec"]["target"]["name"] == "grafana-oidc"
    assert d["spec"]["data"] == [
        {"secretKey": "GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET",
         "remoteRef": {"key": VAULT_PATH, "property": "GRAFANA_CLIENT_SECRET"}}]


def test_external_secret_minio_oidc():
    (d,) = [d for d in _docs("infra/external-secrets/service-oidc.yaml") if d["metadata"]["name"] == "minio-oidc"]
    assert d["metadata"]["namespace"] == "data"
    assert d["spec"]["target"]["name"] == "minio-oidc"
    assert d["spec"]["data"] == [
        {"secretKey": "MINIO_CLIENT_SECRET",
         "remoteRef": {"key": VAULT_PATH, "property": "MINIO_CLIENT_SECRET"}}]


def test_config_cli_gets_service_client_secrets():
    values = yaml.safe_load((K8S_DIR / "charts/auth/values.yaml").read_text())
    by_name = {e["name"]: e for e in values["keycloak"]["keycloakConfigCli"]["extraEnvVars"]}
    for name in SECRET_KEYS:
        ref = by_name[name]["valueFrom"]["secretKeyRef"]
        assert ref == {"name": "keycloak-service-clients", "key": name}


def test_superset_client_secret_target():
    out = _make_n("superset-client-secret")
    assert "vault kv get -format=json secret/auth/keycloak-service-clients" in out
    assert "No value found" in out
    assert "keycloak-service-secrets" in out
    assert "vault kv patch secret/auth/keycloak-service-clients SUPERSET_CLIENT_SECRET=" in out
    assert "kv-put.sh" not in out
    assert "kv put" not in out
    for old in SECRET_KEYS[:3]:
        assert old not in out
    assert not re.search(r'echo "\$\w*secret', out)
    assert out.count("openssl rand -hex 24") == 1
    snippets = re.findall(r"vault-exec\.sh '([^']*)'", out)
    assert snippets and not any("openssl" in sn for sn in snippets)
    (patch,) = [sn for sn in snippets if "kv patch" in sn]
    assert "SUPERSET_CLIENT_SECRET=-" in patch
    assert "${#superset_secret}" in out and '""|*[!0-9a-f]*' in out


def _run_superset_target(tmp_path, kv_state, openssl_stub=None):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    patch_log, patch_stdin = tmp_path / "patch_argv.log", tmp_path / "patch_stdin.log"
    vault = bindir / "vault"
    vault.write_text(f"""#!/bin/sh
if [ "$1 $2" = "kv get" ]; then
  case "{kv_state}" in
    NOPATH) echo "No value found at secret/data/auth/keycloak-service-clients" >&2; exit 2;;
    HAS) echo '{{"data":{{"data":{{"GRAFANA_CLIENT_SECRET":"x","MINIO_CLIENT_SECRET":"x","VAULT_CLIENT_SECRET":"x","SUPERSET_CLIENT_SECRET":"x"}}}}}}';;
    *) echo '{{"data":{{"data":{{"GRAFANA_CLIENT_SECRET":"x","MINIO_CLIENT_SECRET":"x","VAULT_CLIENT_SECRET":"x"}}}}}}';;
  esac
  exit 0
fi
if [ "$1 $2" = "kv patch" ]; then
  echo "$@" >> {patch_log}
  cat >> {patch_stdin}
  exit 0
fi
exit 9
""")
    vault.chmod(0o755)
    if openssl_stub is not None:
        ssl = bindir / "openssl"
        ssl.write_text(f"#!/bin/sh\n{openssl_stub}\n")
        ssl.chmod(0o755)
    kubectl = tmp_path / "kubectl"
    kubectl.write_text("#!/bin/sh\nwhile [ \"$1\" != \"--\" ]; do shift; done; shift\nexec \"$@\"\n")
    kubectl.chmod(0o755)
    init = tmp_path / "init.json"
    init.write_text('{"root_token": "dummy-root-token"}')
    env = {"PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(tmp_path)}
    res = subprocess.run(["make", "-C", str(K8S_DIR), "superset-client-secret", f"KUBECTL={kubectl}",
                          f"VAULT_INIT_FILE={init}"], cwd=REPO_ROOT, capture_output=True, text=True, env=env)
    return res, patch_log, patch_stdin


def test_superset_client_secret_patches_48_hex_via_stdin(tmp_path):
    res, patch_log, patch_stdin = _run_superset_target(tmp_path, "MISSING")
    assert res.returncode == 0, res.stderr
    value = patch_stdin.read_text()
    assert re.fullmatch(r"[0-9a-f]{48}", value)
    argv = patch_log.read_text()
    assert argv.strip() == "kv patch secret/auth/keycloak-service-clients SUPERSET_CLIENT_SECRET=-"
    assert value not in argv and value not in res.stdout and value not in res.stderr
    for old in SECRET_KEYS[:3]:
        assert old not in argv


def test_superset_client_secret_empty_openssl_fails_loudly(tmp_path):
    res, patch_log, _ = _run_superset_target(tmp_path, "MISSING", openssl_stub="exit 0")
    assert res.returncode != 0
    assert not patch_log.exists()


def test_superset_client_secret_keeps_existing(tmp_path):
    res, patch_log, _ = _run_superset_target(tmp_path, "HAS")
    assert res.returncode == 0 and not patch_log.exists()


def test_superset_client_secret_errors_on_missing_path(tmp_path):
    res, patch_log, _ = _run_superset_target(tmp_path, "NOPATH")
    assert res.returncode != 0 and "keycloak-service-secrets" in res.stderr and not patch_log.exists()


def test_apply_external_secrets_auth_waits_for_service_clients():
    assert "externalsecret keycloak-service-clients" in _make_n("apply-external-secrets-auth")


def test_keycloak_service_secrets_target():
    out = _make_n("keycloak-service-secrets")
    assert "secret/auth/keycloak-service-clients" in out
    assert "No value found" in out
    assert "kv-put.sh auth/keycloak-service-clients" in out
    for name in SECRET_KEYS[:3]:
        assert name in out
    assert out.count("openssl rand -hex 24") == 3
    assert "SUPERSET_CLIENT_SECRET" not in out
    assert not re.search(r'echo "\$\w*secret', out)


def test_apply_external_secrets_service_oidc_target():
    out = _make_n("apply-external-secrets-service-oidc")
    assert "service-oidc.yaml" in out
    assert "externalsecret grafana-oidc -n monitoring" in out
    assert "externalsecret minio-oidc -n data" in out


def test_service_oidc_not_in_default_deploy_paths():
    for target in ("apply-external-secrets", "apply-external-secrets-monitoring"):
        assert "service-oidc.yaml" not in _make_n(target)


import json  # noqa: E402

REALM = REPO_ROOT / "infra/keycloak/realm-internal.json"
SERVICE_GROUPS = ["grafana-viewer", "grafana-editor", "grafana-admin", "minio-readonly", "minio-readwrite",
                  "minio-admin", "vault-reader", "vault-admin",
                  "superset-viewer", "superset-editor", "superset-admin"]
MINIO_POLICY_BY_GROUP = {"minio-readonly": ["minio-readonly"], "minio-readwrite": ["minio-readwrite"],
                         "minio-admin": ["consoleAdmin"]}
CLIENT_TABLE = {
    "grafana": {"redirectUris": ["https://grafana.sunstack.org/login/generic_oauth"],
                "attributes": {"post.logout.redirect.uris": "https://grafana.sunstack.org/login",
                               "pkce.code.challenge.method": "S256"}},
    "minio": {"redirectUris": ["https://minio.sunstack.org/oauth_callback"], "attributes": {}},
    "vault": {"redirectUris": ["https://vault.sunstack.org/ui/vault/auth/oidc/oidc/callback",
                               "http://localhost:8250/oidc/callback"], "attributes": {}},
    "superset": {"redirectUris": ["https://superset.sunstack.org/oauth-authorized/keycloak"],
                 "attributes": {"post.logout.redirect.uris": "https://superset.sunstack.org/login/",
                                "pkce.code.challenge.method": "S256"}},
}


def _realm():
    return json.loads(REALM.read_text())


def _client(cid):
    (c,) = [c for c in _realm()["clients"] if c["clientId"] == cid]
    return c


def _mapper(cid, name):
    return [m for m in _client(cid)["protocolMappers"] if m["name"] == name]


@pytest.mark.parametrize("cid", list(CLIENT_TABLE))
def test_service_clients_basic(cid):
    c = _client(cid)
    assert c["publicClient"] is False
    assert c["standardFlowEnabled"] is True
    assert c["directAccessGrantsEnabled"] is False
    assert c["serviceAccountsEnabled"] is False
    assert c["implicitFlowEnabled"] is False
    assert c["secret"] == f"$(env:{cid.upper()}_CLIENT_SECRET)"
    assert c["redirectUris"] == CLIENT_TABLE[cid]["redirectUris"]
    assert c["attributes"] == CLIENT_TABLE[cid]["attributes"]
    assert c["defaultClientScopes"] == ["basic", "profile", "email"]
    assert not c.get("authorizationServicesEnabled")


@pytest.mark.parametrize("cid", ["grafana", "vault", "superset"])
def test_groups_mapper_grafana_vault(cid):
    (m,) = _mapper(cid, "groups")
    assert m["protocolMapper"] == "oidc-group-membership-mapper"
    assert m["config"] == {"claim.name": "groups", "full.path": "false", "id.token.claim": "true",
                           "access.token.claim": "true", "userinfo.token.claim": "true"}


def test_minio_policy_mapper():
    (m,) = _mapper("minio", "minio_policy")
    assert m["protocolMapper"] == "oidc-usermodel-attribute-mapper"
    assert m["config"] == {"user.attribute": "minio_policy", "claim.name": "minio_policy",
                           "jsonType.label": "String", "multivalued": "true", "aggregate.attrs": "true",
                           "id.token.claim": "true", "access.token.claim": "true", "userinfo.token.claim": "true"}
    assert _mapper("minio", "groups") == []


def test_service_groups_declared():
    names = {g["name"] for g in _realm()["groups"]}
    assert set(SERVICE_GROUPS) <= names
    assert {"airflow-users", "airflow-viewer", "airflow-admin"} <= names


def test_minio_policy_attributes_only_on_minio_groups():
    for g in _realm()["groups"]:
        attrs = g.get("attributes", {})
        if g["name"] in MINIO_POLICY_BY_GROUP:
            assert attrs == {"minio_policy": MINIO_POLICY_BY_GROUP[g["name"]]}
        else:
            assert "minio_policy" not in attrs, g["name"]


def test_client_descriptions_fit_keycloak_column():
    for cid in CLIENT_TABLE:
        assert len(_client(cid)["description"]) <= 255


import configparser  # noqa: E402

HOST_ALIASES = [{"ip": "10.105.71.187", "hostnames": ["login.sunstack.org"]}]
OIDC = "https://login.sunstack.org/realms/internal/protocol/openid-connect"
MONITORING_CHART = K8S_DIR / "charts/kube-prometheus-stack"
MONITORING_VALUES = MONITORING_CHART / "values-override.yaml"


def _render_monitoring():
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    res = subprocess.run(["helm", "template", "alpha-monitoring", str(MONITORING_CHART), "-n", "monitoring",
                          "-f", str(MONITORING_VALUES)], cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def _grafana_ini():
    for d in _render_monitoring():
        if d["kind"] == "ConfigMap" and d["metadata"]["name"] == "alpha-monitoring-grafana":
            return d["data"]["grafana.ini"]
    raise AssertionError("ConfigMap alpha-monitoring-grafana không có")


def _grafana_deploy():
    (d,) = [d for d in _render_monitoring()
            if d["kind"] == "Deployment" and d["metadata"]["name"] == "alpha-monitoring-grafana"]
    return d["spec"]["template"]["spec"]


def _ini(text):
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.read_string(text)
    return cp


def test_grafana_generic_oauth_ini():
    text = _grafana_ini()
    cp = _ini(text)
    oa = cp["auth.generic_oauth"]
    assert oa["enabled"] == "true"
    assert oa["name"] == "Keycloak"
    assert oa["client_id"] == "grafana"
    assert oa["scopes"] == "openid profile email"
    assert oa["auth_url"] == f"{OIDC}/auth"
    assert oa["token_url"] == f"{OIDC}/token"
    assert oa["api_url"] == f"{OIDC}/userinfo"
    assert oa["signout_redirect_url"] == (
        f"{OIDC}/logout?client_id=grafana&post_logout_redirect_uri=https%3A%2F%2Fgrafana.sunstack.org%2Flogin")
    assert oa["groups_attribute_path"] == "groups"
    assert oa["role_attribute_path"] == (
        "contains(groups[*], 'grafana-admin') && 'Admin' || contains(groups[*], 'grafana-editor') && 'Editor' "
        "|| contains(groups[*], 'grafana-viewer') && 'Viewer'")
    assert oa["role_attribute_strict"] == "true"
    assert oa["allow_assign_grafana_admin"] == "false"
    assert oa["allow_sign_up"] == "true"
    assert oa["use_pkce"] == "true"
    assert cp["auth"]["oauth_auto_login"] == "true"
    assert "client_secret" not in oa
    assert not re.search(r"^\s*client_secret\s*=", text, re.M)
    assert cp["server"]["root_url"] == "https://grafana.sunstack.org"
    assert cp["analytics"]["reporting_enabled"] == "false"


def test_grafana_no_fallback_role():
    text = _grafana_ini()
    oa = _ini(text)["auth.generic_oauth"]
    for branch in oa["role_attribute_path"].split("||"):
        assert branch.strip().startswith("contains(groups[*], 'grafana-"), branch
    assert "auto_assign_org_role" not in text
    assert not re.search(r"skip_org_role_sync\s*=\s*true", text)


def test_grafana_client_secret_from_secret():
    (c,) = [c for c in _grafana_deploy()["containers"] if c["name"] == "grafana"]
    (e,) = [e for e in c["env"] if e["name"] == "GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET"]
    assert e["valueFrom"]["secretKeyRef"] == {"name": "grafana-oidc",
                                              "key": "GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET"}


def test_grafana_host_alias():
    assert _grafana_deploy()["hostAliases"] == HOST_ALIASES


def test_grafana_break_glass_admin_kept():
    values = yaml.safe_load(MONITORING_VALUES.read_text())
    assert values["grafana"]["admin"]["existingSecret"] == "grafana-admin"
    assert "disable_login_form" not in _grafana_ini()


DATA_VALUES = K8S_DIR / "charts/data/values.yaml"


def _render_data():
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    res = subprocess.run(["helm", "template", "alpha-data", "k8s/charts/data", "-n", "data"],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def _minio_pod_spec(docs):
    (d,) = [d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "alpha-data-minio"]
    return d["spec"]["template"]["spec"]


def test_minio_oidc_env():
    (c,) = [c for c in _minio_pod_spec(_render_data())["containers"] if c["name"] == "minio"]
    env = {e["name"]: e for e in c["env"]}
    assert env["MINIO_IDENTITY_OPENID_CONFIG_URL"]["value"] == (
        "https://login.sunstack.org/realms/internal/.well-known/openid-configuration")
    assert env["MINIO_IDENTITY_OPENID_CLIENT_ID"]["value"] == "minio"
    assert env["MINIO_IDENTITY_OPENID_CLIENT_SECRET"]["valueFrom"]["secretKeyRef"] == {
        "name": "minio-oidc", "key": "MINIO_CLIENT_SECRET"}
    assert env["MINIO_IDENTITY_OPENID_CLAIM_NAME"]["value"] == "minio_policy"
    assert env["MINIO_IDENTITY_OPENID_SCOPES"]["value"] == "openid"
    assert env["MINIO_IDENTITY_OPENID_REDIRECT_URI"]["value"] == "https://minio.sunstack.org/oauth_callback"


def test_minio_host_alias_only_on_minio():
    docs = _render_data()
    assert _minio_pod_spec(docs)["hostAliases"] == HOST_ALIASES
    for d in docs:
        if d["kind"] not in ("Deployment", "StatefulSet", "DaemonSet", "Job", "CronJob"):
            continue
        if d["kind"] == "Deployment" and d["metadata"]["name"] == "alpha-data-minio":
            continue
        tpl = d["spec"]["jobTemplate"]["spec"]["template"] if d["kind"] == "CronJob" else d["spec"]["template"]
        assert "hostAliases" not in tpl["spec"], d["metadata"]["name"]


def test_minio_policies():
    pols = {p["name"]: p for p in yaml.safe_load(DATA_VALUES.read_text())["minio"]["policies"]}
    assert set(pols) == {"minio-readonly", "minio-readwrite", "gitlab-runner-cache"}
    ro = ["s3:GetBucketLocation", "s3:ListBucket", "s3:ListAllMyBuckets"]
    rw_obj = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload",
              "s3:ListMultipartUploadParts"]
    assert pols["minio-readonly"]["statements"] == [
        {"resources": ["arn:aws:s3:::*"], "actions": ro},
        {"resources": ["arn:aws:s3:::*/*"], "actions": ["s3:GetObject"]}]
    assert pols["minio-readwrite"]["statements"] == [
        {"resources": ["arn:aws:s3:::*"], "actions": ro},
        {"resources": ["arn:aws:s3:::*/*"], "actions": rw_obj}]
    banned = {"s3:CreateBucket", "s3:DeleteBucket", "s3:PutBucketPolicy", "s3:*"}
    for p in pols.values():
        for st in p["statements"]:
            assert not banned & set(st["actions"])
            assert not any(a.startswith("admin:") for a in st["actions"])


def test_minio_root_credentials_unchanged():
    assert yaml.safe_load(DATA_VALUES.read_text())["minio"]["auth"]["existingSecret"] == "minio-secret"


VAULT_INFRA = K8S_DIR / "infra/vault"
DENY_PATHS = ["sys/raw", "sys/raw/*", "sys/seal", "sys/auth/oidc", "sys/auth/oidc/*", "sys/auth/token",
              "sys/auth/token/*", "auth/oidc/*", "auth/token/root", "sys/generate-root", "sys/generate-root/*",
              "sys/rekey/*", "sys/policies/acl/admin"]


def _hcl_paths(name):
    text = (VAULT_INFRA / name).read_text()
    out = {}
    for m in re.finditer(r'path\s+"([^"]+)"\s*\{\s*capabilities\s*=\s*\[([^\]]*)\]\s*\}', text):
        out[m.group(1)] = re.findall(r'"([^"]+)"', m.group(2))
    return out


def test_vault_host_alias():
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    res = subprocess.run(["helm", "template", "vault", str(K8S_DIR / "charts/vault"), "-n", "vault",
                          "-f", str(K8S_DIR / "charts/vault/values-override.yaml")],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    docs = [d for d in yaml.safe_load_all(res.stdout) if d]
    (sts,) = [d for d in docs if d["kind"] == "StatefulSet" and d["metadata"]["name"] == "vault"]
    assert sts["spec"]["template"]["spec"]["hostAliases"] == HOST_ALIASES


def test_policy_reader_read_only():
    paths = _hcl_paths("policy-reader.hcl")
    assert len(paths) == 2
    for caps in paths.values():
        assert set(caps) <= {"read", "list"}


def test_policy_admin_denies():
    paths = _hcl_paths("policy-admin.hcl")
    for p in DENY_PATHS:
        assert paths.get(p) == ["deny"], p
    assert "sudo" in paths["*"]


def test_policy_admin_denies_lockout_shortcuts():
    paths = _hcl_paths("policy-admin.hcl")
    for p in ("sys/policy/admin", "sys/remount", "identity/group/name/vault-admin",
              "identity/group/name/vault-reader", "identity/group-alias/*"):
        assert paths.get(p) == ["deny"], p


def test_oidc_setup_checks_kv_before_pipe():
    text = (VAULT_INFRA / "oidc-setup.sh").read_text()
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    check = code.find("vault kv get -field=VAULT_CLIENT_SECRET secret/auth/keycloak-service-clients >/dev/null || exit 1")
    pipe = code.find("vault kv get -field=VAULT_CLIENT_SECRET secret/auth/keycloak-service-clients |")
    assert check != -1 and pipe != -1 and check < pipe


def test_policy_admin_not_shadowed_by_reader():
    reader = _hcl_paths("policy-reader.hcl")
    admin = _hcl_paths("policy-admin.hcl")
    for p in reader:
        assert p in admin, p
        assert set(admin[p]) == set(admin["*"]), p


def test_oidc_setup_script():
    text = (VAULT_INFRA / "oidc-setup.sh").read_text()
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    for needle in ("oidc_discovery_url=https://login.sunstack.org/realms/internal", "oidc_client_id=vault",
                   "oidc_client_secret=-", "type=external", "group-alias"):
        assert needle in code, needle
    for line in code.splitlines():
        if re.search(r"\becho\b", line):
            assert not re.search(r"secret", line, re.I), line
    assert "$(vault kv get" not in code
    assert re.search(r"vault kv get -field=VAULT_CLIENT_SECRET [^\n|]*\|", code)


def test_oidc_role_written_as_json_body():
    text = (VAULT_INFRA / "oidc-setup.sh").read_text()
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    assert "bound_claims='" not in code
    m = re.search(r"vault write auth/oidc/role/default - <<'EOF'[^\n]*\n(.*?)\nEOF\n", text, re.S)
    assert m, "role default phải ghi bằng heredoc JSON"
    role = json.loads(m.group(1))
    assert role["bound_claims"] == {"groups": ["vault-*"]}
    assert role["bound_claims_type"] == "glob"
    assert role["role_type"] == "oidc"
    assert role["user_claim"] == "preferred_username"
    assert role["groups_claim"] == "groups"
    assert role["oidc_scopes"] == ["openid", "profile", "email"]
    assert role["allowed_redirect_uris"] == ["https://vault.sunstack.org/ui/vault/auth/oidc/oidc/callback",
                                             "http://localhost:8250/oidc/callback"]
    assert role["token_ttl"] == "1h" and role["token_max_ttl"] == "8h"
    assert role["token_policies"] == ["default"]


def test_vault_oidc_setup_target():
    out = _make_n("vault-oidc-setup")
    assert "vault-exec.sh" in out
    assert "policy write reader -" in out
    assert "policy write admin -" in out
    assert "oidc-setup.sh" in out
