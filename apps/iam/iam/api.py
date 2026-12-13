from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from iam import store
from iam.authz import get_kc, get_pool
from iam.catalog import ACTIONS, TILES
from iam.guard import IamState, LockoutError, ensure_manager_remains, load_state
from iam.identity import Principal, decode_groups, decode_header_value
from iam.keycloak import KeycloakRejected
from iam.policy import PolicyError, evaluate, validate_document

log = logging.getLogger("iam.api")


async def _same_origin_mutation(request: Request) -> None:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    site = request.headers.get("Sec-Fetch-Site")
    if site is not None and site != "same-origin":
        raise HTTPException(403, "state-changing request from outside the portal was rejected (Sec-Fetch-Site)")


router = APIRouter(dependencies=[Depends(_same_origin_mutation)])

_UUID_RE = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
UserId = Annotated[str, Path(pattern=_UUID_RE)]

VIEW, MANAGE_USERS, MANAGE_GROUPS, MANAGE_POLICIES = (
    "iam:View",
    "iam:ManageUsers",
    "iam:ManageGroups",
    "iam:ManagePolicies",
)


class Forbidden(Exception):
    def __init__(self, action: str):
        super().__init__(action)
        self.action = action


def _json(status: int, detail: str, **extra) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail, **extra})


def _handler(status: int, message):
    async def handle(request: Request, exc: Exception) -> JSONResponse:
        return _json(status, message(exc))

    return handle


async def _forbidden(request: Request, exc: Forbidden) -> JSONResponse:
    return _json(403, f"missing permission {exc.action}", action=exc.action)


async def _keycloak_down(request: Request, exc: httpx.HTTPError) -> JSONResponse:
    log.error("Keycloak lỗi: %r", exc)
    return _json(502, "Keycloak error; the operation was not performed")


async def _keycloak_rejected(request: Request, exc: KeycloakRejected) -> JSONResponse:
    return _json(422, f"Keycloak rejected: {exc}")


def add_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(Forbidden, _forbidden)
    app.add_exception_handler(httpx.HTTPError, _keycloak_down)
    app.add_exception_handler(KeycloakRejected, _keycloak_rejected)
    app.add_exception_handler(LockoutError, _handler(409, str))
    app.add_exception_handler(PolicyError, _handler(422, str))
    app.add_exception_handler(store.PolicyLocked, _handler(409, lambda e: f"policy {e} is locked and cannot be edited or deleted"))
    app.add_exception_handler(store.PolicyInUse, _handler(409, lambda e: f"policy {e} is attached — detach it first"))
    app.add_exception_handler(store.Conflict, _handler(409, lambda e: f"already exists: {e}"))
    app.add_exception_handler(store.NotFound, _handler(404, lambda e: f"not found: {e}"))


def current_principal(request: Request) -> Principal:
    h = request.headers
    sub = decode_header_value(h.get("X-Auth-Request-User", ""))
    if not sub:
        raise HTTPException(401, "not logged in")
    return Principal(
        sub=sub,
        username=decode_header_value(h.get("X-Auth-Request-Preferred-Username", "")),
        email=decode_header_value(h.get("X-Auth-Request-Email", "")),
        groups=decode_groups(h.get("X-Auth-Request-Groups")),
    )


async def get_conn(pool=Depends(get_pool)) -> AsyncIterator:
    async with pool.acquire() as conn:
        yield conn


def require(action: str):
    async def dep(me: Principal = Depends(current_principal), conn=Depends(get_conn)) -> Principal:
        if not evaluate(await store.policies_for(conn, me.sub, me.groups), action).allowed:
            raise Forbidden(action)
        return me

    return dep


@asynccontextmanager
async def _guarded(conn):
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('iam.mutate'))")
        yield


async def _audit(conn, me: Principal, action: str, target: str, before=None, after=None) -> None:
    await store.audit(conn, me.sub, me.username, action, target, before, after)


def _direct_policies(atts, ptype: str, pid: str) -> list[str]:
    return sorted(p for p, t, i in atts if t == ptype and i == pid)


def _user_out(u: dict) -> dict:
    return {
        "id": u["id"],
        "username": u.get("username", ""),
        "email": u.get("email", ""),
        "first_name": u.get("firstName", ""),
        "last_name": u.get("lastName", ""),
        "enabled": bool(u.get("enabled", False)),
    }


def _policy_out(p: store.Policy) -> dict:
    return asdict(p)


class NewUser(BaseModel):
    username: str = Field(min_length=1, max_length=255)
    email: str = Field(min_length=3, max_length=255)
    first_name: str = ""
    last_name: str = ""


class UserPatch(BaseModel):
    enabled: bool


class NewGroup(BaseModel):
    name: str = Field(min_length=1, max_length=255)

    @field_validator("name")
    @classmethod
    def _usable_name(cls, v: str) -> str:
        if v != v.strip() or "/" in v or v.startswith("role:"):
            raise ValueError("group name must not have leading/trailing whitespace or '/', or start with 'role:'")
        if "," in v:
            raise ValueError("group name must not contain ','")
        return v


class PolicyBody(BaseModel):
    description: str = ""
    document: dict


class NewPolicy(PolicyBody):
    name: str = Field(pattern=r"^[A-Za-z0-9+=.@_-]{1,128}$")


class Attachment(BaseModel):
    policy: str
    principal_type: Literal["user", "group"]
    principal_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def _user_id_is_uuid(self) -> "Attachment":
        if self.principal_type == "user" and re.fullmatch(_UUID_RE, self.principal_id) is None:
            raise ValueError("a user's principal_id must be a UUID")
        return self


class Simulate(BaseModel):
    user_id: str = Field(pattern=_UUID_RE)
    action: str


def _visible_tiles(policies) -> list:
    return [t for t in TILES if evaluate(policies, t.action).allowed]


@router.get("/me")
async def me(me: Principal = Depends(current_principal), conn=Depends(get_conn)) -> dict:
    policies = await store.policies_for(conn, me.sub, me.groups)

    def can(action: str) -> bool:
        return evaluate(policies, action).allowed

    return {
        "sub": me.sub,
        "username": me.username,
        "email": me.email,
        "groups": list(me.groups),
        "tiles": [{"service": t.service, "title": t.title, "url": t.url} for t in _visible_tiles(policies)],
        "can": {
            "view": can(VIEW),
            "manageUsers": can(MANAGE_USERS),
            "manageGroups": can(MANAGE_GROUPS),
            "managePolicies": can(MANAGE_POLICIES),
        },
    }


@router.get("/health")
async def health(request: Request, me: Principal = Depends(current_principal), pool=Depends(get_pool)) -> dict:
    async with pool.acquire() as conn:
        policies = await store.policies_for(conn, me.sub, me.groups)
    visible = {t.service for t in _visible_tiles(policies)}
    checked_at, statuses = await request.app.state.health.snapshot()
    return {
        "checked_at": checked_at.isoformat(),
        "services": {
            svc: {"state": st.state, "detail": st.detail} for svc, st in statuses.items() if svc in visible
        },
    }


@router.get("/catalog", dependencies=[Depends(require(VIEW))])
async def catalog() -> dict:
    return {"actions": list(ACTIONS)}


@router.get("/users", dependencies=[Depends(require(VIEW))])
async def list_users(kc=Depends(get_kc)) -> list[dict]:
    return [_user_out(u) for u in await kc.list_users()]


@router.get("/users/{user_id}", dependencies=[Depends(require(VIEW))])
async def get_user(user_id: UserId, kc=Depends(get_kc), conn=Depends(get_conn)) -> dict:
    user = _user_out(await kc.get_user(user_id))
    user["groups"] = await kc.user_groups(user_id)
    user["policies"] = _direct_policies(await store.all_attachments(conn), "user", user_id)
    return user


@router.get("/users/{user_id}/effective", dependencies=[Depends(require(VIEW))])
async def effective(user_id: UserId, kc=Depends(get_kc), conn=Depends(get_conn)) -> list[dict]:
    await kc.get_user(user_id)
    policies = await store.policies_for(conn, user_id, await kc.user_groups(user_id))
    return [{"action": a, **asdict(evaluate(policies, a))} for a in ACTIONS]


@router.post("/users")
async def create_user(body: NewUser, me=Depends(require(MANAGE_USERS)), kc=Depends(get_kc), conn=Depends(get_conn)) -> dict:
    uid, password = await kc.create_user(body.username, body.email, body.first_name, body.last_name)
    await _audit(conn, me, "CreateUser", f"user:{uid}", after=body.model_dump())
    return {"id": uid, "temporary_password": password}


async def _state_with_user(kc, conn, user_id: str) -> IamState:
    await kc.get_user(user_id)
    return await load_state(kc, conn)


@router.patch("/users/{user_id}")
async def set_enabled(
    user_id: UserId, body: UserPatch, me=Depends(require(MANAGE_USERS)), kc=Depends(get_kc), conn=Depends(get_conn)
) -> dict:
    async with _guarded(conn):
        state = await _state_with_user(kc, conn, user_id)
        before = next(u.enabled for u in state.users if u.sub == user_id)
        ensure_manager_remains(state.with_enabled(user_id, body.enabled))
        await _audit(conn, me, "SetUserEnabled", f"user:{user_id}", {"enabled": before}, {"enabled": body.enabled})
        await kc.set_enabled(user_id, body.enabled)
    return {"id": user_id, "enabled": body.enabled}


@router.post("/users/{user_id}/reset-password")
async def reset_password(user_id: UserId, me=Depends(require(MANAGE_USERS)), kc=Depends(get_kc), conn=Depends(get_conn)) -> dict:
    async with _guarded(conn):
        await kc.get_user(user_id)
        await _audit(conn, me, "ResetPassword", f"user:{user_id}")
        password = await kc.reset_password(user_id)
    return {"temporary_password": password}


@router.delete("/users/{user_id}")
async def delete_user(user_id: UserId, me=Depends(require(MANAGE_USERS)), kc=Depends(get_kc), conn=Depends(get_conn)) -> dict:
    async with _guarded(conn):
        state = await _state_with_user(kc, conn, user_id)
        ensure_manager_remains(state.without_user(user_id))
        user = next(u for u in state.users if u.sub == user_id)
        before = {
            "username": user.username,
            "groups": sorted(user.groups),
            "policies": _direct_policies(state.attachments, "user", user_id),
        }
        await store.delete_principal(conn, "user", user_id)
        await _audit(conn, me, "DeleteUser", f"user:{user_id}", before, None)
        await kc.delete_user(user_id)
    return {"id": user_id, "deleted": True}


async def _membership(conn, kc, me: Principal, user_id: str, group: str, member: bool) -> dict:
    async with _guarded(conn):
        state = await _state_with_user(kc, conn, user_id)
        gid = await kc.group_id(group)
        before = sorted(next(u.groups for u in state.users if u.sub == user_id))
        after_state = state.with_membership(user_id, group, member)
        ensure_manager_remains(after_state)
        after = sorted(next(u.groups for u in after_state.users if u.sub == user_id))
        action = "AddUserToGroup" if member else "RemoveUserFromGroup"
        await _audit(conn, me, action, f"user:{user_id}", {"groups": before}, {"groups": after})
        await (kc.add_to_group if member else kc.remove_from_group)(user_id, gid)
    return {"id": user_id, "groups": after}


@router.put("/users/{user_id}/groups/{group}")
async def add_to_group(user_id: UserId, group: str, me=Depends(require(MANAGE_USERS)), kc=Depends(get_kc), conn=Depends(get_conn)) -> dict:
    return await _membership(conn, kc, me, user_id, group, True)


@router.delete("/users/{user_id}/groups/{group}")
async def remove_from_group(
    user_id: UserId, group: str, me=Depends(require(MANAGE_USERS)), kc=Depends(get_kc), conn=Depends(get_conn)
) -> dict:
    return await _membership(conn, kc, me, user_id, group, False)


@router.get("/groups", dependencies=[Depends(require(VIEW))])
async def list_groups(kc=Depends(get_kc)) -> list[dict]:
    return [{"name": g["name"], "member_count": len(await kc.group_members(g["id"]))} for g in await kc.list_groups()]


@router.get("/groups/{name}", dependencies=[Depends(require(VIEW))])
async def get_group(name: str, kc=Depends(get_kc), conn=Depends(get_conn)) -> dict:
    members = await kc.group_members(await kc.group_id(name))
    return {
        "name": name,
        "members": [{"id": u["id"], "username": u.get("username", ""), "email": u.get("email", "")} for u in members],
        "policies": _direct_policies(await store.all_attachments(conn), "group", name),
    }


@router.post("/groups")
async def create_group(body: NewGroup, me=Depends(require(MANAGE_GROUPS)), kc=Depends(get_kc), conn=Depends(get_conn)) -> dict:
    async with _guarded(conn):
        await _audit(conn, me, "CreateGroup", f"group:{body.name}", None, {"name": body.name})
        await kc.create_group(body.name)
    return {"name": body.name}


@router.delete("/groups/{name}")
async def delete_group(name: str, me=Depends(require(MANAGE_GROUPS)), kc=Depends(get_kc), conn=Depends(get_conn)) -> dict:
    async with _guarded(conn):
        gid = await kc.group_id(name)
        state = await load_state(kc, conn)
        ensure_manager_remains(state.without_group(name))
        before = {
            "members": sorted(u.username for u in state.users if name in u.groups),
            "policies": _direct_policies(state.attachments, "group", name),
        }
        await store.delete_principal(conn, "group", name)
        await _audit(conn, me, "DeleteGroup", f"group:{name}", before, None)
        await kc.delete_group(gid)
    return {"name": name, "deleted": True}


@router.get("/policies", dependencies=[Depends(require(VIEW))])
async def list_policies(conn=Depends(get_conn)) -> list[dict]:
    return [_policy_out(p) for p in await store.list_policies(conn)]


@router.get("/policies/{name}", dependencies=[Depends(require(VIEW))])
async def get_policy(name: str, conn=Depends(get_conn)) -> dict:
    out = _policy_out(await store.get_policy(conn, name))
    out["attachments"] = [{"principal_type": t, "principal_id": i} for t, i in await store.attachments_of_policy(conn, name)]
    return out


@router.post("/policies")
async def create_policy(body: NewPolicy, me=Depends(require(MANAGE_POLICIES)), conn=Depends(get_conn)) -> dict:
    async with _guarded(conn):
        policy = await store.create_policy(conn, body.name, body.description, body.document)
        await _audit(conn, me, "CreatePolicy", f"policy:{body.name}", None, {"description": body.description, "document": body.document})
    return _policy_out(policy)


@router.put("/policies/{name}")
async def update_policy(
    name: str, body: PolicyBody, me=Depends(require(MANAGE_POLICIES)), kc=Depends(get_kc), conn=Depends(get_conn)
) -> dict:
    async with _guarded(conn):
        current = await store.get_policy(conn, name)
        if current.locked:
            raise store.PolicyLocked(name)
        validate_document(body.document)
        ensure_manager_remains((await load_state(kc, conn)).with_policy(name, body.document))
        policy = await store.update_policy(conn, name, body.description, body.document)
        await _audit(
            conn,
            me,
            "UpdatePolicy",
            f"policy:{name}",
            {"description": current.description, "document": current.document},
            {"description": body.description, "document": body.document},
        )
    return _policy_out(policy)


@router.delete("/policies/{name}")
async def delete_policy(name: str, me=Depends(require(MANAGE_POLICIES)), conn=Depends(get_conn)) -> dict:
    async with _guarded(conn):
        current = await store.get_policy(conn, name)
        if current.locked:
            raise store.PolicyLocked(name)
        if await store.attachments_of_policy(conn, name):
            raise store.PolicyInUse(name)
        await store.delete_policy(conn, name)
        await _audit(conn, me, "DeletePolicy", f"policy:{name}", {"description": current.description, "document": current.document}, None)
    return {"name": name, "deleted": True}


async def _attachment(conn, kc, me: Principal, body: Attachment, attached: bool) -> dict:
    ptype, pid = body.principal_type, body.principal_id
    async with _guarded(conn):
        await store.get_policy(conn, body.policy)
        if attached:
            await (kc.get_user(pid) if ptype == "user" else kc.group_id(pid))
        state = await load_state(kc, conn)
        ensure_manager_remains(state.with_attachment(body.policy, ptype, pid, attached))
        before = _direct_policies(state.attachments, ptype, pid)
        await (store.attach if attached else store.detach)(conn, body.policy, ptype, pid)
        after = _direct_policies(await store.all_attachments(conn), ptype, pid)
        action = "AttachPolicy" if attached else "DetachPolicy"
        await _audit(conn, me, action, f"{ptype}:{pid}", {"policies": before}, {"policies": after})
    return {"principal_type": ptype, "principal_id": pid, "policies": after}


@router.put("/attachments")
async def attach(body: Attachment, me=Depends(require(MANAGE_POLICIES)), kc=Depends(get_kc), conn=Depends(get_conn)) -> dict:
    return await _attachment(conn, kc, me, body, True)


@router.delete("/attachments")
async def detach(body: Attachment, me=Depends(require(MANAGE_POLICIES)), kc=Depends(get_kc), conn=Depends(get_conn)) -> dict:
    return await _attachment(conn, kc, me, body, False)


@router.post("/simulate", dependencies=[Depends(require(VIEW))])
async def simulate(body: Simulate, kc=Depends(get_kc), conn=Depends(get_conn)) -> dict:
    if body.action not in ACTIONS:
        raise PolicyError(f"action {body.action!r} is not in the catalog")
    await kc.get_user(body.user_id)
    policies = await store.policies_for(conn, body.user_id, await kc.user_groups(body.user_id))
    return asdict(evaluate(policies, body.action))


@router.get("/audit", dependencies=[Depends(require(VIEW))])
async def audit_log(
    limit: int = Query(100, ge=1, le=1000), target: str | None = None, conn=Depends(get_conn)
) -> list[dict]:
    return await store.list_audit(conn, limit, target)
