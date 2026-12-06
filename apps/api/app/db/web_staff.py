from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import asyncpg

Role = Literal["moderator", "lead"]

_STAFF_COLUMNS = (
    "s.user_id, u.username, "
    "case when pr.show_name then nullif(trim(concat_ws(' ', pr.first_name, pr.last_name)), '') end as full_name, "
    "u.email, s.role, s.granted_by, "
    "gb.username as granted_by_username, s.granted_at, s.revoked_at, s.revoked_by"
)
_STAFF_TABLES = (
    "web_staff s "
    "join users u on u.id = s.user_id "
    "left join auth.user_profiles pr on pr.user_id = u.id "
    "left join users gb on gb.id = s.granted_by"
)

_LATEST_STAFF_CTE = (
    "with latest_staff as ("
    " select distinct on (user_id) id, user_id, role, granted_by, granted_at, revoked_at, revoked_by"
    " from web_staff"
    " order by user_id, granted_at desc, id desc"
    ")"
)
_LATEST_STAFF_TABLES = (
    "latest_staff s "
    "join users u on u.id = s.user_id "
    "left join auth.user_profiles pr on pr.user_id = u.id "
    "left join users gb on gb.id = s.granted_by"
)

_TERM_COLUMNS = (
    "s.id, s.user_id, s.role, s.granted_by, "
    "gb.username as granted_by_username, s.granted_at, "
    "s.revoked_by, rb.username as revoked_by_username, s.revoked_at"
)
_TERM_TABLES = (
    "web_staff s "
    "left join users gb on gb.id = s.granted_by "
    "left join users rb on rb.id = s.revoked_by"
)

_CANDIDATE_COLUMNS = (
    "u.id as user_id, u.username, u.email, "
    "case when pr.show_name then nullif(trim(concat_ws(' ', pr.first_name, pr.last_name)), '') end as full_name, "
    "s.role as active_role"
)


@dataclass(slots=True)
class TermRow:
    id: int
    user_id: int
    role: Role
    granted_by: int | None
    granted_by_username: str | None
    granted_at: datetime
    revoked_by: int | None
    revoked_by_username: str | None
    revoked_at: datetime | None


@dataclass(slots=True)
class StaffRow:
    user_id: int
    username: str
    full_name: str | None
    email: str
    role: Role
    granted_by: int | None
    granted_by_username: str | None
    granted_at: datetime
    revoked_at: datetime | None
    revoked_by: int | None


@dataclass(slots=True)
class CandidateRow:
    user_id: int
    username: str
    email: str
    full_name: str | None
    active_role: Role | None


def _row(rec: asyncpg.Record | None) -> StaffRow | None:
    return StaffRow(**dict(rec)) if rec is not None else None


async def get_active_role(conn, user_id: int) -> Role | None:
    return await conn.fetchval(
        "select role from web_staff where user_id = $1 and revoked_at is null",
        user_id,
    )


async def get_staff(conn, user_id: int) -> StaffRow | None:
    rec = await conn.fetchrow(
        f"select {_STAFF_COLUMNS} from {_STAFF_TABLES} "
        "where s.user_id = $1 "
        "order by s.granted_at desc, s.id desc limit 1",
        user_id,
    )
    return _row(rec)


async def list_staff(conn) -> list[StaffRow]:
    recs = await conn.fetch(
        f"{_LATEST_STAFF_CTE} "
        f"select {_STAFF_COLUMNS} from {_LATEST_STAFF_TABLES} "
        "order by (s.revoked_at is not null) asc, "
        "(case when s.revoked_at is null then (s.role <> 'lead') else false end) asc, "
        "(case when s.revoked_at is null then s.granted_at else s.revoked_at end) desc, "
        "s.id desc"
    )
    return [_row(r) for r in recs]


async def list_terms(conn, user_ids: list[int]) -> dict[int, list[TermRow]]:
    if not user_ids:
        return {}
    recs = await conn.fetch(
        f"select {_TERM_COLUMNS} from {_TERM_TABLES} "
        "where s.user_id = any($1::bigint[]) "
        "order by s.granted_at desc, s.id desc",
        user_ids,
    )
    result: dict[int, list[TermRow]] = {}
    for r in recs:
        row = TermRow(**dict(r))
        result.setdefault(row.user_id, []).append(row)
    return result


async def grant(conn, *, user_id: int, role: Role, granted_by: int | None) -> StaffRow:
    async with conn.transaction():
        active = await conn.fetchrow(
            "select id, role from web_staff where user_id = $1 and revoked_at is null",
            user_id,
        )
        if active is not None:
            if active["role"] == role:
                raise ValueError("already active")
            await conn.execute(
                """
                update web_staff
                   set revoked_at = clock_timestamp(),
                       revoked_by = $2
                 where id = $1
                """,
                active["id"], granted_by,
            )

        await conn.execute(
            """
            insert into web_staff (user_id, role, granted_by, granted_at, revoked_at, revoked_by)
            values ($1, $2, $3, clock_timestamp(), null, null)
            """,
            user_id, role, granted_by,
        )
        staff = await get_staff(conn, user_id)
        if staff is None:
            raise ValueError(f"không tìm thấy staff user_id={user_id} sau khi grant")
        return staff


async def revoke(conn, *, user_id: int, revoked_by: int | None) -> StaffRow | None:
    res = await conn.execute(
        """
        update web_staff
           set revoked_at = clock_timestamp(),
               revoked_by = $2
         where user_id = $1 and revoked_at is null
        """,
        user_id, revoked_by,
    )
    if res == "UPDATE 0":
        return None
    return await get_staff(conn, user_id)


async def search_candidates(conn, q: str, limit: int = 20) -> list[CandidateRow]:
    pattern = f"%{q}%"
    recs = await conn.fetch(
        f"select {_CANDIDATE_COLUMNS} "
        "from users u "
        "left join auth.user_profiles pr on pr.user_id = u.id "
        "left join web_staff s on s.user_id = u.id and s.revoked_at is null "
        "where u.is_active = true and (u.username ilike $1 or u.email ilike $1) "
        "order by u.username asc limit $2",
        pattern, limit,
    )
    return [CandidateRow(**dict(r)) for r in recs]
