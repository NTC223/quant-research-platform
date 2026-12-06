from typing import Sequence

import asyncpg

from app.db import users as repo
from app.db.users import UserRow
from app.schemas.auth import UserCreate, UserUpdate


async def get_user(db: asyncpg.Connection, user_id: int) -> UserRow | None:
    return await repo.get_user(db, user_id)


async def get_user_by_id(db: asyncpg.Connection, user_id: int) -> UserRow | None:
    return await repo.get_user(db, user_id)


async def get_user_by_username(db: asyncpg.Connection, username: str) -> UserRow | None:
    return await repo.get_user_by_username(db, username)


async def get_user_by_email(db: asyncpg.Connection, email: str) -> UserRow | None:
    return await repo.get_user_by_email(db, email)


async def get_users(db: asyncpg.Connection, skip: int = 0, limit: int = 100) -> Sequence[UserRow]:
    return await repo.list_users(db, skip=skip, limit=limit)


async def create_user(db: asyncpg.Connection, user_in: UserCreate) -> UserRow:
    return await repo.create_user(
        db,
        email=user_in.email,
        username=user_in.username,
    )


async def update_user(db: asyncpg.Connection, user: UserRow, user_in: UserUpdate) -> UserRow:
    update_data = user_in.model_dump(exclude_unset=True)

    if "password" in update_data:
        update_data.pop("password")

    if "email" in update_data:
        update_data["email"] = update_data["email"].lower()

    return await repo.update_user(db, user.id, update_data)


async def delete_user(db: asyncpg.Connection, user_id: int) -> None:
    await repo.delete_user(db, user_id)


async def count_user_alphas(db: asyncpg.Connection, user_id: int) -> int:
    return await db.fetchval(
        "select count(*) from research.alpha where user_id = $1", user_id
    )


async def count_user_simulations(db: asyncpg.Connection, user_id: int) -> int:
    return await db.fetchval(
        "select count(*) from alpha_runs r "
        "join research.alpha a on a.id = r.alpha_id "
        "where a.user_id = $1",
        user_id,
    )
