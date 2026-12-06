from typing import Sequence

import asyncpg

from app.db.alpha import AlphaRow as Alpha
from app.schemas.alpha import AlphaStatus
from app.crud.alpha import get_alpha, get_alphas, create_alpha, update_alpha
from app.schemas.alpha import AlphaCreate, AlphaUpdate


class AlphaService:
    def __init__(self, db: asyncpg.Connection):
        self.db = db

    async def list_alphas(
        self,
        page: int = 1,
        size: int = 20,
        status: AlphaStatus | None = None,
        owner_id: int | None = None,
    ) -> tuple[int, Sequence[Alpha]]:
        return await get_alphas(
            self.db,
            page=page,
            size=size,
            status=status,
            owner_id=owner_id,
        )

    async def get_alpha(self, alpha_id: int) -> Alpha | None:
        return await get_alpha(self.db, alpha_id)

    async def create_alpha(
        self,
        alpha_in: AlphaCreate,
        owner_id: int,
    ) -> Alpha:
        return await create_alpha(self.db, alpha_in, owner_id)

    async def update_alpha(
        self,
        alpha_id: int,
        alpha_in: AlphaUpdate,
        user_id: int,
    ) -> Alpha:
        alpha = await get_alpha(self.db, alpha_id)
        if not alpha:
            raise ValueError("Alpha not found")

        if alpha.owner_id != user_id:
            raise PermissionError("Not authorized to update this alpha")

        return await update_alpha(self.db, alpha, alpha_in)
