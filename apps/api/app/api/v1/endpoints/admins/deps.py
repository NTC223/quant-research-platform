from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import asyncpg
from fastapi import Depends, HTTPException, status

from app.api.v1.endpoints.users import get_current_user
from app.db import web_staff as staff_repo
from app.db.pool import get_conn
from app.db.users import UserRow as User
from app.db.web_staff import Role


@dataclass(slots=True)
class StaffContext:
    user: User
    role: Role


def require_web_staff(min_role: Role = "moderator") -> Callable:
    async def _dependency(
        db: asyncpg.Connection = Depends(get_conn),
        current_user: User = Depends(get_current_user),
    ) -> StaffContext:
        role = await staff_repo.get_active_role(db, current_user.id)
        if role is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not a community staff member",
            )

        if min_role == "lead" and role != "lead":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Lead role required",
            )

        return StaffContext(user=current_user, role=role)

    return _dependency
