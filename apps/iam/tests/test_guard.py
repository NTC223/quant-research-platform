import pytest

from iam import store
from iam.guard import (
    IamState,
    LockoutError,
    UserView,
    ensure_manager_remains,
    load_state,
    managers,
    policies_of,
)

ADMIN_DOC = {
    "Version": "2026-10-09",
    "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}],
}
DE_DOC = {
    "Version": "2026-10-09",
    "Statement": [{"Effect": "Allow", "Action": ["portal:Access"], "Resource": "*"}],
}


def _state(extra_users=(), extra_attach=(), extra_policies=None):
    users = (
        UserView("a", "alice", True, frozenset()),
        UserView("m", "mike", True, frozenset({"de"})),
        *extra_users,
    )
    policies = {"AdministratorAccess": ADMIN_DOC, "DataEngineerAccess": DE_DOC}
    policies.update(extra_policies or {})
    attachments = frozenset(
        {
            ("AdministratorAccess", "user", "a"),
            ("DataEngineerAccess", "group", "de"),
            *extra_attach,
        }
    )
    return IamState(users=users, policies=policies, attachments=attachments)


def _via_group():
    s = _state(extra_policies={"AdminViaGroup": ADMIN_DOC})
    s = s.with_attachment("AdministratorAccess", "user", "a", False)
    s = s.with_membership("a", "admins", True)
    return s.with_attachment("AdminViaGroup", "group", "admins", True)


def test_only_admin_is_manager():
    s = _state()
    assert managers(s) == ["a"]
    ensure_manager_remains(s)


@pytest.mark.parametrize(
    "op",
    [
        lambda s: s.without_user("a"),
        lambda s: s.with_enabled("a", False),
        lambda s: s.with_attachment("AdministratorAccess", "user", "a", False),
    ],
)
def test_direct_admin_ops_lock_out(op):
    with pytest.raises(LockoutError):
        ensure_manager_remains(op(_state()))


def test_via_group_is_manager():
    assert managers(_via_group()) == ["a"]


@pytest.mark.parametrize(
    "op",
    [
        lambda s: s.with_membership("a", "admins", False),
        lambda s: s.without_group("admins"),
        lambda s: s.with_policy("AdminViaGroup", None),
    ],
)
def test_group_admin_ops_lock_out(op):
    with pytest.raises(LockoutError):
        ensure_manager_remains(op(_via_group()))


def test_second_admin_allows_ops():
    s = _via_group().with_attachment("AdministratorAccess", "user", "b", True)
    s = IamState(
        users=(*s.users, UserView("b", "bob", True, frozenset())),
        policies=s.policies,
        attachments=s.attachments,
    )
    for t in (
        s.without_user("a"),
        s.with_enabled("a", False),
        s.with_membership("a", "admins", False),
        s.without_group("admins"),
        s.with_policy("AdminViaGroup", None),
    ):
        ensure_manager_remains(t)


def test_immutable_and_policies_of_sorted():
    s = _state()
    s.with_enabled("a", False)
    assert s.users[0].enabled is True
    m = s.users[1]
    assert [n for n, _ in policies_of(s, m)] == ["DataEngineerAccess"]
    s2 = s.with_attachment("AdministratorAccess", "user", "m", True)
    assert [n for n, _ in policies_of(s2, m)] == ["AdministratorAccess", "DataEngineerAccess"]


def test_with_policy_replaces_document():
    s = _state().with_policy("X", DE_DOC)
    assert s.policies["X"] == DE_DOC


class FakeKC:
    async def list_users(self):
        return [
            {"id": "a", "username": "alice", "enabled": True},
            {"id": "m", "username": "mike", "enabled": False},
        ]

    async def user_groups(self, uid):
        return ["de"] if uid == "m" else []


async def test_load_state(conn):
    await store.attach(conn, "AdministratorAccess", "user", "a")
    await store.attach(conn, "DataEngineerAccess", "group", "de")
    st = await load_state(FakeKC(), conn)
    assert {u.sub: (u.username, u.enabled, u.groups) for u in st.users} == {
        "a": ("alice", True, frozenset()),
        "m": ("mike", False, frozenset({"de"})),
    }
    assert "AdministratorAccess" in st.policies
    assert ("DataEngineerAccess", "group", "de") in st.attachments
    assert managers(st) == ["a"]


def _deny(action: str) -> dict:
    return {"Version": "2026-10-09", "Statement": [{"Effect": "Deny", "Action": action, "Resource": "*"}]}


@pytest.mark.parametrize("action", ["iam:View", "iam:ManagePolicies", "iam:*"])
def test_deny_attached_to_last_admin_locks_out(action):
    s = _state(extra_policies={"NoAccess": _deny(action)})
    with pytest.raises(LockoutError, match="iam:ManagePolicies"):
        ensure_manager_remains(s.with_attachment("NoAccess", "user", "a", True))


def test_deny_portal_no_longer_locks_out():
    s = _via_group().with_policy("Quarantine", _deny("portal:Access"))
    s = s.with_attachment("Quarantine", "group", "admins", True)
    assert managers(s) == ["a"]
    d = _state(extra_policies={"NoPortal": _deny("portal:*")}).with_attachment("NoPortal", "user", "a", True)
    ensure_manager_remains(d)


def test_manage_policies_without_view_is_not_manager():
    only_manage = {"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": "iam:ManagePolicies", "Resource": "*"}]}
    s = _state(extra_policies={"OnlyManage": only_manage}).with_attachment("OnlyManage", "user", "m", True)
    assert managers(s) == ["a"]
    with pytest.raises(LockoutError):
        ensure_manager_remains(s.without_user("a"))
