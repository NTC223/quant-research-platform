import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
VAULT_PATH = "auth/keycloak-airflow-clients"


def _docs(rel):
    return [d for d in yaml.safe_load_all((K8S_DIR / rel).read_text()) if d]


def _make_n(target):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout


def test_external_secret_keycloak_airflow_clients_auth():
    (d,) = [d for d in _docs("infra/external-secrets/auth.yaml") if d["metadata"]["name"] == "keycloak-airflow-clients"]
    assert d["metadata"]["namespace"] == "auth"
    assert d["spec"]["target"] == {"name": "keycloak-airflow-clients", "creationPolicy": "Owner"}
    assert d["spec"]["dataFrom"][0]["extract"]["key"] == VAULT_PATH


def test_external_secret_airflow_keycloak():
    (d,) = [d for d in _docs("infra/external-secrets/airflow-keycloak.yaml") if d["metadata"]["name"] == "airflow-keycloak"]
    assert d["metadata"]["namespace"] == "airflow"
    assert d["spec"]["target"]["name"] == "airflow-keycloak"
    assert d["spec"]["data"] == [
        {"secretKey": "AIRFLOW__KEYCLOAK_AUTH_MANAGER__CLIENT_SECRET",
         "remoteRef": {"key": VAULT_PATH, "property": "AIRFLOW_CLIENT_SECRET"}},
        {"secretKey": "AIRFLOW_API_CLIENT_SECRET",
         "remoteRef": {"key": VAULT_PATH, "property": "AIRFLOW_CLIENT_SECRET"}},
    ]


def test_config_cli_gets_airflow_client_secrets():
    values = yaml.safe_load((K8S_DIR / "charts/auth/values.yaml").read_text())
    by_name = {e["name"]: e for e in values["keycloak"]["keycloakConfigCli"]["extraEnvVars"]}
    for name in ("AIRFLOW_CLIENT_SECRET", "AIRFLOW_PIPELINE_CLIENT_SECRET"):
        ref = by_name[name]["valueFrom"]["secretKeyRef"]
        assert ref == {"name": "keycloak-airflow-clients", "key": name}


def test_config_cli_does_not_delete_portal_groups():
    values = yaml.safe_load((K8S_DIR / "charts/auth/values.yaml").read_text())
    by_name = {e["name"]: e for e in values["keycloak"]["keycloakConfigCli"]["extraEnvVars"]}
    assert by_name["IMPORT_MANAGED_GROUP"]["value"] == "no-delete"


def test_config_cli_does_not_delete_console_authorization_policies():
    values = yaml.safe_load((K8S_DIR / "charts/auth/values.yaml").read_text())
    by_name = {e["name"]: e for e in values["keycloak"]["keycloakConfigCli"]["extraEnvVars"]}
    assert by_name["IMPORT_MANAGED_CLIENT_AUTHORIZATION_POLICIES"]["value"] == "no-delete"


def test_apply_external_secrets_auth_waits_for_airflow_clients():
    assert "externalsecret keycloak-airflow-clients" in _make_n("apply-external-secrets-auth")


def test_keycloak_airflow_secrets_target():
    out = _make_n("keycloak-airflow-secrets")
    assert "secret/auth/keycloak-airflow-clients" in out
    assert "No value found" in out
    assert out.count("openssl rand -hex 24") == 2
    assert "kv-put.sh auth/keycloak-airflow-clients" in out
    assert '"$airflow_secret"' in out and '"$pipeline_secret"' in out
    assert 'echo "$airflow_secret"' not in out
    assert 'echo "$pipeline_secret"' not in out


REALM = REPO_ROOT / "infra/keycloak/realm-internal.json"

SCOPES = {"GET", "POST", "PUT", "DELETE", "LIST", "MENU"}
STD_SCOPES = {"GET", "POST", "PUT", "DELETE", "LIST"}
STD_RESOURCES = {"Asset", "AssetAlias", "Backfill", "Configuration", "Connection", "Custom", "Dag", "Pool",
                 "Variable", "View"}
MENU_RESOURCES = {"Required Actions", "Assets", "Audit Log", "Config", "Connections", "Dags", "Deadlines", "Docs",
                  "Jobs", "Plugins", "Pools", "Providers", "Variables", "XComs"}
ACTIONS = ["ReadDag", "TriggerDag", "EditDag", "DeleteDag", "ReadVariable", "EditVariable", "ReadConnection",
           "EditConnection", "ReadPool", "EditPool", "ReadAsset", "Admin"]


def _realm():
    return json.loads(REALM.read_text())


def _client(cid):
    (c,) = [c for c in _realm()["clients"] if c["clientId"] == cid]
    return c


def _authz():
    return _client("airflow")["authorizationSettings"]


def _policy(name):
    (p,) = [p for p in _authz()["policies"] if p["name"] == name]
    return p


def _cfg_list(p, key):
    return json.loads(p["config"][key])


def _perms():
    return [p for p in _authz()["policies"] if p["type"] in ("scope", "resource")]


def _perm(prefix):
    return [p for p in _perms() if p["name"].startswith(prefix)]


def test_airflow_client():
    c = _client("airflow")
    assert c["publicClient"] is False
    assert c["standardFlowEnabled"] is True
    assert c["directAccessGrantsEnabled"] is False
    assert c["implicitFlowEnabled"] is False
    assert c["serviceAccountsEnabled"] is True
    assert c["authorizationServicesEnabled"] is True
    realm = _realm()
    sa = "service-account-airflow"
    (su,) = [u for u in realm["users"] if u["username"] == sa]
    assert su["serviceAccountClientId"] == "airflow" and su["enabled"] is True
    assert su["clientRoles"] == {"airflow": ["pipeline-reader"]}
    assert not ({"realmRoles", "groups"} & set(su))
    assert "clientRoles" not in c and "realmRoles" not in c
    in_policies = []
    for p in c["authorizationSettings"]["policies"]:
        if sa in json.loads(p["config"].get("users", "[]")):
            in_policies.append(p["name"])
        assert sa not in [g["path"] for g in json.loads(p["config"].get("groups", "[]"))], p["name"]
        if p["type"] == "group":
            assert sa not in json.loads(p["config"].get("users", "[]")), p["name"]
    assert in_policies == []
    assert c["redirectUris"] == ["https://airflow.sunstack.org/auth/login_callback"]
    assert c["webOrigins"] == ["https://airflow.sunstack.org"]
    assert c["attributes"]["post.logout.redirect.uris"] == "https://airflow.sunstack.org/auth/logout_callback"
    assert c["secret"] == "$(env:AIRFLOW_CLIENT_SECRET)"
    assert {"basic", "profile", "email"} <= set(c["defaultClientScopes"])
    assert "roles" in c["defaultClientScopes"]


def test_airflow_pipeline_client():
    c = _client("airflow-pipeline")
    assert c["serviceAccountsEnabled"] is True
    assert c["standardFlowEnabled"] is False
    assert c["directAccessGrantsEnabled"] is False
    assert c["publicClient"] is False
    assert c["secret"] == "$(env:AIRFLOW_PIPELINE_CLIENT_SECRET)"
    (u,) = [u for u in _realm()["users"] if u["username"] == "service-account-airflow-pipeline"]
    assert u["serviceAccountClientId"] == "airflow-pipeline"
    assert "clientRoles" not in u and "realmRoles" not in u


def test_resource_server_settings():
    a = _authz()
    assert a["policyEnforcementMode"] == "ENFORCING"
    assert a["decisionStrategy"] == "AFFIRMATIVE"
    assert a["allowRemoteResourceManagement"] is False


def test_scopes_and_resources():
    a = _authz()
    assert {s["name"] for s in a["scopes"]} == SCOPES
    by_name = {r["name"]: {s["name"] for s in r["scopes"]} for r in a["resources"]}
    assert len(by_name) == len(a["resources"])
    assert set(by_name) == STD_RESOURCES | MENU_RESOURCES
    for n in STD_RESOURCES:
        assert by_name[n] == STD_SCOPES, n
    for n in MENU_RESOURCES:
        assert by_name[n] == {"MENU"}, n


def test_no_default_authz_objects():
    a = _authz()
    names = [x["name"] for k in ("resources", "policies", "scopes") for x in a.get(k, [])]
    assert not [n for n in names if n.startswith("Default")]


def test_regex_policies_anchored_and_context():
    regex = [p for p in _authz()["policies"] if p["type"] == "regex"]
    assert {p["name"] for p in regex} >= {"entity-is-RUN", "entity-not-RUN", "dag-market_data_modeling"}
    for p in regex:
        assert p["config"]["targetContextAttributes"] == "true", p["name"]
        pat = p["config"]["pattern"]
        assert pat.startswith("^") and pat.endswith("$"), p["name"]
    expect = {"entity-is-RUN": ("dag_entity", "^RUN$"),
              "entity-not-RUN": ("dag_entity", "^(?!RUN$).+$"),
              "dag-market_data_modeling": ("resource_id", "^market_data_modeling$")}
    for name, (claim, pat) in expect.items():
        c = _policy(name)["config"]
        assert (c["targetClaim"], c["pattern"]) == (claim, pat), name


def test_entity_not_run_semantics():
    pat = re.compile(_policy("entity-not-RUN")["config"]["pattern"])
    assert pat.fullmatch("XCOM") and pat.fullmatch("TASK_INSTANCE")
    assert not pat.fullmatch("RUN")
    assert not pat.fullmatch("")


def test_groups_declared():
    assert {g["name"] for g in _realm()["groups"]} >= {"airflow-users", "airflow-viewer", "airflow-admin"}


def test_base_permissions():
    a = _authz()
    policies = {p["name"]: p for p in a["policies"]}
    for g in ("airflow-users", "airflow-viewer", "airflow-admin"):
        gp = policies[f"group-{g}"]
        assert gp["type"] == "group"
        assert json.loads(gp["config"]["groups"]) == [{"path": f"/{g}", "extendChildren": False}]
    assert "user-airflow-pipeline" not in policies
    assert policies["role-airflow-pipeline-reader"]["logic"] == "POSITIVE"
    assert policies["dag-market_data_modeling"]["logic"] == "POSITIVE"
    for p in _perms():
        assert p["decisionStrategy"] == "UNANIMOUS", p["name"]

    def grants(prefix):
        got = set()
        for p in _perm(prefix):
            res = set(_cfg_list(p, "resources"))
            sc = set(_cfg_list(p, "scopes")) if "scopes" in p["config"] else None
            assert _cfg_list(p, "applyPolicies") == _cfg_list(_perm(prefix)[0], "applyPolicies")
            for r in res:
                for s in (sc or [None]):
                    got.add((r, s))
        return got

    base = _perm("Base · airflow-users")
    assert base and all(_cfg_list(p, "applyPolicies") == ["group-airflow-users"] for p in base)
    want = {(r, "MENU") for r in MENU_RESOURCES} | {("View", "GET")} | {(r, "LIST") for r in STD_RESOURCES}
    assert grants("Base · airflow-users") == want
    (rd,) = _perm("ReadDag · airflow-viewer · *")
    assert (rd["type"], _cfg_list(rd, "resources"), _cfg_list(rd, "scopes"), _cfg_list(rd, "applyPolicies")) == \
        ("scope", ["Dag"], ["GET"], ["group-airflow-viewer"])
    (ra,) = _perm("ReadAsset · airflow-viewer · *")
    assert (ra["type"], set(_cfg_list(ra, "resources")), _cfg_list(ra, "scopes"), _cfg_list(ra, "applyPolicies")) == \
        ("scope", {"Asset", "AssetAlias"}, ["GET"], ["group-airflow-viewer"])
    (ad,) = _perm("Admin · airflow-admin · *")
    assert ad["type"] == "resource"
    assert set(_cfg_list(ad, "resources")) == STD_RESOURCES | MENU_RESOURCES
    assert _cfg_list(ad, "applyPolicies") == ["group-airflow-admin"]


def test_permission_and_policy_name_sets_locked():
    names = {p["name"] for p in _perms()}
    assert names == {
        "Base · airflow-users · menu",
        "Base · airflow-users · view",
        "Base · airflow-users · list",
        "ReadDag · airflow-viewer · *",
        "ReadAsset · airflow-viewer · *",
        "Admin · airflow-admin · *",
        "ReadDag · airflow-pipeline · market_data_modeling",
    }
    assert len(_perms()) == 7
    assert {p["name"] for p in _authz()["policies"] if p["type"] not in ("scope", "resource")} == {
        "entity-is-RUN", "entity-not-RUN", "group-airflow-users", "group-airflow-viewer", "group-airflow-admin",
        "role-airflow-pipeline-reader", "dag-market_data_modeling",
    }


def test_pipeline_least_privilege():
    mentioning = [p for p in _perms() if "role-airflow-pipeline-reader" in _cfg_list(p, "applyPolicies")]
    assert [p["name"] for p in mentioning] == ["ReadDag · airflow-pipeline · market_data_modeling"]
    (p,) = mentioning
    assert _cfg_list(p, "scopes") == ["GET"]
    assert _cfg_list(p, "resources") == ["Dag"]
    assert set(_cfg_list(p, "applyPolicies")) == {"role-airflow-pipeline-reader", "dag-market_data_modeling"}
    assert p["decisionStrategy"] == "UNANIMOUS"
    pols = {q["name"]: q for q in _authz()["policies"]}
    rl = pols["role-airflow-pipeline-reader"]
    assert rl["type"] == "role" and rl["logic"] == "POSITIVE" and rl["decisionStrategy"] == "UNANIMOUS"
    assert json.loads(rl["config"]["roles"]) == [{"id": "airflow/pipeline-reader", "required": True}]
    assert "user-airflow-pipeline" not in pols
    assert "client" not in {q["type"] for q in _authz()["policies"]}
    for q in _authz()["policies"]:
        if q["type"] == "user":
            assert not [u for u in json.loads(q["config"]["users"]) if u.startswith("service-account-")], q["name"]
    assert _realm()["roles"]["client"]["airflow"][0]["name"] == "pipeline-reader"
    assert len(_realm()["roles"]["client"]["airflow"]) == 1
    for u in _realm()["users"]:
        held = u.get("clientRoles", {}).get("airflow", [])
        assert ("pipeline-reader" in held) == (u["username"] == "service-account-airflow"), u["username"]
    for g in _realm()["groups"]:
        assert "airflow" not in g.get("clientRoles", {}) and "realmRoles" not in g, g["name"]
    assert pols["dag-market_data_modeling"]["logic"] == "POSITIVE"
    rp = pols["dag-market_data_modeling"]
    assert rp["type"] == "regex" and rp["decisionStrategy"] == "UNANIMOUS"
    assert rp["config"]["pattern"] == "^market_data_modeling$"


def test_apply_external_secrets_airflow_keycloak_target():
    out = _make_n("apply-external-secrets-airflow-keycloak")
    assert "external-secrets/airflow-keycloak.yaml" in out
    assert "wait --for=condition=Ready externalsecret airflow-keycloak -n airflow" in out


def test_airflow_keycloak_not_in_airflow_yaml_nor_deploy_path():
    names = {d["metadata"]["name"] for d in _docs("infra/external-secrets/airflow.yaml")}
    assert "airflow-keycloak" not in names
    for target in ("deploy-airflow", "apply-external-secrets", "deploy-ingress"):
        assert "airflow-keycloak.yaml" not in _make_n(target)


def test_airflow_deploy_guard_requires_airflow_keycloak_secret():
    guard = "get secret airflow-keycloak -n airflow"
    for target in ("deploy-airflow", "upgrade-airflow"):
        out = _make_n(target)
        assert guard in out, target
        assert "make keycloak-airflow-secrets" in out and "make apply-external-secrets-airflow-keycloak" in out, target
        assert out.index(guard) < out.index("helm upgrade"), target


AIRFLOW_VALUES = K8S_DIR / "charts/airflow/values-override.yaml"


def _render_airflow(extra_args=None):
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    cmd = ["helm", "template", "alpha-airflow", str(K8S_DIR / "charts/airflow"), "-n", "airflow",
           "-f", str(AIRFLOW_VALUES)] + (extra_args or [])
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def test_keycloak_auth_manager_config():
    docs = _render_airflow()
    (cm,) = [d for d in docs if d.get("kind") == "ConfigMap" and d["metadata"]["name"] == "alpha-airflow-config"]
    cfg = cm["data"]["airflow.cfg"]
    assert "[keycloak_auth_manager]" in cfg
    section = cfg.split("[keycloak_auth_manager]", 1)[1].split("\n[", 1)[0]
    for line in ("server_url = https://login.sunstack.org", "realm = internal",
                 "client_id = airflow", "cache_ttl_seconds = 30"):
        assert line in section, line
    assert "client_secret =" not in cfg
    parsed = yaml.safe_load(AIRFLOW_VALUES.read_text())
    assert "client_secret" not in parsed["config"]["keycloak_auth_manager"]


def test_api_server_host_alias():
    docs = _render_airflow()
    (dep,) = [d for d in docs if d.get("kind") == "Deployment" and d["metadata"]["name"] == "alpha-airflow-api-server"]
    aliases = dep["spec"]["template"]["spec"].get("hostAliases", [])
    assert any(a["ip"] == "10.105.71.187" and "login.sunstack.org" in a["hostnames"] for a in aliases)


def test_airflow_keycloak_secret_in_env():
    values = yaml.safe_load(AIRFLOW_VALUES.read_text())
    env_from = yaml.safe_load(values["extraEnvFrom"])
    names = [e["secretRef"]["name"] for e in env_from if "secretRef" in e]
    assert "airflow-keycloak" in names
    assert "airflow-runtime-env" in names


def test_client_descriptions_fit_keycloak_column():
    for c in _realm()["clients"]:
        assert len(c.get("description", "")) <= 255, c["clientId"]


def test_pipeline_reader_role_isolation():
    realm = _realm()
    (role,) = realm["roles"]["client"]["airflow"]
    assert role["name"] == "pipeline-reader"
    assert not role.get("composite") and "composites" not in role
    for key in ("defaultRole", "defaultRoles", "scopeMappings", "clientScopeMappings"):
        assert key not in realm, key
    assert [p["name"] for p in _authz()["policies"] if p["type"] == "role"] == ["role-airflow-pipeline-reader"]
