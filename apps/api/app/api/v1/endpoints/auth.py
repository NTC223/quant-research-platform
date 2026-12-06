import asyncpg
from fastapi import APIRouter, Depends
from fastapi.security import HTTPAuthorizationCredentials

from app.core.security import verify_keycloak_token
from app.db.pool import get_conn
from app.db.users import UserRow as User
from app.api.v1.endpoints.users import bearer_credentials, get_current_user
from app.schemas.auth import UserMeResponse
from app.crud.user import (
    count_user_alphas,
    count_user_simulations,
)

router = APIRouter()


@router.get("/me", response_model=UserMeResponse)
async def get_current_user_info(
    current_user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_credentials),
    db: asyncpg.Connection = Depends(get_conn),
) -> UserMeResponse:
    alphas_count = await count_user_alphas(db, current_user.id)
    simulations_count = await count_user_simulations(db, current_user.id)

    roles: list[str] = []
    if credentials:
        try:
            payload = verify_keycloak_token(credentials.credentials)
            roles = payload.get("roles", [])
        except Exception:
            roles = []

    return UserMeResponse(
        id=current_user.id,
        email=current_user.email,
        username=current_user.username,
        is_active=current_user.is_active,
        email_verified=current_user.email_verified,
        created_at=current_user.created_at,
        updated_at=current_user.updated_at,
        alphas_count=alphas_count or 0,
        simulations_count=simulations_count or 0,
        roles=roles,
    )
