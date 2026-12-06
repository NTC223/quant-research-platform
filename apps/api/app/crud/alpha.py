from typing import Sequence

import asyncpg

from app.db import alpha as repo
from app.db.alpha import AlphaRow
from app.schemas.alpha import AlphaCreate, AlphaUpdate, SimulationSettings


async def get_alpha(db: asyncpg.Connection, alpha_id: int) -> AlphaRow | None:
    return await repo.get_alpha(db, alpha_id)


async def get_alphas(db: asyncpg.Connection, *, user_id: int | None = None,
                     status: str | None = None, exclude_status: str | None = None,
                     submitted: bool | None = None,
                     q: str | None = None,
                     sort: str = "created_at", order: str = "desc",
                     skip: int = 0, limit: int = 100,
                     filters: list | None = None) -> Sequence[AlphaRow]:
    return await repo.list_alphas(db, user_id=user_id, status=status,
                                  exclude_status=exclude_status, submitted=submitted, q=q,
                                  sort=sort, order=order, skip=skip, limit=limit,
                                  filters=filters)


async def create_alpha(db: asyncpg.Connection, alpha_in: AlphaCreate,
                       owner_id: int) -> AlphaRow:
    row, _ = await create_or_get_alpha_with_status(db, alpha_in, owner_id)
    return row


async def create_or_get_alpha_with_status(db: asyncpg.Connection, alpha_in: AlphaCreate,
                                         owner_id: int) -> tuple[AlphaRow, bool]:
    from app.services.dsl import compile_and_wrap
    from app.services.alpha_identity import complete_settings

    raw_settings = (
        alpha_in.settings.model_dump(mode="json")
        if isinstance(alpha_in.settings, SimulationSettings)
        else (getattr(alpha_in, "settings", {}) or {})
    )
    settings = complete_settings(raw_settings)

    return await repo.create_or_get_alpha(
        db,
        user_id=owner_id,
        name=alpha_in.name,
        tags=list(alpha_in.tags or []),
        expression=alpha_in.raw_code,
        settings=settings,
        compile=lambda new_id: compile_and_wrap(alpha_in.raw_code, alpha_id=str(new_id)),
    )


async def update_alpha(db: asyncpg.Connection, alpha: AlphaRow,
                       alpha_in: AlphaUpdate) -> AlphaRow:
    update_data = alpha_in.model_dump(exclude_unset=True)
    name = update_data.get("name")
    tags = update_data.get("tags")
    updated = await repo.update_alpha(db, alpha.id, name=name, tags=tags)
    return updated if updated is not None else alpha


async def count_alphas(db: asyncpg.Connection, *, user_id: int | None = None,
                       status: str | None = None, exclude_status: str | None = None,
                       submitted: bool | None = None,
                       q: str | None = None, filters: list | None = None) -> int:
    return await repo.count_alphas(db, user_id=user_id, status=status,
                                   exclude_status=exclude_status, submitted=submitted, q=q,
                                   filters=filters)
