import ipaddress
import logging

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError

from app.core.config import get_settings
from app.db.pool import get_conn
from app.core.security import verify_keycloak_token
from app.db.users import UserRow as User, upsert_user_from_claims
from app.crud.user import get_user_by_id
from app.schemas.auth import UserResponse

router = APIRouter()
security = HTTPBearer(auto_error=False)
logger = logging.getLogger(__name__)

FORWARDED_ACCESS_TOKEN_HEADER = "X-Auth-Request-Access-Token"


async def bearer_credentials(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> HTTPAuthorizationCredentials | None:
    forwarded = request.headers.get(FORWARDED_ACCESS_TOKEN_HEADER)
    if forwarded:
        return HTTPAuthorizationCredentials(scheme="Bearer", credentials=forwarded)
    return credentials


def _client_duoc_tin(client_host: str | None, cidrs: str) -> bool:
    if not client_host:
        return False
    try:
        ip = ipaddress.ip_address(client_host)
    except ValueError:
        return False
    for phan in cidrs.split(","):
        phan = phan.strip()
        if not phan:
            continue
        try:
            if ip in ipaddress.ip_network(phan, strict=False):
                return True
        except ValueError:
            continue
    return False


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_credentials),
    db: asyncpg.Connection = Depends(get_conn),
) -> User:
    settings = get_settings()

    if settings.dev_trust_identity_header:
        danh_tinh = request.headers.get(settings.dev_identity_header)
        if danh_tinh:
            if not _client_duoc_tin(
                request.client.host if request.client else None,
                settings.dev_trust_client_cidrs,
            ):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Dev identity header rejected: client ngoài dải tin cậy",
                )
            user = await upsert_user_from_claims(
                db,
                {
                    "sub": f"dev:{danh_tinh}",
                    "email": f"{danh_tinh}@dev.local",
                    "preferred_username": danh_tinh,
                    "email_verified": True,
                },
            )
            return user

    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = verify_keycloak_token(credentials.credentials)
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user = await upsert_user_from_claims(db, payload)
    except PermissionError as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e),
        )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user",
        )

    return user


@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: int,
    _: User = Depends(get_current_user),
    db: asyncpg.Connection = Depends(get_conn),
) -> User:
    user = await get_user_by_id(db, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    return user
