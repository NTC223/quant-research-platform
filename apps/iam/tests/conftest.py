import os
from urllib.parse import parse_qs, urlparse

import asyncpg
import httpx
import pytest
import pytest_asyncio

from iam import store


FORBIDDEN_TEST_DBS = {"alpha_app"}


def _dsn_database(dsn: str) -> str:
    parsed = urlparse(dsn)
    query = parse_qs(parsed.query)
    for key in ("dbname", "database"):
        if query.get(key):
            return query[key][0]
    return parsed.path.lstrip("/")


def check_test_dsn(dsn: str) -> None:
    db = _dsn_database(dsn)
    if db in FORBIDDEN_TEST_DBS:
        pytest.exit(f"IAM_TEST_DSN trỏ vào DB {db!r} — test xoá schema iam, không chạy trên DB thật", returncode=2)


@pytest_asyncio.fixture
async def conn():
    dsn = os.environ.get("IAM_TEST_DSN")
    if not dsn:
        pytest.skip("IAM_TEST_DSN chưa đặt")
    check_test_dsn(dsn)
    c = await asyncpg.connect(dsn)
    try:
        await c.execute("DROP SCHEMA IF EXISTS iam CASCADE")
        await store.migrate(c)
        yield c
    finally:
        await c.close()


class FakeKeycloak:
    def __init__(self):
        self.users: dict[str, dict] = {}
        self.groups: dict[str, str] = {}
        self.members: dict[str, set[str]] = {}
        self.fail: set[str] = set()
        self._seq = 0

    def _check(self, method: str) -> None:
        if method in self.fail:
            raise httpx.ConnectError(f"keycloak giả: {method} lỗi")

    def _next(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq}"

    def _uuid(self) -> str:
        self._seq += 1
        return f"00000000-0000-4000-8000-{self._seq:012d}"

    def _user(self, user_id: str) -> dict:
        if user_id not in self.users:
            raise store.NotFound(f"/users/{user_id}")
        return self.users[user_id]

    def _group(self, group_id: str) -> str:
        if group_id not in self.groups:
            raise store.NotFound(f"/groups/{group_id}")
        return self.groups[group_id]

    def add_user(self, username: str, enabled: bool = True, groups: tuple[str, ...] = ()) -> str:
        uid = self._uuid()
        self.users[uid] = {"id": uid, "username": username, "email": f"{username}@x.org",
                           "firstName": "", "lastName": "", "enabled": enabled}
        for g in groups:
            gid = next((i for i, n in self.groups.items() if n == g), None) or self.add_group(g)
            self.members[gid].add(uid)
        return uid

    def add_group(self, name: str) -> str:
        gid = self._next("g")
        self.groups[gid] = name
        self.members[gid] = set()
        return gid

    async def list_users(self) -> list[dict]:
        self._check("list_users")
        return [dict(u) for u in self.users.values()]

    async def get_user(self, user_id: str) -> dict:
        self._check("get_user")
        return dict(self._user(user_id))

    async def create_user(self, username: str, email: str, first_name: str, last_name: str) -> tuple[str, str]:
        self._check("create_user")
        if any(u["username"] == username.lower() for u in self.users.values()):
            raise store.Conflict("/users")
        uid = self.add_user(username.lower())
        self.users[uid].update(email=email, firstName=first_name, lastName=last_name)
        return uid, f"tmp-{uid}"

    async def set_enabled(self, user_id: str, enabled: bool) -> None:
        self._check("set_enabled")
        self._user(user_id)["enabled"] = enabled

    async def reset_password(self, user_id: str) -> str:
        self._check("reset_password")
        self._user(user_id)
        return f"reset-{user_id}"

    async def delete_user(self, user_id: str) -> None:
        self._check("delete_user")
        self._user(user_id)
        del self.users[user_id]
        for m in self.members.values():
            m.discard(user_id)

    async def list_groups(self) -> list[dict]:
        self._check("list_groups")
        return [{"id": i, "name": n} for i, n in self.groups.items()]

    async def create_group(self, name: str) -> str:
        self._check("create_group")
        if name in self.groups.values():
            raise store.Conflict("/groups")
        return self.add_group(name)

    async def delete_group(self, group_id: str) -> None:
        self._check("delete_group")
        self._group(group_id)
        del self.groups[group_id]
        del self.members[group_id]

    async def user_groups(self, user_id: str) -> list[str]:
        self._check("user_groups")
        self._user(user_id)
        return [self.groups[g] for g, m in self.members.items() if user_id in m]

    async def group_members(self, group_id: str) -> list[dict]:
        self._check("group_members")
        self._group(group_id)
        return [dict(self.users[u]) for u in sorted(self.members[group_id])]

    async def add_to_group(self, user_id: str, group_id: str) -> None:
        self._check("add_to_group")
        self._user(user_id)
        self._group(group_id)
        self.members[group_id].add(user_id)

    async def remove_from_group(self, user_id: str, group_id: str) -> None:
        self._check("remove_from_group")
        self._user(user_id)
        self._group(group_id)
        self.members[group_id].discard(user_id)

    async def group_id(self, name: str) -> str:
        self._check("group_id")
        for i, n in self.groups.items():
            if n == name:
                return i
        raise store.NotFound(f"group {name}")


@pytest.fixture
def kc():
    return FakeKeycloak()
