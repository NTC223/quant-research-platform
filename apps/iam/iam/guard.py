from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from iam import store
from iam.keycloak import KeycloakAdmin
from iam.policy import evaluate

MANAGE_POLICIES = "iam:ManagePolicies"
MANAGER_ACTIONS = ("iam:View", MANAGE_POLICIES)


class LockoutError(Exception):
    pass


@dataclass(frozen=True)
class UserView:
    sub: str
    username: str
    enabled: bool
    groups: frozenset[str]


@dataclass(frozen=True)
class IamState:
    users: tuple[UserView, ...]
    policies: Mapping[str, dict]
    attachments: frozenset[tuple[str, str, str]]

    def without_user(self, sub: str) -> IamState:
        return replace(
            self,
            users=tuple(u for u in self.users if u.sub != sub),
            attachments=frozenset(a for a in self.attachments if not (a[1] == "user" and a[2] == sub)),
        )

    def _map_user(self, sub: str, fn) -> IamState:
        return replace(self, users=tuple(fn(u) if u.sub == sub else u for u in self.users))

    def with_enabled(self, sub: str, enabled: bool) -> IamState:
        return self._map_user(sub, lambda u: replace(u, enabled=enabled))

    def with_membership(self, sub: str, group: str, member: bool) -> IamState:
        def fn(u: UserView) -> UserView:
            groups = u.groups | {group} if member else u.groups - {group}
            return replace(u, groups=frozenset(groups))

        return self._map_user(sub, fn)

    def with_attachment(self, policy: str, ptype: str, pid: str, attached: bool) -> IamState:
        item = (policy, ptype, pid)
        atts = self.attachments | {item} if attached else self.attachments - {item}
        return replace(self, attachments=frozenset(atts))

    def with_policy(self, name: str, document: dict | None) -> IamState:
        policies = dict(self.policies)
        if document is None:
            policies.pop(name, None)
        else:
            policies[name] = document
        return replace(self, policies=policies)

    def without_group(self, name: str) -> IamState:
        return replace(
            self,
            users=tuple(replace(u, groups=u.groups - {name}) for u in self.users),
            attachments=frozenset(a for a in self.attachments if not (a[1] == "group" and a[2] == name)),
        )


def policies_of(state: IamState, user: UserView) -> list[tuple[str, dict]]:
    names = {
        policy
        for policy, ptype, pid in state.attachments
        if (ptype == "user" and pid == user.sub) or (ptype == "group" and pid in user.groups)
    }
    return [(n, state.policies[n]) for n in sorted(names) if n in state.policies]


def managers(state: IamState) -> list[str]:
    return [
        u.sub
        for u in state.users
        if u.enabled and all(evaluate(policies_of(state, u), a).allowed for a in MANAGER_ACTIONS)
    ]


def ensure_manager_remains(state: IamState) -> None:
    if not managers(state):
        raise LockoutError(f"this operation would leave no enabled user with all of {', '.join(MANAGER_ACTIONS)}")


async def load_state(kc: KeycloakAdmin, conn) -> IamState:
    users = []
    for raw in await kc.list_users():
        groups = await kc.user_groups(raw["id"])
        users.append(
            UserView(raw["id"], raw.get("username", ""), bool(raw.get("enabled", False)), frozenset(groups))
        )
    policies = {p.name: p.document for p in await store.list_policies(conn)}
    attachments = frozenset(await store.all_attachments(conn))
    return IamState(users=tuple(users), policies=policies, attachments=attachments)
