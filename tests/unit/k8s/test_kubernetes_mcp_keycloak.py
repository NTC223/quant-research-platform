import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
REALM = REPO_ROOT / "infra/keycloak/realm-internal.json"


def _realm():
    return json.loads(REALM.read_text())


def _client(cid):
    (c,) = [c for c in _realm()["clients"] if c["clientId"] == cid]
    return c


def _flow(alias):
    (f,) = [f for f in _realm()["authenticationFlows"] if f["alias"] == alias]
    return f


def _execs(alias):
    return sorted(_flow(alias)["authenticationExecutions"], key=lambda e: e["priority"])


def test_client_public_pkce_loopback_only():
    c = _client("kubernetes-mcp-client")
    assert c["publicClient"] is True
    assert c["standardFlowEnabled"] is True
    assert c["implicitFlowEnabled"] is False
    assert c["directAccessGrantsEnabled"] is False
    assert c["serviceAccountsEnabled"] is False
    assert c["attributes"]["pkce.code.challenge.method"] == "S256"
    assert c["redirectUris"] == [
        "http://localhost/*",
        "http://127.0.0.1/*",
        "http://localhost:33418/*",
        "http://127.0.0.1:33418/*",
    ]
    assert "openid" not in c["defaultClientScopes"]
    assert set(c["defaultClientScopes"]) == {"basic", "profile", "email", "kubernetes-mcp"}
    assert c["optionalClientScopes"] == ["offline_access"]


def test_audience_scope_puts_kubernetes_mcp_in_access_token():
    (s,) = [s for s in _realm()["clientScopes"] if s["name"] == "kubernetes-mcp"]
    m = {m["protocolMapper"]: m for m in s["protocolMappers"]}
    aud = m["oidc-audience-mapper"]
    assert aud["config"]["included.custom.audience"] == "kubernetes-mcp"
    assert aud["config"]["access.token.claim"] == "true"
    grp = m["oidc-group-membership-mapper"]
    assert grp["config"]["claim.name"] == "groups"
    assert grp["config"]["full.path"] == "false"
    assert grp["config"]["access.token.claim"] == "true"


def test_group_grants_access_role():
    assert _realm()["roles"]["client"]["kubernetes-mcp-client"] == [
        {"name": "access", "description": "Được dùng kubernetes-mcp-server (chỉ đọc)"}
    ]
    (g,) = [g for g in _realm()["groups"] if g["name"] == "k8s-mcp-users"]
    assert g["clientRoles"] == {"kubernetes-mcp-client": ["access"]}


def test_client_bound_to_gated_browser_flow():
    assert _client("kubernetes-mcp-client")["authenticationFlowBindingOverrides"] == {
        "browser": "browser-kubernetes-mcp"
    }


def test_gate_runs_after_login_even_with_sso_cookie():
    top = _flow("browser-kubernetes-mcp")
    assert top["topLevel"] is True and top["builtIn"] is False and top["providerId"] == "basic-flow"
    assert [(e["requirement"], e.get("flowAlias")) for e in _execs("browser-kubernetes-mcp")] == [
        ("REQUIRED", "kubernetes-mcp-login"),
        ("CONDITIONAL", "kubernetes-mcp-gate"),
    ]
    login = [(e["requirement"], e.get("authenticator") or e.get("flowAlias")) for e in _execs("kubernetes-mcp-login")]
    assert login == [
        ("ALTERNATIVE", "auth-cookie"),
        ("ALTERNATIVE", "identity-provider-redirector"),
        ("ALTERNATIVE", "kubernetes-mcp-forms"),
    ]
    gate = _execs("kubernetes-mcp-gate")
    assert [(e["requirement"], e["authenticator"]) for e in gate] == [
        ("REQUIRED", "conditional-user-role"),
        ("REQUIRED", "deny-access-authenticator"),
    ]
    (cfg,) = [a for a in _realm()["authenticatorConfig"] if a["alias"] == gate[0]["authenticatorConfig"]]
    assert cfg["config"] == {"condUserRole": "kubernetes-mcp-client.access", "negate": "true"}
    client_id, role = cfg["config"]["condUserRole"].split(".", 1)
    assert role in [r["name"] for r in _realm()["roles"]["client"][client_id]]


def test_forms_keep_conditional_otp_like_browser():
    assert [(e["requirement"], e.get("authenticator") or e.get("flowAlias")) for e in _execs("kubernetes-mcp-forms")] == [
        ("REQUIRED", "auth-username-password-form"),
        ("CONDITIONAL", "kubernetes-mcp-2fa"),
    ]
    assert [(e["requirement"], e["authenticator"]) for e in _execs("kubernetes-mcp-2fa")] == [
        ("REQUIRED", "conditional-user-configured"),
        ("REQUIRED", "auth-otp-form"),
    ]
