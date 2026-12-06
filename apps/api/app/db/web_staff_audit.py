from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import asyncpg

ActorKind = Literal["staff", "cli"]
ActorStatus = Literal["current", "former"]
Role = Literal["moderator", "lead"]

_AUDIT_COLUMNS = (
    "a.id, a.actor_user_id, u.username as actor_username, a.actor_kind, "
    "a.action, a.target_type, a.target_id, a.before, a.after, a.reason, a.created_at, "
    "term.role as actor_role_at_time"
)

_AUDIT_FROM = (
    "web_staff_audit a "
    "left join users u on u.id = a.actor_user_id"
)

_TERM_LATERAL = (
    "left join lateral ("
    " select t.role from web_staff t"
    " where t.user_id = a.actor_user_id"
    "   and t.granted_at <= a.created_at"
    "   and (t.revoked_at is null or a.created_at < t.revoked_at)"
    " order by t.granted_at desc, t.id desc limit 1"
    ") term on true"
)


@dataclass(slots=True)
class AuditRow:
    id: int
    actor_user_id: int | None
    actor_username: str | None
    actor_kind: ActorKind
    action: str
    target_type: str
    target_id: int | None
    before: dict | None
    after: dict | None
    reason: str | None
    created_at: datetime
    actor_role_at_time: str | None


async def record(
    conn,
    *,
    actor_user_id: int | None,
    actor_kind: ActorKind,
    action: str,
    target_type: str,
    target_id: int | None,
    before: dict | None = None,
    after: dict | None = None,
    reason: str | None = None,
) -> int:
    rec_id = await conn.fetchval(
        """
        insert into web_staff_audit (
            actor_user_id, actor_kind, action, target_type, target_id, before, after, reason
        )
        values ($1, $2, $3, $4, $5, $6, $7, $8)
        returning id
        """,
        actor_user_id, actor_kind, action, target_type, target_id, before, after, reason,
    )
    return rec_id


def _build_filter(
    *,
    include_lateral: bool,
    actor_user_id: int | None = None,
    actor_status: ActorStatus | None = None,
    actor_role: Role | None = None,
    action: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> tuple[str, list[object]]:
    params: list[object] = []
    conditions: list[str] = []

    if actor_user_id is not None:
        params.append(actor_user_id)
        conditions.append(f"a.actor_user_id = ${len(params)}")

    if actor_status == "current":
        conditions.append(
            "exists(select 1 from web_staff w where w.user_id = a.actor_user_id and w.revoked_at is null)"
        )
    elif actor_status == "former":
        conditions.append(
            "a.actor_user_id is not null and not exists(select 1 from web_staff w where w.user_id = a.actor_user_id and w.revoked_at is null)"
        )

    need_lateral = include_lateral or (actor_role is not None)

    if actor_role is not None:
        params.append(actor_role)
        conditions.append(f"term.role = ${len(params)}")

    if action is not None:
        params.append(action)
        conditions.append(f"a.action = ${len(params)}")

    if since is not None:
        params.append(since)
        conditions.append(f"a.created_at >= ${len(params)}")

    if until is not None:
        params.append(until)
        conditions.append(f"a.created_at <= ${len(params)}")

    from_sql = f"{_AUDIT_FROM} {_TERM_LATERAL}" if need_lateral else _AUDIT_FROM
    where_sql = (" where " + " and ".join(conditions)) if conditions else ""
    return f"from {from_sql}{where_sql}", params


async def list_entries(
    conn,
    *,
    actor_user_id: int | None = None,
    actor_status: ActorStatus | None = None,
    actor_role: Role | None = None,
    action: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    skip: int = 0,
    limit: int = 50,
) -> list[AuditRow]:
    from_where_sql, params = _build_filter(
        include_lateral=True,
        actor_user_id=actor_user_id,
        actor_status=actor_status,
        actor_role=actor_role,
        action=action,
        since=since,
        until=until,
    )
    skip_idx = len(params) + 1
    limit_idx = len(params) + 2
    query_sql = (
        f"select {_AUDIT_COLUMNS} {from_where_sql} "
        f"order by a.created_at desc, a.id desc offset ${skip_idx} limit ${limit_idx}"
    )
    recs = await conn.fetch(query_sql, *params, skip, limit)
    return [AuditRow(**dict(r)) for r in recs]


async def count_entries(
    conn,
    *,
    actor_user_id: int | None = None,
    actor_status: ActorStatus | None = None,
    actor_role: Role | None = None,
    action: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> int:
    from_where_sql, params = _build_filter(
        include_lateral=False,
        actor_user_id=actor_user_id,
        actor_status=actor_status,
        actor_role=actor_role,
        action=action,
        since=since,
        until=until,
    )
    query_sql = f"select count(*) {from_where_sql}"
    return await conn.fetchval(query_sql, *params)
