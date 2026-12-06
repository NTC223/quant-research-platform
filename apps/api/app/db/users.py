from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import asyncpg

_COLUMNS = (
    "id, username, email, is_active, "
    "email_verified, keycloak_id, created_at, updated_at"
)

_UPDATABLE = frozenset({
    "email", "username", "is_active", "email_verified",
})


@dataclass(slots=True)
class UserRow:
    id: int
    username: str
    email: str
    is_active: bool
    email_verified: bool
    keycloak_id: str | None
    created_at: datetime
    updated_at: datetime


def _row(rec: asyncpg.Record | None) -> UserRow | None:
    return UserRow(**dict(rec)) if rec is not None else None


async def upsert_user_from_claims(conn, claims: dict) -> UserRow:
    sub = claims["sub"]
    email = claims.get("email")
    username = claims.get("preferred_username") or email or sub

    try:
        async with conn.transaction():
            rec = await conn.fetchrow(
                """
                insert into users (keycloak_id, email, username, is_active, email_verified)
                values ($1, $2, $3, true, $4)
                on conflict (keycloak_id) do update
                   set email = excluded.email,
                       username = excluded.username,
                       email_verified = excluded.email_verified,
                       updated_at = now()
                returning """ + _COLUMNS,
                sub, email, username, bool(claims.get("email_verified", False)),
            )
            return _row(rec)
    except asyncpg.exceptions.UniqueViolationError:
        if not claims.get("email_verified"):
            raise PermissionError("email chưa xác minh, không nối vào tài khoản sẵn có")

        rec = await conn.fetchrow(
            """
            update users set keycloak_id = $1, username = $2, email_verified = true,
                             updated_at = now()
             where email = $3
            returning """ + _COLUMNS,
            sub, username, email,
        )
        if rec is None:
            raise ValueError(f"không nối được danh tính cho sub={sub}")
        return _row(rec)


async def get_user(conn, user_id: int) -> UserRow | None:
    return _row(await conn.fetchrow(f"select {_COLUMNS} from users where id = $1", user_id))


async def get_user_by_username(conn, username: str) -> UserRow | None:
    return _row(await conn.fetchrow(
        f"select {_COLUMNS} from users where username = $1", username.lower()
    ))


async def get_user_by_email(conn, email: str) -> UserRow | None:
    return _row(await conn.fetchrow(
        f"select {_COLUMNS} from users where email = $1", email.lower()
    ))


async def list_users(conn, skip: int = 0, limit: int = 100) -> list[UserRow]:
    recs = await conn.fetch(
        f"select {_COLUMNS} from users order by created_at desc offset $1 limit $2",
        skip, limit,
    )
    return [_row(r) for r in recs]


async def create_user(conn, *, email: str, username: str,
                      keycloak_id: str | None = None) -> UserRow:
    return _row(await conn.fetchrow(
        "insert into users (email, username, keycloak_id) "
        f"values ($1, $2, $3) returning {_COLUMNS}",
        email.lower(), username.lower(), keycloak_id,
    ))


async def update_user(conn, user_id: int, changes: dict) -> UserRow | None:
    if not changes:
        return await get_user(conn, user_id)

    unknown = set(changes) - _UPDATABLE
    if unknown:
        raise ValueError(f"cột không nằm trong whitelist: {sorted(unknown)}")

    cols = sorted(changes)
    sets = ", ".join(f"{c} = ${i}" for i, c in enumerate(cols, start=1))
    values = [changes[c] for c in cols]
    return _row(await conn.fetchrow(
        f"update users set {sets}, updated_at = now() "
        f"where id = ${len(cols) + 1} returning {_COLUMNS}",
        *values, user_id,
    ))


async def delete_user(conn, user_id: int) -> None:
    await conn.execute("delete from users where id = $1", user_id)

