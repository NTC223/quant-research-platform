from contextlib import asynccontextmanager

import httpx
import pytest
import pytest_asyncio

from iam import store
from iam.config import Settings
from iam.identity import encode_groups, encode_header_value
from iam.main import create_app

ALLOW_ALL = {"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}]}
DENY_IAM = {"Version": "2026-10-09", "Statement": [{"Sid": "NoIam", "Effect": "Deny", "Action": "iam:*", "Resource": "*"}]}
NOPE = "00000000-0000-4000-8000-999999999999"


class OneConnPool:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def _acquire(self):
        yield self._conn

    def acquire(self):
        return self._acquire()


class Env:
    def __init__(self, conn, kc, client):
        self.conn, self.kc, self.client = conn, kc, client

    def as_user(self, uid: str) -> dict:
        u = self.kc.users[uid]
        groups = tuple(n for g, n in self.kc.groups.items() if uid in self.kc.members[g])
        return {
            "X-Auth-Request-User": encode_header_value(uid),
            "X-Auth-Request-Preferred-Username": encode_header_value(u["username"]),
            "X-Auth-Request-Email": encode_header_value(u["email"]),
            "X-Auth-Request-Groups": encode_groups(groups),
        }

    async def audit_actions(self) -> list[str]:
        return [r["action"] for r in await store.list_audit(self.conn)]


@pytest_asyncio.fixture
async def env(conn, kc):
    settings = Settings(
        database_url="postgresql://x",
        keycloak_base_url="http://kc",
        keycloak_client_secret="s",
        oauth2_auth_url="http://oauth2proxy/oauth2/auth",
    )
    app = create_app(settings, kc=kc, pool=OneConnPool(conn))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://iam/api/iam") as client:
        e = Env(conn, kc, client)
        e.admin = kc.add_user("admin")
        e.mike = kc.add_user("mike", groups=("de",))
        await store.attach(conn, "AdministratorAccess", "user", e.admin)
        await store.attach(conn, "DataEngineerAccess", "group", "de")
        yield e


async def _snapshot(env):
    return (
        {k: dict(v) for k, v in env.kc.users.items()},
        {k: set(v) for k, v in env.kc.members.items()},
        dict(env.kc.groups),
        await store.all_attachments(env.conn),
        {p.name: p.document for p in await store.list_policies(env.conn)},
        await env.audit_actions(),
    )


async def test_missing_identity_401(env):
    for path in ("/me", "/users", "/catalog"):
        assert (await env.client.get(path)).status_code == 401
    r = await env.client.post("/groups", json={"name": "x"})
    assert r.status_code == 401
    assert list(env.kc.groups.values()) == ["de"]


async def test_me_tiles_follow_policies(env):
    r = await env.client.get("/me", headers=env.as_user(env.mike))
    assert r.status_code == 200
    body = r.json()
    assert body["sub"] == env.mike and body["username"] == "mike" and body["groups"] == ["de"]
    services = [t["service"] for t in body["tiles"]]
    assert services == ["airflow", "flower", "gitlab", "minio", "spark", "trino", "grafana"]
    assert "vault" not in services and "keycloak" not in services
    assert set(body["tiles"][0]) == {"service", "title", "url"}
    assert body["can"] == {"view": False, "manageUsers": False, "manageGroups": False, "managePolicies": False}

    admin = (await env.client.get("/me", headers=env.as_user(env.admin))).json()
    assert len(admin["tiles"]) == 12
    assert "superset" not in services
    assert "rancher" in [t["service"] for t in admin["tiles"]]
    assert {"gitlab", "teleport"} <= {t["service"] for t in admin["tiles"]}
    assert all(admin["can"].values())


async def test_me_decodes_percent_encoded_identity(env):
    uid = env.kc.add_user("lan")
    env.kc.users[uid]["username"] = "Lan Anh"
    await store.attach(env.conn, "DataEngineerAccess", "group", "Kỹ sư, dữ liệu")
    headers = {
        "X-Auth-Request-User": encode_header_value(uid),
        "X-Auth-Request-Preferred-Username": encode_header_value("Lan Anh"),
        "X-Auth-Request-Email": encode_header_value("lan@x.org"),
        "X-Auth-Request-Groups": encode_groups(("Kỹ sư, dữ liệu", "de")),
    }
    body = (await env.client.get("/me", headers=headers)).json()
    assert body["username"] == "Lan Anh"
    assert body["groups"] == ["Kỹ sư, dữ liệu", "de"]
    assert len(body["tiles"]) == 7


@pytest.mark.parametrize(
    "path",
    ["/catalog", "/users", "/groups", "/policies", "/policies/DataEngineerAccess", "/audit"],
)
async def test_view_requires_iam_view(env, path):
    r = await env.client.get(path, headers=env.as_user(env.mike))
    assert r.status_code == 403
    assert r.json()["action"] == "iam:View"
    assert r.json()["detail"]
    assert (await env.client.get(path, headers=env.as_user(env.admin))).status_code == 200


async def test_mutations_require_specific_action(env):
    ops = env.kc.add_user("ops")
    await store.create_policy(
        env.conn,
        "UserOps",
        "",
        {"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": ["iam:View", "iam:ManageUsers"], "Resource": "*"}]},
    )
    await store.attach(env.conn, "UserOps", "user", ops)
    h = env.as_user(ops)

    r = await env.client.post("/users", headers=h, json={"username": "new", "email": "n@x.org", "first_name": "N", "last_name": "X"})
    assert r.status_code == 200
    assert set(r.json()) == {"id", "temporary_password"}

    r = await env.client.put(
        "/attachments", headers=h, json={"policy": "AdministratorAccess", "principal_type": "user", "principal_id": ops}
    )
    assert r.status_code == 403 and r.json()["action"] == "iam:ManagePolicies"
    r = await env.client.post("/groups", headers=h, json={"name": "g2"})
    assert r.status_code == 403 and r.json()["action"] == "iam:ManageGroups"
    r = await env.client.post("/policies", headers=h, json={"name": "P", "description": "", "document": ALLOW_ALL})
    assert r.status_code == 403 and r.json()["action"] == "iam:ManagePolicies"
    assert ("AdministratorAccess", "user", ops) not in await store.all_attachments(env.conn)
    assert "g2" not in env.kc.groups.values()


async def _admin_via_group(env):
    gid = env.kc.add_group("admins")
    env.kc.members[gid].add(env.admin)
    await store.attach(env.conn, "AdministratorAccess", "group", "admins")
    await store.detach(env.conn, "AdministratorAccess", "user", env.admin)


@pytest.mark.parametrize(
    "case",
    ["delete_user", "disable_user", "detach", "remove_from_group", "delete_group", "edit_policy_to_deny", "attach_deny", "join_deny_group"],
)
async def test_last_admin_cannot_be_deleted_disabled_or_detached(env, case):
    if case in ("remove_from_group", "delete_group"):
        await _admin_via_group(env)
    if case == "edit_policy_to_deny":
        await store.create_policy(env.conn, "IamAdmins", "", ALLOW_ALL)
        await store.attach(env.conn, "IamAdmins", "user", env.admin)
        await store.detach(env.conn, "AdministratorAccess", "user", env.admin)
    if case in ("attach_deny", "join_deny_group"):
        await store.create_policy(env.conn, "NoIam", "", DENY_IAM)
    if case == "join_deny_group":
        env.kc.add_group("quarantine")
        await store.attach(env.conn, "NoIam", "group", "quarantine")
    h = env.as_user(env.admin)
    before = await _snapshot(env)

    if case == "delete_user":
        r = await env.client.delete(f"/users/{env.admin}", headers=h)
    elif case == "disable_user":
        r = await env.client.patch(f"/users/{env.admin}", headers=h, json={"enabled": False})
    elif case == "detach":
        body = {"policy": "AdministratorAccess", "principal_type": "user", "principal_id": env.admin}
        r = await env.client.request("DELETE", "/attachments", headers=h, json=body)
    elif case == "remove_from_group":
        r = await env.client.delete(f"/users/{env.admin}/groups/admins", headers=h)
    elif case == "delete_group":
        r = await env.client.delete("/groups/admins", headers=h)
    elif case == "edit_policy_to_deny":
        r = await env.client.put("/policies/IamAdmins", headers=h, json={"description": "", "document": DENY_IAM})
    elif case == "attach_deny":
        body = {"policy": "NoIam", "principal_type": "user", "principal_id": env.admin}
        r = await env.client.put("/attachments", headers=h, json=body)
    else:
        r = await env.client.put(f"/users/{env.admin}/groups/quarantine", headers=h)

    assert r.status_code == 409, r.text
    assert "iam:ManagePolicies" in r.json()["detail"]
    assert await _snapshot(env) == before


async def test_lockout_allows_change_when_another_manager_remains(env):
    other = env.kc.add_user("other")
    await store.attach(env.conn, "AdministratorAccess", "user", other)
    r = await env.client.patch(f"/users/{env.admin}", headers=env.as_user(other), json={"enabled": False})
    assert r.status_code == 200
    assert env.kc.users[env.admin]["enabled"] is False


async def test_unknown_user_is_404_not_silent(env):
    h = env.as_user(env.admin)
    assert (await env.client.patch(f"/users/{NOPE}", headers=h, json={"enabled": False})).status_code == 404
    assert (await env.client.delete(f"/users/{NOPE}", headers=h)).status_code == 404
    assert (await env.client.put(f"/users/{NOPE}/groups/de", headers=h)).status_code == 404
    assert (await env.client.put(f"/users/{env.mike}/groups/nogroup", headers=h)).status_code == 404
    body = {"policy": "DataEngineerAccess", "principal_type": "user", "principal_id": NOPE}
    assert (await env.client.put("/attachments", headers=h, json=body)).status_code == 404
    assert await env.audit_actions() == []


async def test_delete_user_keycloak_failure_keeps_attachments(env):
    await store.attach(env.conn, "DataEngineerAccess", "user", env.mike)
    env.kc.fail.add("delete_user")
    r = await env.client.delete(f"/users/{env.mike}", headers=env.as_user(env.admin))
    assert r.status_code >= 500
    assert ("DataEngineerAccess", "user", env.mike) in await store.all_attachments(env.conn)
    assert env.mike in env.kc.users
    assert "DeleteUser" not in await env.audit_actions()


async def test_delete_user_removes_attachments_and_audits(env):
    await store.attach(env.conn, "DataEngineerAccess", "user", env.mike)
    r = await env.client.delete(f"/users/{env.mike}", headers=env.as_user(env.admin))
    assert r.status_code == 200
    assert env.mike not in env.kc.users
    assert all(a[2] != env.mike for a in await store.all_attachments(env.conn))
    row = (await store.list_audit(env.conn, target=f"user:{env.mike}"))[0]
    assert row["action"] == "DeleteUser" and row["actor_sub"] == env.admin and row["actor_username"] == "admin"
    assert row["before"]["policies"] == ["DataEngineerAccess"]


async def test_delete_group_keycloak_failure_keeps_attachments(env):
    env.kc.fail.add("delete_group")
    r = await env.client.delete("/groups/de", headers=env.as_user(env.admin))
    assert r.status_code >= 500
    assert ("DataEngineerAccess", "group", "de") in await store.all_attachments(env.conn)
    assert "de" in env.kc.groups.values()

    env.kc.fail.clear()
    assert (await env.client.delete("/groups/de", headers=env.as_user(env.admin))).status_code == 200
    assert ("DataEngineerAccess", "group", "de") not in await store.all_attachments(env.conn)
    assert "DeleteGroup" in await env.audit_actions()


async def test_create_policy_invalid_422_names_bad_action(env):
    doc = {"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": ["airflow:Access", "airflow:Fly"], "Resource": "*"}]}
    r = await env.client.post("/policies", headers=env.as_user(env.admin), json={"name": "Bad", "description": "", "document": doc})
    assert r.status_code == 422
    assert "airflow:Fly" in r.json()["detail"]
    assert "Bad" not in {p.name for p in await store.list_policies(env.conn)}


async def test_policy_conflicts_and_locks_are_409(env):
    h = env.as_user(env.admin)
    r = await env.client.post("/policies", headers=h, json={"name": "DataEngineerAccess", "description": "", "document": ALLOW_ALL})
    assert r.status_code == 409
    r = await env.client.put("/policies/AdministratorAccess", headers=h, json={"description": "", "document": {"x": 1}})
    assert r.status_code == 409
    assert (await env.client.delete("/policies/AdministratorAccess", headers=h)).status_code == 409
    assert (await env.client.delete("/policies/DataEngineerAccess", headers=h)).status_code == 409
    assert (await env.client.get("/policies/DataEngineerAccess", headers=h)).status_code == 200
    assert (await env.client.get("/policies/Nope", headers=h)).status_code == 404


async def test_policy_crud_and_attachments(env):
    h = env.as_user(env.admin)
    r = await env.client.post("/policies", headers=h, json={"name": "Vaulters", "description": "v", "document": ALLOW_ALL})
    assert r.status_code == 200 and r.json()["name"] == "Vaulters"
    body = {"policy": "Vaulters", "principal_type": "group", "principal_id": "de"}
    assert (await env.client.put("/attachments", headers=h, json=body)).status_code == 200
    detail = (await env.client.get("/policies/Vaulters", headers=h)).json()
    assert detail["attachments"] == [{"principal_type": "group", "principal_id": "de"}]
    assert (await env.client.request("DELETE", "/attachments", headers=h, json=body)).status_code == 200
    assert (await env.client.delete("/policies/Vaulters", headers=h)).status_code == 200
    assert "Vaulters" not in {p["name"] for p in (await env.client.get("/policies", headers=h)).json()}
    actions = await env.audit_actions()
    for a in ("CreatePolicy", "AttachPolicy", "DetachPolicy", "DeletePolicy"):
        assert a in actions


async def test_attachment_principal_type_validated_422(env):
    body = {"policy": "DataEngineerAccess", "principal_type": "role", "principal_id": env.mike}
    r = await env.client.put("/attachments", headers=env.as_user(env.admin), json=body)
    assert r.status_code == 422


async def test_audit_records_before_after(env):
    h = env.as_user(env.admin)
    await env.client.post("/policies", headers=h, json={"name": "P1", "description": "a", "document": ALLOW_ALL})
    r = await env.client.put("/policies/P1", headers=h, json={"description": "b", "document": DENY_IAM})
    assert r.status_code == 200
    rows = (await env.client.get("/audit", headers=h, params={"target": "policy:P1"})).json()
    assert [x["action"] for x in rows] == ["UpdatePolicy", "CreatePolicy"]
    upd = rows[0]
    assert upd["before"] == {"description": "a", "document": ALLOW_ALL}
    assert upd["after"] == {"description": "b", "document": DENY_IAM}
    assert upd["actor_sub"] == env.admin
    assert len((await env.client.get("/audit", headers=h, params={"limit": 1})).json()) == 1


async def test_users_and_groups_views(env):
    h = env.as_user(env.admin)
    users = (await env.client.get("/users", headers=h)).json()
    assert {u["username"] for u in users} == {"admin", "mike"}
    mike = (await env.client.get(f"/users/{env.mike}", headers=h)).json()
    assert mike["groups"] == ["de"] and mike["policies"] == []
    admin = (await env.client.get(f"/users/{env.admin}", headers=h)).json()
    assert admin["policies"] == ["AdministratorAccess"]
    assert (await env.client.get(f"/users/{NOPE}", headers=h)).status_code == 404

    eff = (await env.client.get(f"/users/{env.mike}/effective", headers=h)).json()
    by_action = {e["action"]: e for e in eff}
    assert by_action["airflow:Access"] == {
        "action": "airflow:Access", "allowed": True, "policy": "DataEngineerAccess", "statement": "#0", "effect": "Allow"
    }
    assert by_action["vault:Access"]["allowed"] is False and by_action["vault:Access"]["policy"] is None

    groups = (await env.client.get("/groups", headers=h)).json()
    assert groups == [{"name": "de", "member_count": 1}]
    g = (await env.client.get("/groups/de", headers=h)).json()
    assert [m["username"] for m in g["members"]] == ["mike"] and g["policies"] == ["DataEngineerAccess"]


async def test_user_and_group_mutations_audited(env):
    h = env.as_user(env.admin)
    r = await env.client.post("/groups", headers=h, json={"name": "ops"})
    assert r.status_code == 200
    assert (await env.client.post("/groups", headers=h, json={"name": "ops"})).status_code == 409
    assert (await env.client.post("/groups", headers=h, json={"name": "role:x"})).status_code == 422
    assert (await env.client.put(f"/users/{env.mike}/groups/ops", headers=h)).status_code == 200
    assert (await env.client.delete(f"/users/{env.mike}/groups/ops", headers=h)).status_code == 200
    r = await env.client.post(f"/users/{env.mike}/reset-password", headers=h)
    assert r.json() == {"temporary_password": f"reset-{env.mike}"}
    assert (await env.client.patch(f"/users/{env.mike}", headers=h, json={"enabled": False})).status_code == 200
    assert env.kc.users[env.mike]["enabled"] is False
    actions = await env.audit_actions()
    for a in ("CreateGroup", "AddUserToGroup", "RemoveUserFromGroup", "ResetPassword", "SetUserEnabled"):
        assert a in actions
    for row in await store.list_audit(env.conn):
        assert "reset-" not in str(row["before"]) + str(row["after"])


async def test_simulate_returns_deciding_statement(env):
    h = env.as_user(env.admin)
    doc = {
        "Version": "2026-10-09",
        "Statement": [
            {"Sid": "All", "Effect": "Allow", "Action": "*", "Resource": "*"},
            {"Sid": "NoSecrets", "Effect": "Deny", "Action": "vault:*", "Resource": "*"},
        ],
    }
    await store.create_policy(env.conn, "MostThings", "", doc)
    await store.attach(env.conn, "MostThings", "user", env.mike)
    r = await env.client.post("/simulate", headers=h, json={"user_id": env.mike, "action": "vault:Access"})
    assert r.status_code == 200
    assert r.json() == {"allowed": False, "policy": "MostThings", "statement": "NoSecrets", "effect": "Deny"}
    r = await env.client.post("/simulate", headers=h, json={"user_id": env.mike, "action": "trino:Access"})
    assert r.json()["allowed"] is True
    assert (await env.client.post("/simulate", headers=h, json={"user_id": env.mike, "action": "x:Y"})).status_code == 422
    assert (await env.client.post("/simulate", headers=h, json={"user_id": NOPE, "action": "trino:Access"})).status_code == 404


async def test_catalog_lists_actions(env):
    body = (await env.client.get("/catalog", headers=env.as_user(env.admin))).json()
    assert body["actions"][0] == "portal:Access" and body["actions"][-1] == "superset:Access"


@pytest.mark.parametrize("deny_action", ["iam:View", "iam:*"])
@pytest.mark.parametrize("how", ["attach", "edit"])
async def test_deny_view_on_last_admin_is_409(env, how, deny_action):
    deny = {"Version": "2026-10-09", "Statement": [{"Effect": "Deny", "Action": deny_action, "Resource": "*"}]}
    h = env.as_user(env.admin)
    if how == "attach":
        await store.create_policy(env.conn, "Quarantine", "", deny)
        before = await _snapshot(env)
        body = {"policy": "Quarantine", "principal_type": "user", "principal_id": env.admin}
        r = await env.client.put("/attachments", headers=h, json=body)
    else:
        await store.create_policy(env.conn, "Harmless", "", ALLOW_ALL)
        await store.attach(env.conn, "Harmless", "user", env.admin)
        before = await _snapshot(env)
        r = await env.client.put("/policies/Harmless", headers=h, json={"description": "", "document": deny})
    assert r.status_code == 409, r.text
    assert "iam:View" in r.json()["detail"] and "iam:ManagePolicies" in r.json()["detail"]
    assert await _snapshot(env) == before


async def test_deny_portal_no_longer_locks_out_via_api(env):
    deny = {"Version": "2026-10-09", "Statement": [{"Effect": "Deny", "Action": "portal:Access", "Resource": "*"}]}
    await store.create_policy(env.conn, "Quarantine", "", deny)
    body = {"policy": "Quarantine", "principal_type": "user", "principal_id": env.admin}
    r = await env.client.put("/attachments", headers=env.as_user(env.admin), json=body)
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("name", ["Ops,Admins", "a,", ",b"])
async def test_group_name_with_comma_rejected(env, name):
    r = await env.client.post("/groups", headers=env.as_user(env.admin), json={"name": name})
    assert r.status_code == 422
    assert name not in env.kc.groups.values()


@pytest.mark.parametrize("bad", ["nope", "a%3Fx", "x.y", "ABCDEF00-0000-4000-8000-00000000000A", f"{NOPE}x"])
async def test_non_uuid_user_id_in_path_is_422(env, bad):
    h = env.as_user(env.admin)
    before = await _snapshot(env)
    for method, path, kw in (
        ("GET", f"/users/{bad}", {}),
        ("GET", f"/users/{bad}/effective", {}),
        ("PATCH", f"/users/{bad}", {"json": {"enabled": False}}),
        ("POST", f"/users/{bad}/reset-password", {}),
        ("DELETE", f"/users/{bad}", {}),
        ("PUT", f"/users/{bad}/groups/de", {}),
        ("DELETE", f"/users/{bad}/groups/de", {}),
    ):
        r = await env.client.request(method, path, headers=h, **kw)
        assert r.status_code == 422, (method, path, r.status_code)
    assert await _snapshot(env) == before


async def test_non_uuid_user_id_in_body_is_422(env):
    h = env.as_user(env.admin)
    before = await _snapshot(env)
    for pid in (f"{env.mike}?x", "nope", "..", f"{env.mike} "):
        body = {"policy": "DataEngineerAccess", "principal_type": "user", "principal_id": pid}
        assert (await env.client.put("/attachments", headers=h, json=body)).status_code == 422
        assert (await env.client.request("DELETE", "/attachments", headers=h, json=body)).status_code == 422
        r = await env.client.post("/simulate", headers=h, json={"user_id": pid, "action": "trino:Access"})
        assert r.status_code == 422
    assert await _snapshot(env) == before
    body = {"policy": "DataEngineerAccess", "principal_type": "group", "principal_id": "de"}
    assert (await env.client.request("DELETE", "/attachments", headers=h, json=body)).status_code == 200


@pytest.mark.parametrize("site", ["cross-site", "same-site", "none"])
async def test_cross_site_mutation_forbidden(env, site):
    h = {**env.as_user(env.admin), "Sec-Fetch-Site": site}
    before = await _snapshot(env)
    r = await env.client.post(f"/users/{env.mike}/reset-password", headers=h)
    assert r.status_code == 403
    r = await env.client.post("/groups", headers=h, json={"name": "evil"})
    assert r.status_code == 403
    assert await _snapshot(env) == before
    assert (await env.client.get("/me", headers=h)).status_code == 200


@pytest.mark.parametrize("site", [None, "same-origin"])
async def test_same_origin_or_missing_fetch_site_allowed(env, site):
    h = env.as_user(env.admin)
    if site:
        h["Sec-Fetch-Site"] = site
    assert (await env.client.post("/groups", headers=h, json={"name": f"ok-{site}"})).status_code == 200


async def test_keycloak_400_is_422_with_message(env, monkeypatch):
    from iam.keycloak import KeycloakRejected

    async def reject(*a, **kw):
        raise KeycloakRejected("invalidEmailMessage")

    monkeypatch.setattr(env.kc, "create_user", reject)
    r = await env.client.post(
        "/users", headers=env.as_user(env.admin), json={"username": "x", "email": "bad@", "first_name": "", "last_name": ""}
    )
    assert r.status_code == 422
    assert "invalidEmailMessage" in r.json()["detail"]
    assert "CreateUser" not in await env.audit_actions()
